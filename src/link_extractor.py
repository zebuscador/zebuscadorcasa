"""Extrator de metadados públicos (nome, preço, imagem e SKU) a partir de links de afiliado."""

from __future__ import annotations

import html
import json
import re
import unicodedata
from typing import Any
from urllib.parse import unquote, urljoin, urlparse

import requests

GENERIC_SHORTENER_HOSTS = {
    "bit.ly",
    "tinyurl.com",
    "t.co",
    "cutt.ly",
    "rebrand.ly",
    "linktr.ee",
    "is.gd",
    "ow.ly",
}

DESKTOP_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)


def parse_brl_price(text: str | None) -> float | None:
    """Converte uma string com valor monetário (ex.: 'R$ 1.252,10', 'R$ 199' ou '252.10') em float."""
    if not text:
        return None
    cleaned = str(text).strip()
    m_brl = re.search(r"(\d{1,3}(?:\.\d{3})*,\d{2}|\d+,\d{2})", cleaned)
    if m_brl:
        normalized = m_brl.group(1).replace(".", "").replace(",", ".")
        try:
            return round(float(normalized), 2)
        except ValueError:
            return None

    m_thou = re.search(r"(?<!\d)(\d{1,3}(?:\.\d{3})+)(?!\d)", cleaned)
    if m_thou:
        try:
            return round(float(m_thou.group(1).replace(".", "")), 2)
        except ValueError:
            return None

    m_dot = re.search(r"(\d+(?:\.\d{1,2})?)", cleaned)
    if m_dot:
        try:
            return round(float(m_dot.group(1)), 2)
        except ValueError:
            return None
    return None


def _extract_html_price(raw_html: str, metas: dict[str, str]) -> float | None:
    """Tenta extrair preço de metadados estruturados (product:price, itemprop, JSON-LD)."""
    if metas.get("product:price:amount"):
        val = parse_brl_price(metas["product:price:amount"])
        if val and val > 0:
            return val

    for tag_match in re.finditer(r"<meta\b[^>]*>", raw_html, re.IGNORECASE):
        tag = tag_match.group(0)
        if not re.search(r'\bitemprop\s*=\s*["\']price["\']', tag, re.IGNORECASE):
            continue
        val_m = re.search(r'\bcontent\s*=\s*["\']([^"\']+)["\']', tag, re.IGNORECASE)
        if val_m:
            val = parse_brl_price(val_m.group(1))
            if val and val > 0:
                return val

    for ld_match in re.finditer(
        r'<script\b[^>]*type\s*=\s*["\']application/ld\+json["\'][^>]*>(.*?)</script>',
        raw_html,
        re.IGNORECASE | re.DOTALL,
    ):
        raw_json = ld_match.group(1).strip()
        if not raw_json:
            continue
        try:
            data = json.loads(raw_json)
        except ValueError:
            continue
        items = data if isinstance(data, list) else [data]
        for entry in items:
            if not isinstance(entry, dict):
                continue
            offers = entry.get("offers")
            offer_list = offers if isinstance(offers, list) else [offers]
            for of in offer_list:
                if isinstance(of, dict) and of.get("price") is not None:
                    val = parse_brl_price(str(of["price"]))
                    if val and val > 0:
                        return val
    return None


def slugify(text: str, max_len: int = 48) -> str:
    """Gera slug URL-safe a partir do título do produto."""
    norm = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", norm.lower()).strip("-")
    if len(slug) <= max_len:
        return slug or "produto"
    trimmed = slug[:max_len]
    if "-" in trimmed:
        trimmed = trimmed.rsplit("-", 1)[0]
    return trimmed.strip("-") or slug[:max_len].strip("-") or "produto"


def detect_marketplace(url: str) -> str | None:
    """Identifica o marketplace pelo domínio ou URL."""
    lower = url.lower()
    host = urlparse(lower).netloc
    target = host or lower
    if "meli.la" in target or "mercadolivre.com" in target or "mercadolibre.com" in target:
        return "Mercado Livre"
    if "shopee.com" in target or "shope.ee" in target:
        return "Shopee"
    if "magazineluiza" in target or "magazinevoce" in target or "magalu" in target:
        return "Magalu"
    if "amzn.to" in target or "amazon.com" in target:
        return "Amazon"
    return None


