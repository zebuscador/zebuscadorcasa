"""Cliente oficial da Shopee Affiliate Open API (GraphQL Brasil)."""

from __future__ import annotations

import hashlib
import json
import re
import time
import unicodedata
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlparse, urlsplit, urlunsplit

import requests

from src.config import load_env
from src.link_extractor import resolve_url_hops

SHOPEE_GRAPHQL_URL = "https://open-api.affiliate.shopee.com.br/graphql"


def get_shopee_credentials() -> tuple[str, str]:
    """Lê SHOPEE_APP_ID e SHOPEE_APP_SECRET do .env ou ambiente."""
    env = load_env()
    app_id = (env.get("SHOPEE_APP_ID") or "").strip()
    app_secret = (env.get("SHOPEE_APP_SECRET") or "").strip()
    return app_id, app_secret


def is_shopee_api_configured() -> bool:
    """Retorna True se App ID e App Secret da Shopee estiverem preenchidos."""
    app_id, app_secret = get_shopee_credentials()
    return bool(app_id and app_secret)


def _build_auth_header(
    app_id: str,
    app_secret: str,
    payload_str: str,
    timestamp: int | None = None,
) -> str:
    ts = int(time.time()) if timestamp is None else int(timestamp)
    base_str = f"{app_id}{ts}{payload_str}{app_secret}"
    signature = hashlib.sha256(base_str.encode("utf-8")).hexdigest()
    return f"SHA256 Credential={app_id}, Timestamp={ts}, Signature={signature}"


def _graphql_request(
    query: str,
    variables: dict[str, Any] | None = None,
    timeout: int = 20,
) -> dict[str, Any]:
    app_id, app_secret = get_shopee_credentials()
    if not app_id or not app_secret:
        raise ValueError(
            "SHOPEE_APP_ID e SHOPEE_APP_SECRET não configurados no arquivo .env."
        )

    body: dict[str, Any] = {"query": query}
    if variables:
        body["variables"] = variables

    payload_str = json.dumps(body, separators=(",", ":"), ensure_ascii=False)
    auth_header = _build_auth_header(app_id, app_secret, payload_str)

    try:
        resp = requests.post(
            SHOPEE_GRAPHQL_URL,
            data=payload_str.encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": auth_header,
            },
            timeout=timeout,
        )
    except requests.RequestException as exc:
        raise RuntimeError("Falha de conexão com a Shopee Affiliate Open API.") from exc

    try:
        parsed = resp.json()
    except ValueError as exc:
        raise RuntimeError(
            f"Resposta inválida da Shopee Open API (HTTP {resp.status_code})."
        ) from exc

    if resp.status_code >= 400:
        msg = parsed.get("message") or f"HTTP {resp.status_code}"
        raise RuntimeError(f"Erro na Shopee Open API: {msg}")

    errors = parsed.get("errors")
    if errors:
        first = errors[0] if isinstance(errors, list) and errors else errors
        msg = first.get("message") if isinstance(first, dict) else str(first)
        raise RuntimeError(f"Erro GraphQL Shopee: {msg}")

    return parsed.get("data") or {}


def _to_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _normalize_offer_node(node: dict[str, Any]) -> dict[str, Any]:
    raw_rate = _to_float(node.get("commissionRate"), 0.0)
    comissao_pct = round(raw_rate * 100, 2) if 0 < raw_rate <= 1 else round(raw_rate, 2)
    return {
        "item_id": str(node.get("itemId") or ""),
        "shop_id": str(node.get("shopId") or ""),
        "shop_name": str(node.get("shopName") or ""),
        "nome": str(node.get("productName") or "").strip(),
        "preco_min": round(_to_float(node.get("priceMin"), 0.0), 2),
        "preco_max": round(_to_float(node.get("priceMax"), 0.0), 2),
        "comissao_pct": comissao_pct,
        "comissao_valor": round(_to_float(node.get("commission"), 0.0), 2),
        "vendas": int(_to_float(node.get("sales"), 0)),
        "nota": round(_to_float(node.get("ratingStar"), 0.0), 2),
        "imagem_url": node.get("imageUrl") or None,
        "product_link": node.get("productLink") or None,
        "offer_link": node.get("offerLink") or None,
    }


