"""Gerador de textos formatados (Telegram, WhatsApp, Social e Roteiro de Vídeo)."""

from __future__ import annotations

import html
import re
from pathlib import Path
from typing import Any

from src.config import BRAND_HANDLE, BRAND_NAME, OUTPUT_DIR, TELEGRAM_URL, get_site_url
from src.link_extractor import classify_affiliate_link

_WA_TOP_MEDALS = ("🥇", "🥈", "🥉", "4️⃣", "5️⃣", "6️⃣", "7️⃣", "8️⃣")


def format_brl(value: float | int | None) -> str:
    """Formata um número em moeda brasileira (ex.: R$ 249,90)."""
    if value is None:
        return "—"
    formatted = f"{float(value):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"R$ {formatted}"


def _effective_price(oferta: dict[str, Any]) -> float:
    """Retorna o preço efetivo da oferta (com cupom aplicado se disponível)."""
    val = oferta.get("preco_final")
    return float(val if val is not None else oferta["preco"])


def _applied_coupon(oferta: dict[str, Any]) -> dict[str, Any] | None:
    """Retorna metadados do cupom se ele estiver ativo e reduzindo o preço."""
    ci = oferta.get("cupom_info")
    if not isinstance(ci, dict) or not ci.get("aplicavel"):
        return None
    if _effective_price(oferta) + 1e-9 >= float(oferta["preco"]):
        return None
    return ci


def applied_coupon_list_link(oferta: dict[str, Any]) -> str | None:
    """Retorna o link afiliado validado da lista de produtos elegíveis do cupom aplicado."""
    ci = _applied_coupon(oferta)
    if not ci:
        return None
    cup_link = str(ci.get("link") or "").strip()
    if not cup_link or not cup_link.startswith(("http://", "https://")):
        return None
    if cup_link == str(oferta.get("link_afiliado") or "").strip():
        return None
    ok, _ = classify_affiliate_link(
        cup_link, ci.get("marketplace") or oferta.get("marketplace")
    )
    return cup_link if ok else None


def _format_coupon_rules_short(ci: dict[str, Any]) -> str:
    """Resumo curto de compra mínima, teto e validade de um cupom."""
    parts: list[str] = []
    if ci.get("compra_minima"):
        parts.append(f"Mín.: {ci['compra_minima']}")
    if ci.get("desconto_maximo"):
        parts.append(f"Máx.: {ci['desconto_maximo']}")
    val = str(ci.get("validade") or "").strip()
    if val:
        if re.match(r"^(?:somente|apenas|s[oó]|hoje)\b", val, re.IGNORECASE):
            parts.append(f"Válido {val}")
        else:
            parts.append(f"Válido até {val}")
    return " • ".join(parts)