def resolve_url_hops(url: str, max_hops: int = 5, timeout: int = 10) -> str:
    """Segue redirecionamentos HTTP 3xx lendo apenas o cabeçalho Location."""
    cur = (url or "").strip()
    if not cur:
        return ""
    for _ in range(max_hops):
        try:
            resp = requests.get(
                cur,
                headers={"User-Agent": DESKTOP_USER_AGENT},
                allow_redirects=False,
                stream=True,
                timeout=timeout,
            )
            loc = resp.headers.get("Location")
            status = resp.status_code
            resp.close()
        except requests.RequestException:
            break
        if status in (301, 302, 303, 307, 308) and loc:
            cur = urljoin(cur, loc.strip())
            continue
        break
    return cur


def classify_affiliate_link(
    url: str | None, marketplace: str | None = None
) -> tuple[bool, str]:
    """Valida se a URL possui tag pessoal de afiliado (rejeitando bit.ly e links genéricos)."""
    raw = (url or "").strip()
    if not raw:
        return False, "sem link"

    lower = raw.lower()
    host = urlparse(lower).netloc.split(":")[0]
    if host in GENERIC_SHORTENER_HOSTS or host.endswith(".bit.ly"):
        return False, "link genérico de canal (bit.ly) — sem sua tag de afiliado"

    mkt = (
        marketplace
        if marketplace and marketplace not in {"Outros", "Loja"}
        else detect_marketplace(raw)
    )
    if mkt == "Mercado Livre":
        if "meli.la" in host or "/sec/" in lower or "matt_word=" in lower:
            return True, "link de afiliado Mercado Livre"
        return False, "link do ML sem sua tag de afiliado (gere seu meli.la)"

    if mkt == "Shopee":
        if "s.shopee" in host or "shope.ee" in host or "shp.ee" in host:
            return True, "link de afiliado Shopee"
        return False, "link da Shopee sem tag de afiliado"

    if mkt == "Magalu":
        if "onelink.me" in host or "magazinevoce.com.br" in host or "promoter_id=" in lower:
            return True, "link de afiliado Magalu"
        return False, "link do Magalu sem sua tag de afiliado"

    if mkt == "Amazon":
        if "amzn.to" in host or "tag=" in lower:
            return True, "link de afiliado Amazon"
        return False, "link da Amazon sem sua tag de afiliado"

    return False, "link não reconhecido como afiliado"


def _extract_meta_tags(raw_html: str) -> dict[str, str]:
    """Extrai propriedades OpenGraph e meta descriptions independentemente da ordem dos atributos."""
    metas: dict[str, str] = {}
    for tag_match in re.finditer(r"<meta\b[^>]*>", raw_html, re.IGNORECASE):
        tag = tag_match.group(0)
        key_m = re.search(r'\b(?:property|name)\s*=\s*["\']([^"\']+)["\']', tag, re.IGNORECASE)
        val_m = re.search(r'\bcontent\s*=\s*["\']([^"\']*)["\']', tag, re.IGNORECASE)
        if key_m and val_m:
            key = key_m.group(1).strip().lower()
            if key not in metas:
                metas[key] = html.unescape(val_m.group(1)).strip()
    return metas


def _clean_slug_title(raw_slug: str) -> str:
    """Limpa slug de URL da Shopee ou Magalu para um título legível."""
    decoded = unquote(raw_slug)
    words = [w for w in re.split(r"[-_]+", decoded) if w]
    return " ".join(words).strip()


def _extract_shopee_shop_item(
    candidate_urls: list[str],
) -> tuple[str | None, str | None, str | None]:
    """Extrai (shop_id, item_id, slug_name) de URLs da Shopee em diferentes formatos."""
    for cand in candidate_urls:
        if not cand:
            continue
        target = unquote(cand)
        m_slug = re.search(r"/([^/?#]+)-i\.(\d+)\.(\d+)", target)
        if m_slug:
            return m_slug.group(2), m_slug.group(3), _clean_slug_title(m_slug.group(1))
        m_direct = re.search(
            r"/(?:opaanlp|product|universal-link/product)/(\d+)/(\d+)", target
        )
        if m_direct:
            return m_direct.group(1), m_direct.group(2), None
    return None, None, None


def _format_brl_simple(val: float) -> str:
    """Formata um float em moeda brasileira (ex.: R$ 399,00)."""
    formatted = f"{float(val):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"R$ {formatted}"


