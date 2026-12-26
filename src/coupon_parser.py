"""Interpretador de cupons encaminhados (Telegram/WhatsApp) e mensagens rápidas de ofertas."""

from __future__ import annotations

import calendar
import re
from datetime import date, timedelta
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
    if any(
        k in combined
        for k in (
            "mercado livre",
            "mercadolivre",
            "meli.la",
            "meli ",
            "meli+",
            "meligarante",
            "meliacha",
            "melimais",
            "chegueiml",
            "mercadopago",
            "mercado pago",
        )
    ):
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

    # Padrão explícito: "Cupom: CODIGO10" ou "Código: CODIGO10"
    m_exp = re.search(
        r"\b(?:cupom|c[oó]digo|use(?:\s+o)?\s+cupom)(?:\s*[:\-–—]\s*|\s+)([A-Z0-9][A-Z0-9_-]{3,23})\b",
        line,
        re.IGNORECASE,
    )
    if m_exp:
        cand = m_exp.group(1).upper()
        if _is_valid_coupon_code(cand, explicit_marker=True):
            return cand

    # Linha com código em caixa alta acompanhado de "% OFF" ou "R$ ... OFF"
    if re.search(r"(?:\d+\s*%\s*OFF|R\$\s*[\d.,]+\s*OFF)", cleaned, re.IGNORECASE):
        for tok in re.findall(r"\b([A-Z0-9]{4,24})\b", cleaned):
            if _is_valid_coupon_code(tok, explicit_marker=False):
                return tok

    return None


_PT_MONTHS: dict[str, int] = {
    "janeiro": 1,
    "jan": 1,
    "fevereiro": 2,
    "fev": 2,
    "marco": 3,
    "março": 3,
    "mar": 3,
    "abril": 4,
    "abr": 4,
    "maio": 5,
    "mai": 5,
    "junho": 6,
    "jun": 6,
    "julho": 7,
    "jul": 7,
    "agosto": 8,
    "ago": 8,
    "setembro": 9,
    "set": 9,
    "outubro": 10,
    "out": 10,
    "novembro": 11,
    "nov": 11,
    "dezembro": 12,
    "dez": 12,
}

_PT_MONTH_NAMES_RE = (
    r"(?:janeiro|fevereiro|mar[cç]o|abril|maio|junho|julho|agosto|"
    r"setembro|outubro|novembro|dezembro)"
)
_PT_MONTH_ANY_RE = (
    r"(?:janeiro|fevereiro|mar[cç]o|abril|maio|junho|julho|agosto|"
    r"setembro|outubro|novembro|dezembro|jan|fev|mar|abr|mai|jun|jul|ago|set|out|nov|dez)"
)


def _resolve_day_month(
    day: int, month: int, raw_year: str | None, today: date
) -> date | None:
    try:
        if raw_year:
            year = int(raw_year)
            if year < 100:
                year += 2000
            return date(year, month, day)
        cand = date(today.year, month, day)
        if (today - cand).days > 15:
            cand = date(today.year + 1, month, day)
        return cand
    except ValueError:
        return None


def _resolve_month_end_date(
    month: int, raw_year: str | None, today: date
) -> date:
    if raw_year:
        year = int(raw_year)
        if year < 100:
            year += 2000
        last_day = calendar.monthrange(year, month)[1]
        return date(year, month, last_day)
    year = today.year
    last_day = calendar.monthrange(year, month)[1]
    cand = date(year, month, last_day)
    if (today - cand).days > 15:
        year += 1
        last_day = calendar.monthrange(year, month)[1]
        cand = date(year, month, last_day)
    return cand


