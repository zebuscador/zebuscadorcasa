"""Gerador de cards PNG (Telegram 16:9, Feed 1080x1350 e Story 1080x1920) com Pillow."""

from __future__ import annotations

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
    tw = _text_width(draw, text, font)
    th = _text_height(draw, text, font)
    w = tw + pad_x * 2
    h = th + pad_y * 2 + 4
    draw.rounded_rectangle([x, y, x + w, y + h], radius=h // 2, fill=bg_color)
    draw.text((x + pad_x, y + pad_y - 1), text, font=font, fill=text_color)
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


def _load_product_image(comp: dict[str, Any], prod_dir: Path) -> Image.Image | None:
    """Carrega a foto do produto do cache local ou baixa da imagem_url."""
    cache_path = prod_dir / "produto_img.png"
    if cache_path.exists():
        try:
            with Image.open(cache_path) as cached:
                return cached.convert("RGBA")
        except Exception:
            pass

    image_url = comp.get("imagem_url")
    if not image_url or not str(image_url).startswith(("http://", "https://")):
        return None

    try:
        resp = requests.get(
            str(image_url),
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
            converted = raw.convert("RGBA")
        prod_dir.mkdir(parents=True, exist_ok=True)
        converted.save(cache_path, format="PNG")
        return converted
    except Exception:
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


def _format_row_subline(oferta: dict[str, Any]) -> str:
    parts: list[str] = []
    if oferta.get("frete_info"):
        parts.append(str(oferta["frete_info"]))
    if oferta.get("cupom"):
        parts.append(f"Cupom: {oferta['cupom']}")
    return " • ".join(parts) if parts else "Oferta verificada hoje"


def _render_telegram_card(
    comp: dict[str, Any],
    output_path: Path,
    prod_img: Image.Image | None,
) -> Path:
    """Gera card wide 16:9 (1200x675) otimizado para exibição grande no Telegram."""
    width, height = 1200, 675
    margin = 36
    img = Image.new("RGB", (width, height), PALETTE["creme"])
    draw = ImageDraw.Draw(img)

    f_brand = _load_font(BOLD_FONT_CANDIDATES, 22)
    f_handle = _load_font(REGULAR_FONT_CANDIDATES, 19)
    f_pill_sm = _load_font(BOLD_FONT_CANDIDATES, 15)
    f_title = _load_font(BOLD_FONT_CANDIDATES, 34)
    f_notes = _load_font(REGULAR_FONT_CANDIDATES, 18)
    f_mkt_best = _load_font(BOLD_FONT_CANDIDATES, 28)
    f_mkt = _load_font(BOLD_FONT_CANDIDATES, 26)
    f_price_best = _load_font(BOLD_FONT_CANDIDATES, 38)
    f_price = _load_font(BOLD_FONT_CANDIDATES, 35)
    f_sub = _load_font(REGULAR_FONT_CANDIDATES, 18)

    # Barra superior terracota
    draw.rectangle([0, 0, width, 10], fill=PALETTE["terracota"])

    # Cabeçalho compacto
    header_y = 24
    has_icon = _paste_rounded_icon(img, BRAND_ICON_PATH, margin, header_y - 4, size=36, radius=8)
    brand_x = margin + 36 + 12 if has_icon else margin
    draw.text((brand_x, header_y + 1), BRAND_NAME.upper(), font=f_brand, fill=PALETTE["terracota"])
    bw = _text_width(draw, BRAND_NAME.upper(), f_brand)

    _draw_pill(
        draw,
        brand_x + bw + 14,
        header_y - 1,
        comp["categoria"],
        f_pill_sm,
        PALETTE["terracota"],
        "#FFFFFF",
        pad_x=14,
        pad_y=5,
    )

    hw = _text_width(draw, BRAND_HANDLE, f_handle)
    draw.text((width - margin - hw, header_y + 4), BRAND_HANDLE, font=f_handle, fill=PALETTE["cinza"])

    main_top = 78
    main_bottom = 568
    main_h = main_bottom - main_top

    if prod_img is not None:
        photo_x = margin
        photo_w = 376
        draw.rounded_rectangle(
            [photo_x, main_top, photo_x + photo_w, main_bottom],
            radius=20,
            fill=PALETTE["superficie"],
            outline=PALETTE["borda"],
            width=2,
        )
        badge_txt = "Menor histórico" if comp.get("eh_menor_historico") else comp.get("destaque")
        top_img_pad = 16
        if badge_txt:
            _draw_pill(
                draw,
                photo_x + 16,
                main_top + 16,
                str(badge_txt),
                f_pill_sm,
                PALETTE["verde_claro"],
                PALETTE["verde"],
                pad_x=14,
                pad_y=5,
            )
            top_img_pad = 54
        _paste_product_photo(
            img,
            prod_img,
            photo_x,
            main_top,
            photo_w,
            main_h,
            pad=18,
            top_pad=top_img_pad,
        )
        col_x = photo_x + photo_w + 26
        col_w = width - margin - col_x
    else:
        col_x = margin
        col_w = width - margin * 2

    y = main_top
    title_lines = _wrap_text(draw, comp["nome"], f_title, col_w, max_lines=2)
    for line in title_lines:
        draw.text((col_x, y), line, font=f_title, fill=PALETTE["carvao"])
        y += 40

    if comp.get("notas"):
        y += 4
        note_txt = _truncate_text(draw, str(comp["notas"]), f_notes, col_w)
        draw.text((col_x, y), note_txt, font=f_notes, fill=PALETTE["cinza"])
        y += 28
    else:
        y += 8

    # Linhas de comparação das lojas ocupando o restante da coluna direita
    ofertas = (comp.get("ofertas") or [])[:4]
    avail_rows_h = max(120, main_bottom - y)
    num_ofertas = max(1, len(ofertas))
    gap = 10 if num_ofertas >= 4 else 14
    row_h = min(114, max(76, (avail_rows_h - gap * (num_ofertas - 1)) // num_ofertas))

    for idx, oferta in enumerate(ofertas):
        is_best = idx == 0
        row_bg = PALETTE["verde_claro"] if is_best else PALETTE["superficie"]
        row_outline = PALETTE["verde"] if is_best else PALETTE["borda"]
        outline_w = 4 if is_best else 2

        draw.rounded_rectangle(
            [col_x, y, col_x + col_w, y + row_h],
            radius=18,
            fill=row_bg,
            outline=row_outline,
            width=outline_w,
        )

        pad_x = 22
        price_str = format_brl(oferta["preco"])
        f_p = f_price_best if is_best else f_price
        pw_price = _text_width(draw, price_str, f_p)
        ph_price = _text_height(draw, price_str, f_p)
        price_x = col_x + col_w - pad_x - pw_price
        price_y = y + (row_h - ph_price) // 2 - 4
        draw.text(
            (price_x, price_y),
            price_str,
            font=f_p,
            fill=PALETTE["verde"] if is_best else PALETTE["carvao"],
        )

        f_m = f_mkt_best if is_best else f_mkt
        mkt_name = oferta["marketplace"]
        top_row_y = y + (14 if row_h >= 94 else 10)
        draw.text((col_x + pad_x, top_row_y), mkt_name, font=f_m, fill=PALETTE["carvao"])
        mkt_w = _text_width(draw, mkt_name, f_m)

        if is_best:
            _draw_pill(
                draw,
                col_x + pad_x + mkt_w + 12,
                top_row_y + 1,
                "MENOR PREÇO",
                f_pill_sm,
                PALETTE["verde"],
                "#FFFFFF",
                pad_x=12,
                pad_y=4,
            )

        sub_txt = _format_row_subline(oferta)
        max_sub_w = max(120, price_x - (col_x + pad_x) - 18)
        sub_txt = _truncate_text(draw, sub_txt, f_sub, max_sub_w)
        sub_y = top_row_y + (44 if row_h >= 94 else 38)
        draw.text(
            (col_x + pad_x, sub_y),
            sub_txt,
            font=f_sub,
            fill=PALETTE["verde"] if is_best else PALETTE["cinza"],
        )

        y += row_h + gap

    # Banner inferior de economia (full width)
    banner_y = 582
    banner_h = 70
    draw.rounded_rectangle(
        [margin, banner_y, width - margin, banner_y + banner_h],
        radius=16,
        fill=PALETTE["verde"],
    )

    if comp.get("economia_reais", 0) > 0:
        econ_txt = f"Economize até {format_brl(comp['economia_reais'])} ({comp['economia_pct']:.0f}%)"
    elif comp.get("melhor_oferta"):
        econ_txt = f"Melhor oferta hoje: {format_brl(comp['melhor_oferta']['preco'])}"
    else:
        econ_txt = f"Comparativo verificado pelo {BRAND_NAME}"

    if comp.get("eh_menor_historico"):
        suffix = "Menor preço do nosso histórico!"
    elif comp.get("media_historica"):
        suffix = f"Média histórica: {format_brl(comp['media_historica'])}"
    else:
        suffix = "Comparativo verificado hoje"

    banner_line = f"{econ_txt}  •  {suffix}"
    f_ban = _load_font(BOLD_FONT_CANDIDATES, 26)
    if _text_width(draw, banner_line, f_ban) > (width - margin * 2 - 40):
        f_ban = _load_font(BOLD_FONT_CANDIDATES, 22)
    bw_ban = _text_width(draw, banner_line, f_ban)
    bh_ban = _text_height(draw, banner_line, f_ban)
    draw.text(
        ((width - bw_ban) // 2, banner_y + (banner_h - bh_ban) // 2 - 3),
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

    if comp.get("notas"):
        text_y += 6
        note_lines = _wrap_text(draw, comp["notas"], f_sub, text_w, max_lines=2)
        for nline in note_lines:
            draw.text((margin, text_y), nline, font=f_sub, fill=PALETTE["cinza"])
            text_y += 32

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
        top_y = y + (28 if is_story else 20)

        # Right side: Price + previous price (calculado antes para evitar colisão)
        price_str = format_brl(oferta["preco"])
        pw_price = _text_width(draw, price_str, f_price)
        price_color = PALETTE["verde"] if is_best else PALETTE["carvao"]
        price_x = width - margin - 28 - pw_price
        price_y = y + (32 if is_story else 24)
        draw.text((price_x, price_y), price_str, font=f_price, fill=price_color)

        if oferta.get("preco_anterior") and oferta["preco_anterior"] > oferta["preco"]:
            old_str = f"antes {format_brl(oferta['preco_anterior'])}"
            ow = _text_width(draw, old_str, f_old)
            old_x = width - margin - 28 - ow
            old_y = price_y + (54 if is_story else 46)
            draw.text((old_x, old_y), old_str, font=f_old, fill=PALETTE["cinza"])

        # Marketplace name + badge
        mkt_name = oferta["marketplace"]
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
        sub_txt = _format_row_subline(oferta)
        max_sub_w = max(160, price_x - inner_x - 24)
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

    if comp.get("economia_reais", 0) > 0:
        headline = f"Economize até {format_brl(comp['economia_reais'])} ({comp['economia_pct']:.0f}%)"
    elif comp.get("melhor_oferta"):
        headline = f"Melhor oferta hoje: {format_brl(comp['melhor_oferta']['preco'])}"
    else:
        headline = f"Comparativo verificado pelo {BRAND_NAME}"

    if comp.get("eh_menor_historico"):
        subline = "Menor preço já registrado no nosso histórico monitorado"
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
    disclaimer = "Preços e estoques podem variar sem aviso prévio • Divulgação via links de afiliado"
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
