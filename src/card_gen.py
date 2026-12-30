"""Gerador de cards PNG (Telegram 16:9, Feed 1080x1350 e Story 1080x1920) com Pillow."""

from __future__ import annotations

import re
from io import BytesIO
from pathlib import Path
from typing import Any

import requests
from PIL import Image, ImageDraw, ImageFont, ImageOps

from src.config import BRAND_HANDLE, BRAND_ICON_PATH, BRAND_NAME, OUTPUT_DIR, PALETTE
from src.content_gen import format_brl

BOLD_FONT_CANDIDATES = (
    r"C:\Windows\Fonts\segoeuib.ttf",
    r"C:\Windows\Fonts\arialbd.ttf",
    r"C:\Windows\Fonts\calibrib.ttf",
)
REGULAR_FONT_CANDIDATES = (
    r"C:\Windows\Fonts\segoeui.ttf",
    r"C:\Windows\Fonts\arial.ttf",
    r"C:\Windows\Fonts\calibri.ttf",
)


def _load_font(candidates: tuple[str, ...], size: int) -> ImageFont.ImageFont:
    for path in candidates:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size=size)
            except OSError:
                continue
    return ImageFont.load_default()


def _text_width(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont) -> int:
    bbox = draw.textbbox((0, 0), text, font=font)
    return int(bbox[2] - bbox[0])


def _text_height(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont) -> int:
    bbox = draw.textbbox((0, 0), text, font=font)
    return int(bbox[3] - bbox[1])


def _truncate_text(
    draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont, max_width: int
) -> str:
    if _text_width(draw, text, font) <= max_width:
        return text
    trimmed = text.rstrip()
    while len(trimmed) > 4 and _text_width(draw, f"{trimmed}...", font) > max_width:
        trimmed = trimmed[:-1].rstrip()
    return f"{trimmed}..." if len(trimmed) > 3 else text[:3]


def _wrap_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.ImageFont,
    max_width: int,
    max_lines: int = 3,
) -> list[str]:
    words = text.split()
    if not words:
        return []
    lines: list[str] = []
    current = words[0]

    for word in words[1:]:
        trial = f"{current} {word}"
        if _text_width(draw, trial, font) <= max_width:
            current = trial
        else:
            lines.append(current)
            current = word
            if len(lines) == max_lines - 1:
                break

    used_words = sum(len(line.split()) for line in lines)
    remaining = words[used_words:]
    if remaining:
        tail = " ".join(remaining)
        tail = _truncate_text(draw, tail, font, max_width)
        lines.append(tail)
    else:
        lines.append(current)

    return lines[:max_lines]


def _draw_pill(
    draw: ImageDraw.ImageDraw,
    x: int,
    y: int,
    text: str,
    font: ImageFont.ImageFont,
    bg_color: str,
    text_color: str,
    pad_x: int = 20,
    pad_y: int = 10,
) -> tuple[int, int]:
    bbox = draw.textbbox((0, 0), text, font=font)
    tw = int(bbox[2] - bbox[0])
    th = int(bbox[3] - bbox[1])
    w = tw + pad_x * 2
    h = th + pad_y * 2
    draw.rounded_rectangle([x, y, x + w, y + h], radius=h // 2, fill=bg_color)
    draw.text((x + pad_x - bbox[0], y + pad_y - bbox[1]), text, font=font, fill=text_color)
    return w, h


def _paste_rounded_icon(
    img: Image.Image,
    icon_path: Path,
    x: int,
    y: int,
    size: int = 44,
    radius: int = 10,
) -> bool:
    if not icon_path.exists():
        return False
    with Image.open(icon_path) as raw_icon:
        resized = raw_icon.convert("RGB").resize((size, size), Image.Resampling.LANCZOS)
    mask = Image.new("L", (size, size), 0)
    mask_draw = ImageDraw.Draw(mask)
    mask_draw.rounded_rectangle([0, 0, size - 1, size - 1], radius=radius, fill=255)
    img.paste(resized, (x, y), mask)
    return True


def _candidate_hd_image_urls(image_url: str) -> list[str]:
    """Retorna URLs candidatas em ordem de resolução (faz upgrade de miniaturas ML)."""
    clean = str(image_url or "").strip()
    if not clean:
        return []
    candidates: list[str] = []
    if "mlstatic.com" in clean.lower():
        for suffix in ("-F", "-O"):
            upgraded = re.sub(
                r"-[PIVO]\.(webp|jpe?g)(\?.*)?$",
                rf"{suffix}.\1\2",
                clean,
                flags=re.IGNORECASE,
            )
            if upgraded != clean and upgraded not in candidates:
                candidates.append(upgraded)
    if clean not in candidates:
        candidates.append(clean)
    return candidates


def _download_image_rgba(url: str) -> Image.Image | None:
    try:
        resp = requests.get(
            url,
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
                )
            },
            timeout=12,
        )
        resp.raise_for_status()
        with Image.open(BytesIO(resp.content)) as raw:
            return raw.convert("RGBA")
    except Exception:
        return None


