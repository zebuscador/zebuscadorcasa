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
    max_retries: int = 2,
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
    last_err: Exception | None = None

    for attempt in range(max_retries + 1):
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
            last_err = RuntimeError("Falha de conexão com a Shopee Affiliate Open API.")
            if attempt < max_retries:
                time.sleep(0.7 * (attempt + 1))
                continue
            raise last_err from exc

        try:
            parsed = resp.json()
        except ValueError as exc:
            last_err = RuntimeError(
                f"Resposta inválida da Shopee Open API (HTTP {resp.status_code})."
            )
            if attempt < max_retries and resp.status_code >= 500:
                time.sleep(0.7 * (attempt + 1))
                continue
            raise last_err from exc

        if resp.status_code >= 400:
            msg = parsed.get("message") or f"HTTP {resp.status_code}"
            last_err = RuntimeError(f"Erro na Shopee Open API: {msg}")
            if attempt < max_retries and (resp.status_code == 429 or resp.status_code >= 500):
                time.sleep(0.7 * (attempt + 1))
                continue
            raise last_err

        errors = parsed.get("errors")
        if errors:
            first = errors[0] if isinstance(errors, list) and errors else errors
            msg = first.get("message") if isinstance(first, dict) else str(first)
            last_err = RuntimeError(f"Erro GraphQL Shopee: {msg}")
            if attempt < max_retries and ("10000" in str(msg) or "system error" in str(msg).lower()):
                time.sleep(0.7 * (attempt + 1))
                continue
            raise last_err

        return parsed.get("data") or {}

    if last_err:
        raise last_err
    return {}


def _to_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _to_pct(value: Any) -> float:
    raw = _to_float(value, 0.0)
    if raw <= 0:
        return 0.0
    if raw <= 1.0:
        return round(raw * 100.0, 2)
    return round(raw, 2)


def _normalize_offer_node(node: dict[str, Any]) -> dict[str, Any]:
    return {
        "item_id": str(node.get("itemId") or ""),
        "shop_id": str(node.get("shopId") or ""),
        "shop_name": str(node.get("shopName") or ""),
        "nome": str(node.get("productName") or "").strip(),
        "preco_min": round(_to_float(node.get("priceMin"), 0.0), 2),
        "preco_max": round(_to_float(node.get("priceMax"), 0.0), 2),
        "comissao_pct": _to_pct(node.get("commissionRate")),
        "comissao_extra_pct": _to_pct(node.get("sellerCommissionRate")),
        "comissao_shopee_pct": _to_pct(node.get("shopeeCommissionRate")),
        "comissao_valor": round(_to_float(node.get("commission"), 0.0), 2),
        "desconto_pct": int(_to_float(node.get("priceDiscountRate"), 0)),
        "vendas": int(_to_float(node.get("sales"), 0)),
        "nota": round(_to_float(node.get("ratingStar"), 0.0), 2),
        "imagem_url": node.get("imageUrl") or None,
        "product_link": node.get("productLink") or None,
        "offer_link": node.get("offerLink") or None,
    }