def _format_offer_note(oferta: dict[str, Any]) -> str:
    """Formata frete/pagamento e cupom sem parênteses duplicados."""
    parts: list[str] = []
    frete_raw = (oferta.get("frete_info") or "").strip()
    if frete_raw:
        clean_frete = re.sub(r"\s*\(([^)]+)\)", r" • \1", frete_raw)
        clean_frete = clean_frete.strip(" •")
        parts.append(clean_frete)
    if oferta.get("cupom") and not _applied_coupon(oferta):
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

    lines.append("#publi")
    nome = html.escape(comp["nome"])
    lines.append(f"🏠 <b>{nome}</b>")
    notas_txt = str(comp.get("notas") or "").strip()
    if notas_txt:
        lines.append(f"📌 <i>{html.escape(notas_txt)}</i>")
    lines.append("")

    any_applied_coupon = any(_applied_coupon(o) is not None for o in ofertas)

    if melhor:
        mkt = html.escape(melhor["marketplace"])
        prep_best = "no" if melhor["marketplace"] == "Mercado Livre" else "na"
        eff_best = _effective_price(melhor)
        preco_txt = html.escape(format_brl(eff_best))
        ci_best = _applied_coupon(melhor)

        if ci_best:
            full_txt = html.escape(format_brl(melhor["preco"]))
            lines.append(
                f"✅ <b>Menor preço estimado: {preco_txt} {prep_best} {mkt}</b> "
                f"(com cupom • preço cheio {full_txt})"
            )
        else:
            lines.append(f"✅ <b>Menor preço hoje: {preco_txt} {prep_best} {mkt}</b>")

        if comp.get("economia_reais", 0) > 0:
            econ = html.escape(format_brl(comp["economia_reais"]))
            pct = comp["economia_pct"]
            lines.append(f"💰 Economia de até <b>{econ} ({pct:.0f}%)</b> comparando as lojas")
        elif ci_best:
            econ_c = html.escape(format_brl(ci_best["desconto_reais"]))
            lines.append(f"💰 Desconto estimado de <b>{econ_c}</b> usando o cupom")

        if ci_best:
            cod = html.escape(str(ci_best["codigo"]))
            desc_c = (
                f" — <b>{html.escape(str(ci_best['desconto_texto']))}</b>"
                if ci_best.get("desconto_texto")
                else ""
            )
            rules_c = _format_coupon_rules_short(ci_best)
            rules_suffix = f" ({html.escape(rules_c)})" if rules_c else ""
            lines.append(f"🎟 Cupom exclusivo: <code>{cod}</code>{desc_c}{rules_suffix}")
        elif melhor.get("cupom"):
            lines.append(f"🎟 Cupom exclusivo: <code>{html.escape(melhor['cupom'])}</code>")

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
            eff_p = _effective_price(oferta)
            preco = html.escape(format_brl(eff_p))
            link = html.escape(oferta["link_afiliado"], quote=True)
            prefix = "🥇" if idx == 0 else "▫️"
            ci_of = _applied_coupon(oferta)
            if ci_of:
                full_p = html.escape(format_brl(oferta["preco"]))
                cod_of = html.escape(str(ci_of["codigo"]))
                lines.append(
                    f"{prefix} <b>{mkt} — {preco}</b> (de {full_p} com cupom <code>{cod_of}</code>)"
                )
            else:
                lines.append(f"{prefix} <b>{mkt} — {preco}</b>")
            nota = _format_offer_note(oferta)
            if nota:
                lines.append(html.escape(nota))
            prep = "no" if oferta["marketplace"] == "Mercado Livre" else "na"
            lines.append(f'🔗 <a href="{link}">Ver oferta {prep} {mkt}</a>')
            cup_list_link = applied_coupon_list_link(oferta)
            if cup_list_link and ci_of:
                cup_href = html.escape(cup_list_link, quote=True)
                cod_esc = html.escape(str(ci_of["codigo"]))
                lines.append(
                    f'🎟 <a href="{cup_href}">Ver outros produtos deste cupom ({cod_esc})</a>'
                )
            lines.append("")

    if any_applied_coupon:
        lines.append(
            "💡 Toque no código acima para copiar e cole na área de cupons do carrinho antes de finalizar para garantir o desconto!"
        )

    lines.append(
        "💡 <b>Comparativo pelo preço cheio</b> — ao abrir a loja, ainda podem entrar "
        "<b>descontos pela forma de pagamento</b> e <b>cupons</b>!"
    )
    lines.append("")
    lines.append(
        f"<i>{html.escape(BRAND_NAME)} ({html.escape(BRAND_HANDLE)}) • "
        "Links de afiliado. Preços e estoques sujeitos a alteração pelas lojas.</i>"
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

    lines.append("#publi")
    lines.append(f"🏠 *{comp['nome']}*")
    if comp.get("destaque"):
        lines.append(f"🔥 _{comp['destaque']}_")
    notas_txt = str(comp.get("notas") or "").strip()
    if notas_txt:
        lines.append(f"📌 _{notas_txt}_")
    lines.append("")

    any_applied_coupon = any(_applied_coupon(o) is not None for o in ofertas)

    if melhor:
        eff_best = _effective_price(melhor)
        ci_best = _applied_coupon(melhor)
        prep_best = "no" if melhor["marketplace"] == "Mercado Livre" else "na"
        if ci_best:
            lines.append(
                f"✅ *Menor preço estimado:* {format_brl(eff_best)} {prep_best} *{melhor['marketplace']}* "
                f"(com cupom • cheio {format_brl(melhor['preco'])})"
            )
            rules_c = _format_coupon_rules_short(ci_best)
            desc_c = f" ({ci_best['desconto_texto']})" if ci_best.get("desconto_texto") else ""
            rules_txt = f" — {rules_c}" if rules_c else ""
            lines.append(f"🎟 *Cupom exclusivo:* `{ci_best['codigo']}`{desc_c}{rules_txt}")
        else:
            lines.append(
                f"✅ *Menor preço hoje:* {format_brl(eff_best)} {prep_best} *{melhor['marketplace']}*"
            )
            if melhor.get("cupom"):
                lines.append(f"🎟 *Cupom exclusivo:* `{melhor['cupom']}`")
        if comp.get("eh_menor_historico"):
            lines.append("📉 *Menor preço do nosso histórico!*")
        lines.append("")

    if ofertas:
        lines.append("🔎 *Comparativo entre marketplaces:*")
        for idx, oferta in enumerate(ofertas):
            selo = "🥇 " if idx == 0 else "▫️ "
            eff_p = _effective_price(oferta)
            ci_of = _applied_coupon(oferta)
            note = _format_offer_note(oferta)
            if ci_of:
                cup_seg = f"de {format_brl(oferta['preco'])} c/ cupom `{ci_of['codigo']}`"
                note_full = f"{cup_seg} • {note}" if note else cup_seg
                note_txt = f" ({note_full})"
            else:
                note_txt = f" ({note})" if note else ""
            lines.append(
                f"{selo}*{oferta['marketplace']}:* {format_brl(eff_p)}{note_txt}\n👉 {oferta['link_afiliado']}"
            )
            cup_list_link = applied_coupon_list_link(oferta)
            if cup_list_link and ci_of:
                desc_hint = f" ({ci_of['desconto_texto']})" if ci_of.get("desconto_texto") else ""
                lines.append(
                    f"🎟 _Ver outros produtos deste cupom `{ci_of['codigo']}`{desc_hint}:_ {cup_list_link}"
                )
        lines.append("")

    if any_applied_coupon:
        lines.append(
            "💡 _Copie o código acima e cole na área de cupons do carrinho antes de finalizar para garantir o desconto!_"
        )

    if comp.get("economia_reais", 0) > 0:
        lines.append(
            f"💰 *Economia de até {format_brl(comp['economia_reais'])} ({comp['economia_pct']:.0f}%)* na loja mais barata."
        )
        lines.append("")

    lines.append(f"📲 Mais achados e comparativos: {site_url}")
    lines.append(
        "_Comparativo pelo preço cheio. Podem ser aplicados descontos pela forma de pagamento (como Pix) e cupons nas lojas. Links de afiliado._"
    )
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

    lines.append("#publi")
    if melhor and comp.get("economia_reais", 0) > 0:
        lines.append(
            f"A diferença de preço do {comp['nome']} hoje chega a {format_brl(comp['economia_reais'])}! 👀"
        )
    else:
        lines.append(f"Raio-X de preço hoje: {comp['nome']} 🏠")

    notas_txt = str(comp.get("notas") or "").strip()
    if notas_txt:
        lines.append(f"📌 Obs.: {notas_txt}")

    lines.append("")
    coupon_lines: list[str] = []
    for idx, oferta in enumerate(ofertas):
        tag = "✅ MELHOR PREÇO:" if idx == 0 else "•"
        eff_p = _effective_price(oferta)
        ci_of = _applied_coupon(oferta)
        obs_parts: list[str] = []
        if ci_of:
            obs_parts.append(f"de {format_brl(oferta['preco'])} c/ cupom {ci_of['codigo']}")
            rules_c = _format_coupon_rules_short(ci_of)
            coupon_lines.append(
                f"🎟 Cupom Exclusivo {oferta['marketplace']}: {ci_of['codigo']}"
                + (f" ({ci_of['desconto_texto']})" if ci_of.get("desconto_texto") else "")
                + (f" • {rules_c}" if rules_c else "")
            )
        if oferta.get("frete_info"):
            obs_parts.append(str(oferta["frete_info"]))
        obs_txt = f" ({' • '.join(obs_parts)})" if obs_parts else ""
        lines.append(f"{tag} {oferta['marketplace']} — {format_brl(eff_p)}{obs_txt}")

    lines.append("")
    for cl in coupon_lines:
        lines.append(cl)
    if coupon_lines:
        lines.append(
            "💡 Copie o código e cole na área de cupons do carrinho antes de finalizar para garantir o desconto!"
        )
    elif melhor and melhor.get("cupom"):
        lines.append(f"🎟 Cupom encontrado na loja campeã: {melhor['cupom']}")

    lines.append(
        "ℹ️ Valores pelo preço cheio (ou preço estimado com cupom indicado); na loja ainda podem entrar descontos no Pix."
    )
    if comp.get("eh_menor_historico"):
        lines.append("📉 E atenção: está no menor valor do nosso histórico monitorado.")
    elif comp.get("media_historica"):
        lines.append(f"📊 Média que acompanhamos recentemente: {format_brl(comp['media_historica'])}.")

    if maior and melhor and maior > _effective_price(melhor):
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
    melhor_preco = format_brl(_effective_price(melhor)) if melhor else "—"
    maior_preco = format_brl(maior) if maior else "—"
    econ = format_brl(comp.get("economia_reais", 0))

    linhas_lojas = "\n".join(
        f"- **{o['marketplace']}:** {format_brl(_effective_price(o))}"
        + (
            f" (de {format_brl(o['preco'])} com cupom `{o['cupom']}` — aplicar no carrinho)"
            if _applied_coupon(o)
            else (f" (cupom `{o['cupom']}`)" if o.get("cupom") else "")
        )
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

    cupom_script = ""
    if melhor and _applied_coupon(melhor):
        ci_m = _applied_coupon(melhor)
        cupom_script = f'> "Mas atenção: copie o cupom **{ci_m["codigo"]}** e aplique no carrinho antes de finalizar para cair para **{melhor_preco}**!"'
    elif melhor and melhor.get("cupom"):
        cupom_script = f'> "E ainda tem o cupom **{melhor["cupom"]}** ativo no momento da pesquisa."'

    return f"""# Roteiro de Vídeo Curto (Reels / TikTok / Shorts)

{aviso}**Produto:** {nome}
**Duração alvo:** 25 a 35 segundos
**Formato sugerido:** Fundo com `card_story.png` ou gravação de tela do comparador + voz direta
**Conformidade:** exibir `#publi` visível desde 0s e ativar o selo nativo de conteúdo gerado por IA quando usar o personagem Zé Buscador.

---

## 0s–3s | Gancho (falar rápido e direto)
> "Antes de comprar o **{nome}**, olha a diferença de preço que eu achei comparando {lojas_txt}."

## 3s–18s | Comparação na tela
*(Mostrar a lista de preços na tela conforme for falando)*

{linhas_lojas}

> "Enquanto em uma loja está saindo por **{maior_preco}**, na **{melhor_loja}** apareceu por **{melhor_preco}**."

## 18s–25s | Histórico e Veredito
{veredito_linha}
{cupom_script}

## 25s–30s | Chamada para Ação (CTA)
> "Todos os links comparados estão no link da bio e no canal **{BRAND_HANDLE}** no Telegram. Salva esse vídeo para não pagar mais caro depois!"
"""


def build_whatsapp_product_text(
    comp: dict[str, Any], site_url: str | None = None
) -> str:
    """Retorna texto formatado pronto para colar no WhatsApp para um produto/comparativo."""
    return _build_whatsapp_text(comp, site_url or get_site_url())


def build_whatsapp_single_coupon_text(cupom: dict[str, Any]) -> str:
    """Retorna texto formatado pronto para colar no WhatsApp para um único cupom."""
    mkt = str(cupom.get("marketplace") or "Loja")
    cod = str(cupom["codigo"])
    desc = f" — *{cupom['desconto_texto']}*" if cupom.get("desconto_texto") else ""
    lines = ["#publi", f"🎟 *Cupom Exclusivo {mkt}*{desc}"]
    if cupom.get("titulo"):
        lines.append(f"🏷 *{cupom['titulo']}*")
    lines.append(f"🔑 *Cupom exclusivo:* `{cod}`")

    rules = _format_coupon_rules_short(cupom)
    if rules:
        lines.append(f"📌 {rules}")
    else:
        lines.append("📌 Aplicável na lista de produtos elegíveis.")

    lines.append(
        "💡 _Copie o código acima e cole na área de cupons do carrinho antes de finalizar para garantir o desconto!_"
    )

    link = str(cupom.get("link") or "").strip()
    is_aff, _ = classify_affiliate_link(link, cupom.get("marketplace"))
    if link and is_aff:
        lines.append("")
        lines.append(f"🛍 *Ver produtos elegíveis ({mkt}):*\n👉 {link}")

    lines.append("")
    lines.append(
        f"_{BRAND_NAME} ({BRAND_HANDLE}) • Links de afiliado. Regras, lista elegível e estoque sujeitos à loja._"
    )
    return "\n".join(lines)


def build_whatsapp_coupons_digest(
    cupons: list[dict[str, Any]], filtro_loja: str | None = None
) -> str:
    """Retorna resumo de cupons ativos formatado para WhatsApp."""
    titulo = (
        f"🎟 *Cupons Exclusivos — {filtro_loja}*"
        if filtro_loja
        else "🎟 *Cupons Exclusivos Zé Buscador*"
    )
    lines = ["#publi", titulo, ""]

    for cupom in cupons[:12]:
        mkt = str(cupom.get("marketplace") or "Loja")
        cod = str(cupom["codigo"])
        desc = f" 👉 *{cupom['desconto_texto']}*" if cupom.get("desconto_texto") else ""
        lines.append(f"🏷 *{mkt}* | `{cod}`{desc}")
        if cupom.get("titulo"):
            lines.append(f"📌 {cupom['titulo']}")

        rules = _format_coupon_rules_short(cupom)
        if rules:
            lines.append(rules)

        link = str(cupom.get("link") or "").strip()
        is_aff, _ = classify_affiliate_link(link, cupom.get("marketplace"))
        if link and is_aff:
            lines.append(f"👉 {link}")
        lines.append("")

    lines.append(
        "💡 _Copie o código acima e cole na área de cupons do carrinho antes de finalizar para garantir o desconto!_"
    )
    lines.append(
        f"_{BRAND_NAME} ({BRAND_HANDLE}) • Links de afiliado. Regras, lista elegível e estoque sujeitos à loja._"
    )
    return "\n".join(lines)


def build_whatsapp_campaign_text(camp: dict[str, Any]) -> str:
    """Retorna texto formatado pronto para colar no WhatsApp para campanha de loja."""
    mkt = str(camp.get("marketplace") or "Loja")
    titulo = str(camp.get("titulo") or "Campanha em oferta")
    lines = ["#publi", f"🏪 *{titulo}*", f"🏷 *{mkt}*"]
    if camp.get("desconto_texto"):
        lines.append(f"🔥 *{camp['desconto_texto']}*")
    if camp.get("descricao"):
        lines.append(str(camp["descricao"]))
    if camp.get("cupom"):
        lines.append(f"🎟 *Cupom exclusivo:* `{camp['cupom']}`")
    if camp.get("validade"):
        lines.append(f"⏳ Válido até: {camp['validade']}")
    link = str(camp.get("link_afiliado") or "").strip()
    if link:
        lines.append("")
        lines.append(f"👉 {link}")
    lines.append("")
    lines.append(
        f"_{BRAND_NAME} ({BRAND_HANDLE}) • Links de afiliado. Estoque e preços sujeitos à loja._"
    )
    return "\n".join(lines)


def build_whatsapp_top_text(
    top_comps: list[dict[str, Any]], site_url: str | None = None
) -> str:
    """Retorna ranking Top N formatado pronto para colar no WhatsApp."""
    url_site = site_url or get_site_url()
    k = len(top_comps)
    lines = [
        "#publi",
        f"🏆 *Top {k} maiores diferenças de preço da semana!*",
        "",
    ]

    for idx, comp in enumerate(top_comps):
        medal = _WA_TOP_MEDALS[idx] if idx < len(_WA_TOP_MEDALS) else f"{idx + 1}."
        ofertas = comp.get("ofertas") or []
        melhor = comp.get("melhor_oferta") or (ofertas[0] if ofertas else None)
        if not melhor:
            continue

        nome_raw = str(comp.get("nome") or "")
        econ = format_brl(comp.get("economia_reais"))
        pct = float(comp.get("economia_pct") or 0.0)

        lines.append(f"{medal} *{nome_raw}*")
        lines.append(f"💰 Economia de *{econ} ({pct:.0f}%)*")

        eff_best = _effective_price(melhor)
        ci_best = _applied_coupon(melhor)
        obs_best = f" _{melhor['frete_info']}_" if melhor.get("frete_info") else ""
        if ci_best:
            cup_best = f" • de {format_brl(melhor['preco'])} c/ cupom `{ci_best['codigo']}`"
        elif melhor.get("cupom"):
            cup_best = f" • cupom `{melhor['cupom']}`"
        else:
            cup_best = ""
        lines.append(f"✅ *{melhor['marketplace']}:* {format_brl(eff_best)}{obs_best}{cup_best}")

        for of in ofertas[1:]:
            eff_of = _effective_price(of)
            obs_other = f" _{of['frete_info']}_" if of.get("frete_info") else ""
            ci_of = _applied_coupon(of)
            cup_of = f" • c/ cupom `{ci_of['codigo']}`" if ci_of else ""
            lines.append(f"▫️ {of['marketplace']}: {format_brl(eff_of)}{obs_other}{cup_of}")

        best_link = str(melhor.get("link_afiliado") or "")
        is_aff, _ = classify_affiliate_link(best_link, melhor.get("marketplace"))
        if is_aff:
            lines.append(f"👉 {best_link}")
        lines.append("")

    lines.append(
        "💡 *Comparativo pelo preço cheio* — ao abrir a loja, ainda podem entrar descontos pela forma de pagamento e cupons!"
    )
    if url_site:
        lines.append(f"🌐 Ver todos os comparativos: {url_site}")
    lines.append("")
    lines.append(
        f"_{BRAND_NAME} ({BRAND_HANDLE}) • Links de afiliado. Preços e estoques sujeitos a alteração pelas lojas._"
    )
    return "\n".join(lines)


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