def search_shopee_offers(
    keyword: str, limit: int = 5, sort_type: int = 2
) -> list[dict[str, Any]]:
    """Busca ofertas na Shopee Open API já retornando preço, comissão e link de afiliado."""
    query = """
    query ProductSearch($keyword: String, $limit: Int, $sortType: Int) {
      productOfferV2(keyword: $keyword, listType: 0, sortType: $sortType, page: 1, limit: $limit) {
        nodes {
          itemId
          shopId
          shopName
          productName
          priceMin
          priceMax
          commissionRate
          commission
          sales
          ratingStar
          imageUrl
          productLink
          offerLink
        }
      }
    }
    """
    data = _graphql_request(
        query,
        variables={"keyword": keyword, "limit": int(limit), "sortType": int(sort_type)},
    )
    nodes = ((data.get("productOfferV2") or {}).get("nodes")) or []
    return [_normalize_offer_node(n) for n in nodes if isinstance(n, dict)]


def get_shopee_product_by_id(item_id: int | str) -> dict[str, Any] | None:
    """Consulta um item específico da Shopee pelo itemId."""
    try:
        numeric_id = int(str(item_id).strip())
    except ValueError:
        return None
    if numeric_id <= 0:
        return None

    query = f"""
    {{
      productOfferV2(itemId: {numeric_id}, page: 1, limit: 1) {{
        nodes {{
          itemId
          shopId
          shopName
          productName
          priceMin
          priceMax
          commissionRate
          commission
          sales
          ratingStar
          imageUrl
          productLink
          offerLink
        }}
      }}
    }}
    """
    data = _graphql_request(query)
    nodes = ((data.get("productOfferV2") or {}).get("nodes")) or []
    if not nodes:
        return None
    return _normalize_offer_node(nodes[0])


def generate_shopee_short_link(
    origin_url: str, sub_ids: list[str] | None = None
) -> str:
    """Gera um link curto oficial de afiliado Shopee a partir de qualquer URL de produto."""
    mutation = """
    mutation ShortLink($originUrl: String!, $subIds: [String!]) {
      generateShortLink(input: { originUrl: $originUrl, subIds: $subIds }) {
        shortLink
      }
    }
    """
    data = _graphql_request(
        mutation,
        variables={
            "originUrl": origin_url.strip(),
            "subIds": sub_ids if sub_ids is not None else ["zebuscadorcasa"],
        },
    )
    short_link = ((data.get("generateShortLink") or {}).get("shortLink")) or ""
    if not short_link:
        raise RuntimeError("Shopee Open API não retornou shortLink.")
    return str(short_link)


_SHOPEE_TRACKING_PARAMS = {
    "mmp_pid",
    "uls_trackid",
    "gad_source",
    "gclid",
    "smtt",
    "sp_atk",
    "xptdk",
    "fbclid",
    "deep_and_web",
}


def convert_shopee_url_to_affiliate(url: str) -> str | None:
    """Resolve links da Shopee (incluindo bit.ly/s.shopee) e gera shortLink pessoal via API."""
    if not is_shopee_api_configured() or not (url or "").strip():
        return None

    target = url.strip()
    host = urlparse(target.lower()).netloc.split(":")[0]
    if "shopee.com.br" not in host:
        resolved = resolve_url_hops(target)
        if resolved:
            target = resolved

    resolved_host = urlparse(target.lower()).netloc.split(":")[0]
    if "shopee.com" not in resolved_host:
        return None

    parts = urlsplit(target)
    kept_params = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=False)
        if not k.lower().startswith(("utm_", "af_"))
        and k.lower() not in _SHOPEE_TRACKING_PARAMS
    ]
    clean_url = urlunsplit(
        (parts.scheme or "https", parts.netloc, parts.path, urlencode(kept_params), "")
    )
    try:
        return generate_shopee_short_link(clean_url)
    except Exception:
        return None