def extract_validity_from_text(
    text: str, ref_date: date | None = None, allow_bare_month: bool = False
) -> tuple[str | None, str | None]:
    """Extrai (validade_curta, expira_em_iso) de datas numéricas ou meses por extenso."""
    if not text or not text.strip():
        return None, None
    today = ref_date or date.today()

    if allow_bare_month and re.fullmatch(r"\s*hoje\s*", text, re.IGNORECASE):
        return f"somente hoje ({today:%d/%m})", today.isoformat()

    if re.search(
        r"v[aá]lidos?\s+(?:somente|apenas|s[oó])\s+hoje\b|\b(?:somente|apenas|s[oó])\s+hoje\b",
        text,
        re.IGNORECASE,
    ):
        return f"somente hoje ({today:%d/%m})", today.isoformat()

    m_num = re.search(
        r"v[aá]lidos?\s+at[eé]\s+(\d{1,2})[./](\d{1,2})(?:[./](\d{2,4}))?",
        text,
        re.IGNORECASE,
    )
    if not m_num and allow_bare_month:
        m_num = re.search(
            r"\b(\d{1,2})[./](\d{1,2})(?:[./](\d{2,4}))?\b",
            text,
        )
    if m_num:
        day, month, raw_year = int(m_num.group(1)), int(m_num.group(2)), m_num.group(3)
        resolved = _resolve_day_month(day, month, raw_year, today)
        if resolved:
            label = f"{day:02d}/{month:02d}" + (f"/{resolved.year}" if raw_year else "")
            return label, resolved.isoformat()

    # Dia + mês por extenso (ex.: "até 31 de dezembro", "15 de janeiro de 2027", "15 jan")
    m_dm_ext = re.search(
        rf"\b(\d{{1,2}})\s+(?:de\s+)?({_PT_MONTH_ANY_RE})\b(?:\s+(?:de\s+)?(\d{{2,4}}))?",
        text,
        re.IGNORECASE,
    )
    if m_dm_ext:
        day = int(m_dm_ext.group(1))
        month = _PT_MONTHS[m_dm_ext.group(2).lower()]
        raw_year = m_dm_ext.group(3)
        resolved = _resolve_day_month(day, month, raw_year, today)
        if resolved:
            label = f"{day:02d}/{month:02d}" + (f"/{resolved.year}" if raw_year else "")
            return label, resolved.isoformat()

    # Mês por extenso em contexto explícito de validade
    m_month_ctx = re.search(
        rf"(?:m[eê]s\s+de|durante\s+(?:o\s+m[eê]s\s+de\s+)?|"
        rf"v[aá]lidos?\s+(?:em|no\s+m[eê]s\s+de|durante(?:\s+o\s+m[eê]s\s+de)?|para(?:\s+o\s+m[eê]s\s+de)?|por\s+todo(?:\s+o\s+m[eê]s\s+de)?)\s+|"
        rf"(?:at[eé]\s+(?:o\s+)?)?(?:final|fim)\s+de)\s*({_PT_MONTH_NAMES_RE})\b(?:\s+de\s+(\d{{2,4}}))?",
        text,
        re.IGNORECASE,
    )
    if m_month_ctx:
        month = _PT_MONTHS[m_month_ctx.group(1).lower()]
        raw_year = m_month_ctx.group(2)
        resolved = _resolve_month_end_date(month, raw_year, today)
        label = f"{resolved.day:02d}/{resolved.month:02d}" + (
            f"/{resolved.year}" if raw_year else ""
        )
        return label, resolved.isoformat()

    # Fallback de mês completo sozinho (ex.: input manual "dezembro" ou "em dezembro")
    if allow_bare_month:
        m_bare = re.search(
            rf"\b(?:em\s+)?({_PT_MONTH_NAMES_RE})\b(?:\s+de\s+(\d{{2,4}}))?",
            text,
            re.IGNORECASE,
        )
        if m_bare:
            month = _PT_MONTHS[m_bare.group(1).lower()]
            raw_year = m_bare.group(2)
            resolved = _resolve_month_end_date(month, raw_year, today)
            label = f"{resolved.day:02d}/{resolved.month:02d}" + (
                f"/{resolved.year}" if raw_year else ""
            )
            return label, resolved.isoformat()

    return None, None


def parse_coupon_validity_input(
    raw_text: str, ref_date: date | None = None
) -> tuple[str | None, str | None]:
    """Interpreta validade digitada manualmente pelo admin (ex.: '31/12', 'hoje', 'mês de dezembro')."""
    if not raw_text or not raw_text.strip():
        return None, None
    cleaned = re.sub(
        r"^(?:v[aá]lidos?\s+at[eé]|validade\s*:?)\s*",
        "",
        raw_text.strip(),
        flags=re.IGNORECASE,
    ).strip()
    return extract_validity_from_text(cleaned, ref_date=ref_date, allow_bare_month=True)