def search_shopee_offers(
    keyword: str,
    limit: int = 5,
    sort_type: int = 2,
    is_ams_offer: bool | None = None,
) -> list[dict[str, Any]]:
    """Busca ofertas na Shopee Open API já retornando preço, comissão e link de afiliado."""
    if is_ams_offer is not None:
        query = """
        query ProductSearch($keyword: String, $limit: Int, $sortType: Int, $isAMSOffer: Boolean) {
          productOfferV2(keyword: $keyword, listType: 0, sortType: $sortType, isAMSOffer: $isAMSOffer, page: 1, limit: $limit) {
            nodes {
              itemId
              shopId
              shopName
              productName
              priceMin
              priceMax
              commissionRate
              sellerCommissionRate
              shopeeCommissionRate
              commission
              priceDiscountRate
              sales
              ratingStar
              imageUrl
              productLink
              offerLink
            }
          }
        }
        """
        variables: dict[str, Any] = {
            "keyword": keyword,
            "limit": int(limit),
            "sortType": int(sort_type),
            "isAMSOffer": bool(is_ams_offer),
        }
    else:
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
              sellerCommissionRate
              shopeeCommissionRate
              commission
              priceDiscountRate
              sales
              ratingStar
              imageUrl
              productLink
              offerLink
            }
          }
        }
        """
        variables = {
            "keyword": keyword,
            "limit": int(limit),
            "sortType": int(sort_type),
        }
    data = _graphql_request(query, variables=variables)
    nodes = ((data.get("productOfferV2") or {}).get("nodes")) or []
    return [_normalize_offer_node(n) for n in nodes if isinstance(n, dict)]


def search_shopee_extra_commission(
    keyword: str,
    limit: int = 8,
    min_sales: int = 10,
    min_rating: float = 4.5,
) -> list[dict[str, Any]]:
    """Busca produtos mais vendidos com Comissão Extra (AMS), priorizando vendas e nota."""
    fetch_limit = max(25, int(limit) * 3)
    raw = search_shopee_offers(
        keyword,
        limit=fetch_limit,
        sort_type=2,
        is_ams_offer=True,
    )
    valid = [
        it
        for it in raw
        if float(it.get("preco_min") or 0) > 0
        and (it.get("offer_link") or it.get("product_link"))
    ]
    qualified = [
        it
        for it in valid
        if int(it.get("vendas") or 0) >= int(min_sales)
        and float(it.get("nota") or 0) >= float(min_rating)
    ]
    qualified.sort(
        key=lambda it: (
            -float(it.get("comissao_extra_pct") or 0),
            -float(it.get("comissao_pct") or 0),
            -int(it.get("vendas") or 0),
        )
    )
    if len(qualified) >= limit:
        return qualified[:limit]

    seen_ids = {it.get("item_id") or it.get("nome") for it in qualified}
    remainder = [
        it for it in valid if (it.get("item_id") or it.get("nome")) not in seen_ids
    ]
    remainder.sort(
        key=lambda it: (
            -int(it.get("vendas") or 0),
            -float(it.get("comissao_extra_pct") or 0),
            -float(it.get("comissao_pct") or 0),
        )
    )
    return (qualified + remainder)[:limit]


def _normalize_shop_node(node: dict[str, Any]) -> dict[str, Any]:
    raw_types = node.get("shopType") or []
    shop_types: list[int] = []
    if isinstance(raw_types, list):
        for t in raw_types:
            try:
                shop_types.append(int(t))
            except (TypeError, ValueError):
                continue
    return {
        "shop_id": str(node.get("shopId") or ""),
        "shop_name": str(node.get("shopName") or "").strip(),
        "comissao_pct": _to_pct(node.get("commissionRate")),
        "nota": round(_to_float(node.get("ratingStar"), 0.0), 2),
        "cobertura_extra_pct": _to_pct(node.get("sellerCommCoveRatio")),
        "is_official": 1 in shop_types,
        "shop_types": shop_types,
        "offer_link": node.get("offerLink") or None,
        "original_link": node.get("originalLink") or None,
    }


def search_shopee_shops(
    keyword: str | None = None,
    limit: int = 8,
    sort_type: int = 2,
) -> list[dict[str, Any]]:
    """Busca lojas participantes com comissão turbinada via shopOfferV2."""
    kw = (keyword or "").strip()
    if kw:
        query = """
        query ShopSearch($keyword: String, $sortType: Int, $limit: Int) {
          shopOfferV2(keyword: $keyword, sortType: $sortType, page: 1, limit: $limit) {
            nodes {
              shopId
              shopName
              commissionRate
              ratingStar
              offerLink
              originalLink
              shopType
              sellerCommCoveRatio
            }
          }
        }
        """
        variables: dict[str, Any] = {
            "keyword": kw,
            "sortType": int(sort_type),
            "limit": int(limit),
        }
    else:
        query = """
        query ShopSearch($sortType: Int, $limit: Int) {
          shopOfferV2(sortType: $sortType, page: 1, limit: $limit) {
            nodes {
              shopId
              shopName
              commissionRate
              ratingStar
              offerLink
              originalLink
              shopType
              sellerCommCoveRatio
            }
          }
        }
        """
        variables = {
            "sortType": int(sort_type),
            "limit": int(limit),
        }
    data = _graphql_request(query, variables=variables)
    nodes = ((data.get("shopOfferV2") or {}).get("nodes")) or []
    return [_normalize_shop_node(n) for n in nodes if isinstance(n, dict)]


_SHOPEE_CAMPAIGN_SYNONYMS: dict[str, tuple[str, ...]] = {
    "casa": ("home", "living", "house"),
    "cozinha": ("home", "kitchen", "living"),
    "eletro": ("appliances", "home appliances"),
    "eletroportateis": ("appliances", "home appliances"),
    "eletrodomesticos": ("appliances", "home appliances"),
    "construcao": ("construction", "home & construction", "tools"),
    "ferramentas": ("construction", "tools"),
    "jardim": ("garden", "home"),
    "limpeza": ("home", "living", "appliances"),
    "decor": ("home", "living"),
    "decoracao": ("home", "living"),
}

_SHOPEE_HOME_KEYWORDS = (
    "home",
    "appliances",
    "construction",
    "kitchen",
    "living",
    "tools",
)


def _normalize_campaign_node(node: dict[str, Any]) -> dict[str, Any]:
    raw_name = str(node.get("offerName") or "").strip()
    clean_name = re.sub(r"^(?:-\s*)+", "", raw_name).strip() or raw_name
    return {
        "offer_name": clean_name,
        "comissao_pct": _to_pct(node.get("commissionRate")),
        "offer_type": int(_to_float(node.get("offerType"), 0)),
        "offer_link": node.get("offerLink") or None,
        "original_link": node.get("originalLink") or None,
        "period_start": int(_to_float(node.get("periodStartTime"), 0)),
        "period_end": int(_to_float(node.get("periodEndTime"), 0)),
    }


def list_shopee_campaigns(
    filtro: str | None = None,
    limit: int = 15,
    only_home_niche: bool = True,
) -> list[dict[str, Any]]:
    """Lista campanhas e categorias da Shopee (shopeeOfferV2) com filtro local PT/EN."""
    query = """
    query ShopeeCampaigns($limit: Int) {
      shopeeOfferV2(sortType: 2, page: 1, limit: $limit) {
        nodes {
          offerName
          commissionRate
          offerLink
          originalLink
          offerType
          periodStartTime
          periodEndTime
        }
      }
    }
    """
    data = _graphql_request(query, variables={"limit": 50})
    nodes = ((data.get("shopeeOfferV2") or {}).get("nodes")) or []
    items = [_normalize_campaign_node(n) for n in nodes if isinstance(n, dict)]
    items.sort(key=lambda it: (0 if it["offer_type"] == 1 else 1, -it["comissao_pct"], it["offer_name"]))

    filt_norm = _norm(filtro) if filtro else ""
    if filt_norm in {"tudo", "all", "todas", "todos"}:
        return items[:limit]

    if filt_norm:
        terms = {filt_norm}
        for pt_key, en_vals in _SHOPEE_CAMPAIGN_SYNONYMS.items():
            if pt_key in filt_norm:
                terms.update(en_vals)
        matched = [
            it
            for it in items
            if any(
                t in _norm(it["offer_name"]) or t in _norm(str(it.get("original_link") or ""))
                for t in terms
            )
        ]
        return matched[:limit]

    if only_home_niche:
        niche = [
            it
            for it in items
            if it["offer_type"] == 1
            or any(
                kw in _norm(it["offer_name"]) or kw in _norm(str(it.get("original_link") or ""))
                for kw in _SHOPEE_HOME_KEYWORDS
            )
        ]
        if niche:
            return niche[:limit]

    return items[:limit]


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
          sellerCommissionRate
          shopeeCommissionRate
          commission
          priceDiscountRate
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
    "canhao",
    "snow",
    "foam",
    "difusor",
    "ponteira",
    "leque",
    "engate",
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
    "compacta",
    "compacto",
    "alta",
    "pressao",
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
    "cinza",
    "prata",
    "azul",
    "amarelo",
    "amarela",
    "rosa",
    "bege",
}


_SPEC_TOKEN_RE = re.compile(
    r"^\d+(?:[.,]\d+)?(?:w|v|l|ml|kg|g|kw|hz|un|x|psi|bar|rpm|mah|btu|pol|cm|mm|m)$"
)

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
    "tramontina",
    "philips",
    "walita",
    "bosch",
    "makita",
    "karcher",
    "lg",
    "samsung",
    "panasonic",
    "suggar",
    "nespresso",
    "mallory",
    "ventisol",
    "vonder",
}


def _norm(text: str) -> str:
    stripped = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"\s+", " ", stripped.lower()).strip()


def _strip_compound_units(norm_text: str) -> str:
    return re.sub(r"\b\d+(?:[.,]\d+)?[a-z]{1,3}/[a-z]{1,3}\b", " ", norm_text)


def _is_model_sku(tok: str) -> bool:
    if _SPEC_TOKEN_RE.match(tok):
        return False
    if re.fullmatch(r"\d+em\d+", tok) or re.fullmatch(r"\d+[a-z]", tok):
        return False
    if re.fullmatch(r"[a-z]\d", tok):
        return True
    has_alpha = bool(re.search(r"[a-z]", tok))
    has_digit = bool(re.search(r"\d", tok))
    return bool(has_alpha and has_digit and (len(tok) >= 3 or "-" in tok))


def _sku_matches_title(sku_compact: str, t_norm: str) -> bool:
    if len(sku_compact) <= 3:
        return bool(
            re.search(
                rf"(?<![a-z0-9]){re.escape(sku_compact)}(?![a-z0-9])",
                t_norm,
            )
        )
    return sku_compact in t_norm.replace("-", "").replace(" ", "")


def _extract_model_skus(norm_text: str) -> list[tuple[str, str]]:
    """Extrai SKUs colados (afn-40-bi, k21) e pares com espaço (wl 1800)."""
    cleaned = _strip_compound_units(norm_text)
    raw_tokens = re.findall(r"[a-z0-9]+(?:-[a-z0-9]+)*", cleaned)
    skus: list[tuple[str, str]] = []
    seen_compact: set[str] = set()

    for tok in raw_tokens:
        if _is_model_sku(tok):
            compact = tok.replace("-", "")
            if compact not in seen_compact:
                seen_compact.add(compact)
                skus.append((tok, compact))

    for i in range(len(raw_tokens) - 1):
        a, b = raw_tokens[i], raw_tokens[i + 1]
        if (
            re.fullmatch(r"[a-z]{1,4}", a)
            and a not in _NOISE_WORDS
            and a not in _COMPETING_BRANDS
            and re.fullmatch(r"\d{2,4}", b)
        ):
            display = f"{a} {b}"
            compact = f"{a}{b}"
            if compact not in seen_compact:
                seen_compact.add(compact)
                skus.append((display, compact))

    return skus


def _build_shopee_search_queries(product_name: str) -> list[str]:
    norm_full = _norm(product_name)
    main_title = re.split(r"\s+[|\-]\s+", product_name.strip(), maxsplit=1)[0].strip()
    norm = _norm(main_title) if len(main_title) >= 8 else norm_full
    cleaned = _strip_compound_units(norm)
    raw_tokens = re.findall(r"[a-z0-9]+(?:-[a-z0-9]+)*", cleaned)
    skus = _extract_model_skus(norm) or _extract_model_skus(norm_full)
    sku_compacts = {c for _, c in skus}

    sku_display = skus[0][0] if skus else None
    sku_compact = skus[0][1] if skus else None
    sku_idx: int | None = None
    if sku_display:
        sku_parts = sku_display.split()
        for i in range(len(raw_tokens)):
            if len(sku_parts) == 2 and i + 1 < len(raw_tokens):
                if raw_tokens[i] == sku_parts[0] and raw_tokens[i + 1] == sku_parts[1]:
                    sku_idx = i
                    break
            elif raw_tokens[i].replace("-", "") == sku_compact:
                sku_idx = i
                break

    brands: list[str] = []
    brand_idx: int | None = None
    core_words: list[str] = []

    for i, tok in enumerate(raw_tokens):
        if (
            _SPEC_TOKEN_RE.match(tok)
            or tok.replace("-", "") in sku_compacts
            or re.fullmatch(r"\d+em\d+", tok)
        ):
            continue
        if tok in _COMPETING_BRANDS:
            if tok not in brands:
                brands.append(tok)
                if brand_idx is None:
                    brand_idx = i
            if tok not in core_words:
                core_words.append(tok)
            continue
        if tok in _NOISE_WORDS:
            continue
        if len(tok) >= 2 and not re.fullmatch(r"\d+(?:\.\d+)?", tok):
            if tok not in core_words:
                core_words.append(tok)

    brand = brands[0] if brands else None
    product_type = next((w for w in core_words if w != brand), None)

    line_words: list[str] = []
    if brand_idx is not None:
        end_idx = sku_idx if (sku_idx is not None and sku_idx > brand_idx) else len(raw_tokens)
        for tok in raw_tokens[brand_idx + 1 : end_idx]:
            if (
                _SPEC_TOKEN_RE.match(tok)
                or tok.replace("-", "") in sku_compacts
                or tok in _NOISE_WORDS
                or tok in _COMPETING_BRANDS
                or re.fullmatch(r"\d+(?:\.\d+)?", tok)
                or re.fullmatch(r"\d+em\d+", tok)
            ):
                continue
            if len(tok) >= 2 and tok not in line_words:
                line_words.append(tok)
                if len(line_words) >= 2:
                    break

    queries: list[str] = []
    if brand and sku_display and sku_compact:
        if len(sku_compact) <= 3:
            if line_words:
                queries.append(f"{brand} {' '.join(line_words)} {sku_display}")
            queries.append(f"{brand} {sku_display}")
            if product_type:
                queries.append(f"{product_type} {brand} {sku_display}")
        else:
            queries.append(f"{brand} {sku_display}")
            if line_words:
                queries.append(f"{brand} {' '.join(line_words)} {sku_display}")
            elif product_type:
                queries.append(f"{product_type} {brand} {sku_display}")
            if product_type:
                queries.append(f"{product_type} {brand}")
    elif sku_display:
        queries.append(f"{' '.join(core_words[:2])} {sku_display}".strip())
    elif brand:
        if line_words:
            queries.append(f"{brand} {' '.join(line_words)}")
        if product_type:
            queries.append(f"{product_type} {brand}")

    if core_words:
        queries.append(" ".join(core_words[:3]))

    unique: list[str] = []
    for q in queries:
        words = q.strip().split()[:4]
        while len(words) > 2 and len(" ".join(words)) > 36:
            words.pop()
        q_clean = " ".join(words)
        if q_clean and q_clean not in unique:
            unique.append(q_clean)
    return unique[:3]


def find_matching_shopee_offers_detailed(
    product_name: str,
    reference_price: float | None = None,
    limit: int = 3,
    reference_image_url: str | None = None,
    reference_category: str | None = None,
    use_ai: bool = True,
) -> dict[str, Any]:
    """Busca ofertas correspondentes na Shopee API retornando matches e diagnóstico."""
    result: dict[str, Any] = {
        "matches": [],
        "queries": [],
        "raw_total": 0,
        "filtered_out": {
            "acessorio": 0,
            "faixa_preco": 0,
            "marca_diferente": 0,
            "baixa_similaridade": 0,
            "ia_diferente": 0,
        },
        "errors": [],
        "ai_used": False,
        "ai_model": None,
        "ai_rejected": 0,
        "ai_images_used": 0,
        "ai_error": None,
        "ai_summary": None,
    }
    if not is_shopee_api_configured() or not product_name.strip():
        return result

    queries = _build_shopee_search_queries(product_name)
    result["queries"] = queries
    if not queries:
        return result

    ref_norm = _norm(product_name)
    ref_cleaned = _strip_compound_units(ref_norm)
    sku_pairs = _extract_model_skus(ref_norm)
    ref_skus = [c for _, c in sku_pairs]
    ref_tokens = [
        t
        for t in re.findall(r"[a-z0-9]+", ref_cleaned)
        if len(t) >= 2 and t not in _NOISE_WORDS and not _SPEC_TOKEN_RE.match(t)
    ]
    ref_brands = {b for b in _COMPETING_BRANDS if b in ref_tokens}

    candidates_by_id: dict[str, dict[str, Any]] = {}
    for idx_q, q in enumerate(queries):
        if idx_q > 0:
            time.sleep(0.4)
        try:
            batch = search_shopee_offers(q, limit=8, sort_type=2)
        except Exception as exc:
            result["errors"].append(f"{q}: {exc}")
            continue

        found_sku_in_batch = False
        for item in batch:
            iid = item.get("item_id") or item.get("nome")
            if iid and iid not in candidates_by_id:
                candidates_by_id[iid] = item
                item_norm = _norm(item.get("nome") or "")
                if ref_skus and any(_sku_matches_title(sku, item_norm) for sku in ref_skus):
                    found_sku_in_batch = True
        if found_sku_in_batch:
            break

    result["raw_total"] = len(candidates_by_id)
    scored: list[tuple[float, dict[str, Any]]] = []
    for item in candidates_by_id.values():
        preco = float(item.get("preco_min") or 0.0)
        link = item.get("offer_link") or item.get("product_link")
        title = item.get("nome") or ""
        if preco <= 0 or not link or not title:
            continue

        t_norm = _norm(title)
        t_words = set(re.findall(r"[a-z0-9]+", t_norm))

        if any(
            (acc in t_words if " " not in acc else acc in t_norm)
            and (acc not in ref_norm)
            for acc in SHOPEE_ACCESSORY_BLOCKLIST
        ):
            result["filtered_out"]["acessorio"] += 1
            continue

        if reference_price and reference_price > 0:
            if preco < reference_price * 0.35 or preco > reference_price * 2.5:
                result["filtered_out"]["faixa_preco"] += 1
                continue

        if ref_brands:
            has_same_brand = any(b in t_words for b in ref_brands)
            other_brands = {b for b in _COMPETING_BRANDS if b in t_words and b not in ref_brands}
            if other_brands and not has_same_brand:
                result["filtered_out"]["marca_diferente"] += 1
                continue

        sku_score = 60.0 if any(_sku_matches_title(sku, t_norm) for sku in ref_skus) else 0.0

        overlap = sum(1 for tok in ref_tokens if tok in t_words)
        overlap_ratio = overlap / max(1, len(ref_tokens))
        if overlap_ratio < 0.20 and sku_score == 0:
            result["filtered_out"]["baixa_similaridade"] += 1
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
    procedural_matches = [pair[1] for pair in scored]

    if use_ai and procedural_matches:
        from src.ai_matcher import is_gemini_configured, verify_shopee_candidates_with_ai

        if is_gemini_configured():
            pool = procedural_matches[:8]
            try:
                ai_res = verify_shopee_candidates_with_ai(
                    reference_name=product_name,
                    candidates=pool,
                    reference_price=reference_price,
                    reference_image_url=reference_image_url,
                    reference_category=reference_category,
                )
                result["ai_used"] = True
                result["ai_model"] = ai_res.get("model")
                result["ai_images_used"] = int(ai_res.get("images_used") or 0)
                result["ai_summary"] = ai_res.get("reference_summary")
                approved = ai_res.get("matches") or []
                rejected_n = len(pool) - len(approved)
                result["ai_rejected"] = rejected_n
                result["filtered_out"]["ia_diferente"] = rejected_n
                result["matches"] = approved[:limit]
                return result
            except Exception as exc:
                result["ai_error"] = f"{type(exc).__name__}: {str(exc)[:140]}"

    result["matches"] = procedural_matches[:limit]
    return result


def find_matching_shopee_offers(
    product_name: str,
    reference_price: float | None = None,
    limit: int = 3,
) -> list[dict[str, Any]]:
    """Busca ofertas correspondentes na Shopee API filtrando acessórios e preços fora da faixa."""
    return find_matching_shopee_offers_detailed(
        product_name, reference_price=reference_price, limit=limit
    )["matches"]