def check_shopee_api() -> dict[str, Any]:
    """Executa uma consulta leve para validar App ID e App Secret da Shopee."""
    query = """
    query HealthCheck {
      productOfferV2(limit: 1) {
        nodes {
          itemId
        }
      }
    }
    """
    data = _graphql_request(query)
    nodes = ((data.get("productOfferV2") or {}).get("nodes")) or []
    return {"ok": True, "sample_count": len(nodes)}


SHOPEE_ACCESSORY_BLOCKLIST = {
    "cesto",
    "peca",
    "pecas",
    "reposicao",
    "capa",
    "filtro",
    "refil",
    "suporte",
    "forma",
    "papel",
    "manteiga",
    "borracha",
    "tampa",
    "cabo",
    "grade",
    "alca",
    "puxador",
    "bico",
    "mangueira",
    "silicone",
    "grelha",
    "resistencia",
    "ducha fria",
    "desviador",
}

_NOISE_WORDS = {
    "de",
    "da",
    "do",
    "das",
    "dos",
    "e",
    "em",
    "com",
    "sem",
    "para",
    "por",
    "na",
    "no",
    "cor",
    "oleo",
    "potencia",
    "luxo",
    "eletrica",
    "eletrico",
    "preto",
    "preta",
    "branco",
    "branca",
    "dourado",
    "durado",
    "vermelho",
    "vermelha",
    "inox",
    "110v",
    "127v",
    "220v",
    "bivolt",
    "kw",
}


_SPEC_TOKEN_RE = re.compile(r"^\d+(?:[.,]\d+)?(?:w|v|l|ml|kg|g|kw|hz|un|x)$")

_COMPETING_BRANDS = {
    "mondial",
    "britania",
    "philco",
    "arno",
    "oster",
    "wap",
    "elgin",
    "electrolux",
    "brastemp",
    "consul",
    "cadence",
    "agratto",
    "midea",
    "lorenzetti",
    "hydra",
    "fame",
    "zagonel",
}


def _norm(text: str) -> str:
    stripped = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"\s+", " ", stripped.lower()).strip()


def _is_model_sku(tok: str) -> bool:
    if _SPEC_TOKEN_RE.match(tok):
        return False
    has_alpha = bool(re.search(r"[a-z]", tok))
    has_digit = bool(re.search(r"\d", tok))
    return bool(has_alpha and has_digit and (len(tok) >= 4 or "-" in tok))


def _build_shopee_search_queries(product_name: str) -> list[str]:
    norm = _norm(product_name)
    raw_tokens = re.findall(r"[a-z0-9]+(?:-[a-z0-9]+)*", norm)
    skus: list[str] = []
    core_words: list[str] = []

    for tok in raw_tokens:
        if tok in _NOISE_WORDS or _SPEC_TOKEN_RE.match(tok):
            continue
        if _is_model_sku(tok):
            if tok not in skus:
                skus.append(tok)
        elif len(tok) >= 2 and not re.fullmatch(r"\d+(?:\.\d+)?", tok):
            if tok not in core_words:
                core_words.append(tok)

    queries: list[str] = []
    if skus:
        queries.append(f"{' '.join(core_words[:4])} {skus[0]}".strip())
        if len(core_words) >= 3:
            queries.append(f"{' '.join(core_words[1:4])} {skus[0]}".strip())
    if core_words:
        queries.append(" ".join(core_words[:4]))
        if len(core_words) >= 4:
            queries.append(" ".join(core_words[1:5]))
    if skus:
        queries.append(skus[0])

    unique: list[str] = []
    for q in queries:
        q_clean = q.strip()
        if q_clean and q_clean not in unique:
            unique.append(q_clean)
    return unique[:4]