def parse_coupon_expiration_date(
    validade: str | None, ref_date: date | None = None
) -> str | None:
    """Converte texto de validade (ex.: '01/01', 'somente hoje', 'mês de dezembro') para ISO YYYY-MM-DD."""
    if not validade:
        return None
    today = ref_date or date.today()
    low = validade.strip().lower()
    if "hoje" in low:
        return today.isoformat()

    m = re.search(r"(\d{1,2})[./](\d{1,2})(?:[./](\d{2,4}))?", validade)
    if m:
        resolved = _resolve_day_month(
            int(m.group(1)), int(m.group(2)), m.group(3), today
        )
        return resolved.isoformat() if resolved else None

    _, exp_iso = extract_validity_from_text(validade, ref_date=today, allow_bare_month=True)
    return exp_iso


def _extract_footnote_validity(
    text: str, ref_date: date | None = None
) -> str | None:
    today = ref_date or date.today()
    for raw_ln in text.splitlines():
        ln = raw_ln.strip()
        if not ln.startswith("*"):
            continue
        val_txt, _ = extract_validity_from_text(ln, ref_date=today, allow_bare_month=False)
        if val_txt:
            return val_txt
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


def parse_forwarded_coupons(
    text: str,
    origem: str | None = None,
    ref_date: date | None = None,
) -> list[dict[str, Any]]:
    """Extrai lista estruturada de cupons a partir de mensagens de Telegram/WhatsApp."""
    if not text or not text.strip():
        return []

    today = ref_date or date.today()
    footnote_val = _extract_footnote_validity(text, ref_date=today)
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
        has_star = bool(m_desc and m_desc.group(1).rstrip().endswith("*"))
        desconto_texto = (
            re.sub(r"\s+", " ", m_desc.group(1)).strip().rstrip("*").strip()
            if m_desc
            else None
        )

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

        val_block, exp_block = extract_validity_from_text(
            block, ref_date=today, allow_bare_month=False
        )
        if val_block:
            validade = val_block
            expira_em = exp_block
        elif has_star and footnote_val:
            validade = footnote_val
            expira_em = parse_coupon_expiration_date(validade, ref_date=today)
        else:
            validade = None
            expira_em = None

        block_low = block.lower()
        restrictions: list[str] = []
        if "meli+" in block_low:
            restrictions.append("Assinantes Meli+")
        if "primeira compra" in block_low:
            restrictions.append("Primeira compra")
        if re.search(r"(?:somente|apenas|exclusivo)\s+no\s+app\b", block_low):
            restrictions.append("Somente no app")
        titulo = " • ".join(restrictions) if restrictions else None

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
                "titulo": titulo,
                "desconto_texto": desconto_texto,
                "compra_minima": compra_minima,
                "desconto_maximo": desconto_maximo,
                "validade": validade,
                "expira_em": expira_em,
                "link": link,
                "origem": origem or "Telegram/WhatsApp",
            }
        )

    # Se houver apenas 1 cupom e a validade estiver em parágrafo separado (sem *)
    if len(results) == 1 and not results[0].get("validade"):
        global_val, global_exp = extract_validity_from_text(
            text, ref_date=today, allow_bare_month=False
        )
        if global_val:
            results[0]["validade"] = global_val
            results[0]["expira_em"] = global_exp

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
        "imagem_url": None,
        "ofertas": [],
    }

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue

        m_img = re.match(r"^(?:imagem|foto)\s*:\s*(https?://\S+)\s*$", line, re.IGNORECASE)
        if m_img:
            parsed["imagem_url"] = m_img.group(1).rstrip(".,;)>]")
            continue

        m_field = re.match(
            r"^(id|produto|nome|categoria|marca|destaque|notas|obs|observa[cç][aã]o)\s*:\s*(.+)$",
            line,
            re.IGNORECASE,
        )
        if m_field and "http" not in line.lower():
            key = m_field.group(1).lower()
            val = m_field.group(2).strip()
            if key in {"produto", "nome"}:
                parsed["nome"] = val
            elif key in {"notas", "obs", "observacao", "observação"}:
                if val.strip().lower() in {"-", "limpar", "remover", "nenhum", "nenhuma"}:
                    parsed["notas"] = ""
                else:
                    parsed["notas"] = val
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


