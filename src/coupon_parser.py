"""Interpretador de cupons encaminhados (Telegram/WhatsApp) e mensagens rápidas de ofertas."""

from __future__ import annotations

import re
from typing import Any

from src.link_extractor import detect_marketplace, parse_brl_price

IGNORE_CODE_WORDS = {
    "OFF",
    "HTTP",
    "HTTPS",
    "PIX",
    "APP",
    "LINK",
    "HOJE",
    "SOHOJE",
    "CUPOM",
    "CUPONS",
    "OFERTA",
    "OFERTAS",
    "FRETE",
    "GRATIS",
    "BRASIL",
    "DESCONTO",
    "COMPRA",
    "MINIMA",
    "MAXIMO",
    "VALIDO",
    "NATAL",
    "MELI",
    "SHOPEE",
    "MAGALU",
    "AMAZON",
}


def detect_marketplace_from_text(text: str, origem: str | None = None) -> str:
    """Infere o marketplace pelo texto, links ou nome do canal de origem."""
    url_m = re.search(r"https?://\S+", text)
    if url_m:
        by_url = detect_marketplace(url_m.group(0))
        if by_url:
            return by_url

    combined = f"{origem or ''}\n{text}".lower()
    if any(k in combined for k in ("mercado livre", "mercadolivre", "meli.la", "meli ", "meligarante", "chegueiml")):
        return "Mercado Livre"
    if any(k in combined for k in ("shopee", "s.shopee", "shope.ee")):
        return "Shopee"
    if any(k in combined for k in ("magalu", "magazine luiza", "magazinevoce", "magazineluiza")):
        return "Magalu"
    if any(k in combined for k in ("amazon", "amzn.to")):
        return "Amazon"
    return "Outros"


def _is_valid_coupon_code(token: str, explicit_marker: bool = False) -> bool:
    code = token.strip().upper()
    if len(code) < 4 or len(code) > 24:
        return False
    if code in IGNORE_CODE_WORDS:
        return False
    if not re.search(r"[A-Z]", code):
        return False
    if explicit_marker:
        return True
    return bool(re.search(r"\d", code) or len(code) >= 6)


def _extract_code_from_line(line: str) -> str | None:
    """Extrai possível código de cupom no início/corpo de uma linha."""
    # Padrão explícito: "Cupom: CODIGO10" ou "Código: CODIGO10"
    m_exp = re.search(
        r"(?:cupom|c[oó]digo|use(?:\s+o)?\s+cupom)\s*[:\-–—]?\s*([A-Z0-9][A-Z0-9_-]{3,23})\b",
        line,
        re.IGNORECASE,
    )
    if m_exp:
        cand = m_exp.group(1).upper()
        if _is_valid_coupon_code(cand, explicit_marker=True):
            return cand

    # Padrão canal ML / Telegram: "🎟️ MELIGARANTE35 👉 35% OFF" ou "CODIGO10 - 20% OFF"
    cleaned = re.sub(r"https?://\S+", "", line)
    m_lead = re.search(
        r"(?:🎟️?|🏷️?|💸|🔥)?\s*\b([A-Z0-9]{4,24})\b\s*(?:👉|->|=>|[-–—:])\s*\d",
        cleaned,
    )
    if m_lead:
        cand = m_lead.group(1).upper()
        if _is_valid_coupon_code(cand, explicit_marker=True):
            return cand

    # Linha com código em caixa alta acompanhado de "% OFF" ou "R$ ... OFF"
    if re.search(r"(?:\d+\s*%\s*OFF|R\$\s*[\d.,]+\s*OFF)", cleaned, re.IGNORECASE):
        for tok in re.findall(r"\b([A-Z0-9]{4,24})\b", cleaned):
            if _is_valid_coupon_code(tok, explicit_marker=False):
                return tok

    return None


def _split_coupon_blocks(text: str) -> list[str]:
    """Divide um texto em blocos individuais de cupom."""
    lines = [ln.strip() for ln in text.splitlines()]
    blocks: list[list[str]] = []
    current: list[str] = []

    for ln in lines:
        if not ln:
            if current:
                blocks.append(current)
                current = []
            continue

        starts_new = _extract_code_from_line(ln) is not None
        if starts_new and current:
            # Se o bloco atual já tem um código, inicia novo bloco
            if any(_extract_code_from_line(prev) for prev in current):
                blocks.append(current)
                current = [ln]
                continue
        current.append(ln)

    if current:
        blocks.append(current)

    return ["\n".join(b) for b in blocks if b]