def _extract_ml_price_details(raw_html: str) -> dict[str, Any]:
    """Extrai preço cheio e preço Pix (quando aplicável) do JSON da página social do ML."""
    empty: dict[str, Any] = {"preco_cheio": None, "preco_pix": None, "frete_info": None}
    if not raw_html:
        return empty

    idx = raw_html.find('"type":"price","id":"price"')
    if idx == -1:
        return empty
    price_key_idx = raw_html.find('"price":{', idx)
    if price_key_idx == -1 or price_key_idx - idx > 200:
        return empty
    obj_start = raw_html.find("{", price_key_idx)
    if obj_start == -1:
        return empty

    try:
        price_obj, _ = json.JSONDecoder().raw_decode(raw_html, obj_start)
    except ValueError:
        return empty
    if not isinstance(price_obj, dict):
        return empty

    curr_val = (price_obj.get("current_price") or {}).get("value")
    if curr_val is None:
        return empty
    try:
        current_price = float(curr_val)
    except (TypeError, ValueError):
        return empty
    if current_price <= 0:
        return empty

    discount_label = str((price_obj.get("discount_label") or {}).get("text") or "")
    installments = price_obj.get("installments") or {}
    inst_text = str(installments.get("text") or "")
    is_pix = ("pix" in discount_label.lower()) or ("outros meios" in inst_text.lower())

    if not is_pix:
        return {
            "preco_cheio": round(current_price, 2),
            "preco_pix": None,
            "frete_info": None,
        }

    full_price: float | None = None
    for val_item in installments.get("values") or []:
        if not isinstance(val_item, dict):
            continue
        if val_item.get("key") == "price_total":
            cand = (val_item.get("price") or {}).get("value")
            if cand is not None:
                try:
                    cand_f = float(cand)
                    if cand_f > current_price:
                        full_price = cand_f
                        break
                except (TypeError, ValueError):
                    pass

    if full_price is None:
        prev_val = (price_obj.get("previous_price") or {}).get("value")
        disc_pct = price_obj.get("discount_pct")
        if prev_val is not None and disc_pct is not None:
            try:
                prev_f = float(prev_val)
                pct_f = float(disc_pct)
                if prev_f > current_price:
                    calc_pct = ((prev_f - current_price) / prev_f) * 100.0
                    if abs(calc_pct - pct_f) <= 1.5:
                        full_price = prev_f
            except (TypeError, ValueError):
                pass

    if full_price is not None and full_price > current_price:
        pix_rounded = round(current_price, 2)
        return {
            "preco_cheio": round(full_price, 2),
            "preco_pix": pix_rounded,
            "frete_info": f"{_format_brl_simple(pix_rounded)} no Pix",
        }

    pix_rounded = round(current_price, 2)
    return {
        "preco_cheio": pix_rounded,
        "preco_pix": pix_rounded,
        "frete_info": f"{_format_brl_simple(pix_rounded)} no Pix",
    }