def _load_product_image(comp: dict[str, Any], prod_dir: Path) -> Image.Image | None:
    """Carrega a foto do produto do cache local ou baixa em alta resolução da imagem_url."""
    cache_path = prod_dir / "produto_img.png"
    image_url = str(comp.get("imagem_url") or "").strip()
    candidates = (
        _candidate_hd_image_urls(image_url)
        if image_url.startswith(("http://", "https://"))
        else []
    )

    cached_img: Image.Image | None = None
    if cache_path.exists():
        try:
            with Image.open(cache_path) as cached:
                cached_img = cached.convert("RGBA")
        except Exception:
            cached_img = None

    if cached_img is not None:
        if max(cached_img.size) >= 500 or len(candidates) <= 1:
            return cached_img
        for hd_url in candidates[:-1]:
            hd_img = _download_image_rgba(hd_url)
            if hd_img is not None and max(hd_img.size) > max(cached_img.size):
                prod_dir.mkdir(parents=True, exist_ok=True)
                hd_img.save(cache_path, format="PNG")
                return hd_img
        return cached_img

    for cand_url in candidates:
        converted = _download_image_rgba(cand_url)
        if converted is not None:
            prod_dir.mkdir(parents=True, exist_ok=True)
            converted.save(cache_path, format="PNG")
            return converted
    return None


def _paste_product_photo(
    canvas: Image.Image,
    prod_img: Image.Image,
    box_x: int,
    box_y: int,
    box_w: int,
    box_h: int,
    pad: int = 16,
    top_pad: int = 16,
) -> None:
    """Ajusta a foto do produto com proporção preservada dentro de uma moldura branca."""
    avail_w = max(40, box_w - pad * 2)
    avail_h = max(40, box_h - top_pad - pad)
    contained = ImageOps.contain(prod_img, (avail_w, avail_h), Image.Resampling.LANCZOS)
    px = box_x + (box_w - contained.width) // 2
    py = box_y + top_pad + (avail_h - contained.height) // 2
    if contained.mode == "RGBA":
        canvas.paste(contained, (px, py), contained)
    else:
        canvas.paste(contained, (px, py))


def _effective_price(oferta: dict[str, Any]) -> float:
    val = oferta.get("preco_final")
    return float(val if val is not None else oferta["preco"])


def _applied_coupon(oferta: dict[str, Any]) -> dict[str, Any] | None:
    ci = oferta.get("cupom_info")
    if not isinstance(ci, dict) or not ci.get("aplicavel"):
        return None
    if _effective_price(oferta) + 1e-9 >= float(oferta["preco"]):
        return None
    return ci


def _short_coupon_validity(val: str | None) -> str:
    txt = str(val or "").strip()
    if not txt:
        return ""
    if re.match(r"^(?:somente|apenas|s[oó]|hoje)\b", txt, re.IGNORECASE):
        return f"válido {txt}"
    return f"até {txt}"


def _format_row_subline(oferta: dict[str, Any]) -> str:
    parts: list[str] = []
    frete = str(oferta.get("frete_info") or "").strip()
    if frete:
        parts.append(frete)
    ci = _applied_coupon(oferta)
    if ci:
        desc = f" {ci['desconto_texto']}" if ci.get("desconto_texto") else ""
        val_s = _short_coupon_validity(ci.get("validade"))
        val_seg = f" • {val_s}" if val_s else ""
        parts.append(f"Cupom {ci['codigo']} ({desc.strip()}){val_seg} • Aplique no carrinho")
    else:
        cupom = str(oferta.get("cupom") or "").strip()
        if cupom:
            parts.append(f"Cupom: {cupom}")
    return " • ".join(parts)


def _draw_strikethrough_text(
    draw: ImageDraw.ImageDraw,
    x: int,
    y: int,
    text: str,
    font: ImageFont.ImageFont,
    color: str,
    line_width: int = 2,
) -> None:
    bbox = draw.textbbox((0, 0), text, font=font)
    draw.text((x, y), text, font=font, fill=color)
    mid_y = y + (bbox[1] + bbox[3]) // 2
    draw.line([(x, mid_y), (x + (bbox[2] - bbox[0]), mid_y)], fill=color, width=line_width)


def _draw_note_callout(
    draw: ImageDraw.ImageDraw,
    x: int,
    y: int,
    max_w: int,
    text: str,
    font: ImageFont.ImageFont,
    scale: int = 1,
    max_lines: int = 2,
) -> int:
    """Desenha caixa de destaque âmbar suave para observações (ex.: 220V, kit) e retorna a altura."""
    pad_x = 16 * scale
    pad_y = 10 * scale
    bar_w = 5 * scale
    line_gap = 6 * scale
    label = f"Obs.: {text.strip()}"
    inner_w = max(80 * scale, max_w - pad_x * 2 - bar_w)
    lines = _wrap_text(draw, label, font, inner_w, max_lines=max_lines)
    if not lines:
        return 0
    line_heights = [max(16 * scale, _text_height(draw, ln, font)) for ln in lines]
    total_text_h = sum(line_heights) + line_gap * (len(lines) - 1)
    box_h = total_text_h + pad_y * 2
    radius = 10 * scale

    draw.rounded_rectangle(
        [x, y, x + max_w, y + box_h],
        radius=radius,
        fill=PALETTE["ambar_claro"],
        outline="#E7C98A",
        width=max(1, int(1.5 * scale)),
    )
    draw.rounded_rectangle(
        [x, y, x + bar_w + 4 * scale, y + box_h],
        radius=radius,
        fill=PALETTE["ambar"],
    )
    draw.rectangle(
        [x + bar_w, y + max(1, int(1.5 * scale)), x + bar_w + 5 * scale, y + box_h - max(1, int(1.5 * scale))],
        fill=PALETTE["ambar_claro"],
    )

    ty = y + pad_y
    tx = x + bar_w + pad_x
    for ln, lh in zip(lines, line_heights):
        bbox = draw.textbbox((0, 0), ln, font=font)
        draw.text((tx, ty - bbox[1]), ln, font=font, fill=PALETTE["carvao"])
        ty += lh + line_gap
    return box_h