_CAMPAIGN_SIGNAL_RE = re.compile(
    r"(?:\d{1,2}\s*%\s*off\b|at[eé]\s+\d{1,2}\s*%|produtos\s+selecionados|"
    r"loja\s+oficial|em\s+oferta|sald[aã]o|esquenta|festival|"
    r"recomenda[cç][oõ]es|descontos?)",
    re.IGNORECASE,
)

_AFFILIATE_CHANNEL_FLUFF_RE = re.compile(
    r"(?:pra|para)\s+incluir\s+nas\s+suas\s+recomenda[cç][oõ]es:?|"
    r"nas\s+suas\s+recomenda[cç][oõ]es:?|"
    r"aproveite\s+(?:pra|para)\s+divulgar[^.!?\n]*|"
    r"\bcompartilhe!?\b|"
    r"\bboas\s+vendas!?\b",
    re.IGNORECASE,
)


def _strip_edge_emojis(value: str) -> str:
    return re.sub(r"^[^\wÀ-úR$%]+|[^\wÀ-ú.%!?)]+$", "", value).strip()


def parse_forwarded_campaign_message(
    text: str, origem: str | None = None
) -> dict[str, Any] | None:
    """Detecta e extrai anúncios encaminhados de vitrine/loja sem código de cupom."""
    if not text or not text.strip():
        return None

    m_url = re.search(r"https?://\S+", text)
    if not m_url:
        return None
    link = m_url.group(0).rstrip(".,;)>]")

    low = text.lower()
    # Não interceptar cadastros estruturados de produto ou oferta rápida multi-loja
    if re.search(r"^\s*(?:id|produto|nome|categoria|marca|destaque|notas|obs|observa[cç][aã]o)\s*:", text, re.IGNORECASE | re.MULTILINE):
        return None
    if re.search(r"(?:R\$\s*)?(?:\d{1,3}(?:\.\d{3})*,\d{2}|\d+\.\d{2})\s*\|", text):
        return None
    if re.search(r"^\s*(?:ml|mercado\s*livre|shopee|magalu|amazon)\s*:\s*https?://", text, re.IGNORECASE | re.MULTILINE):
        return None

    has_signal = bool(_CAMPAIGN_SIGNAL_RE.search(text))
    is_forwarded_short = bool(
        origem and any(h in link.lower() for h in ("bit.ly", "tinyurl.com", "cutt.ly", "t.co"))
    )
    if not has_signal and not is_forwarded_short:
        return None

    # Desconto (ex.: "Até 40% OFF")
    desconto_texto: str | None = None
    m_desc = re.search(
        r"((?:at[eé]\s+)?(?:\d{1,2}\s*%\s*OFF\*?|R\$\s*[\d.,]+\s*(?:OFF|de\s+desconto)))",
        text,
        re.IGNORECASE,
    )
    if m_desc:
        raw_desc = re.sub(r"\s+", " ", m_desc.group(1)).strip()
        raw_desc = re.sub(r"^at[eé]\b", "Até", raw_desc, flags=re.IGNORECASE)
        raw_desc = re.sub(r"\boff\b", "OFF", raw_desc, flags=re.IGNORECASE)
        desconto_texto = raw_desc

    # Validade opcional
    validade: str | None = None
    m_val = re.search(
        r"v[aá]lido\s+(?:at[eé]|somente\s+em)\s+(\d{1,2}[./]\d{1,2}(?:[./]\d{2,4})?)",
        text,
        re.IGNORECASE,
    )
    if m_val:
        validade = m_val.group(1).strip()

    # Título / Marca
    titulo: str | None = None
    m_brand1 = re.search(
        r"(?:loja(?:\s+oficial)?|marca|especial|festival|sele[cç][aã]o(?:\s+da|\s+do|\s+de)?)\s+"
        r"(?:da\s+|do\s+|de\s+)?([A-ZÀ-Ú][A-Za-zÀ-ú0-9&\-]{1,24}(?:\s+[A-ZÀ-Ú][A-Za-zÀ-ú0-9&\-]{1,20})?)",
        text,
    )
    if m_brand1:
        brand = m_brand1.group(1).strip()
        if brand.lower() not in {"oferta", "ofertas", "produtos", "natal", "fim", "ano", "casa"}:
            titulo = f"Loja Oficial {brand}" if "loja" in m_brand1.group(0).lower() else f"Ofertas {brand}"

    if not titulo:
        m_brand2 = re.search(
            r"(?:^|[.!?\n]\s*)(?:[Aa]\s+|[Oo]\s+)?([A-ZÀ-Ú][A-Z0-9&]{1,20}(?:\s+[A-ZÀ-Ú][A-Za-z0-9&]{1,20})?)\s+"
            r"(?:t[aá]|est[aá]|chegou|entrou|trouxe|oferece)\s+com\b",
            text,
            re.MULTILINE,
        )
        if m_brand2:
            brand = m_brand2.group(1).strip()
            if brand.lower() not in {"a", "o", "ela", "ele", "loja", "casa"}:
                titulo = f"Ofertas {brand}"

    cleaned_lines: list[str] = []
    for raw_ln in text.splitlines():
        ln = re.sub(r"https?://\S+", "", raw_ln).strip()
        ln = _AFFILIATE_CHANNEL_FLUFF_RE.sub("", ln)
        ln = re.sub(r"^[\s:\-•🔗👉]+", "", ln)
        ln = re.sub(r"[\s:;\-]+$", "", ln)
        ln = re.sub(r"\s{2,}", " ", ln).strip()
        if ln and len(ln) >= 4:
            cleaned_lines.append(ln)

    if not titulo:
        for ln in cleaned_lines:
            if _CAMPAIGN_SIGNAL_RE.search(ln):
                titulo = _strip_edge_emojis(ln)[:68].rstrip(" ,;:-")
                break
        if not titulo and cleaned_lines:
            titulo = _strip_edge_emojis(cleaned_lines[0])[:68].rstrip(" ,;:-")

    if not titulo:
        titulo = "Campanha em oferta"

    desc_lines: list[str] = []
    for ln in cleaned_lines:
        if _strip_edge_emojis(ln).lower() == titulo.lower():
            continue
        if desconto_texto and ln.lower() == desconto_texto.lower():
            continue
        if re.search(r"^v[aá]lido\s+(?:at[eé]|somente\s+em)\b", ln, re.IGNORECASE):
            continue
        if not re.search(r"[.!?🎄🎁✨🔥🚀🛒]$", ln) and re.search(r"[A-Za-zÀ-ú0-9]$", ln):
            ln = ln + "."
        desc_lines.append(ln)

    descricao = "\n".join(desc_lines) if desc_lines else None
    if descricao and len(descricao) > 420:
        descricao = descricao[:417].rsplit(" ", 1)[0].rstrip(" ,;:-") + "..."

    mkt = detect_marketplace_from_text(text, origem=origem)
    if mkt == "Outros":
        mkt = None

    return {
        "titulo": titulo,
        "desconto_texto": desconto_texto,
        "descricao": descricao,
        "validade": validade,
        "link": link,
        "marketplace": mkt,
    }