def parse_forwarded_coupons(text: str, origem: str | None = None) -> list[dict[str, Any]]:
    """Extrai lista estruturada de cupons a partir de mensagens de Telegram/WhatsApp."""
    if not text or not text.strip():
        return []

    default_mkt = detect_marketplace_from_text(text, origem=origem)
    blocks = _split_coupon_blocks(text)
    results: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()

    for block in blocks:
        codigo = None
        for ln in block.splitlines():
            codigo = _extract_code_from_line(ln)
            if codigo:
                break
        if not codigo:
            continue

        m_desc = re.search(
            r"(\d{1,2}\s*%\s*OFF\*?|R\$\s*[\d.,]+\s*(?:OFF|de\s+desconto))",
            block,
            re.IGNORECASE,
        )
        desconto_texto = re.sub(r"\s+", " ", m_desc.group(1)).strip() if m_desc else None

        m_min = re.search(
            r"(?:compra\s*m[ií]n\.?|m[ií]nimo(?:\s+de)?)\s*[:\-]?\s*(R\$\s*[\d.,]+)",
            block,
            re.IGNORECASE,
        )
        compra_minima = re.sub(r"\s+", "", m_min.group(1)) if m_min else None

        m_max = re.search(
            r"(?:desconto\s*m[aá]x\.?|m[aá]ximo(?:\s+de)?|limitado\s+a)\s*[:\-]?\s*(R\$\s*[\d.,]+)",
            block,
            re.IGNORECASE,
        )
        desconto_maximo = re.sub(r"\s+", "", m_max.group(1)) if m_max else None

        m_val = re.search(
            r"v[aá]lido\s+at[eé]\s+(\d{1,2}[./]\d{1,2}(?:[./]\d{2,4})?)",
            block,
            re.IGNORECASE,
        )
        validade = m_val.group(1) if m_val else None

        m_url = re.search(r"https?://\S+", block)
        link = m_url.group(0).rstrip(".,;)>]") if m_url else None

        mkt = detect_marketplace_from_text(block, origem=origem)
        if mkt == "Outros":
            mkt = default_mkt

        key = (mkt, codigo)
        if key in seen:
            continue
        seen.add(key)

        results.append(
            {
                "marketplace": mkt,
                "codigo": codigo,
                "desconto_texto": desconto_texto,
                "compra_minima": compra_minima,
                "desconto_maximo": desconto_maximo,
                "validade": validade,
                "link": link,
                "origem": origem or "Telegram/WhatsApp",
            }
        )

    return results


def _detect_store_alias(line_without_url: str, url: str) -> str | None:
    by_url = detect_marketplace(url)
    if by_url:
        return by_url
    low = line_without_url.lower()
    if any(k in low for k in ("mercado livre", "mercadolivre", "ml:")):
        return "Mercado Livre"
    if "shopee" in low:
        return "Shopee"
    if "magalu" in low or "magazine" in low:
        return "Magalu"
    if "amazon" in low:
        return "Amazon"
    return None


def parse_quick_offer_message(text: str) -> dict[str, Any]:
    """Interpreta uma mensagem com links de produto e preços opcionais para cadastro rápido."""
    parsed: dict[str, Any] = {
        "id": None,
        "nome": None,
        "categoria": None,
        "marca": None,
        "destaque": None,
        "notas": None,
        "ofertas": [],
    }

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue

        m_field = re.match(
            r"^(id|produto|nome|categoria|marca|destaque|notas)\s*:\s*(.+)$",
            line,
            re.IGNORECASE,
        )
        if m_field and "http" not in line.lower():
            key = m_field.group(1).lower()
            val = m_field.group(2).strip()
            if key in {"produto", "nome"}:
                parsed["nome"] = val
            else:
                parsed[key] = val
            continue

        m_url = re.search(r"(https?://\S+)", line)
        if not m_url:
            continue

        url = m_url.group(1).rstrip(".,;)>]")
        text_no_url = (line[: m_url.start()] + " " + line[m_url.end() :]).strip()
        marketplace = _detect_store_alias(text_no_url, url)

        m_cupom = re.search(r"cupom\s*[:\-]?\s*([A-Z0-9]{4,24})", text_no_url, re.IGNORECASE)
        cupom = m_cupom.group(1).upper() if m_cupom else None
        if m_cupom:
            text_no_url = (
                text_no_url[: m_cupom.start()] + " " + text_no_url[m_cupom.end() :]
            ).strip()

        m_price = re.search(r"(?:R\$\s*)?(\d{1,3}(?:\.\d{3})*,\d{2}|\d+\.\d{2})", text_no_url)
        preco = parse_brl_price(m_price.group(1)) if m_price else None
        if m_price:
            text_no_url = (
                text_no_url[: m_price.start()] + " " + text_no_url[m_price.end() :]
            ).strip()

        # Limpa nome da loja e separadores para restar eventual condição de frete/pagamento
        cleaned_note = re.sub(
            r"\b(?:mercado\s+livre|mercadolivre|shopee|magalu|magazine\s+luiza|amazon|ml)\b",
            "",
            text_no_url,
            flags=re.IGNORECASE,
        )
        cleaned_note = re.sub(r"^[\s\-|:•,]+|[\s\-|:•,]+$", "", cleaned_note)
        cleaned_note = re.sub(r"\s*[|•]\s*[|•]\s*", " • ", cleaned_note).strip(" -|:•,")

        parsed["ofertas"].append(
            {
                "marketplace": marketplace,
                "url": url,
                "preco": preco,
                "cupom": cupom,
                "frete_info": cleaned_note or None,
            }
        )

    return parsed


