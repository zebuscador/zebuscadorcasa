"""Gerador de textos formatados (Telegram, WhatsApp, Social e Roteiro de Vídeo)."""

from __future__ import annotations

import html
import re
from pathlib import Path
from typing import Any

from src.config import BRAND_HANDLE, BRAND_NAME, OUTPUT_DIR, TELEGRAM_URL, get_site_url


def format_brl(value: float | int | None) -> str:
    """Formata um número em moeda brasileira (ex.: R$ 249,90)."""
    if value is None:
        return "—"
    formatted = f"{float(value):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"R$ {formatted}"


def _format_offer_note(oferta: dict[str, Any]) -> str:
    """Formata frete/pagamento e cupom sem parênteses duplicados."""
    parts: list[str] = []
    frete_raw = (oferta.get("frete_info") or "").strip()
    if frete_raw:
        clean_frete = re.sub(r"\s*\(([^)]+)\)", r" • \1", frete_raw)
        clean_frete = clean_frete.strip(" •")
        parts.append(clean_frete)
    if oferta.get("cupom"):
        parts.append(f"Cupom: {oferta['cupom']}")
    return " • ".join(parts)


def _build_telegram_html(comp: dict[str, Any], site_url: str) -> str:
    ofertas = comp.get("ofertas") or []
    melhor = comp.get("melhor_oferta")
    is_ex = bool(comp.get("is_exemplo"))

    lines: list[str] = []
    if is_ex:
        lines.append("⚠️ <b>[EXEMPLO - ATUALIZAR PREÇOS E LINKS ANTES DE POSTAR]</b>")
        lines.append("")

    nome = html.escape(comp["nome"])
    lines.append(f"🏠 <b>{nome}</b>")
    lines.append("")

    if melhor:
        mkt = html.escape(melhor["marketplace"])
        preco = html.escape(format_brl(melhor["preco"]))
        lines.append(f"✅ <b>Menor preço hoje: {preco} na {mkt}</b>")
        if comp.get("economia_reais", 0) > 0:
            econ = html.escape(format_brl(comp["economia_reais"]))
            pct = comp["economia_pct"]
            lines.append(f"💰 Economia de até <b>{econ} ({pct:.0f}%)</b> comparando as lojas")
        if melhor.get("cupom"):
            lines.append(f"🎟 Cupom: <code>{html.escape(melhor['cupom'])}</code>")
        if comp.get("eh_menor_historico"):
            lines.append("📉 <b>Menor preço do nosso histórico!</b>")
        elif comp.get("media_historica"):
            lines.append(
                f"📊 Média histórica: {html.escape(format_brl(comp['media_historica']))}"
            )
        lines.append("")

    if ofertas:
        lines.append("🏷 <b>Onde comprar mais barato</b>")
        lines.append("")
        for idx, oferta in enumerate(ofertas):
            mkt = html.escape(oferta["marketplace"])
            preco = html.escape(format_brl(oferta["preco"]))
            link = html.escape(oferta["link_afiliado"], quote=True)
            prefix = "🥇" if idx == 0 else "▫️"
            lines.append(f"{prefix} <b>{mkt} — {preco}</b>")
            nota = _format_offer_note(oferta)
            if nota:
                lines.append(html.escape(nota))
            prep = "no" if oferta["marketplace"] == "Mercado Livre" else "na"
            lines.append(f'🔗 <a href="{link}">Ver oferta {prep} {mkt}</a>')
            lines.append("")

    lines.append(
        f"<i>{html.escape(BRAND_NAME)} ({html.escape(BRAND_HANDLE)}) • "
        "Links de afiliado. Preços sujeitos a alteração.</i>"
    )
    return "\n".join(lines)


def _build_whatsapp_text(comp: dict[str, Any], site_url: str) -> str:
    ofertas = comp.get("ofertas") or []
    melhor = comp.get("melhor_oferta")
    is_ex = bool(comp.get("is_exemplo"))

    lines: list[str] = []
    if is_ex:
        lines.append("⚠️ *[EXEMPLO - ATUALIZAR PREÇOS E LINKS ANTES DE POSTAR]*")
        lines.append("")

    lines.append(f"🏠 *{comp['nome']}*")
    if comp.get("destaque"):
        lines.append(f"🔥 _{comp['destaque']}_")
    lines.append("")

    if melhor:
        lines.append(f"✅ *Menor preço hoje:* {format_brl(melhor['preco'])} na *{melhor['marketplace']}*")
        if melhor.get("cupom"):
            lines.append(f"🎟 *Cupom:* `{melhor['cupom']}`")
        if comp.get("eh_menor_historico"):
            lines.append("📉 *Menor preço do nosso histórico!*")
        lines.append("")

    if ofertas:
        lines.append("🔎 *Comparativo entre marketplaces:*")
        for idx, oferta in enumerate(ofertas):
            selo = "🥇 " if idx == 0 else "▫️ "
            cupom_txt = f" | Cupom: {oferta['cupom']}" if oferta.get("cupom") else ""
            lines.append(
                f"{selo}*{oferta['marketplace']}:* {format_brl(oferta['preco'])}{cupom_txt}\n👉 {oferta['link_afiliado']}"
            )
        lines.append("")

    if comp.get("economia_reais", 0) > 0:
        lines.append(
            f"💰 *Economia de até {format_brl(comp['economia_reais'])} ({comp['economia_pct']:.0f}%)* na loja mais barata."
        )
        lines.append("")

    lines.append(f"📲 Mais achados e comparativos: {site_url}")
    lines.append("_Transparência: links de afiliado. Valores sujeitos a alteração sem aviso._")
    return "\n".join(lines)