_EDIT_FIELD_RE = re.compile(
    r"^(t[ií]tulo|titulo|desconto|texto|descri[cç][aã]o|descricao|cupom|c[oó]digo|validade|link)\s*:\s*(.*)$",
    re.IGNORECASE,
)


def parse_campaign_edit_payload(text: str) -> dict[str, Any]:
    """Interpreta mensagem de edição de campanha (campos rotulados, URL ou texto livre)."""
    raw = (text or "").strip()
    result: dict[str, Any] = {
        "titulo": None,
        "desconto_texto": None,
        "descricao": None,
        "cupom": None,
        "validade": None,
        "link": None,
    }
    if not raw:
        return result

    if re.fullmatch(r"https?://\S+", raw):
        result["link"] = raw.rstrip(".,;)>]")
        return result

    has_labels = any(_EDIT_FIELD_RE.match(ln.strip()) for ln in raw.splitlines() if ln.strip())
    if not has_labels:
        result["descricao"] = raw
        return result

    current_key: str | None = None
    multiline_desc: list[str] = []

    for raw_ln in raw.splitlines():
        ln = raw_ln.strip()
        m = _EDIT_FIELD_RE.match(ln)
        if m:
            raw_key = m.group(1).lower()
            val = m.group(2).strip()
            current_key = raw_key
            if raw_key in {"título", "titulo"}:
                result["titulo"] = val or None
            elif raw_key == "desconto":
                result["desconto_texto"] = val or None
            elif raw_key in {"texto", "descrição", "descricão", "descriçao", "descricao"}:
                if val:
                    multiline_desc.append(val)
            elif raw_key in {"cupom", "código", "codigo"}:
                result["cupom"] = val.upper() if val else ""
            elif raw_key == "validade":
                result["validade"] = val
            elif raw_key == "link":
                m_u = re.search(r"https?://\S+", val)
                if m_u:
                    result["link"] = m_u.group(0).rstrip(".,;)>]")
        elif current_key in {"texto", "descrição", "descricão", "descriçao", "descricao"} and ln:
            multiline_desc.append(ln)

    if multiline_desc:
        result["descricao"] = "\n".join(multiline_desc)

    return result


