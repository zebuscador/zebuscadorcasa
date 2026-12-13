"""Cliente oficial da Shopee Affiliate Open API (GraphQL Brasil)."""

from __future__ import annotations

import hashlib
import json
import time
from typing import Any

import requests

from src.config import load_env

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
    query = """
    query ProductById($itemId: Int64) {
      productOfferV2(itemId: $itemId, page: 1, limit: 1) {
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
    try:
        numeric_id = int(str(item_id).strip())
    except ValueError:
        return None
    data = _graphql_request(query, variables={"itemId": numeric_id})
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