def find_matching_shopee_offers(
    product_name: str,
    reference_price: float | None = None,
    limit: int = 3,
) -> list[dict[str, Any]]:
    """Busca ofertas correspondentes na Shopee API filtrando acessórios e preços fora da faixa."""
    if not is_shopee_api_configured() or not product_name.strip():
        return []

    queries = _build_shopee_search_queries(product_name)
    if not queries:
        return []

    ref_norm = _norm(product_name)
    ref_raw_tokens = re.findall(r"[a-z0-9]+(?:-[a-z0-9]+)*", ref_norm)
    ref_skus = [tok.replace("-", "") for tok in ref_raw_tokens if _is_model_sku(tok)]
    ref_tokens = [
        t
        for t in re.findall(r"[a-z0-9]+", ref_norm)
        if len(t) >= 2 and t not in _NOISE_WORDS and not _SPEC_TOKEN_RE.match(t)
    ]
    ref_brands = {b for b in _COMPETING_BRANDS if b in ref_tokens}

    candidates_by_id: dict[str, dict[str, Any]] = {}
    for q in queries:
        try:
            batch = search_shopee_offers(q, limit=8, sort_type=2)
        except Exception:
            continue
        for item in batch:
            iid = item.get("item_id") or item.get("nome")
            if iid and iid not in candidates_by_id:
                candidates_by_id[iid] = item

    scored: list[tuple[float, dict[str, Any]]] = []
    for item in candidates_by_id.values():
        preco = float(item.get("preco_min") or 0.0)
        link = item.get("offer_link") or item.get("product_link")
        title = item.get("nome") or ""
        if preco <= 0 or not link or not title:
            continue

        t_norm = _norm(title)
        t_words = set(re.findall(r"[a-z0-9]+", t_norm))

        # Filtra acessórios/peças que não fazem parte do produto original
        if any(
            (acc in t_words if " " not in acc else acc in t_norm)
            and (acc not in ref_norm)
            for acc in SHOPEE_ACCESSORY_BLOCKLIST
        ):
            continue

        if reference_price and reference_price > 0:
            if preco < reference_price * 0.35 or preco > reference_price * 2.5:
                continue

        # Se a consulta especifica uma marca (ex.: Mondial), rejeita marcas concorrentes
        if ref_brands:
            has_same_brand = any(b in t_words for b in ref_brands)
            other_brands = {b for b in _COMPETING_BRANDS if b in t_words and b not in ref_brands}
            if other_brands and not has_same_brand:
                continue

        t_compact = t_norm.replace("-", "").replace(" ", "")
        sku_score = 60.0 if any(sku in t_compact for sku in ref_skus) else 0.0

        overlap = sum(1 for tok in ref_tokens if tok in t_words)
        overlap_ratio = overlap / max(1, len(ref_tokens))
        if overlap_ratio < 0.25 and sku_score == 0:
            continue
        overlap_score = overlap_ratio * 30.0
        brand_bonus = 12.0 if (ref_brands and any(b in t_words for b in ref_brands)) else 0.0

        sales = int(item.get("vendas") or 0)
        rating = float(item.get("nota") or 0.0)
        quality_score = min(12.0, sales / 100.0) + (3.0 if rating >= 4.7 else 0.0)

        price_score = 0.0
        if reference_price and reference_price > 0:
            rel_diff = abs(preco - reference_price) / reference_price
            price_score = max(0.0, 10.0 * (1.0 - rel_diff))

        total_score = sku_score + brand_bonus + overlap_score + quality_score + price_score
        item_copy = dict(item)
        item_copy["match_score"] = round(total_score, 1)
        scored.append((total_score, item_copy))

    scored.sort(key=lambda pair: (-pair[0], float(pair[1]["preco_min"])))
    return [pair[1] for pair in scored[:limit]]