def _render_telegram_card(
    comp: dict[str, Any],
    output_path: Path,
    prod_img: Image.Image | None,
) -> Path:
    """Gera card wide 16:9 em alta resolução (2400x1350) para exibição nítida no Telegram."""
    s = 2
    width, height = 1200 * s, 675 * s
    margin = 36 * s
    img = Image.new("RGB", (width, height), PALETTE["creme"])
    draw = ImageDraw.Draw(img)

    f_brand = _load_font(BOLD_FONT_CANDIDATES, 22 * s)
    f_handle = _load_font(REGULAR_FONT_CANDIDATES, 19 * s)
    f_pill_sm = _load_font(BOLD_FONT_CANDIDATES, 16 * s)
    f_title = _load_font(BOLD_FONT_CANDIDATES, 34 * s)
    f_notes = _load_font(REGULAR_FONT_CANDIDATES, 20 * s)
    f_mkt_best = _load_font(BOLD_FONT_CANDIDATES, 28 * s)
    f_mkt = _load_font(BOLD_FONT_CANDIDATES, 26 * s)
    f_price_best = _load_font(BOLD_FONT_CANDIDATES, 38 * s)
    f_price = _load_font(BOLD_FONT_CANDIDATES, 35 * s)
    f_price_old = _load_font(REGULAR_FONT_CANDIDATES, 18 * s)
    f_sub = _load_font(REGULAR_FONT_CANDIDATES, 20 * s)

    # Barra superior terracota
    draw.rectangle([0, 0, width, 10 * s], fill=PALETTE["terracota"])

    # Cabeçalho compacto
    header_y = 24 * s
    has_icon = _paste_rounded_icon(
        img, BRAND_ICON_PATH, margin, header_y - 4 * s, size=36 * s, radius=8 * s
    )
    brand_x = margin + (36 + 12) * s if has_icon else margin
    draw.text((brand_x, header_y + 1 * s), BRAND_NAME.upper(), font=f_brand, fill=PALETTE["terracota"])
    bw = _text_width(draw, BRAND_NAME.upper(), f_brand)

    _draw_pill(
        draw,
        brand_x + bw + 14 * s,
        header_y - 1 * s,
        comp["categoria"],
        f_pill_sm,
        PALETTE["terracota"],
        "#FFFFFF",
        pad_x=14 * s,
        pad_y=7 * s,
    )

    hw = _text_width(draw, BRAND_HANDLE, f_handle)
    draw.text((width - margin - hw, header_y + 4 * s), BRAND_HANDLE, font=f_handle, fill=PALETTE["cinza"])

    main_top = 78 * s
    main_bottom = 568 * s
    main_h = main_bottom - main_top

    if prod_img is not None:
        photo_x = margin
        photo_w = 376 * s
        draw.rounded_rectangle(
            [photo_x, main_top, photo_x + photo_w, main_bottom],
            radius=20 * s,
            fill=PALETTE["superficie"],
            outline=PALETTE["borda"],
            width=2 * s,
        )
        badge_txt = "Menor histórico" if comp.get("eh_menor_historico") else comp.get("destaque")
        top_img_pad = 16 * s
        if badge_txt:
            _draw_pill(
                draw,
                photo_x + 16 * s,
                main_top + 16 * s,
                str(badge_txt),
                f_pill_sm,
                PALETTE["verde_claro"],
                PALETTE["verde"],
                pad_x=14 * s,
                pad_y=7 * s,
            )
            top_img_pad = 54 * s
        _paste_product_photo(
            img,
            prod_img,
            photo_x,
            main_top,
            photo_w,
            main_h,
            pad=18 * s,
            top_pad=top_img_pad,
        )
        col_x = photo_x + photo_w + 26 * s
        col_w = width - margin - col_x
    else:
        col_x = margin
        col_w = width - margin * 2

    y = main_top
    title_lines = _wrap_text(draw, comp["nome"], f_title, col_w, max_lines=2)
    for line in title_lines:
        draw.text((col_x, y), line, font=f_title, fill=PALETTE["carvao"])
        y += 42 * s

    notas_clean = str(comp.get("notas") or "").strip()
    if notas_clean:
        y += 12 * s
        box_h = _draw_note_callout(
            draw, col_x, y, col_w, notas_clean, f_notes, scale=s, max_lines=2
        )
        y += box_h + 16 * s
    else:
        y += 10 * s

    # Linhas de comparação das lojas ocupando o restante da coluna direita
    ofertas = (comp.get("ofertas") or [])[:4]
    avail_rows_h = max(120 * s, main_bottom - y)
    num_ofertas = max(1, len(ofertas))
    gap = (10 if num_ofertas >= 4 else 14) * s
    has_any_coupon = any(_applied_coupon(o) is not None for o in ofertas)
    max_row_h = (124 if has_any_coupon else 114) * s
    row_h = min(max_row_h, max(70 * s, (avail_rows_h - gap * (num_ofertas - 1)) // num_ofertas))

    for idx, oferta in enumerate(ofertas):
        is_best = idx == 0
        row_bg = PALETTE["verde_claro"] if is_best else PALETTE["superficie"]
        row_outline = PALETTE["verde"] if is_best else PALETTE["borda"]
        outline_w = (4 if is_best else 2) * s

        draw.rounded_rectangle(
            [col_x, y, col_x + col_w, y + row_h],
            radius=18 * s,
            fill=row_bg,
            outline=row_outline,
            width=outline_w,
        )

        pad_x = 22 * s
        eff_price = _effective_price(oferta)
        ci = _applied_coupon(oferta)
        price_str = format_brl(eff_price)
        f_p = f_price_best if is_best else f_price
        pw_price = _text_width(draw, price_str, f_p)
        ph_price = _text_height(draw, price_str, f_p)
        price_x = col_x + col_w - pad_x - pw_price
        left_block_limit = price_x

        if ci:
            old_str = f"de {format_brl(oferta['preco'])}"
            pw_old = _text_width(draw, old_str, f_price_old)
            ph_old = _text_height(draw, old_str, f_price_old)
            old_x = col_x + col_w - pad_x - pw_old
            left_block_limit = min(price_x, old_x)
            stack_gap = 6 * s
            total_stack_h = ph_old + stack_gap + ph_price
            old_y = y + (row_h - total_stack_h) // 2 - 2 * s
            price_y = old_y + ph_old + stack_gap
            _draw_strikethrough_text(
                draw,
                old_x,
                old_y,
                old_str,
                f_price_old,
                PALETTE["cinza"],
                line_width=max(2, int(1.5 * s)),
            )
        else:
            price_y = y + (row_h - ph_price) // 2 - 4 * s

        draw.text(
            (price_x, price_y),
            price_str,
            font=f_p,
            fill=PALETTE["verde"] if is_best else PALETTE["carvao"],
        )

        f_m = f_mkt_best if is_best else f_mkt
        mkt_name = oferta["marketplace"]
        sub_txt = _format_row_subline(oferta)
        if sub_txt:
            top_row_y = y + (16 if row_h >= 100 * s else 12) * s
        else:
            mkt_h = _text_height(draw, mkt_name, f_m)
            top_row_y = y + (row_h - mkt_h) // 2 - 3 * s
        draw.text((col_x + pad_x, top_row_y), mkt_name, font=f_m, fill=PALETTE["carvao"])
        mkt_w = _text_width(draw, mkt_name, f_m)

        if is_best:
            _draw_pill(
                draw,
                col_x + pad_x + mkt_w + 12 * s,
                top_row_y + 1 * s,
                "MENOR PREÇO",
                f_pill_sm,
                PALETTE["verde"],
                "#FFFFFF",
                pad_x=12 * s,
                pad_y=6 * s,
            )

        if sub_txt:
            max_sub_w = max(120 * s, left_block_limit - (col_x + pad_x) - 18 * s)
            sub_txt = _truncate_text(draw, sub_txt, f_sub, max_sub_w)
            sub_y = top_row_y + (46 if row_h >= 100 * s else 40) * s
            draw.text(
                (col_x + pad_x, sub_y),
                sub_txt,
                font=f_sub,
                fill=PALETTE["verde"] if is_best else PALETTE["cinza"],
            )

        y += row_h + gap

    # Banner inferior de economia (full width)
    banner_y = 582 * s
    banner_h = 70 * s
    draw.rounded_rectangle(
        [margin, banner_y, width - margin, banner_y + banner_h],
        radius=16 * s,
        fill=PALETTE["verde"],
    )

    melhor = comp.get("melhor_oferta")
    ci_best = _applied_coupon(melhor) if melhor else None
    if comp.get("economia_reais", 0) > 0:
        econ_txt = f"Economize até {format_brl(comp['economia_reais'])} ({comp['economia_pct']:.0f}%)"
    elif melhor and ci_best:
        econ_txt = (
            f"Com cupom {ci_best['codigo']}: {format_brl(_effective_price(melhor))} "
            f"(-{format_brl(ci_best['desconto_reais'])})"
        )
    elif melhor:
        econ_txt = f"Melhor oferta hoje: {format_brl(_effective_price(melhor))}"
    else:
        econ_txt = f"Comparativo verificado pelo {BRAND_NAME}"

    if comp.get("eh_menor_historico"):
        suffix = "Menor preço do nosso histórico!"
    elif ci_best:
        suffix = f"Aplique {ci_best['codigo']} no carrinho"
    elif comp.get("media_historica"):
        suffix = f"Média histórica: {format_brl(comp['media_historica'])}"
    else:
        suffix = "Comparativo verificado hoje"

    banner_line = f"{econ_txt}  •  {suffix}"
    f_ban = _load_font(BOLD_FONT_CANDIDATES, 26 * s)
    if _text_width(draw, banner_line, f_ban) > (width - margin * 2 - 40 * s):
        f_ban = _load_font(BOLD_FONT_CANDIDATES, 22 * s)
    bw_ban = _text_width(draw, banner_line, f_ban)
    bh_ban = _text_height(draw, banner_line, f_ban)
    draw.text(
        ((width - bw_ban) // 2, banner_y + (banner_h - bh_ban) // 2 - 3 * s),
        banner_line,
        font=f_ban,
        fill="#FFFFFF",
    )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(output_path, format="PNG", optimize=True)
    return output_path


def _render_card(
    comp: dict[str, Any],
    output_path: Path,
    width: int,
    height: int,
    is_story: bool,
    prod_img: Image.Image | None = None,
) -> Path:
    img = Image.new("RGB", (width, height), PALETTE["creme"])
    draw = ImageDraw.Draw(img)

    margin = 64
    content_w = width - margin * 2
    is_ex = bool(comp.get("is_exemplo"))

    f_brand = _load_font(BOLD_FONT_CANDIDATES, 28)
    f_handle = _load_font(REGULAR_FONT_CANDIDATES, 24)
    f_pill = _load_font(BOLD_FONT_CANDIDATES, 22)
    f_title = _load_font(BOLD_FONT_CANDIDATES, 46 if is_story else 40)
    f_sub = _load_font(REGULAR_FONT_CANDIDATES, 25 if is_story else 23)
    f_mkt = _load_font(BOLD_FONT_CANDIDATES, 32 if is_story else 30)
    f_meta = _load_font(REGULAR_FONT_CANDIDATES, 22)
    f_price = _load_font(BOLD_FONT_CANDIDATES, 42 if is_story else 38)
    f_old = _load_font(REGULAR_FONT_CANDIDATES, 22)
    f_banner = _load_font(BOLD_FONT_CANDIDATES, 32 if is_story else 28)
    f_banner_sub = _load_font(REGULAR_FONT_CANDIDATES, 24 if is_story else 22)
    f_footer = _load_font(BOLD_FONT_CANDIDATES, 24)
    f_footer_sub = _load_font(REGULAR_FONT_CANDIDATES, 20)

    # Top accent bar
    draw.rectangle([0, 0, width, 16], fill=PALETTE["terracota"])

    y = 48
    if is_ex:
        strip_h = 46
        draw.rounded_rectangle(
            [margin, y, width - margin, y + strip_h],
            radius=12,
            fill=PALETTE["ambar_claro"],
            outline=PALETTE["ambar"],
            width=2,
        )
        strip_text = "MODELO DE EXEMPLO • ATUALIZAR PREÇOS E LINKS ANTES DE POSTAR"
        sw = _text_width(draw, strip_text, f_meta)
        draw.text(
            ((width - sw) // 2, y + 10),
            strip_text,
            font=f_meta,
            fill=PALETTE["carvao"],
        )
        y += strip_h + 24

    # Header brand row
    has_icon = _paste_rounded_icon(img, BRAND_ICON_PATH, margin, y - 5, size=44, radius=10)
    brand_x = margin + 44 + 14 if has_icon else margin
    draw.text((brand_x, y), BRAND_NAME.upper(), font=f_brand, fill=PALETTE["terracota"])
    hw = _text_width(draw, BRAND_HANDLE, f_handle)
    draw.text((width - margin - hw, y + 3), BRAND_HANDLE, font=f_handle, fill=PALETTE["cinza"])
    y += 56

    # Category & Highlight pills
    pw, ph = _draw_pill(
        draw,
        margin,
        y,
        comp["categoria"],
        f_pill,
        PALETTE["terracota"],
        "#FFFFFF",
    )
    if comp.get("destaque"):
        _draw_pill(
            draw,
            margin + pw + 14,
            y,
            comp["destaque"],
            f_pill,
            PALETTE["verde_claro"],
            PALETTE["verde"],
        )
    y += ph + (30 if is_story else 24)

    # Bloco de título + miniatura do produto (quando disponível)
    if prod_img is not None:
        thumb_size = 240 if is_story else 210
        thumb_x = width - margin - thumb_size
        thumb_y = y
        draw.rounded_rectangle(
            [thumb_x, thumb_y, thumb_x + thumb_size, thumb_y + thumb_size],
            radius=20,
            fill=PALETTE["superficie"],
            outline=PALETTE["borda"],
            width=2,
        )
        _paste_product_photo(img, prod_img, thumb_x, thumb_y, thumb_size, thumb_size, pad=14, top_pad=14)
        text_w = content_w - thumb_size - 24
    else:
        thumb_size = 0
        text_w = content_w

    text_y = y
    title_lines = _wrap_text(draw, comp["nome"], f_title, text_w, max_lines=3)
    line_step = 56 if is_story else 48
    for line in title_lines:
        draw.text((margin, text_y), line, font=f_title, fill=PALETTE["carvao"])
        text_y += line_step

    notas_v = str(comp.get("notas") or "").strip()
    if notas_v:
        text_y += 12
        box_h = _draw_note_callout(
            draw, margin, text_y, text_w, notas_v, f_sub, scale=1, max_lines=2
        )
        text_y += box_h + 12

    y = max(text_y, y + thumb_size) + (34 if is_story else 24)

    # Marketplace comparison rows
    ofertas = (comp.get("ofertas") or [])[:4]
    row_h = 166 if is_story else 132
    row_gap = 24 if is_story else 18

    for idx, oferta in enumerate(ofertas):
        is_best = idx == 0
        row_bg = PALETTE["verde_claro"] if is_best else PALETTE["superficie"]
        row_outline = PALETTE["verde"] if is_best else PALETTE["borda"]
        outline_w = 4 if is_best else 2

        draw.rounded_rectangle(
            [margin, y, width - margin, y + row_h],
            radius=22,
            fill=row_bg,
            outline=row_outline,
            width=outline_w,
        )

        inner_x = margin + 28
        sub_txt = _format_row_subline(oferta)
        mkt_name = oferta["marketplace"]
        if sub_txt:
            top_y = y + (28 if is_story else 20)
        else:
            mkt_h = _text_height(draw, mkt_name, f_mkt)
            top_y = y + (row_h - mkt_h) // 2 - 3

        # Right side: Price + previous/full price (calculado antes para evitar colisão)
        eff_price = _effective_price(oferta)
        ci = _applied_coupon(oferta)
        price_str = format_brl(eff_price)
        pw_price = _text_width(draw, price_str, f_price)
        price_color = PALETTE["verde"] if is_best else PALETTE["carvao"]
        price_x = width - margin - 28 - pw_price
        price_y = y + (32 if is_story else 24)
        draw.text((price_x, price_y), price_str, font=f_price, fill=price_color)

        left_limit_x = price_x
        if ci:
            old_str = f"de {format_brl(oferta['preco'])}"
            ow = _text_width(draw, old_str, f_old)
            old_x = width - margin - 28 - ow
            left_limit_x = min(price_x, old_x)
            old_y = price_y + (54 if is_story else 46)
            _draw_strikethrough_text(
                draw, old_x, old_y, old_str, f_old, PALETTE["cinza"], line_width=2
            )
        elif oferta.get("preco_anterior") and oferta["preco_anterior"] > oferta["preco"]:
            old_str = f"antes {format_brl(oferta['preco_anterior'])}"
            ow = _text_width(draw, old_str, f_old)
            old_x = width - margin - 28 - ow
            left_limit_x = min(price_x, old_x)
            old_y = price_y + (54 if is_story else 46)
            draw.text((old_x, old_y), old_str, font=f_old, fill=PALETTE["cinza"])

        # Marketplace name + badge
        draw.text((inner_x, top_y), mkt_name, font=f_mkt, fill=PALETTE["carvao"])
        mkt_w = _text_width(draw, mkt_name, f_mkt)
        if is_best:
            _draw_pill(
                draw,
                inner_x + mkt_w + 16,
                top_y - 2,
                "MENOR PREÇO",
                _load_font(BOLD_FONT_CANDIDATES, 18),
                PALETTE["verde"],
                "#FFFFFF",
                pad_x=14,
                pad_y=6,
            )

        # Sub-info (frete / cupom) truncada com folga antes do preço
        if sub_txt:
            max_sub_w = max(160, left_limit_x - inner_x - 24)
            sub_txt = _truncate_text(draw, sub_txt, f_meta, max_sub_w)
            sub_color = PALETTE["verde"] if is_best else PALETTE["cinza"]
            draw.text((inner_x, top_y + (60 if is_story else 50)), sub_txt, font=f_meta, fill=sub_color)

        y += row_h + row_gap

    # Economy / Historical Banner posicionado com equilíbrio antes do rodapé
    footer_y = height - 118
    banner_h = 148 if is_story else 124
    max_banner_y = footer_y - banner_h - 28
    ideal_banner_y = max(y + 12, max_banner_y - (40 if is_story else 20))
    banner_y = min(ideal_banner_y, max_banner_y)

    draw.rounded_rectangle(
        [margin, banner_y, width - margin, banner_y + banner_h],
        radius=22,
        fill=PALETTE["verde"],
    )

    melhor = comp.get("melhor_oferta")
    ci_best = _applied_coupon(melhor) if melhor else None
    if comp.get("economia_reais", 0) > 0:
        headline = f"Economize até {format_brl(comp['economia_reais'])} ({comp['economia_pct']:.0f}%)"
    elif melhor and ci_best:
        headline = (
            f"Com cupom {ci_best['codigo']}: {format_brl(_effective_price(melhor))} "
            f"(-{format_brl(ci_best['desconto_reais'])})"
        )
    elif melhor:
        headline = f"Melhor oferta hoje: {format_brl(_effective_price(melhor))}"
    else:
        headline = f"Comparativo verificado pelo {BRAND_NAME}"

    if comp.get("eh_menor_historico"):
        subline = "Menor preço já registrado no nosso histórico monitorado"
    elif ci_best:
        subline = f"Copie {ci_best['codigo']} e aplique no carrinho antes de finalizar"
    elif comp.get("media_historica"):
        subline = f"Média histórica recente: {format_brl(comp['media_historica'])}"
    else:
        subline = "Pesquisa em tempo real nos principais marketplaces"

    hw_ban = _text_width(draw, headline, f_banner)
    sw_ban = _text_width(draw, subline, f_banner_sub)
    draw.text(
        ((width - hw_ban) // 2, banner_y + (30 if is_story else 22)),
        headline,
        font=f_banner,
        fill="#FFFFFF",
    )
    draw.text(
        ((width - sw_ban) // 2, banner_y + (82 if is_story else 68)),
        subline,
        font=f_banner_sub,
        fill="#E6F4EE",
    )

    # Footer
    draw.line([margin, footer_y, width - margin, footer_y], fill=PALETTE["borda"], width=2)
    cta = f"Links atualizados na bio ({BRAND_HANDLE}) e no Telegram"
    disclaimer = "Preços cheios • Descontos por pagamento (Pix)/cupons e variação nas lojas • Links de afiliado"
    cw = _text_width(draw, cta, f_footer)
    dw = _text_width(draw, disclaimer, f_footer_sub)
    draw.text(((width - cw) // 2, footer_y + 20), cta, font=f_footer, fill=PALETTE["carvao"])
    draw.text(((width - dw) // 2, footer_y + 56), disclaimer, font=f_footer_sub, fill=PALETTE["cinza"])

    output_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(output_path, format="PNG", optimize=True)
    return output_path


def generate_cards_for_product(
    comp: dict[str, Any], output_dir: Path = OUTPUT_DIR
) -> dict[str, Path]:
    """Gera card_telegram.png (1200x675), card_feed.png (1080x1350) e card_story.png (1080x1920)."""
    prod_dir = output_dir / comp["id"]
    prod_img = _load_product_image(comp, prod_dir)

    telegram_path = _render_telegram_card(
        comp, prod_dir / "card_telegram.png", prod_img=prod_img
    )
    feed_path = _render_card(
        comp, prod_dir / "card_feed.png", width=1080, height=1350, is_story=False, prod_img=prod_img
    )
    story_path = _render_card(
        comp, prod_dir / "card_story.png", width=1080, height=1920, is_story=True, prod_img=prod_img
    )
    return {"telegram_card": telegram_path, "feed": feed_path, "story": story_path}


def _fit_font_size(
    draw: ImageDraw.ImageDraw,
    text: str,
    candidates: tuple[str, ...],
    start_size: int,
    min_size: int,
    max_width: int,
) -> ImageFont.ImageFont:
    size = start_size
    while size > min_size:
        font = _load_font(candidates, size)
        if _text_width(draw, text, font) <= max_width:
            return font
        size -= 4
    return _load_font(candidates, min_size)


def generate_coupon_card(
    cupom: dict[str, Any], output_dir: Path = OUTPUT_DIR
) -> Path:
    """Gera card PNG de cupom em alta resolução (2400x1350) na identidade Zé Buscador Casa."""
    s = 2
    width, height = 1200 * s, 675 * s
    margin = 36 * s
    img = Image.new("RGB", (width, height), PALETTE["creme"])
    draw = ImageDraw.Draw(img)

    f_brand = _load_font(BOLD_FONT_CANDIDATES, 22 * s)
    f_handle = _load_font(REGULAR_FONT_CANDIDATES, 19 * s)
    f_pill = _load_font(BOLD_FONT_CANDIDATES, 18 * s)
    f_pill_sm = _load_font(BOLD_FONT_CANDIDATES, 16 * s)
    f_label = _load_font(BOLD_FONT_CANDIDATES, 18 * s)
    f_rules = _load_font(REGULAR_FONT_CANDIDATES, 22 * s)
    f_banner = _load_font(BOLD_FONT_CANDIDATES, 22 * s)

    # Barra superior terracota
    draw.rectangle([0, 0, width, 10 * s], fill=PALETTE["terracota"])

    # Cabeçalho padrão da marca
    header_y = 24 * s
    has_icon = _paste_rounded_icon(
        img, BRAND_ICON_PATH, margin, header_y - 4 * s, size=36 * s, radius=8 * s
    )
    brand_x = margin + (36 + 12) * s if has_icon else margin
    draw.text((brand_x, header_y + 1 * s), BRAND_NAME.upper(), font=f_brand, fill=PALETTE["terracota"])
    bw = _text_width(draw, BRAND_NAME.upper(), f_brand)

    _draw_pill(
        draw,
        brand_x + bw + 14 * s,
        header_y - 1 * s,
        "CUPOM EXCLUSIVO",
        f_pill_sm,
        PALETTE["ambar"],
        "#FFFFFF",
        pad_x=14 * s,
        pad_y=7 * s,
    )

    hw = _text_width(draw, BRAND_HANDLE, f_handle)
    draw.text((width - margin - hw, header_y + 4 * s), BRAND_HANDLE, font=f_handle, fill=PALETTE["cinza"])

    # Card central branco
    card_top = 84 * s
    card_bottom = 564 * s
    card_w = width - margin * 2
    draw.rounded_rectangle(
        [margin, card_top, margin + card_w, card_bottom],
        radius=24 * s,
        fill=PALETTE["superficie"],
        outline=PALETTE["borda"],
        width=2 * s,
    )

    # Pills centralizadas (Loja + rótulo opcional)
    mkt_txt = str(cupom.get("marketplace") or "Loja").strip()
    titulo_txt = str(cupom.get("titulo") or "").strip()
    pill_pad_x = 18 * s
    pill_pad_y = 9 * s
    mkt_w = _text_width(draw, mkt_txt, f_pill) + pill_pad_x * 2
    tit_w = (_text_width(draw, titulo_txt, f_pill) + pill_pad_x * 2) if titulo_txt else 0
    pill_gap = 14 * s
    total_pills_w = mkt_w + (pill_gap + tit_w if titulo_txt else 0)
    px = (width - total_pills_w) // 2
    py = card_top + 42 * s
    _draw_pill(
        draw,
        px,
        py,
        mkt_txt,
        f_pill,
        "#F6E7DF",
        PALETTE["terracota_escura"],
        pad_x=pill_pad_x,
        pad_y=pill_pad_y,
    )
    if titulo_txt:
        _draw_pill(
            draw,
            px + mkt_w + pill_gap,
            py,
            titulo_txt,
            f_pill,
            PALETTE["verde_claro"],
            PALETTE["verde"],
            pad_x=pill_pad_x,
            pad_y=pill_pad_y,
        )

    # Desconto gigante centralizado
    desc_txt = str(cupom.get("desconto_texto") or "").strip().upper() or "CUPOM DE DESCONTO"
    f_desc = _fit_font_size(draw, desc_txt, BOLD_FONT_CANDIDATES, 88 * s, 44 * s, card_w - 100 * s)
    desc_bbox = draw.textbbox((0, 0), desc_txt, font=f_desc)
    desc_w = desc_bbox[2] - desc_bbox[0]
    desc_h = desc_bbox[3] - desc_bbox[1]
    desc_y = card_top + 116 * s
    draw.text(
        ((width - desc_w) // 2, desc_y - desc_bbox[1]),
        desc_txt,
        font=f_desc,
        fill=PALETTE["verde"],
    )

    # Caixa central do código do cupom
    codigo_txt = str(cupom.get("codigo") or "").strip().upper()
    code_box_w = min(card_w - 140 * s, max(480 * s, 660 * s))
    f_code = _fit_font_size(draw, codigo_txt, BOLD_FONT_CANDIDATES, 56 * s, 30 * s, code_box_w - 80 * s)
    code_bbox = draw.textbbox((0, 0), codigo_txt, font=f_code)
    code_w = code_bbox[2] - code_bbox[0]
    code_h = code_bbox[3] - code_bbox[1]
    code_box_w = max(code_box_w, code_w + 110 * s)
    code_box_w = min(card_w - 80 * s, code_box_w)
    code_box_h = 136 * s
    cb_x = (width - code_box_w) // 2
    cb_y = max(desc_y + desc_h + 36 * s, card_top + 242 * s)

    draw.rounded_rectangle(
        [cb_x, cb_y, cb_x + code_box_w, cb_y + code_box_h],
        radius=18 * s,
        fill=PALETTE["ambar_claro"],
        outline=PALETTE["ambar"],
        width=3 * s,
    )
    lbl_code = "CÓDIGO DO CUPOM"
    lbl_bbox = draw.textbbox((0, 0), lbl_code, font=f_label)
    lbl_w = lbl_bbox[2] - lbl_bbox[0]
    draw.text(
        ((width - lbl_w) // 2, cb_y + 20 * s - lbl_bbox[1]),
        lbl_code,
        font=f_label,
        fill=PALETTE["cinza"],
    )
    draw.text(
        ((width - code_w) // 2, cb_y + 54 * s + (60 * s - code_h) // 2 - code_bbox[1]),
        codigo_txt,
        font=f_code,
        fill=PALETTE["carvao"],
    )

    # Regras centralizadas abaixo da caixa
    regras: list[str] = []
    if cupom.get("compra_minima"):
        regras.append(f"Mín.: {cupom['compra_minima']}")
    if cupom.get("desconto_maximo"):
        regras.append(f"Máx.: {cupom['desconto_maximo']}")
    val_raw = str(cupom.get("validade") or "").strip()
    if val_raw:
        if re.match(r"^(?:somente|apenas|s[oó]|hoje)\b", val_raw, re.IGNORECASE):
            regras.append(f"Válido {val_raw}")
        else:
            regras.append(f"Válido até {val_raw}")
    rules_txt = " • ".join(regras) if regras else "Aplicável na lista de produtos elegíveis"
    rules_txt = _truncate_text(draw, rules_txt, f_rules, card_w - 80 * s)
    rules_bbox = draw.textbbox((0, 0), rules_txt, font=f_rules)
    rules_w = rules_bbox[2] - rules_bbox[0]
    rules_y = min(card_bottom - 52 * s, cb_y + code_box_h + 30 * s)
    draw.text(
        ((width - rules_w) // 2, rules_y - rules_bbox[1]),
        rules_txt,
        font=f_rules,
        fill=PALETTE["cinza"],
    )

    # Banner inferior verde
    banner_y = 582 * s
    banner_h = 60 * s
    draw.rounded_rectangle(
        [margin, banner_y, width - margin, banner_y + banner_h],
        radius=18 * s,
        fill=PALETTE["verde"],
    )
    ban_txt = "Copie o código e cole na área de cupons do carrinho antes de finalizar"
    ban_bbox = draw.textbbox((0, 0), ban_txt, font=f_banner)
    ban_w = ban_bbox[2] - ban_bbox[0]
    ban_h = ban_bbox[3] - ban_bbox[1]
    draw.text(
        ((width - ban_w) // 2, banner_y + (banner_h - ban_h) // 2 - ban_bbox[1]),
        ban_txt,
        font=f_banner,
        fill="#FFFFFF",
    )

    safe_code = re.sub(r"[^A-Za-z0-9_-]+", "", codigo_txt) or "CUPOM"
    cid = cupom.get("id") or "avulso"
    out_path = output_dir / "cupons" / f"cupom_{cid}_{safe_code}.png"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, format="PNG", optimize=True)
    return out_path