def _build_social_caption(comp: dict[str, Any]) -> str:
    ofertas = comp.get("ofertas") or []
    melhor = comp.get("melhor_oferta")
    maior = comp.get("maior_preco")
    is_ex = bool(comp.get("is_exemplo"))

    lines: list[str] = []
    if is_ex:
        lines.append("[EXEMPLO - ATUALIZAR DADOS REAIS ANTES DE POSTAR]")
        lines.append("")

    if melhor and comp.get("economia_reais", 0) > 0:
        lines.append(
            f"A diferença de preço do {comp['nome']} hoje chega a {format_brl(comp['economia_reais'])}! 👀"
        )
    else:
        lines.append(f"Raio-X de preço hoje: {comp['nome']} 🏠")

    lines.append("")
    for idx, oferta in enumerate(ofertas):
        tag = "✅ MELHOR PREÇO:" if idx == 0 else "•"
        lines.append(f"{tag} {oferta['marketplace']} — {format_brl(oferta['preco'])}")

    lines.append("")
    if melhor and melhor.get("cupom"):
        lines.append(f"🎟 Cupom encontrado na loja campeã: {melhor['cupom']}")
    if comp.get("eh_menor_historico"):
        lines.append("📉 E atenção: está no menor valor do nosso histórico monitorado.")
    elif comp.get("media_historica"):
        lines.append(f"📊 Média que acompanhamos recentemente: {format_brl(comp['media_historica'])}.")

    if maior and melhor and maior > melhor["preco"]:
        lines.append(
            f"Quem pesquisa antes de clicar economiza {comp['economia_pct']:.0f}% só escolhendo a loja certa."
        )

    lines.append("")
    lines.append(f"🔗 Os links atualizados ficam na bio ({BRAND_HANDLE}) e no nosso canal do Telegram: {TELEGRAM_URL}")
    lines.append("💬 Você já tem esse produto em casa? Comenta se vale a pena!")
    lines.append("")
    lines.append(
        "#zebuscadorcasa #zebuscador #achadinhos #casaecozinha #eletroportateis #comparadordeprecos #ofertasdodia #promocao #economia"
    )
    return "\n".join(lines)


def _build_video_script(comp: dict[str, Any]) -> str:
    ofertas = comp.get("ofertas") or []
    melhor = comp.get("melhor_oferta")
    maior = comp.get("maior_preco")
    nome = comp["nome"]

    melhor_loja = melhor["marketplace"] if melhor else "a loja mais barata"
    melhor_preco = format_brl(melhor["preco"]) if melhor else "—"
    maior_preco = format_brl(maior) if maior else "—"
    econ = format_brl(comp.get("economia_reais", 0))

    linhas_lojas = "\n".join(
        f"- **{o['marketplace']}:** {format_brl(o['preco'])}"
        + (f" (cupom `{o['cupom']}`)" if o.get("cupom") else "")
        for o in ofertas
    )

    aviso = (
        "> **AVISO:** Este produto está marcado como `is_exemplo`. Atualize preços e links reais antes de gravar.\n\n"
        if comp.get("is_exemplo")
        else ""
    )

    lojas_txt = (
        f"as {len(ofertas)} lojas hoje" if len(ofertas) >= 2 else "as grandes lojas hoje"
    )
    media_hist = comp.get("media_historica")
    veredito_linha = (
        f'> "No nosso histórico monitorado, a média dele costuma ficar em **{format_brl(media_hist)}** — então hoje dá pra economizar até **{econ}** comprando no lugar certo."'
        if media_hist
        else f'> "Comparando as lojas hoje, dá pra economizar até **{econ}** comprando no lugar certo."'
    )

    return f"""# Roteiro de Vídeo Curto (Reels / TikTok / Shorts)

{aviso}**Produto:** {nome}
**Duração alvo:** 25 a 35 segundos
**Formato sugerido:** Fundo com `card_story.png` ou gravação de tela do comparador + voz direta

---

## 0s–3s | Gancho (falar rápido e direto)
> "Antes de comprar o **{nome}**, olha a diferença de preço que eu achei comparando {lojas_txt}."

## 3s–18s | Comparação na tela
*(Mostrar a lista de preços na tela conforme for falando)*

{linhas_lojas}

> "Enquanto em uma loja está saindo por **{maior_preco}**, na **{melhor_loja}** apareceu por **{melhor_preco}**."

## 18s–25s | Histórico e Veredito
{veredito_linha}
{f'> "E ainda tem o cupom **{melhor["cupom"]}** ativo no momento da pesquisa."' if melhor and melhor.get("cupom") else ""}

## 25s–30s | Chamada para Ação (CTA)
> "Todos os links comparados estão no link da bio e no canal **{BRAND_HANDLE}** no Telegram. Salva esse vídeo para não pagar mais caro depois!"
"""


def generate_content_for_product(
    comp: dict[str, Any], output_dir: Path = OUTPUT_DIR
) -> dict[str, Path]:
    """Gera os 4 arquivos de texto de um produto em output/<produto_id>/."""
    prod_dir = output_dir / comp["id"]
    prod_dir.mkdir(parents=True, exist_ok=True)
    site_url = get_site_url()

    files = {
        "telegram": prod_dir / "telegram.txt",
        "whatsapp": prod_dir / "whatsapp.txt",
        "social_legenda": prod_dir / "social_legenda.txt",
        "roteiro_video": prod_dir / "roteiro_video.md",
    }

    files["telegram"].write_text(_build_telegram_html(comp, site_url), encoding="utf-8")
    files["whatsapp"].write_text(_build_whatsapp_text(comp, site_url), encoding="utf-8")
    files["social_legenda"].write_text(_build_social_caption(comp), encoding="utf-8")
    files["roteiro_video"].write_text(_build_video_script(comp), encoding="utf-8")
    return files