def parse_store_campaign_message(text: str) -> dict[str, Any]:
    """Interpreta mensagem /loja (ou /campanha) com título, desconto opcional, cupom e link."""
    body = re.sub(r"^\s*/(?:loja|campanha)(?:@\w+)?\b", "", text or "", flags=re.IGNORECASE).strip()

    m_url = re.search(r"https?://\S+", body)
    link = m_url.group(0).rstrip(".,;)>]") if m_url else None
    text_no_url = (
        (body[: m_url.start()] + " " + body[m_url.end() :]).strip() if m_url else body
    )

    chunks = [c.strip() for c in re.split(r"\s*\|\s*|\r?\n", text_no_url) if c.strip()]

    cupom: str | None = None
    validade: str | None = None
    explicit_mkt: str | None = None
    free_chunks: list[str] = []

    for chunk in chunks:
        m_cup = re.match(
            r"^(?:cupom|c[oó]digo)\s*[:\-–—]\s*([A-Z0-9_-]{4,24})$",
            chunk,
            re.IGNORECASE,
        )
        if m_cup:
            cupom = m_cup.group(1).strip().upper()
            continue

        m_val = re.match(
            r"^(?:validade\s*[:\-–—]\s*|v[aá]lido\s+at[eé]\s*[:\-–—]?\s*)(.+)$",
            chunk,
            re.IGNORECASE,
        )
        if not m_val:
            m_val = re.match(
                r"^at[eé]\s+(\d{1,2}[./]\d{1,2}(?:[./]\d{2,4})?.*|(?:hoje|amanh[aã]|domingo|segunda|ter[çc]a|quarta|quinta|sexta|s[aá]bado).*)$",
                chunk,
                re.IGNORECASE,
            )
        if m_val:
            validade = m_val.group(1).strip()
            continue

        m_mkt = re.match(r"^(?:loja|marketplace)\s*[:\-–—]\s*(.+)$", chunk, re.IGNORECASE)
        if m_mkt:
            explicit_mkt = detect_marketplace_from_text(m_mkt.group(1))
            if explicit_mkt == "Outros":
                explicit_mkt = m_mkt.group(1).strip()
            continue

        free_chunks.append(chunk)

    titulo = free_chunks[0] if free_chunks else None
    desconto_texto: str | None = None
    desc_parts: list[str] = []

    if len(free_chunks) >= 2:
        second = free_chunks[1]
        if len(second) <= 48 and re.search(r"(?:%|off\b|r\$|frete|desconto)", second, re.IGNORECASE):
            desconto_texto = second
        else:
            desc_parts.append(second)
    if len(free_chunks) >= 3:
        desc_parts.extend(free_chunks[2:])

    descricao = " • ".join(desc_parts) if desc_parts else None

    mkt = explicit_mkt
    if not mkt and link:
        mkt = detect_marketplace(link)
    if not mkt:
        inferred = detect_marketplace_from_text(body)
        mkt = None if inferred == "Outros" else inferred

    return {
        "titulo": titulo,
        "desconto_texto": desconto_texto,
        "descricao": descricao,
        "cupom": cupom,
        "validade": validade,
        "link": link,
        "marketplace": mkt or "Loja",
    }