def extract_link_metadata(url: str, timeout: int = 15) -> dict[str, Any]:
    """Resolve redirecionamentos e extrai metadados disponíveis de um link de afiliado."""
    result: dict[str, Any] = {
        "url": url,
        "final_url": url,
        "status_code": None,
        "marketplace": detect_marketplace(url),
        "nome": None,
        "preco": None,
        "preco_min": None,
        "preco_max": None,
        "tem_variacao_preco": False,
        "preco_pix": None,
        "frete_info": None,
        "imagem_url": None,
        "sku_ou_id": None,
        "is_affiliate": False,
        "precisa_preco": True,
        "erro": None,
    }

    try:
        resp = requests.get(
            url,
            headers={
                "User-Agent": DESKTOP_USER_AGENT,
                "Accept-Language": "pt-BR,pt;q=0.9,en-US;q=0.8",
            },
            timeout=timeout,
            allow_redirects=True,
        )
    except requests.RequestException as exc:
        result["erro"] = f"Falha ao acessar URL: {exc}"
        return result

    final_url = resp.url
    result["final_url"] = final_url
    result["status_code"] = resp.status_code

    marketplace = detect_marketplace(final_url) or detect_marketplace(url)
    result["marketplace"] = marketplace

    metas = _extract_meta_tags(resp.text or "")
    og_title = metas.get("og:title") or ""
    og_desc = metas.get("og:description") or ""
    og_image = metas.get("og:image") or None
    if og_image:
        result["imagem_url"] = og_image

    nome: str | None = None
    preco: float | None = None
    sku_ou_id: str | None = None
    is_affiliate = False

    if marketplace == "Mercado Livre":
        is_affiliate = (
            "meli.la" in url.lower()
            or "/sec/" in url.lower()
            or "matt_tool=" in final_url.lower()
            or "matt_word=" in final_url.lower()
        )
        m_ml = re.match(
            r"^(.*?)\s*-\s*R\$\s*([\d\.]+(?:,\d{2})?)(?:\s*\|.*)?$",
            og_title,
        )
        if m_ml:
            nome = m_ml.group(1).strip()
            preco = parse_brl_price(m_ml.group(2))
        elif og_title:
            nome = re.sub(r"\s*\|\s*Mercado\s*Livre.*$", "", og_title, flags=re.IGNORECASE).strip()

        if preco is None and og_desc:
            m_desc = re.search(r"R\$\s*([\d\.]+(?:,\d{2})?)", og_desc)
            if m_desc:
                preco = parse_brl_price(m_desc.group(1))

        if preco is None:
            preco = _extract_html_price(resp.text or "", metas)

        ml_details = _extract_ml_price_details(resp.text or "")
        if ml_details.get("preco_cheio") is not None:
            preco = ml_details["preco_cheio"]
            result["preco_pix"] = ml_details["preco_pix"]
            result["frete_info"] = ml_details["frete_info"]

        m_mlb = re.search(r"(MLB-?\d+)", final_url, re.IGNORECASE)
        if m_mlb:
            sku_ou_id = m_mlb.group(1).upper().replace("-", "")

    elif marketplace == "Shopee":
        is_affiliate = (
            "s.shopee" in url.lower()
            or "shope.ee" in url.lower()
            or "utm_medium=affiliates" in final_url.lower()
            or "mmp_pid=" in final_url.lower()
        )
        candidate_urls = [final_url, url] + [
            h.headers.get("Location", "")
            for h in resp.history
            if h.headers.get("Location")
        ]
        shop_id, item_id, slug_name = _extract_shopee_shop_item(candidate_urls)
        if slug_name:
            nome = slug_name
        if shop_id and item_id:
            sku_ou_id = f"shop:{shop_id}/item:{item_id}"
            try:
                from src.shopee_api import get_shopee_product_by_id, is_shopee_api_configured

                if is_shopee_api_configured():
                    api_item = get_shopee_product_by_id(item_id)
                    if api_item:
                        p_min = float(api_item.get("preco_min") or 0)
                        p_max = float(api_item.get("preco_max") or 0)
                        if p_min > 0:
                            preco = round(p_min, 2)
                            result["preco_min"] = preco
                            result["preco_max"] = round(p_max, 2) if p_max >= p_min else preco
                            result["tem_variacao_preco"] = bool(p_max > p_min + 0.01)
                        if api_item.get("nome"):
                            nome = api_item["nome"]
                        if not result["imagem_url"] and api_item.get("imagem_url"):
                            result["imagem_url"] = api_item["imagem_url"]
            except Exception:
                pass
        if not nome and og_title:
            nome = re.sub(r"\s*\|\s*Shopee.*$", "", og_title, flags=re.IGNORECASE).strip()

    elif marketplace == "Magalu":
        is_affiliate = (
            "onelink.me" in url.lower()
            or "promoter_id=" in final_url.lower()
            or "magazinevoce.com.br" in final_url.lower()
        )
        candidate_urls = [final_url] + [
            h.headers.get("Location", "") for h in resp.history if h.headers.get("Location")
        ]
        for cand in candidate_urls:
            path = urlparse(cand).path
            m_mag = re.search(r"/([^/]+)/p/([^/]+)/", path)
            if m_mag:
                nome = _clean_slug_title(m_mag.group(1)).title()
                sku_ou_id = m_mag.group(2)
                break
        if not nome and og_title and "não é possível acessar" not in og_title.lower():
            nome = re.sub(r"\s*[-|]\s*Magazine\s*Luiza.*$", "", og_title, flags=re.IGNORECASE).strip()

    elif marketplace == "Amazon":
        is_affiliate = "amzn.to" in url.lower() or "tag=" in final_url.lower()
        m_asin = re.search(r"/(?:dp|gp/product)/([A-Z0-9]{10})", final_url, re.IGNORECASE)
        if m_asin:
            sku_ou_id = m_asin.group(1).upper()
        if og_title:
            nome = re.sub(r"\s*:\s*Amazon\.com\.br.*$", "", og_title, flags=re.IGNORECASE).strip()

    else:
        nome = og_title or None

    if preco is None and og_title:
        m_generic = re.search(r"R\$\s*([\d\.]+(?:,\d{2})?)", og_title)
        if m_generic:
            preco = parse_brl_price(m_generic.group(1))

    if preco is None and og_desc:
        m_generic_desc = re.search(r"R\$\s*([\d\.]+(?:,\d{2})?)", og_desc)
        if m_generic_desc:
            preco = parse_brl_price(m_generic_desc.group(1))

    result["nome"] = nome or None
    result["preco"] = preco
    result["sku_ou_id"] = sku_ou_id
    result["is_affiliate"] = is_affiliate
    result["precisa_preco"] = preco is None
    return result