def calculate_coupon_discount(
    preco_base: float, cupom: dict[str, Any]
) -> dict[str, Any]:
    """Calcula o desconto estimado de um cupom respeitando compra mínima e teto máximo."""
    base = round(float(preco_base or 0.0), 2)
    if base <= 0:
        return {
            "aplicavel": False,
            "desconto_reais": 0.0,
            "preco_com_cupom": 0.0,
            "motivo_nao_aplicavel": "Preço inválido",
        }

    desconto_texto = str(cupom.get("desconto_texto") or "").strip()
    min_raw = cupom.get("compra_minima")
    max_raw = cupom.get("desconto_maximo")
    compra_minima = parse_brl_price(str(min_raw)) if min_raw else None
    desconto_maximo = parse_brl_price(str(max_raw)) if max_raw else None

    if compra_minima is not None and compra_minima > 0 and base + 1e-9 < compra_minima:
        return {
            "aplicavel": False,
            "desconto_reais": 0.0,
            "preco_com_cupom": base,
            "motivo_nao_aplicavel": f"Válido para compras a partir de {min_raw}",
        }

    raw_desc = 0.0
    m_pct = re.search(r"(\d+(?:[.,]\d+)?)\s*%", desconto_texto)
    if m_pct:
        pct = float(m_pct.group(1).replace(",", "."))
        raw_desc = round(base * (pct / 100.0), 2)
    else:
        m_fix = re.search(r"R\$\s*([\d.,]+)", desconto_texto, re.IGNORECASE)
        if m_fix:
            fixed_val = parse_brl_price(m_fix.group(1))
            if fixed_val and fixed_val > 0:
                raw_desc = round(fixed_val, 2)

    if raw_desc <= 0:
        return {
            "aplicavel": False,
            "desconto_reais": 0.0,
            "preco_com_cupom": base,
            "motivo_nao_aplicavel": "Regra de desconto não numérica",
        }

    if desconto_maximo is not None and desconto_maximo > 0:
        raw_desc = min(raw_desc, float(desconto_maximo))

    desconto_reais = round(min(raw_desc, max(0.0, base - 0.01)), 2)
    preco_com_cupom = round(max(0.01, base - desconto_reais), 2)
    return {
        "aplicavel": desconto_reais > 0,
        "desconto_reais": desconto_reais,
        "preco_com_cupom": preco_com_cupom,
        "motivo_nao_aplicavel": None if desconto_reais > 0 else "Sem desconto aplicável",
    }
