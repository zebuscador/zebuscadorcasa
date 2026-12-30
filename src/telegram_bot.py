"""Assistente privado no Telegram (@zebuscadorcasabot) para cupons, ofertas e publicação."""

from __future__ import annotations

import html
import json
import re
import shutil
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import requests

from src.build_site import build_site_data
from src.card_gen import generate_cards_for_product, generate_coupon_card
from src.config import (
    BRAND_HANDLE,
    BRAND_NAME,
    DB_PATH,
    OUTPUT_DIR,
    SITE_DATA_DIR,
    get_site_url,
    load_env,
)
from src.content_gen import (
    build_whatsapp_campaign_text,
    build_whatsapp_coupons_digest,
    build_whatsapp_product_text,
    build_whatsapp_single_coupon_text,
    build_whatsapp_top_text,
    format_brl,
    generate_content_for_product,
)
from src.coupon_parser import (
    calculate_coupon_discount,
    parse_campaign_edit_payload,
    parse_coupon_validity_input,
    parse_forwarded_campaign_message,
    parse_forwarded_coupons,
    parse_quick_offer_message,
    parse_store_campaign_message,
)
from src.db import (
    atualizar_campanha,
    atualizar_cupom_oferta,
    atualizar_cupom_por_id,
    atualizar_imagem_produto,
    atualizar_link_cupom,
    criar_campanha,
    desativar_campanha_por_id,
    desativar_cupom_por_id,
    desativar_oferta_por_id,
    desativar_todas_campanhas,
    desativar_todos_cupons,
    get_bot_state,
    init_db,
    listar_campanhas,
    listar_comparativos,
    listar_cupons,
    listar_produtos_com_cupom,
    obter_campanha,
    obter_cupom,
    obter_cupom_por_codigo,
    registrar_oferta,
    remover_produto,
    set_bot_state,
    upsert_cupom,
    upsert_produto,
)
from src.link_extractor import (
    classify_affiliate_link,
    detect_marketplace,
    extract_link_metadata,
    resolve_url_hops,
    slugify,
)
from src.price_updater import refresh_monitored_prices
from src.scoring import calcular_score_comparativo
from src.shopee_api import (
    convert_shopee_url_to_affiliate,
    find_matching_shopee_offers_detailed,
    generate_shopee_short_link,
    is_shopee_api_configured,
    list_shopee_campaigns,
    search_shopee_extra_commission,
    search_shopee_offers,
    search_shopee_shops,
)
from src.telegram_publisher import (
    PHOTO_CAPTION_LIMIT,
    _visible_html_length,
    publish_to_telegram,
)

FILTER_ALIASES = {
    "ml": "Mercado Livre",
    "mercadolivre": "Mercado Livre",
    "shopee": "Shopee",
    "magalu": "Magalu",
    "amazon": "Amazon",
}


def _log_bot(msg: str) -> None:
    """Imprime log com horário no terminal do bot sem expor segredos."""
    ts = datetime.now().strftime("%H:%M:%S")
    print(f"[{ts}] {msg}", flush=True)


class TelegramBotClient:
    """Wrapper leve da Bot API sem expor o token em logs ou exceções."""

    def __init__(self, token: str) -> None:
        if not token:
            raise ValueError("TELEGRAM_BOT_TOKEN não configurado no arquivo .env.")
        self._base = f"https://api.telegram.org/bot{token}"

    def call(
        self,
        method: str,
        data: dict[str, Any] | None = None,
        files: dict[str, Any] | None = None,
        timeout: int = 30,
    ) -> dict[str, Any]:
        try:
            resp = requests.post(
                f"{self._base}/{method}",
                data=data,
                files=files,
                timeout=timeout,
            )
        except requests.RequestException as exc:
            raise RuntimeError(f"Erro de conexão com Telegram ({method}).") from exc

        try:
            body = resp.json()
        except ValueError as exc:
            raise RuntimeError(
                f"Resposta inválida da API do Telegram em {method} (HTTP {resp.status_code})."
            ) from exc

        if not body.get("ok"):
            desc = body.get("description") or f"HTTP {resp.status_code}"
            raise RuntimeError(f"Telegram recusou {method}: {desc}")
        return body

    def send_text(
        self,
        chat_id: int | str,
        text: str,
        parse_mode: str | None = "HTML",
        reply_markup: dict[str, Any] | None = None,
        disable_preview: bool = True,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "chat_id": chat_id,
            "text": text,
            "disable_web_page_preview": "true" if disable_preview else "false",
        }
        if parse_mode:
            payload["parse_mode"] = parse_mode
        if reply_markup:
            payload["reply_markup"] = json.dumps(reply_markup)
        return self.call("sendMessage", data=payload)

    def send_photo(
        self,
        chat_id: int | str,
        photo_path: Path,
        caption: str,
        reply_markup: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "chat_id": chat_id,
            "caption": caption,
            "parse_mode": "HTML",
        }
        if reply_markup:
            payload["reply_markup"] = json.dumps(reply_markup)
        with photo_path.open("rb") as fh:
            return self.call("sendPhoto", data=payload, files={"photo": fh}, timeout=35)

    def answer_callback(self, callback_id: str, text: str = "") -> None:
        try:
            self.call(
                "answerCallbackQuery",
                data={"callback_query_id": callback_id, "text": text[:180]},
                timeout=10,
            )
        except RuntimeError:
            pass

    def clear_buttons(self, chat_id: int | str, message_id: int) -> None:
        try:
            self.call(
                "editMessageReplyMarkup",
                data={
                    "chat_id": chat_id,
                    "message_id": message_id,
                    "reply_markup": json.dumps({"inline_keyboard": []}),
                },
                timeout=10,
            )
        except RuntimeError:
            pass


def _extract_forward_origin(msg: dict[str, Any]) -> str | None:
    fwd_origin = msg.get("forward_origin") or {}
    if isinstance(fwd_origin, dict):
        chat = fwd_origin.get("chat") or fwd_origin.get("sender_chat") or {}
        if isinstance(chat, dict) and chat.get("title"):
            return str(chat["title"])
        sender_user = fwd_origin.get("sender_user") or {}
        if isinstance(sender_user, dict) and sender_user.get("first_name"):
            return str(sender_user["first_name"])
    fwd_chat = msg.get("forward_from_chat") or {}
    if isinstance(fwd_chat, dict) and fwd_chat.get("title"):
        return str(fwd_chat["title"])
    return None


def _format_coupon_validity_label(validade: str | None) -> str | None:
    if not validade:
        return None
    val = str(validade).strip()
    if re.match(r"^(?:somente|apenas|s[oó]|hoje)\b", val, re.IGNORECASE):
        return f"Válido {val}"
    return f"Válido até {val}"


def _format_coupons_digest(
    cupons: list[dict[str, Any]], filtro_loja: str | None = None
) -> str:
    titulo = (
        f"🎟 <b>Cupons Exclusivos — {html.escape(filtro_loja)}</b>"
        if filtro_loja
        else "🎟 <b>Cupons Exclusivos Zé Buscador</b>"
    )
    lines = ["#publi", titulo, ""]

    for cupom in cupons[:12]:
        mkt = html.escape(cupom["marketplace"])
        cod = html.escape(cupom["codigo"])
        desc = f" 👉 <b>{html.escape(cupom['desconto_texto'])}</b>" if cupom.get("desconto_texto") else ""
        lines.append(f"🏷 <b>{mkt}</b> | <code>{cod}</code>{desc}")
        if cupom.get("titulo"):
            lines.append(f"📌 {html.escape(str(cupom['titulo']))}")

        regras: list[str] = []
        if cupom.get("compra_minima"):
            regras.append(f"Mín.: {html.escape(cupom['compra_minima'])}")
        if cupom.get("desconto_maximo"):
            regras.append(f"Máx.: {html.escape(cupom['desconto_maximo'])}")
        val_lbl = _format_coupon_validity_label(cupom.get("validade"))
        if val_lbl:
            regras.append(html.escape(val_lbl))
        if regras:
            lines.append(" • ".join(regras))
        if cupom.get("link"):
            is_aff, _ = classify_affiliate_link(cupom["link"], cupom.get("marketplace"))
            if is_aff:
                href = html.escape(cupom["link"], quote=True)
                lines.append(f'🔗 <a href="{href}">Ver produtos elegíveis ({mkt})</a>')
        lines.append("")

    lines.append(
        "💡 Toque no código acima para copiar e cole na área de cupons do carrinho antes de finalizar para garantir o desconto!"
    )
    lines.append(
        f"<i>{html.escape(BRAND_NAME)} ({html.escape(BRAND_HANDLE)}) • "
        "Regras, lista elegível e estoque sujeitos à loja.</i>"
    )
    return "\n".join(lines)


def _format_single_coupon_post(
    cupom: dict[str, Any]
) -> tuple[str, dict[str, Any] | None]:
    mkt = html.escape(str(cupom.get("marketplace") or "Loja"))
    cod = html.escape(str(cupom["codigo"]))
    desc = (
        f" — <b>{html.escape(str(cupom['desconto_texto']))}</b>"
        if cupom.get("desconto_texto")
        else ""
    )
    lines = ["#publi", f"🎟 <b>Cupom Exclusivo {mkt}</b>{desc}"]
    if cupom.get("titulo"):
        lines.append(f"🏷 <b>{html.escape(str(cupom['titulo']))}</b>")
    lines.append(f"🔑 Cupom exclusivo: <code>{cod}</code>")

    regras: list[str] = []
    if cupom.get("compra_minima"):
        regras.append(f"Mín.: {html.escape(str(cupom['compra_minima']))}")
    if cupom.get("desconto_maximo"):
        regras.append(f"Máx.: {html.escape(str(cupom['desconto_maximo']))}")
    val_lbl = _format_coupon_validity_label(cupom.get("validade"))
    if val_lbl:
        regras.append(html.escape(val_lbl))
    if regras:
        lines.append("📌 " + " • ".join(regras))
    else:
        lines.append("📌 Aplicável na lista de produtos elegíveis.")

    lines.append(
        "💡 Toque no código acima para copiar e cole na área de cupons do carrinho antes de finalizar para garantir o desconto!"
    )

    keyboard: dict[str, Any] | None = None
    link = str(cupom.get("link") or "").strip()
    is_aff, _ = classify_affiliate_link(link, cupom.get("marketplace"))
    if link and is_aff:
        href = html.escape(link, quote=True)
        lines.append("")
        lines.append(f'🔗 <a href="{href}">Ver produtos elegíveis ({mkt})</a>')
        keyboard = {
            "inline_keyboard": [
                [{"text": f"🛍 Ver produtos elegíveis ({cupom['marketplace']})", "url": link}]
            ]
        }

    lines.append("")
    lines.append(
        f"<i>{html.escape(BRAND_NAME)} ({html.escape(BRAND_HANDLE)}) • "
        "Regras, lista elegível e estoque sujeitos à loja.</i>"
    )
    return "\n".join(lines), keyboard


def _send_single_coupon_preview(
    client: TelegramBotClient,
    admin_chat_id: int,
    cupom: dict[str, Any],
    output_dir: Path = OUTPUT_DIR,
) -> None:
    cid = int(cupom["id"])
    body, _ = _format_single_coupon_post(cupom)
    keyboard = {
        "inline_keyboard": [
            [
                {
                    "text": f"🚀 Publicar este cupom no {BRAND_HANDLE}",
                    "callback_data": f"pub_c:{cid}",
                }
            ],
            [
                {"text": "📲 Texto p/ WhatsApp", "callback_data": f"wa_c:{cid}"},
            ],
            [
                {"text": "✏️ Editar rótulo", "callback_data": f"ed_c:{cid}"},
                {"text": "📅 Editar validade", "callback_data": f"ed_c_val:{cid}"},
            ],
            [
                {"text": "🗑 Desativar", "callback_data": f"del_c:{cid}"},
            ],
        ]
    }
    caption = (
        body
        + "\n\n🌐 <i>Já salvo no site local (use /subir_site para publicar).</i>"
    )
    if _visible_html_length(caption) <= PHOTO_CAPTION_LIMIT:
        card_path = generate_coupon_card(cupom, output_dir=output_dir)
        client.send_photo(admin_chat_id, card_path, caption, reply_markup=keyboard)
    else:
        client.send_text(
            admin_chat_id,
            caption,
            reply_markup=keyboard,
            disable_preview=True,
        )


def _send_pending_coupons_triage(
    client: TelegramBotClient,
    admin_chat_id: int,
    cupons_pendentes: list[dict[str, Any]],
) -> None:
    if not cupons_pendentes:
        client.send_text(admin_chat_id, "Nenhum cupom pendente de triagem no momento.")
        return

    lines = [
        f"🔎 <b>Triagem de cupons ({len(cupons_pendentes)} pendente(s)):</b>",
        "<i>Ocultos do site e do canal até você vincular seu link de afiliado.</i>",
        "",
    ]
    rows: list[list[dict[str, str]]] = []
    for cp in cupons_pendentes[:12]:
        cid = int(cp["id"])
        cod = str(cp["codigo"])
        mkt = str(cp.get("marketplace") or "Loja")
        desc = f" — <b>{html.escape(str(cp['desconto_texto']))}</b>" if cp.get("desconto_texto") else ""
        tit = f" • <i>{html.escape(str(cp['titulo']))}</i>" if cp.get("titulo") else ""
        lines.append(f"• <code>{html.escape(cod)}</code>{desc}{tit}")

        regras: list[str] = []
        if cp.get("compra_minima"):
            regras.append(f"Mín. {html.escape(str(cp['compra_minima']))}")
        if cp.get("desconto_maximo"):
            regras.append(f"Máx. {html.escape(str(cp['desconto_maximo']))}")
        val_lbl = _format_coupon_validity_label(cp.get("validade"))
        if val_lbl:
            regras.append(html.escape(val_lbl))
        if regras:
            lines.append("  " + " • ".join(regras))

        obs = str(cp.get("observacoes") or "")
        raw_link = cp.get("raw_link") or (
            obs.replace("LINK_ORIGEM:", "", 1).strip() if obs.startswith("LINK_ORIGEM:") else ""
        )
        if raw_link:
            href = html.escape(str(raw_link), quote=True)
            lines.append(f'  🔗 <a href="{href}">Abrir lista no {html.escape(mkt)} (gerar meli.la)</a>')
        lines.append("")

        rows.append(
            [
                {"text": f"🔗 Vincular {cod}"[:32], "callback_data": f"lk_c:{cid}"},
                {"text": "🗑 Ignorar", "callback_data": f"del_c:{cid}"},
            ]
        )

    rows.append([{"text": "❌ Fechar", "callback_data": "cancel:coupon"}])
    client.send_text(
        admin_chat_id,
        "\n".join(lines),
        reply_markup={"inline_keyboard": rows},
        disable_preview=True,
    )


def _send_publish_single_coupon_menu(
    client: TelegramBotClient,
    admin_chat_id: int,
    db_path: Path,
) -> None:
    cupons = listar_cupons(
        apenas_ativos=True,
        apenas_com_link=True,
        ocultar_expirados=True,
        db_path=db_path,
    )
    validos = [
        c for c in cupons if classify_affiliate_link(c.get("link"), c.get("marketplace"))[0]
    ]
    if not validos:
        client.send_text(
            admin_chat_id,
            "Nenhum cupom pronto com link de afiliado ainda. Use /cupons para triar os pendentes.",
        )
        return
    rows: list[list[dict[str, str]]] = []
    for cp in validos[:15]:
        desc = f" ({cp['desconto_texto']})" if cp.get("desconto_texto") else ""
        tit = f" • {cp['titulo']}" if cp.get("titulo") else ""
        label = f"🎟 {cp['codigo']}{desc}{tit}"[:56]
        rows.append([{"text": label, "callback_data": f"prev_c:{cp['id']}"}])
    rows.append([{"text": "❌ Fechar", "callback_data": "cancel:coupon"}])
    client.send_text(
        admin_chat_id,
        "🚀 <b>Escolha o cupom para prévia e publicação individual:</b>",
        reply_markup={"inline_keyboard": rows},
    )


_TOP_MEDALS = ("🥇", "🥈", "🥉", "4️⃣", "5️⃣", "6️⃣", "7️⃣", "8️⃣")


def _get_top_comparativos(limit: int, db_path: Path) -> list[dict[str, Any]]:
    comps = [
        c
        for c in listar_comparativos(db_path=db_path)
        if not c["is_exemplo"]
        and len(c.get("ofertas") or []) >= 2
        and float(c.get("economia_reais") or 0) > 0
    ]
    comps.sort(
        key=lambda c: (
            -float(c.get("economia_reais") or 0),
            -float(c.get("economia_pct") or 0),
            str(c.get("nome") or ""),
        )
    )
    return comps[: max(1, limit)]


def _format_top_digest(
    top_comps: list[dict[str, Any]], site_url: str
) -> tuple[str, dict[str, Any]]:
    k = len(top_comps)
    lines = [
        "#publi",
        f"🏆 <b>Top {k} maiores diferenças de preço da semana!</b>",
        "",
    ]
    btn_rows: list[list[dict[str, str]]] = []

    for idx, comp in enumerate(top_comps):
        medal = _TOP_MEDALS[idx] if idx < len(_TOP_MEDALS) else f"{idx + 1}."
        ofertas = comp.get("ofertas") or []
        melhor = comp.get("melhor_oferta") or (ofertas[0] if ofertas else None)
        if not melhor:
            continue

        nome_raw = str(comp.get("nome") or "")
        econ = format_brl(comp.get("economia_reais"))
        pct = float(comp.get("economia_pct") or 0.0)

        lines.append(f"{medal} <b>{html.escape(nome_raw)}</b>")
        lines.append(f"💰 Economia de <b>{html.escape(econ)} ({pct:.0f}%)</b>")

        eff_best = float(
            melhor["preco_final"] if melhor.get("preco_final") is not None else melhor["preco"]
        )
        ci_best = melhor.get("cupom_info") if isinstance(melhor.get("cupom_info"), dict) else None
        has_applied_best = bool(ci_best and ci_best.get("aplicavel") and eff_best < float(melhor["preco"]))
        obs_best = (
            f" <i>({html.escape(str(melhor['frete_info']))})</i>"
            if melhor.get("frete_info")
            else ""
        )
        cup_best = (
            f" • de {html.escape(format_brl(melhor['preco']))} c/ cupom <code>{html.escape(str(melhor['cupom']))}</code>"
            if has_applied_best
            else (
                f" • cupom <code>{html.escape(str(melhor['cupom']))}</code>"
                if melhor.get("cupom")
                else ""
            )
        )
        lines.append(
            f"✅ <b>{html.escape(str(melhor['marketplace']))}:</b> "
            f"{html.escape(format_brl(eff_best))}{obs_best}{cup_best}"
        )

        for of in ofertas[1:]:
            eff_of = float(
                of["preco_final"] if of.get("preco_final") is not None else of["preco"]
            )
            obs_other = (
                f" <i>({html.escape(str(of['frete_info']))})</i>"
                if of.get("frete_info")
                else ""
            )
            ci_of = of.get("cupom_info") if isinstance(of.get("cupom_info"), dict) else None
            cup_of = (
                f" • c/ cupom <code>{html.escape(str(of['cupom']))}</code>"
                if ci_of and ci_of.get("aplicavel") and eff_of < float(of["preco"])
                else ""
            )
            lines.append(
                f"▫️ {html.escape(str(of['marketplace']))}: "
                f"{html.escape(format_brl(eff_of))}{obs_other}{cup_of}"
            )

        best_link = str(melhor.get("link_afiliado") or "")
        is_aff, _ = classify_affiliate_link(best_link, melhor.get("marketplace"))
        if is_aff:
            prep = "no" if melhor["marketplace"] == "Mercado Livre" else "na"
            href = html.escape(best_link, quote=True)
            lines.append(
                f'🔗 <a href="{href}">Ver menor preço {prep} {html.escape(str(melhor["marketplace"]))}</a>'
            )
            short_name = nome_raw[:28].rstrip() + ("..." if len(nome_raw) > 28 else "")
            btn_rows.append(
                [
                    {
                        "text": f"{medal} {short_name} — {format_brl(eff_best)}",
                        "url": best_link,
                    }
                ]
            )
        lines.append("")

    lines.append(
        "💡 <b>Comparativo pelo preço cheio</b> — ao abrir a loja, ainda podem entrar "
        "<b>descontos pela forma de pagamento</b> e <b>cupons</b>!"
    )
    if site_url:
        lines.append(
            f'🌐 <a href="{html.escape(site_url, quote=True)}">Ver todos os comparativos no site</a>'
        )
        btn_rows.append([{"text": "🌐 Ver comparador completo", "url": site_url}])
    lines.append("")
    lines.append(
        f"<i>{html.escape(BRAND_NAME)} ({html.escape(BRAND_HANDLE)}) • "
        "Links de afiliado. Preços e estoques sujeitos a alteração pelas lojas.</i>"
    )
    return "\n".join(lines), {"inline_keyboard": btn_rows}


def _send_top_preview(
    client: TelegramBotClient,
    admin_chat_id: int,
    limit: int,
    db_path: Path,
) -> None:
    top_comps = _get_top_comparativos(limit, db_path=db_path)
    if not top_comps:
        client.send_text(
            admin_chat_id,
            "Ainda não há produtos reais com 2+ lojas e diferença de preço para montar o Top.",
        )
        return

    digest, _ = _format_top_digest(top_comps, get_site_url())
    k = len(top_comps)
    preview_kb = {
        "inline_keyboard": [
            [
                {
                    "text": f"🚀 Publicar Top {k} no {BRAND_HANDLE}",
                    "callback_data": f"pub_top:{k}",
                }
            ],
            [
                {
                    "text": "📲 Texto p/ WhatsApp",
                    "callback_data": f"wa_top:{k}",
                }
            ],
            [
                {
                    "text": "🔄 Atualizar preços e regerar",
                    "callback_data": f"ref_top:{k}",
                },
                {
                    "text": "❌ Cancelar",
                    "callback_data": "cancel:top",
                },
            ],
        ]
    }
    client.send_text(
        admin_chat_id,
        digest,
        reply_markup=preview_kb,
        disable_preview=True,
    )


def _record_preview_message(
    message_id: int | None, produto_id: str, db_path: Path
) -> None:
    if not message_id:
        return
    raw = get_bot_state("preview_map", default="{}", db_path=db_path) or "{}"
    try:
        mapping = json.loads(raw)
        if not isinstance(mapping, dict):
            mapping = {}
    except ValueError:
        mapping = {}
    mapping[str(message_id)] = produto_id
    if len(mapping) > 100:
        keys = list(mapping.keys())[-100:]
        mapping = {k: mapping[k] for k in keys}
    set_bot_state("preview_map", json.dumps(mapping), db_path=db_path)


def _resolve_replied_produto_id(
    msg: dict[str, Any], db_path: Path
) -> str | None:
    reply = msg.get("reply_to_message")
    if not isinstance(reply, dict):
        return None

    reply_mid = reply.get("message_id")
    if reply_mid is not None:
        raw = get_bot_state("preview_map", default="{}", db_path=db_path) or "{}"
        try:
            mapping = json.loads(raw)
            if isinstance(mapping, dict) and str(reply_mid) in mapping:
                return str(mapping[str(reply_mid)])
        except ValueError:
            pass

    reply_text = (reply.get("text") or reply.get("caption") or "").strip()
    m = re.search(r"Pr[eé]via pronta:\s*([a-z0-9-]+)", reply_text, re.IGNORECASE)
    if m:
        return m.group(1)
    return None


def _get_active_draft(db_path: Path) -> dict[str, Any] | None:
    raw = get_bot_state("active_draft", default="", db_path=db_path) or ""
    if not raw:
        return None
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else None
    except ValueError:
        return None


def _set_active_draft(draft: dict[str, Any] | None, db_path: Path) -> None:
    set_bot_state(
        "active_draft",
        json.dumps(draft) if draft is not None else "",
        db_path=db_path,
    )


def _get_active_edit(db_path: Path) -> str | None:
    val = (get_bot_state("active_edit", default="", db_path=db_path) or "").strip()
    return val or None


def _set_active_edit(produto_id: str | None, db_path: Path) -> None:
    set_bot_state("active_edit", produto_id or "", db_path=db_path)


def _get_active_obs_edit(db_path: Path) -> str | None:
    val = (get_bot_state("active_obs_edit", default="", db_path=db_path) or "").strip()
    return val or None


def _set_active_obs_edit(produto_id: str | None, db_path: Path) -> None:
    set_bot_state("active_obs_edit", produto_id or "", db_path=db_path)


def _get_active_coupon_action(db_path: Path) -> dict[str, Any] | None:
    raw = get_bot_state("active_coupon_action", default="", db_path=db_path) or ""
    if not raw:
        return None
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) and data.get("cupom_id") else None
    except ValueError:
        return None


def _set_active_coupon_action(action: dict[str, Any] | None, db_path: Path) -> None:
    set_bot_state(
        "active_coupon_action",
        json.dumps(action) if action is not None else "",
        db_path=db_path,
    )


def _save_shopee_suggestion(
    produto_id: str,
    items: list[dict[str, Any]],
    draft_mode: bool,
    db_path: Path,
) -> str:
    raw = get_bot_state("shopee_suggestions", default="{}", db_path=db_path) or "{}"
    try:
        store = json.loads(raw)
        if not isinstance(store, dict):
            store = {}
    except ValueError:
        store = {}
    skey = f"s{int(time.time() * 1000) % 1000000}"
    store[skey] = {
        "produto_id": produto_id,
        "draft_mode": bool(draft_mode),
        "items": items,
    }
    if len(store) > 20:
        keys = list(store.keys())[-20:]
        store = {k: store[k] for k in keys}
    set_bot_state("shopee_suggestions", json.dumps(store), db_path=db_path)
    return skey


def _get_shopee_suggestion(skey: str, db_path: Path) -> dict[str, Any] | None:
    raw = get_bot_state("shopee_suggestions", default="{}", db_path=db_path) or "{}"
    try:
        store = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(store, dict):
        return None
    val = store.get(skey)
    return val if isinstance(val, dict) else None


def _has_significant_price_variation(
    p_min: float | None, p_max: float | None
) -> bool:
    """Indica se um anúncio da Shopee possui variações com diferença relevante de preço."""
    if p_min is None or p_max is None:
        return False
    low = float(p_min)
    high = float(p_max)
    if low <= 0 or high <= low + 0.01:
        return False
    return (high - low) >= 5.0 or high >= low * 1.05


def _format_shopee_price_range(p_min: float | None, p_max: float | None) -> str:
    low = float(p_min or 0)
    high = float(p_max or 0)
    if low > 0 and high > low + 0.01:
        return f"{format_brl(low)} a {format_brl(high)} ⚠️ (variações)"
    return format_brl(low)


def _format_variacoes_manuais_lines(variacoes: list[dict[str, Any]]) -> list[str]:
    if not variacoes:
        return []
    lines = ["", "🎛 <b>Preços manuais de variação preservados:</b>"]
    for v in variacoes:
        aviso_faixa = " • ⚠️ <i>fora da faixa — conferir!</i>" if v.get("fora_da_faixa") else ""
        lines.append(
            f"• <b>{html.escape(str(v['nome']))}</b> ({html.escape(str(v['marketplace']))}): "
            f"mantido <b>{format_brl(v['preco_salvo'])}</b> "
            f"(faixa Shopee {format_brl(v['preco_min'])}–{format_brl(v['preco_max'])}){aviso_faixa}"
        )
    return lines


def _send_shopee_suggestions_if_missing(
    client: TelegramBotClient,
    admin_chat_id: int,
    produto_id: str,
    draft_mode: bool,
    db_path: Path,
    allow_replace: bool = False,
) -> None:
    if not is_shopee_api_configured():
        return
    comps = listar_comparativos(produto_id=produto_id, db_path=db_path)
    if not comps:
        return
    comp = comps[0]
    ofertas = comp.get("ofertas") or []
    has_shopee = any(o.get("marketplace") == "Shopee" for o in ofertas)
    if has_shopee and not allow_replace:
        return

    non_shopee = [o for o in ofertas if o.get("marketplace") != "Shopee"]
    if non_shopee:
        ref_price: float | None = min(float(o["preco"]) for o in non_shopee)
    else:
        ref_price = (
            float(comp["melhor_oferta"]["preco"]) if comp.get("melhor_oferta") else None
        )
    _log_bot(f"Buscando Shopee para '{comp['nome']}' (ref={ref_price})")
    try:
        info = find_matching_shopee_offers_detailed(
            comp["nome"],
            reference_price=ref_price,
            limit=3,
            reference_image_url=comp.get("imagem_url"),
            reference_category=comp.get("categoria"),
        )
    except Exception as exc:
        _log_bot(f"Erro inesperado na busca Shopee: {exc}")
        client.send_text(
            admin_chat_id,
            f"⚠️ <b>Busca automática na Shopee falhou:</b> {html.escape(str(exc))}",
        )
        return

    matches = info.get("matches") or []
    queries = info.get("queries") or []
    raw_total = int(info.get("raw_total") or 0)
    filtered = info.get("filtered_out") or {}
    errors = info.get("errors") or []
    ai_used = bool(info.get("ai_used"))
    ai_model = info.get("ai_model") or ""
    ai_rejected = int(info.get("ai_rejected") or 0)
    ai_images = int(info.get("ai_images_used") or 0)
    ai_error = info.get("ai_error")

    _log_bot(
        f"Shopee resultado: queries={queries} | brutos={raw_total} | "
        f"compativeis={len(matches)} | filtros={filtered} | "
        f"ai_used={ai_used} | ai_err={ai_error} | erros={len(errors)}"
    )

    if not matches:
        q_txt = ", ".join(f"<code>{html.escape(q)}</code>" for q in queries) or "nenhuma"
        reasons: list[str] = []
        if filtered.get("acessorio"):
            reasons.append(f"{filtered['acessorio']} acessório(s)/peça(s)")
        if filtered.get("faixa_preco"):
            reasons.append(f"{filtered['faixa_preco']} fora da faixa de preço")
        if filtered.get("marca_diferente"):
            reasons.append(f"{filtered['marca_diferente']} de outra marca")
        if filtered.get("baixa_similaridade"):
            reasons.append(f"{filtered['baixa_similaridade']} com nome diferente")
        if filtered.get("ia_diferente"):
            reasons.append(
                f"{filtered['ia_diferente']} descartado(s) pela IA (outro modelo/especificação)"
            )

        diag = [
            f"🔎 <b>Busca automática na Shopee para:</b> {html.escape(comp['nome'])}",
            f"• Consultas tentadas: {q_txt}",
            f"• Anúncios analisados: {raw_total} → <b>0 compatíveis</b>",
        ]
        if reasons:
            diag.append("• Descartados: " + ", ".join(reasons))
        if ai_used:
            diag.append(
                f"• 🤖 Validação IA (<code>{html.escape(str(ai_model))}</code>): nenhum anúncio confirmado como o mesmo modelo exato."
            )
        if ai_error:
            diag.append(f"⚠️ Validação IA falhou: {html.escape(str(ai_error))}")
        if errors:
            diag.append("⚠️ Erro na API Shopee: " + html.escape(errors[0]))
        suggested_q = queries[0] if queries else " ".join(comp["nome"].split()[:3])
        diag.append(
            f"\n💡 Teste manual: <code>/shopee {html.escape(suggested_q)}</code>"
        )
        client.send_text(admin_chat_id, "\n".join(diag))
        return

    skey = _save_shopee_suggestion(produto_id, matches, draft_mode, db_path)
    titulo_sug = (
        f"🔄 <b>Trocar oferta na Shopee para:</b> {html.escape(comp['nome'])}"
        if has_shopee
        else f"🛍 <b>Encontrei na Shopee para:</b> {html.escape(comp['nome'])}"
    )
    lines = [
        titulo_sug,
        "Confira o modelo exato e adicione com 1 clique:",
        "",
    ]
    rows: list[list[dict[str, str]]] = []
    for idx, it in enumerate(matches):
        p_min_it = float(it.get("preco_min") or 0)
        p_max_it = float(it.get("preco_max") or 0)
        has_var = p_max_it > p_min_it + 0.01
        preco_txt = _format_shopee_price_range(p_min_it, p_max_it)
        link = it.get("offer_link") or it.get("product_link") or ""
        lines.append(f"<b>{idx + 1})</b> {html.escape(it['nome'])}")
        lines.append(
            f"   💰 <b>{preco_txt}</b> • 🛒 {it['vendas']} vendas • ⭐ {it['nota']:.1f} • Comissão {it['comissao_pct']:.1f}%"
        )
        if it.get("ai_verified"):
            badge = (
                "✅ Mesmo modelo"
                if it.get("ai_verdict") == "exact"
                else "🎨 Mesmo modelo (variação)"
            )
            reason_txt = html.escape(str(it.get("ai_reason") or ""))
            conf = int(it.get("ai_confidence") or 0)
            lines.append(f"   🤖 {badge} ({conf}%) — {reason_txt}")
        if link:
            lines.append(f'   🔗 <a href="{html.escape(str(link), quote=True)}">Ver oferta na Shopee</a>')
        lines.append("")
        btn_price = (
            f"{format_brl(p_min_it)}–{format_brl(p_max_it).replace('R$ ', '')} ⚠️"
            if has_var
            else format_brl(p_min_it)
        )
        rows.append(
            [
                {
                    "text": f"✅ {idx + 1}) {btn_price} • {it['vendas']} vendas • {it['comissao_pct']:.1f}%"[:56],
                    "callback_data": f"add_sh:{skey}:{idx}",
                }
            ]
        )
    q_first = html.escape(queries[0]) if queries else ""
    lines.append(
        f"🔎 <i>Log: busca \"{q_first}\" • {raw_total} analisados → {len(matches)} compatível(is).</i>"
    )
    if ai_used:
        lines.append(
            f"🤖 <i>IA ({html.escape(str(ai_model))}, {ai_images} foto(s)) • "
            f"{raw_total} analisados → {len(matches)} confirmado(s) ({ai_rejected} descartado(s)).</i>"
        )
    elif ai_error:
        lines.append("⚠️ <i>IA indisponível (usando filtro padrão).</i>")
    rows.append([{"text": "⏭️ Pular Shopee", "callback_data": f"skip_sh:{skey}"}])
    client.send_text(
        admin_chat_id,
        "\n".join(lines),
        reply_markup={"inline_keyboard": rows},
        disable_preview=True,
    )


def _send_edit_products_menu(
    client: TelegramBotClient,
    admin_chat_id: int,
    db_path: Path,
) -> None:
    comps = [c for c in listar_comparativos(db_path=db_path) if not c["is_exemplo"]]
    if not comps:
        client.send_text(admin_chat_id, "Nenhum produto cadastrado para editar.")
        return
    rows: list[list[dict[str, str]]] = []
    for comp in comps[:20]:
        n_lojas = len(comp.get("ofertas") or [])
        label = comp["nome"][:34] + ("..." if len(comp["nome"]) > 34 else "")
        btn_txt = f"✏️ {label} ({n_lojas} loja{'s' if n_lojas != 1 else ''})"[:56]
        rows.append(
            [{"text": btn_txt, "callback_data": f"ed_p:{comp['id'][:48]}"}]
        )
    rows.append([{"text": "❌ Fechar", "callback_data": "cancel:edit"}])
    client.send_text(
        admin_chat_id,
        "✏️ <b>Escolha o produto que deseja editar:</b>",
        reply_markup={"inline_keyboard": rows},
    )


def _send_product_edit_panel(
    client: TelegramBotClient,
    admin_chat_id: int,
    produto_id: str,
    db_path: Path,
) -> None:
    comps = listar_comparativos(produto_id=produto_id, db_path=db_path)
    if not comps:
        _set_active_edit(None, db_path)
        client.send_text(
            admin_chat_id, f"Produto <code>{html.escape(produto_id)}</code> não encontrado."
        )
        return

    _set_active_draft(None, db_path)
    _set_active_obs_edit(None, db_path)
    _set_active_edit(produto_id, db_path)
    comp = comps[0]
    ofertas = comp.get("ofertas") or []
    foto_status = "✅ Definida" if comp.get("imagem_url") else "⚠️ Sem foto"

    lines = [
        f"✏️ <b>Editando produto:</b> {html.escape(comp['nome'])}",
        f"🆔 <code>{html.escape(produto_id)}</code> | 📂 {html.escape(comp['categoria'])}",
    ]
    if comp.get("marca"):
        lines.append(f"🏷 Marca: {html.escape(str(comp['marca']))}")
    lines.append(f"🖼 Foto: {foto_status}")
    obs_atual = str(comp.get("notas") or "").strip()
    if obs_atual:
        lines.append(f"📌 Obs.: {html.escape(obs_atual)}")
    else:
        lines.append("📌 Obs.: <i>nenhuma</i>")
    lines.append("")
    lines.append("<b>Lojas cadastradas:</b>")

    rows: list[list[dict[str, str]]] = []
    if ofertas:
        for of in ofertas:
            ci = of.get("cupom_info") if isinstance(of.get("cupom_info"), dict) else None
            eff_p = float(
                of["preco_final"] if of.get("preco_final") is not None else of["preco"]
            )
            if ci and ci.get("aplicavel") and eff_p < float(of["preco"]):
                cup_txt = (
                    f" • cupom <code>{html.escape(str(of['cupom']))}</code> "
                    f"(estimado <b>{format_brl(eff_p)}</b>)"
                )
            elif of.get("cupom"):
                cup_txt = f" • cupom <code>{html.escape(str(of['cupom']))}</code>"
            else:
                cup_txt = ""
            href = html.escape(str(of["link_afiliado"]), quote=True)
            lines.append(
                f'• <b>{html.escape(str(of["marketplace"]))}</b>: '
                f'{format_brl(of["preco"])}{cup_txt} (<a href="{href}">abrir</a>)'
            )
            row_btns: list[dict[str, str]] = [
                {
                    "text": f"🗑 Remover {of['marketplace']} ({format_brl(of['preco'])})"[:56],
                    "callback_data": f"rm_of:{of['id']}",
                }
            ]
            rows.append(row_btns)
            if of.get("cupom"):
                rows.append(
                    [
                        {
                            "text": f"🧹 Remover cupom {of['cupom']} ({of['marketplace']})"[:56],
                            "callback_data": f"rm_of_c:{of['id']}",
                        }
                    ]
                )
    else:
        lines.append(
            "⚠️ <i>Sem ofertas ativas — envie um link para adicionar uma loja ou exclua o produto.</i>"
        )

    rows.append(
        [
            {"text": "📌 Editar observação", "callback_data": f"ed_obs:{produto_id[:48]}"},
        ]
    )

    if ofertas:
        rows.append(
            [
                {
                    "text": "🎟 Vincular cupom a uma loja",
                    "callback_data": f"menu_cp_p:{produto_id[:48]}",
                }
            ]
        )

    if is_shopee_api_configured():
        has_sh = any(o.get("marketplace") == "Shopee" for o in ofertas)
        sh_label = (
            "🔄 Trocar oferta da Shopee (API)"
            if has_sh
            else "🛍 Buscar oferta na Shopee (API)"
        )
        rows.append([{"text": sh_label, "callback_data": f"ed_sh:{produto_id[:48]}"}])

    if ofertas:
        rows.append(
            [
                {
                    "text": "🖼 Atualizar foto pelos links",
                    "callback_data": f"ed_img:{produto_id[:48]}",
                }
            ]
        )

    rows.append(
        [
            {"text": "👁 Ver prévia / Concluir", "callback_data": f"ed_done:{produto_id[:48]}"},
            {"text": "🗑 Excluir produto", "callback_data": f"del_p:{produto_id[:48]}"},
        ]
    )

    lines.extend(
        [
            "",
            "<b>Modo edição ativo — envie agora:</b>",
            "• Link novo para trocar ou adicionar loja (ex.: <code>https://meli.la/...</code> ou <code>249,90 | https://s.shopee.com.br/...</code>)",
            "• Ou campos: <code>Produto: ...</code>, <code>Categoria: ...</code>, <code>Marca: ...</code>, <code>Destaque: ...</code>, <code>Obs: Somente 220V</code> (ou <code>Obs: limpar</code>), <code>Imagem: https://...</code>",
            "• Ou toque em <b>🎟 Vincular cupom a uma loja</b> acima.",
        ]
    )

    res = client.send_text(
        admin_chat_id,
        "\n".join(lines),
        reply_markup={"inline_keyboard": rows},
        disable_preview=True,
    )
    _record_preview_message((res.get("result") or {}).get("message_id"), produto_id, db_path)


def _send_link_coupon_to_product_menu(
    client: TelegramBotClient,
    admin_chat_id: int,
    produto_id: str,
    db_path: Path,
) -> None:
    comps = listar_comparativos(produto_id=produto_id, db_path=db_path)
    if not comps:
        client.send_text(
            admin_chat_id, f"Produto <code>{html.escape(produto_id)}</code> não encontrado."
        )
        return
    comp = comps[0]
    ofertas = comp.get("ofertas") or []
    if not ofertas:
        client.send_text(
            admin_chat_id,
            "⚠️ Este produto ainda não possui lojas ativas para vincular cupom.",
        )
        return

    cupons_raw = listar_cupons(
        apenas_ativos=True,
        apenas_com_link=True,
        ocultar_expirados=True,
        db_path=db_path,
    )
    cupons = [
        c for c in cupons_raw if classify_affiliate_link(c.get("link"), c.get("marketplace"))[0]
    ]
    if not cupons:
        client.send_text(
            admin_chat_id,
            "Nenhum cupom pronto (com link afiliado vinculado) no momento. Use /cupons para triar os pendentes primeiro.",
            reply_markup={
                "inline_keyboard": [
                    [{"text": "⬅️ Voltar", "callback_data": f"ed_p:{produto_id[:48]}"}]
                ]
            },
        )
        return

    rows: list[list[dict[str, str]]] = []
    lines = [
        f"🎟 <b>Vincular cupom em:</b> {html.escape(comp['nome'])}",
        "Escolha o cupom + loja para aplicar no comparativo:",
        "",
    ]
    for of in ofertas:
        mkt_of = str(of.get("marketplace") or "")
        candidates = [
            c
            for c in cupons
            if str(c.get("marketplace") or "").lower() == mkt_of.lower()
        ]
        if not candidates:
            continue
        for cp in candidates[:10]:
            calc = calculate_coupon_discount(float(of["preco"]), cp)
            desc = f" ({cp['desconto_texto']})" if cp.get("desconto_texto") else ""
            if calc["aplicavel"]:
                price_note = f" → {format_brl(calc['preco_com_cupom'])}"
            else:
                price_note = " (mín. não atingido)"
            btn_text = f"🎟 {cp['codigo']}{desc} • {mkt_of}{price_note}"[:56]
            rows.append(
                [
                    {
                        "text": btn_text,
                        "callback_data": f"lk_of_c:{of['id']}:{cp['id']}",
                    }
                ]
            )
            val_lbl = _format_coupon_validity_label(cp.get("validade"))
            val_txt = f" • {html.escape(val_lbl)}" if val_lbl else ""
            tit_txt = f" • <i>{html.escape(str(cp['titulo']))}</i>" if cp.get("titulo") else ""
            lines.append(
                f"• <b>{html.escape(mkt_of)}</b> + <code>{html.escape(str(cp['codigo']))}</code>"
                f"{html.escape(desc)}{tit_txt}{val_txt}"
                + (
                    f" → <b>{format_brl(calc['preco_com_cupom'])}</b>"
                    if calc["aplicavel"]
                    else ""
                )
            )

    if not rows:
        client.send_text(
            admin_chat_id,
            "Não encontrei cupons ativos compatíveis com as lojas deste produto.",
            reply_markup={
                "inline_keyboard": [
                    [{"text": "⬅️ Voltar", "callback_data": f"ed_p:{produto_id[:48]}"}]
                ]
            },
        )
        return

    rows.append([{"text": "⬅️ Voltar para edição", "callback_data": f"ed_p:{produto_id[:48]}"}])
    client.send_text(
        admin_chat_id,
        "\n".join(lines),
        reply_markup={"inline_keyboard": rows},
        disable_preview=True,
    )


def _send_delete_products_menu(
    client: TelegramBotClient,
    admin_chat_id: int,
    db_path: Path,
) -> None:
    comps = [c for c in listar_comparativos(db_path=db_path) if not c["is_exemplo"]]
    if not comps:
        client.send_text(admin_chat_id, "Nenhum produto cadastrado para apagar.")
        return
    rows: list[list[dict[str, str]]] = []
    for comp in comps[:20]:
        label = comp["nome"][:40] + ("..." if len(comp["nome"]) > 40 else "")
        rows.append(
            [{"text": f"🗑 {label}", "callback_data": f"del_p:{comp['id'][:48]}"}]
        )
    rows.append(
        [
            {"text": "🎟 Gerenciar cupons", "callback_data": "menu_del_c"},
            {"text": "❌ Fechar", "callback_data": "cancel:del"},
        ]
    )
    client.send_text(
        admin_chat_id,
        "🗑 <b>Escolha o produto que deseja excluir:</b>",
        reply_markup={"inline_keyboard": rows},
    )


def _send_delete_coupons_menu(
    client: TelegramBotClient,
    admin_chat_id: int,
    db_path: Path,
) -> None:
    cupons = listar_cupons(apenas_ativos=True, db_path=db_path)
    if not cupons:
        client.send_text(admin_chat_id, "Nenhum cupom ativo para desativar.")
        return
    rows: list[list[dict[str, str]]] = []
    for cp in cupons[:20]:
        desc = f" ({cp['desconto_texto']})" if cp.get("desconto_texto") else ""
        rows.append(
            [
                {
                    "text": f"🗑 {cp['marketplace']} • {cp['codigo']}{desc}"[:56],
                    "callback_data": f"del_c:{cp['id']}",
                }
            ]
        )
    rows.append(
        [
            {"text": "🧹 Desativar todos", "callback_data": "del_c_all"},
            {"text": "❌ Fechar", "callback_data": "cancel:del"},
        ]
    )
    client.send_text(
        admin_chat_id,
        "🎟 <b>Toque em um cupom para desativar:</b>",
        reply_markup={"inline_keyboard": rows},
    )


def _format_campaign_post(camp: dict[str, Any]) -> str:
    mkt = html.escape(str(camp.get("marketplace") or "Loja"))
    titulo = html.escape(str(camp.get("titulo") or "Campanha em oferta"))
    lines = ["#publi", f"🏪 <b>{titulo}</b>", f"🏷 {mkt}"]
    if camp.get("desconto_texto"):
        lines.append(f"🔥 <b>{html.escape(str(camp['desconto_texto']))}</b>")
    if camp.get("descricao"):
        lines.append(html.escape(str(camp["descricao"])))
    if camp.get("cupom"):
        lines.append(f"🎟 Cupom: <code>{html.escape(str(camp['cupom']))}</code>")
    if camp.get("validade"):
        lines.append(f"⏳ Válido até: {html.escape(str(camp['validade']))}")
    lines.append("")
    if camp.get("link_afiliado"):
        href = html.escape(str(camp["link_afiliado"]), quote=True)
        lines.append(f'🔗 <a href="{href}">Ver loja em oferta ({mkt})</a>')
    lines.append("")
    lines.append(
        f"<i>{html.escape(BRAND_NAME)} ({html.escape(BRAND_HANDLE)}) • "
        "Divulgação via link de afiliado. Estoque e preços sujeitos à loja.</i>"
    )
    return "\n".join(lines)


def _send_delete_campaigns_menu(
    client: TelegramBotClient,
    admin_chat_id: int,
    db_path: Path,
) -> None:
    camps = listar_campanhas(apenas_ativos=True, db_path=db_path)
    if not camps:
        client.send_text(admin_chat_id, "Nenhuma campanha/loja ativa para desativar.")
        return
    rows: list[list[dict[str, str]]] = []
    for c in camps[:20]:
        desc = f" ({c['desconto_texto']})" if c.get("desconto_texto") else ""
        rows.append(
            [
                {
                    "text": f"🗑 {c['marketplace']} • {c['titulo']}{desc}"[:56],
                    "callback_data": f"del_camp:{c['id']}",
                }
            ]
        )
    rows.append(
        [
            {"text": "🧹 Desativar todas", "callback_data": "del_camp_all"},
            {"text": "❌ Fechar", "callback_data": "cancel:del"},
        ]
    )
    client.send_text(
        admin_chat_id,
        "🏪 <b>Toque em uma campanha/loja para desativar:</b>",
        reply_markup={"inline_keyboard": rows},
    )


def _record_campaign_preview(
    message_id: int | None, campanha_id: int, db_path: Path
) -> None:
    if not message_id:
        return
    raw = get_bot_state("campaign_preview_map", default="{}", db_path=db_path) or "{}"
    try:
        mapping = json.loads(raw)
        if not isinstance(mapping, dict):
            mapping = {}
    except ValueError:
        mapping = {}
    mapping[str(message_id)] = int(campanha_id)
    if len(mapping) > 50:
        keys = list(mapping.keys())[-50:]
        mapping = {k: mapping[k] for k in keys}
    set_bot_state("campaign_preview_map", json.dumps(mapping), db_path=db_path)


def _resolve_replied_campaign_id(msg: dict[str, Any], db_path: Path) -> int | None:
    reply = msg.get("reply_to_message")
    if not isinstance(reply, dict):
        return None
    reply_mid = reply.get("message_id")
    if reply_mid is None:
        return None
    raw = get_bot_state("campaign_preview_map", default="{}", db_path=db_path) or "{}"
    try:
        mapping = json.loads(raw)
    except ValueError:
        return None
    if isinstance(mapping, dict) and str(reply_mid) in mapping:
        try:
            return int(mapping[str(reply_mid)])
        except (TypeError, ValueError):
            return None
    return None


def _send_campaign_preview(
    client: TelegramBotClient,
    admin_chat_id: int,
    camp: dict[str, Any],
    db_path: Path = DB_PATH,
) -> None:
    cid = int(camp["id"])
    body = _format_campaign_post(camp)
    keyboard = {
        "inline_keyboard": [
            [{"text": "🛍 Testar link da loja", "url": str(camp["link_afiliado"])}],
            [
                {"text": f"🚀 Publicar no {BRAND_HANDLE}", "callback_data": f"pub_camp:{cid}"},
                {"text": "📲 Texto p/ WhatsApp", "callback_data": f"wa_camp:{cid}"},
            ],
            [
                {"text": "🗑 Apagar", "callback_data": f"del_camp:{cid}"},
            ],
        ]
    }
    res = client.send_text(
        admin_chat_id,
        (
            body
            + f"\n\n🆔 Campanha <code>#{cid}</code> • 🌐 <i>Já salva no site local (use /subir_site para publicar).</i>\n"
            "💡 <i>Responda (Reply) a esta prévia para alterar o texto, título ou desconto.</i>"
        ),
        reply_markup=keyboard,
        disable_preview=True,
    )
    _record_campaign_preview((res.get("result") or {}).get("message_id"), cid, db_path)


def _apply_campaign_edit(
    client: TelegramBotClient,
    admin_chat_id: int,
    cid: int,
    raw_edit_text: str,
    db_path: Path,
    site_data_dir: Path,
) -> None:
    camp = obter_campanha(cid, db_path=db_path)
    if not camp:
        client.send_text(admin_chat_id, f"Campanha <code>#{cid}</code> não encontrada.")
        return

    parsed = parse_campaign_edit_payload(raw_edit_text)
    if not any(parsed[k] is not None for k in parsed):
        client.send_text(
            admin_chat_id,
            (
                "⚠️ Nada para alterar. Envie o novo texto direto ou com rótulos:\n"
                "<code>Texto: ...\nTítulo: ...\nDesconto: ...</code>"
            ),
        )
        return

    link_final = parsed.get("link")
    mkt_final: str | None = None
    if link_final:
        if is_shopee_api_configured() and any(
            k in link_final.lower() for k in ("shopee", "shope.ee", "shp.ee", "bit.ly")
        ):
            conv = convert_shopee_url_to_affiliate(link_final)
            if conv:
                link_final = conv
                mkt_final = "Shopee"

        inferred_mkt = detect_marketplace(link_final)
        mkt_check = mkt_final or inferred_mkt or (
            camp.get("marketplace") if camp.get("marketplace") != "Loja" else None
        )
        is_aff, reason = classify_affiliate_link(link_final, mkt_check)
        if not is_aff:
            client.send_text(
                admin_chat_id,
                f"⚠️ <b>Link bloqueado ({html.escape(reason)}).</b> Nenhuma alteração aplicada.",
            )
            return
        mkt_final = mkt_final or inferred_mkt

    ok = atualizar_campanha(
        campanha_id=cid,
        titulo=parsed.get("titulo"),
        desconto_texto=parsed.get("desconto_texto"),
        descricao=parsed.get("descricao"),
        cupom=parsed.get("cupom"),
        validade=parsed.get("validade"),
        link_afiliado=link_final,
        marketplace=mkt_final,
        db_path=db_path,
    )
    if not ok:
        client.send_text(admin_chat_id, f"Não foi possível atualizar a campanha <code>#{cid}</code>.")
        return

    build_site_data(db_path=db_path, site_data_dir=site_data_dir)
    updated = obter_campanha(cid, db_path=db_path)
    client.send_text(admin_chat_id, f"✅ Campanha <code>#{cid}</code> atualizada!")
    if updated:
        _send_campaign_preview(client, admin_chat_id, updated, db_path=db_path)


def _load_pending_campaigns(db_path: Path) -> dict[str, Any]:
    raw = get_bot_state("pending_campaigns", default="{}", db_path=db_path) or "{}"
    try:
        mapping = json.loads(raw)
        return mapping if isinstance(mapping, dict) else {}
    except ValueError:
        return {}


def _save_pending_campaign(
    message_id: int | None, data: dict[str, Any], db_path: Path
) -> None:
    if not message_id:
        return
    mapping = _load_pending_campaigns(db_path)
    mapping[str(message_id)] = data
    if len(mapping) > 20:
        keys = list(mapping.keys())[-20:]
        mapping = {k: mapping[k] for k in keys}
    set_bot_state("pending_campaigns", json.dumps(mapping, ensure_ascii=False), db_path=db_path)


def _resolve_replied_pending_campaign(
    msg: dict[str, Any], db_path: Path
) -> tuple[str, dict[str, Any]] | None:
    reply = msg.get("reply_to_message")
    if not isinstance(reply, dict):
        return None
    reply_mid = reply.get("message_id")
    if reply_mid is None:
        return None
    mapping = _load_pending_campaigns(db_path)
    item = mapping.get(str(reply_mid))
    if isinstance(item, dict):
        return str(reply_mid), item
    return None


def _delete_pending_campaign(reply_mid: str, db_path: Path) -> None:
    mapping = _load_pending_campaigns(db_path)
    if reply_mid in mapping:
        mapping.pop(reply_mid, None)
        set_bot_state("pending_campaigns", json.dumps(mapping, ensure_ascii=False), db_path=db_path)


def _handle_forwarded_campaign(
    client: TelegramBotClient,
    admin_chat_id: int,
    camp_data: dict[str, Any],
    db_path: Path,
    site_data_dir: Path,
) -> None:
    raw_link = str(camp_data["link"])
    link_final = raw_link
    mkt = camp_data.get("marketplace")
    shopee_converted = False

    if is_shopee_api_configured() and (
        mkt == "Shopee"
        or any(k in raw_link.lower() for k in ("shopee", "shope.ee", "shp.ee", "bit.ly"))
    ):
        conv = convert_shopee_url_to_affiliate(raw_link)
        if conv:
            link_final = conv
            mkt = "Shopee"
            shopee_converted = True

    if not mkt:
        try:
            resolved = resolve_url_hops(link_final, max_hops=2, timeout=6)
            mkt = detect_marketplace(resolved) or detect_marketplace(link_final)
        except Exception:
            mkt = detect_marketplace(link_final)
    mkt_final = mkt or "Loja"

    is_aff, _ = classify_affiliate_link(link_final, mkt_final if mkt_final != "Loja" else None)
    if is_aff:
        cid = criar_campanha(
            marketplace=mkt_final,
            titulo=str(camp_data["titulo"]),
            link_afiliado=link_final,
            desconto_texto=camp_data.get("desconto_texto"),
            descricao=camp_data.get("descricao"),
            validade=camp_data.get("validade"),
            db_path=db_path,
        )
        build_site_data(db_path=db_path, site_data_dir=site_data_dir)
        camp = obter_campanha(cid, db_path=db_path)
        if camp:
            if shopee_converted:
                client.send_text(
                    admin_chat_id,
                    "✅ <b>Anúncio Shopee detectado e link convertido automaticamente!</b>",
                )
            _send_campaign_preview(client, admin_chat_id, camp, db_path=db_path)
        return

    lines = [
        "🏪 <b>Promoção de loja detectada!</b>",
        f"• <b>Título:</b> {html.escape(str(camp_data['titulo']))}",
        f"• <b>Loja:</b> {html.escape(mkt_final)}",
    ]
    if camp_data.get("desconto_texto"):
        lines.append(f"• <b>Desconto:</b> {html.escape(str(camp_data['desconto_texto']))}")
    if camp_data.get("descricao"):
        lines.append(f"• <b>Resumo:</b> {html.escape(str(camp_data['descricao']))}")
    if camp_data.get("validade"):
        lines.append(f"• <b>Validade:</b> {html.escape(str(camp_data['validade']))}")

    lines.extend(
        [
            "",
            "⚠️ O link do anúncio é genérico e <b>não gera comissão</b>:",
            f"1) Abra logado: {html.escape(raw_link)}",
            "2) Gere seu <code>meli.la/...</code> na barra de afiliados",
            "3) <b>Responda (Reply) a esta mensagem</b> colando apenas o seu <code>https://meli.la/...</code>!",
        ]
    )

    res = client.send_text(
        admin_chat_id,
        "\n".join(lines),
        reply_markup={
            "inline_keyboard": [
                [{"text": "❌ Ignorar", "callback_data": "cancel:pending_camp"}]
            ]
        },
        disable_preview=True,
    )
    msg_id = (res.get("result") or {}).get("message_id")
    _save_pending_campaign(
        msg_id,
        {
            "titulo": camp_data["titulo"],
            "desconto_texto": camp_data.get("desconto_texto"),
            "descricao": camp_data.get("descricao"),
            "validade": camp_data.get("validade"),
            "marketplace": mkt_final,
        },
        db_path,
    )


def _send_product_preview(
    client: TelegramBotClient,
    admin_chat_id: int,
    produto_id: str,
    db_path: Path,
    output_dir: Path,
) -> None:
    comps = listar_comparativos(produto_id=produto_id, db_path=db_path)
    if not comps:
        client.send_text(admin_chat_id, f"Produto <code>{html.escape(produto_id)}</code> não encontrado.")
        return
    comp = comps[0]
    if not comp.get("ofertas"):
        client.send_text(
            admin_chat_id,
            f"⚠️ O produto <code>{html.escape(produto_id)}</code> está sem ofertas ativas. Adicione uma loja para gerar a prévia.",
        )
        _send_product_edit_panel(client, admin_chat_id, produto_id, db_path)
        return

    score_info = calcular_score_comparativo(comp)
    prod_dir = output_dir / produto_id
    card_path = prod_dir / "card_telegram.png"
    caption_path = prod_dir / "telegram.txt"

    generate_content_for_product(comp, output_dir=output_dir)
    generate_cards_for_product(comp, output_dir=output_dir)

    caption = caption_path.read_text(encoding="utf-8")
    keyboard = {
        "inline_keyboard": [
            [
                {
                    "text": f"🚀 Publicar no {BRAND_HANDLE}",
                    "callback_data": f"pub:{produto_id[:55]}",
                },
                {
                    "text": "❌ Cancelar",
                    "callback_data": f"cancel:{produto_id[:50]}",
                },
            ],
            [
                {
                    "text": "📲 Texto p/ WhatsApp",
                    "callback_data": f"wa_p:{produto_id[:50]}",
                },
                {
                    "text": "🌐 Atualizar site",
                    "callback_data": "push_site",
                },
            ],
            [
                {
                    "text": "✏️ Editar produto",
                    "callback_data": f"ed_p:{produto_id[:48]}",
                },
                {
                    "text": "🗑 Excluir produto",
                    "callback_data": f"del_p:{produto_id[:48]}",
                },
            ],
        ]
    }
    res_hdr = client.send_text(
        admin_chat_id,
        (
            f"📦 <b>Prévia pronta:</b> <code>{html.escape(produto_id)}</code>\n"
            f"📊 <b>Score:</b> {score_info['score']}/100 [<b>{score_info['classificacao']}</b>]\n"
            "💡 <i>Responda (Reply) a esta mensagem com outro link para adicionar mais lojas.</i>"
        ),
    )
    if _visible_html_length(caption) <= PHOTO_CAPTION_LIMIT:
        res_photo = client.send_photo(admin_chat_id, card_path, caption, reply_markup=keyboard)
    else:
        res_card = client.send_photo(
            admin_chat_id,
            card_path,
            f"🏠 <b>{html.escape(comp['nome'])}</b>",
        )
        _record_preview_message((res_card.get("result") or {}).get("message_id"), produto_id, db_path)
        res_photo = client.send_text(
            admin_chat_id,
            caption,
            reply_markup=keyboard,
            disable_preview=True,
        )
    _record_preview_message((res_hdr.get("result") or {}).get("message_id"), produto_id, db_path)
    _record_preview_message((res_photo.get("result") or {}).get("message_id"), produto_id, db_path)


def _send_draft_status(
    client: TelegramBotClient,
    admin_chat_id: int,
    produto_id: str,
    db_path: Path,
) -> None:
    comps = listar_comparativos(produto_id=produto_id, db_path=db_path)
    if not comps:
        return
    comp = comps[0]
    ofertas = comp.get("ofertas") or []
    lines = [
        f"🧩 <b>Montando comparativo:</b> {html.escape(comp['nome'])}",
        f"🆔 <code>{html.escape(produto_id)}</code> | 📂 {html.escape(comp['categoria'])}",
        "",
        f"<b>Lojas adicionadas ({len(ofertas)}):</b>",
    ]
    for of in ofertas:
        eff_p = float(of["preco_final"] if of.get("preco_final") is not None else of["preco"])
        cup_s = f" (cupom {of['cupom']})" if of.get("cupom") and eff_p < float(of["preco"]) else ""
        lines.append(f"• <b>{html.escape(of['marketplace'])}:</b> {format_brl(eff_p)}{html.escape(cup_s)}")
    lines.append("")
    lines.append("Envie a próxima loja ou clique abaixo para finalizar:")
    keyboard = {
        "inline_keyboard": [
            [
                {"text": "✅ Fechar e gerar card", "callback_data": "close_draft"},
                {"text": "❌ Cancelar montagem", "callback_data": "cancel_draft"},
            ]
        ]
    }
    res = client.send_text(admin_chat_id, "\n".join(lines), reply_markup=keyboard)
    _record_preview_message((res.get("result") or {}).get("message_id"), produto_id, db_path)


def _finalize_draft(
    client: TelegramBotClient,
    admin_chat_id: int,
    db_path: Path,
    output_dir: Path,
    site_data_dir: Path,
) -> None:
    draft = _get_active_draft(db_path)
    _set_active_draft(None, db_path)
    if not draft or not draft.get("produto_id"):
        client.send_text(admin_chat_id, "Nenhuma montagem com produto ativo para fechar.")
        return

    produto_id = str(draft["produto_id"])
    comps = listar_comparativos(produto_id=produto_id, db_path=db_path)
    if comps:
        generate_content_for_product(comps[0], output_dir=output_dir)
        generate_cards_for_product(comps[0], output_dir=output_dir)
    build_site_data(db_path=db_path, site_data_dir=site_data_dir)
    _send_product_preview(client, admin_chat_id, produto_id, db_path, output_dir)


def _handle_quick_offer(
    client: TelegramBotClient,
    admin_chat_id: int,
    text: str,
    db_path: Path,
    output_dir: Path,
    site_data_dir: Path,
    target_produto_id: str | None = None,
    draft_mode: bool = False,
    draft_categoria: str | None = None,
    edit_mode: bool = False,
) -> str | None:
    parsed = parse_quick_offer_message(text)
    ofertas_raw = parsed["ofertas"]
    forced_id = target_produto_id or parsed["id"]

    existing_comp: dict[str, Any] | None = None
    if forced_id:
        found = listar_comparativos(produto_id=forced_id, db_path=db_path)
        if found:
            existing_comp = found[0]

    if not ofertas_raw:
        if existing_comp and any(
            parsed[k] is not None for k in ("nome", "categoria", "marca", "destaque", "notas", "imagem_url")
        ):
            upsert_produto(
                produto_id=existing_comp["id"],
                nome=parsed["nome"] or existing_comp["nome"],
                categoria=parsed["categoria"] or existing_comp["categoria"],
                marca=parsed["marca"] or existing_comp.get("marca"),
                destaque=parsed["destaque"] or existing_comp.get("destaque"),
                imagem_url=parsed.get("imagem_url") or existing_comp.get("imagem_url"),
                notas=parsed["notas"] if parsed["notas"] is not None else existing_comp.get("notas"),
                is_exemplo=False,
                db_path=db_path,
            )
            comps = listar_comparativos(produto_id=existing_comp["id"], db_path=db_path)
            if comps and comps[0].get("ofertas"):
                generate_content_for_product(comps[0], output_dir=output_dir)
                generate_cards_for_product(comps[0], output_dir=output_dir)
            build_site_data(db_path=db_path, site_data_dir=site_data_dir)
            if edit_mode:
                client.send_text(admin_chat_id, "✅ Comparativo atualizado!")
            _send_product_preview(client, admin_chat_id, existing_comp["id"], db_path, output_dir)
            return existing_comp["id"]
        client.send_text(admin_chat_id, "Não encontrei links válidos na mensagem.")
        return None

    resolved: list[dict[str, Any]] = []
    missing_prices: list[str] = []
    best_name = parsed["nome"] or (existing_comp["nome"] if existing_comp else None)
    best_image: str | None = parsed.get("imagem_url") or (
        existing_comp.get("imagem_url") if existing_comp else None
    )

    for item in ofertas_raw:
        url_item = str(item["url"])
        if is_shopee_api_configured() and (
            item["marketplace"] == "Shopee"
            or any(k in url_item.lower() for k in ("shopee", "shope.ee", "shp.ee"))
        ):
            is_aff_sh, _ = classify_affiliate_link(url_item, "Shopee")
            if not is_aff_sh:
                conv = convert_shopee_url_to_affiliate(url_item)
                if conv:
                    url_item = conv

        meta = extract_link_metadata(url_item)
        mkt = item["marketplace"] or meta.get("marketplace")
        preco = item["preco"] if item["preco"] is not None else meta.get("preco")
        _log_bot(f"Link extraido: loja={mkt} | preco={preco} | nome={meta.get('nome')}")
        if not best_name and meta.get("nome"):
            best_name = meta["nome"]
        if not best_image and meta.get("imagem_url"):
            best_image = meta["imagem_url"]

        if (
            item["preco"] is None
            and mkt == "Shopee"
            and _has_significant_price_variation(meta.get("preco_min"), meta.get("preco_max"))
        ):
            preco = None
            missing_prices.append(
                f"<b>Shopee</b> tem variações de <b>{format_brl(meta['preco_min'])}</b> a "
                f"<b>{format_brl(meta['preco_max'])}</b> — informe o preço da variação certa "
                f"(ex.: <code>PRECO | {html.escape(url_item)}</code>)"
            )
        elif not mkt:
            missing_prices.append(f"Loja não identificada para {url_item}")
        elif preco is None:
            missing_prices.append(f"<b>{html.escape(mkt)}</b> sem preço automático")

        resolved.append(
            {
                "marketplace": mkt,
                "url": url_item,
                "preco": preco,
                "cupom": item["cupom"],
                "frete_info": item["frete_info"] or meta.get("frete_info"),
            }
        )

    if missing_prices:
        msg = (
            "⚠️ <b>Faltou informar o preço de alguma loja:</b>\n"
            + "\n".join(f"• {m}" for m in missing_prices)
            + "\n\nEnvie assim:\n"
            "<code>265,10 | No Pix | https://s.shopee.com.br/...</code>\n"
            "ou tudo junto com <code>Categoria: ...</code> + 1 loja por linha."
        )
        client.send_text(admin_chat_id, msg)
        return None

    if not best_name:
        client.send_text(
            admin_chat_id,
            "⚠️ Não consegui detectar o nome do produto. Inclua uma linha <code>Produto: Nome do Modelo</code>.",
        )
        return None

    produto_id = forced_id or slugify(best_name)
    categoria_final = (
        parsed["categoria"]
        or (existing_comp["categoria"] if existing_comp else None)
        or draft_categoria
        or "Casa & Cozinha"
    )
    init_db(db_path)
    upsert_produto(
        produto_id=produto_id,
        nome=best_name,
        categoria=categoria_final,
        marca=parsed["marca"] or (existing_comp.get("marca") if existing_comp else None),
        destaque=parsed["destaque"] or (existing_comp.get("destaque") if existing_comp else None),
        imagem_url=best_image,
        notas=parsed["notas"] if parsed["notas"] is not None else (existing_comp.get("notas") if existing_comp else None),
        is_exemplo=False,
        db_path=db_path,
    )
    for of in resolved:
        registrar_oferta(
            produto_id=produto_id,
            marketplace=str(of["marketplace"]),
            preco=float(of["preco"]),
            link_afiliado=str(of["url"]),
            cupom=of["cupom"],
            frete_info=of["frete_info"],
            substituir_historico_hoje=bool(existing_comp),
            db_path=db_path,
        )

    if draft_mode:
        draft = _get_active_draft(db_path) or {}
        draft["produto_id"] = produto_id
        draft["categoria"] = categoria_final
        _set_active_draft(draft, db_path)
        _send_draft_status(client, admin_chat_id, produto_id, db_path)
        _send_shopee_suggestions_if_missing(
            client, admin_chat_id, produto_id, draft_mode=True, db_path=db_path
        )
        return produto_id

    comps = listar_comparativos(produto_id=produto_id, db_path=db_path)
    if comps and comps[0].get("ofertas"):
        generate_content_for_product(comps[0], output_dir=output_dir)
        generate_cards_for_product(comps[0], output_dir=output_dir)
    build_site_data(db_path=db_path, site_data_dir=site_data_dir)
    if edit_mode:
        client.send_text(admin_chat_id, "✅ Comparativo atualizado!")
    _send_product_preview(client, admin_chat_id, produto_id, db_path, output_dir)
    if not edit_mode:
        _send_shopee_suggestions_if_missing(
            client, admin_chat_id, produto_id, draft_mode=False, db_path=db_path
        )
    return produto_id


def _handle_admin_message(
    client: TelegramBotClient,
    msg: dict[str, Any],
    db_path: Path,
    output_dir: Path,
    site_data_dir: Path,
) -> None:
    chat_id = int(msg["chat"]["id"])
    user_id = int(msg["from"]["id"])
    text = (msg.get("text") or msg.get("caption") or "").strip()
    if not text:
        return

    first_line = text.splitlines()[0].strip()
    _log_bot(f"Comando/mensagem recebida: {first_line[:90]}")

    low = text.lower()
    if low.startswith("/start") or low.startswith("/ajuda"):
        help_msg = (
            "🤖 <b>Zé Buscador Casa — Painel Privado</b>\n\n"
            "<b>Comandos principais:</b>\n"
            "/novo [categoria] • /fechar • /cancelar — cadastrar produto 1 loja por vez\n"
            "/loja ... — cadastrar vitrine ou loja inteira em oferta\n"
            "/lojas • /editar_loja • /apagar_lojas — gerenciar campanhas de loja\n"
            "/cupons • /postar_cupom [CODIGO] • /postar_cupons [loja] • /apagar_cupons — cupons\n"
            "/link_cupom CODIGO URL [| Rótulo] — vincular link afiliado e rótulo\n"
            "/produtos • /editar • /apagar • /publicar &lt;slug&gt; — gerenciar produtos salvos\n"
            "/top [N] — prévia e postagem do Top maiores economias da semana\n"
            "/whatsapp [slug] — gerar texto pronto para copiar no WhatsApp\n"
            "/shopee &lt;busca&gt; • /shopee_extra &lt;busca&gt; — buscar produtos (comissão extra)\n"
            "/shopee_lojas [busca] • /shopee_campanhas [filtro] — lojas e campanhas Shopee API\n"
            "/buscar_shopee [slug] — sugerir oferta Shopee para um produto\n"
            "/atualizar — atualizar preços ao vivo\n"
            "/subir_site — publicar alterações no site agora (GitHub)\n"
            "/ciclo — atualizar preços + site + GitHub\n\n"
            "📌 <b>Exemplos prontos para copiar:</b>\n\n"
            "<b>1) Produto rápido (ML já puxa preço e acha na Shopee!):</b>\n"
            "<code>https://meli.la/SEU_LINK</code>\n\n"
            "<b>2) Produto completo (várias lojas):</b>\n"
            "<code>Categoria: Cozinha &amp; Eletroportáteis\n"
            "ML: https://meli.la/...\n"
            "Shopee: 265,10 | No Pix | https://s.shopee.com.br/...\n"
            "Magalu: 238,01 | No Pix | https://magazineluiza.onelink.me/...</code>\n\n"
            "<b>3) Loja inteira / vitrine sem cupom:</b>\n"
            "• Só <b>encaminhe o anúncio</b> da promoção e responda com seu <code>https://meli.la/...</code>!\n"
            "• Ou digite: <code>/loja Loja Oficial WAP | Até 40% OFF em aspiradores e airfryers | https://meli.la/SEU_LINK</code>\n\n"
            "<b>4) Vincular seu link a um cupom do ML:</b>\n"
            "Encaminhe os cupons do canal do ML e depois responda:\n"
            "<code>/link_cupom DESCONTOEXTRA https://meli.la/SEU_LINK</code>"
        )
        client.send_text(chat_id, help_msg)
        return

    if low.startswith("/meu_id"):
        client.send_text(chat_id, f"🆔 Seu ID numérico autorizado: <code>{user_id}</code>")
        return

    if low.startswith("/cupons"):
        parts = text.split(maxsplit=1)
        filtro = FILTER_ALIASES.get(parts[1].strip().lower(), parts[1].strip()) if len(parts) > 1 else None
        prontos = listar_cupons(
            marketplace=filtro,
            apenas_ativos=True,
            apenas_com_link=True,
            ocultar_expirados=True,
            db_path=db_path,
        )
        pendentes = listar_cupons(
            marketplace=filtro,
            apenas_ativos=True,
            apenas_pendentes=True,
            ocultar_expirados=True,
            db_path=db_path,
        )
        if not prontos and not pendentes:
            client.send_text(chat_id, "Nenhum cupom ativo salvo ainda. Encaminhe uma mensagem de cupom para mim!")
            return

        lines: list[str] = []
        if prontos:
            lines.append(f"✅ <b>Cupons prontos / no site ({len(prontos)}):</b>")
            for c in prontos[:15]:
                desc = f" — {html.escape(c['desconto_texto'])}" if c.get("desconto_texto") else ""
                tit = f" • <i>{html.escape(str(c['titulo']))}</i>" if c.get("titulo") else ""
                val_lbl = _format_coupon_validity_label(c.get("validade"))
                val = f" ({html.escape(val_lbl)})" if val_lbl else ""
                lines.append(
                    f"• <b>{html.escape(c['marketplace'])}</b>: <code>{html.escape(c['codigo'])}</code>{desc}{tit}{val}"
                )
            lines.append("")

        if pendentes:
            lines.append(f"⏳ <b>Pendentes de triagem / ocultos ({len(pendentes)}):</b>")
            for c in pendentes[:15]:
                desc = f" — {html.escape(c['desconto_texto'])}" if c.get("desconto_texto") else ""
                val_lbl = _format_coupon_validity_label(c.get("validade"))
                val = f" ({html.escape(val_lbl)})" if val_lbl else ""
                lines.append(
                    f"• <b>{html.escape(c['marketplace'])}</b>: <code>{html.escape(c['codigo'])}</code>{desc}{val}"
                )

        kb_rows: list[list[dict[str, str]]] = []
        if prontos:
            kb_rows.append(
                [
                    {"text": "🚀 Postar 1 cupom", "callback_data": "menu_pub_c"},
                    {"text": "📢 Postar resumo", "callback_data": "preview_coupons_all"},
                ]
            )
        if pendentes:
            kb_rows.append(
                [
                    {
                        "text": f"🔗 Triar pendentes ({len(pendentes)})",
                        "callback_data": "menu_pend_c",
                    }
                ]
            )
        kb_rows.append([{"text": "🗑 Desativar cupons", "callback_data": "menu_del_c"}])
        client.send_text(
            chat_id,
            "\n".join(lines).strip(),
            reply_markup={"inline_keyboard": kb_rows},
        )
        return

    if low.startswith("/link_cupom"):
        parts = text.split(maxsplit=2)
        if len(parts) < 3:
            client.send_text(
                chat_id,
                "Use: <code>/link_cupom CODIGO https://meli.la/... | Rótulo opcional</code>",
            )
            return
        codigo = parts[1].strip().upper()
        rest = parts[2].strip()
        titulo_opt: str | None = None
        if "|" in rest:
            left_part, right_part = rest.split("|", 1)
            rest = left_part.strip()
            titulo_opt = right_part.strip() or None
        m_url = re.search(r"https?://\S+", rest)
        if not m_url:
            client.send_text(chat_id, "⚠️ Informe uma URL válida junto com o código.")
            return
        url_final = m_url.group(0).rstrip(".,;)>]")
        if titulo_opt is None:
            after_url = (rest[: m_url.start()] + " " + rest[m_url.end() :]).strip(" -|:,")
            if after_url:
                titulo_opt = after_url[:80]

        shopee_converted = False
        if is_shopee_api_configured() and any(
            k in url_final.lower() for k in ("shopee", "shope.ee", "shp.ee", "bit.ly")
        ):
            conv = convert_shopee_url_to_affiliate(url_final)
            if conv:
                url_final = conv
                shopee_converted = True

        is_aff, reason = classify_affiliate_link(url_final)
        if not is_aff:
            client.send_text(
                chat_id,
                (
                    f"⚠️ <b>Link bloqueado ({html.escape(reason)}).</b>\n\n"
                    "No Mercado Livre, abra a página logado e gere seu link <code>https://meli.la/...</code> "
                    "na barra de afiliados antes de vincular ao cupom."
                ),
            )
            return

        updated = atualizar_link_cupom(
            codigo, url_final, titulo=titulo_opt, db_path=db_path
        )
        if updated == 0:
            client.send_text(
                chat_id,
                f"Cupom <code>{html.escape(codigo)}</code> não encontrado. Confira a lista em /cupons.",
            )
            return
        build_site_data(db_path=db_path, site_data_dir=site_data_dir)
        conv_note = " (convertido via Shopee API)" if shopee_converted else ""
        client.send_text(
            chat_id,
            f"✅ Link afiliado vinculado ao cupom <code>{html.escape(codigo)}</code>{conv_note}!",
        )
        cupom_obj = obter_cupom_por_codigo(codigo, db_path=db_path)
        if cupom_obj:
            _send_single_coupon_preview(client, chat_id, cupom_obj)
        return

    if re.match(r"^/postar_cupons(?:@\w+)?(?:\s|$)", low):
        parts = text.split(maxsplit=1)
        raw_arg = parts[1].strip().lower() if len(parts) > 1 else "todos"
        filtro = FILTER_ALIASES.get(raw_arg, None if raw_arg == "todos" else parts[1].strip())
        cupons = listar_cupons(
            marketplace=filtro,
            apenas_ativos=True,
            apenas_com_link=True,
            ocultar_expirados=True,
            db_path=db_path,
        )
        if not cupons:
            pend = listar_cupons(
                marketplace=filtro,
                apenas_ativos=True,
                apenas_pendentes=True,
                ocultar_expirados=True,
                db_path=db_path,
            )
            if pend:
                client.send_text(
                    chat_id,
                    f"Nenhum cupom pronto com link afiliado ainda ({len(pend)} pendente(s) em /cupons).",
                )
            else:
                client.send_text(chat_id, "Nenhum cupom ativo pronto para montar a postagem.")
            return
        digest = _format_coupons_digest(cupons, filtro_loja=filtro)
        cb_key = filtro or "todos"
        keyboard = {
            "inline_keyboard": [
                [
                    {
                        "text": f"🚀 Publicar cupons no {BRAND_HANDLE}",
                        "callback_data": f"pub_coupons:{cb_key[:32]}",
                    },
                    {"text": "❌ Cancelar", "callback_data": "cancel:coupons"},
                ],
                [
                    {
                        "text": "📲 Texto p/ WhatsApp",
                        "callback_data": f"wa_coupons:{cb_key[:32]}",
                    }
                ],
            ]
        }
        client.send_text(chat_id, digest, reply_markup=keyboard, disable_preview=True)
        return

    if re.match(r"^/postar_cupom(?:@\w+)?(?:\s|$)", low):
        parts = text.split(maxsplit=1)
        if len(parts) < 2 or not parts[1].strip():
            _send_publish_single_coupon_menu(client, chat_id, db_path)
            return
        codigo = parts[1].strip().upper()
        cp = obter_cupom_por_codigo(codigo, db_path=db_path)
        if not cp or not cp.get("ativo"):
            client.send_text(
                chat_id,
                f"Cupom <code>{html.escape(codigo)}</code> não encontrado ou inativo.",
            )
            return
        if not classify_affiliate_link(cp.get("link"), cp.get("marketplace"))[0]:
            _set_active_coupon_action({"cupom_id": int(cp["id"]), "mode": "link"}, db_path)
            client.send_text(
                chat_id,
                f"⚠️ O cupom <code>{html.escape(codigo)}</code> ainda está pendente sem seu link afiliado.\n"
                "Envie agora seu <code>https://meli.la/...</code> (opcional: <code>| Rótulo curto</code>).",
            )
            return
        _send_single_coupon_preview(client, chat_id, cp)
        return

    if low.startswith("/produtos"):
        comps = [c for c in listar_comparativos(db_path=db_path) if not c["is_exemplo"]]
        if not comps:
            client.send_text(chat_id, "Nenhum produto real cadastrado ainda.")
            return
        lines = [f"📦 <b>Produtos monitorados ({len(comps)}):</b>", ""]
        for comp in comps:
            sc = calcular_score_comparativo(comp)
            melhor = comp.get("melhor_oferta")
            if melhor:
                eff_m = float(
                    melhor["preco_final"]
                    if melhor.get("preco_final") is not None
                    else melhor["preco"]
                )
                cup_s = f" • cupom {melhor['cupom']}" if melhor.get("cupom") else ""
                best_txt = f"{format_brl(eff_m)} ({html.escape(melhor['marketplace'])}{html.escape(cup_s)})"
            else:
                best_txt = "sem ofertas"
            lines.append(
                f"• <code>{html.escape(comp['id'])}</code> — {best_txt} | Score <b>{sc['score']}/100</b>"
            )
        client.send_text(
            chat_id,
            "\n".join(lines),
            reply_markup={
                "inline_keyboard": [
                    [
                        {"text": "✏️ Editar produto", "callback_data": "menu_ed_p"},
                        {"text": "🗑 Apagar produto", "callback_data": "menu_del_p"},
                    ]
                ]
            },
        )
        return

    if low.startswith("/apagar_cupons") or low.startswith("/deletar_cupons"):
        _send_delete_coupons_menu(client, chat_id, db_path)
        return

    if re.match(r"^/(?:apagar_lojas|deletar_lojas|remover_lojas)\b", low):
        _send_delete_campaigns_menu(client, chat_id, db_path)
        return

    if re.match(r"^/(?:apagar|deletar|remover)(?:@\w+)?(?:\s|$)", low):
        _send_delete_products_menu(client, chat_id, db_path)
        return

    if low.startswith("/atualizar"):
        client.send_text(chat_id, "⏳ Verificando preços ao vivo dos links monitorados...")
        res = refresh_monitored_prices(
            force_record=False,
            db_path=db_path,
            output_dir=output_dir,
            site_data_dir=site_data_dir,
        )
        lines = [
            "🔄 <b>Atualização concluída</b>",
            f"• Links verificados: {res['verificados']}",
            f"• Registros salvos/atualizados: {len(res['atualizados'])}",
            f"• Quedas detectadas: {len(res['alertas_queda'])}",
        ]
        for q in res["alertas_queda"]:
            lines.append(
                f"📉 <b>{html.escape(q['nome'])}</b> ({html.escape(q['marketplace'])}): "
                f"{format_brl(q['preco_anterior'])} → <b>{format_brl(q['preco_novo'])}</b>"
            )
        lines.extend(_format_variacoes_manuais_lines(res.get("variacoes_manuais") or []))
        if res["erros"]:
            lines.append(f"⚠️ Erros: {len(res['erros'])}")
        client.send_text(chat_id, "\n".join(lines))
        return

    if low.startswith("/publicar"):
        parts = text.split(maxsplit=1)
        if len(parts) < 2:
            client.send_text(chat_id, "Use: <code>/publicar slug-do-produto</code>")
            return
        _send_product_preview(client, chat_id, parts[1].strip(), db_path, output_dir)
        return

    if re.match(r"^/(?:top|resumo|ranking)(?:@\w+)?(?:\s|$)", low):
        parts = text.split(maxsplit=1)
        n_items = 3
        if len(parts) > 1 and parts[1].strip().isdigit():
            n_items = max(1, min(8, int(parts[1].strip())))
        _send_top_preview(client, chat_id, n_items, db_path)
        return

    if re.match(r"^/whatsapp(?:@\w+)?(?:\s|$)", low):
        parts = text.split(maxsplit=1)
        if len(parts) < 2 or not parts[1].strip():
            comps = [c for c in listar_comparativos(db_path=db_path) if not c["is_exemplo"]]
            hint_slug = comps[0]["id"] if comps else "slug-do-produto"
            client.send_text(
                chat_id,
                (
                    "📲 Use: <code>/whatsapp &lt;slug&gt;</code> para receber o texto pronto para copiar no WhatsApp.\n"
                    f"Exemplo: <code>/whatsapp {html.escape(hint_slug)}</code>\n\n"
                    "💡 Você também pode tocar em <b>📲 Texto p/ WhatsApp</b> em qualquer prévia de produto, cupom, campanha ou Top."
                ),
            )
            return
        target_pid = parts[1].strip()
        comps = listar_comparativos(produto_id=target_pid, db_path=db_path)
        if not comps:
            client.send_text(
                chat_id,
                f"Produto <code>{html.escape(target_pid)}</code> não encontrado. Veja os IDs em /produtos.",
            )
            return
        wa_text = build_whatsapp_product_text(comps[0])
        client.send_text(chat_id, wa_text, parse_mode=None, disable_preview=True)
        return

    if re.match(r"^/(?:shopee_extra|extra)(?:@\w+)?(?:\s|$)", low):
        parts = text.split(maxsplit=1)
        if len(parts) < 2 or not parts[1].strip():
            client.send_text(
                chat_id,
                "Use: <code>/shopee_extra pote hermetico</code> (ou <code>/extra organizador cozinha</code>)",
            )
            return
        if not is_shopee_api_configured():
            client.send_text(
                chat_id,
                "⏳ Shopee Open API não configurada no arquivo <code>.env</code>.",
            )
            return
        query = parts[1].strip()
        try:
            items = search_shopee_extra_commission(query, limit=6)
        except Exception as exc:
            client.send_text(chat_id, f"❌ Erro na Shopee API: {html.escape(str(exc))}")
            return
        if not items:
            client.send_text(
                chat_id,
                f"Nenhum produto com comissão extra encontrado para <b>{html.escape(query)}</b>.",
            )
            return
        lines = [f"💸 <b>Shopee Comissão Extra — {html.escape(query)}</b>", ""]
        for it in items:
            link = html.escape(it.get("offer_link") or it.get("product_link") or "", quote=True)
            preco_range = _format_shopee_price_range(it.get("preco_min"), it.get("preco_max"))
            extra_pct = float(it.get("comissao_extra_pct") or 0.0)
            com_val = float(it.get("comissao_valor") or 0.0)
            extra_seg = f" ({extra_pct:.1f}% extra" + (f" ≈ {format_brl(com_val)}" if com_val > 0 else "") + ")" if extra_pct > 0 else (f" (≈ {format_brl(com_val)})" if com_val > 0 else "")
            shop_txt = f" • 🏪 {html.escape(it['shop_name'])}" if it.get("shop_name") else ""
            lines.append(f"• <b>{html.escape(it['nome'])}</b>")
            lines.append(
                f"  {preco_range} | ⭐ {it['nota']:.1f} | 🛒 {it['vendas']} vendas{shop_txt}"
            )
            lines.append(f"  💰 Comissão: <b>{it['comissao_pct']:.1f}%</b>{html.escape(extra_seg)}")
            if link:
                lines.append(f'  🔗 <a href="{link}">Link de afiliado pronto</a>')
            lines.append("")
        client.send_text(chat_id, "\n".join(lines), disable_preview=True)
        return

    if re.match(r"^/shopee_lojas(?:@\w+)?(?:\s|$)", low):
        parts = text.split(maxsplit=1)
        query = parts[1].strip() if len(parts) > 1 and parts[1].strip() else "cozinha"
        if not is_shopee_api_configured():
            client.send_text(
                chat_id,
                "⏳ Shopee Open API não configurada no arquivo <code>.env</code>.",
            )
            return
        try:
            shops = search_shopee_shops(query, limit=8)
        except Exception as exc:
            client.send_text(chat_id, f"❌ Erro na Shopee API: {html.escape(str(exc))}")
            return
        if not shops:
            client.send_text(
                chat_id,
                f"Nenhuma loja com comissão extra encontrada para <b>{html.escape(query)}</b>.",
            )
            return
        lines = [f"🏪 <b>Lojas Shopee com comissão turbinada — {html.escape(query)}</b>", ""]
        for sh in shops:
            badge = " ✅ Oficial" if sh.get("is_official") else ""
            cov = float(sh.get("cobertura_extra_pct") or 0.0)
            cov_txt = f" | Cobertura extra: {cov:.0f}%" if cov > 0 else ""
            link = html.escape(sh.get("offer_link") or sh.get("original_link") or "", quote=True)
            lines.append(f"• <b>{html.escape(sh['shop_name'])}</b>{badge}")
            lines.append(
                f"  💰 Comissão: <b>{sh['comissao_pct']:.1f}%</b>{cov_txt} | ⭐ {sh['nota']:.1f}"
            )
            if link:
                lines.append(f'  🔗 <a href="{link}">Abrir loja (link afiliado)</a>')
            lines.append("")
        client.send_text(chat_id, "\n".join(lines), disable_preview=True)
        return

    if re.match(r"^/shopee_campanhas(?:@\w+)?(?:\s|$)", low):
        parts = text.split(maxsplit=1)
        filtro = parts[1].strip() if len(parts) > 1 and parts[1].strip() else None
        if not is_shopee_api_configured():
            client.send_text(
                chat_id,
                "⏳ Shopee Open API não configurada no arquivo <code>.env</code>.",
            )
            return
        try:
            camps = list_shopee_campaigns(filtro=filtro, limit=15)
        except Exception as exc:
            client.send_text(chat_id, f"❌ Erro na Shopee API: {html.escape(str(exc))}")
            return
        if not camps:
            client.send_text(
                chat_id,
                f"Nenhuma campanha/categoria Shopee encontrada para <b>{html.escape(filtro or 'casa')}</b>.\n"
                "💡 Tente <code>/shopee_campanhas tudo</code>.",
            )
            return
        titulo = (
            f"🎯 <b>Campanhas/Categorias Shopee — {html.escape(filtro)}</b>"
            if filtro
            else "🎯 <b>Campanhas/Categorias Shopee (Casa &amp; Eletros)</b>"
        )
        lines = [titulo, ""]
        for cp in camps:
            tag = "🔥 Campanha" if cp.get("offer_type") == 1 else "📂 Categoria"
            link = html.escape(cp.get("offer_link") or cp.get("original_link") or "", quote=True)
            lines.append(
                f"• {tag}: <b>{html.escape(cp['offer_name'])}</b> — Comissão {cp['comissao_pct']:.1f}%"
            )
            if link:
                lines.append(f'  🔗 <a href="{link}">Link de afiliado pronto</a>')
        lines.append("\n💡 Use <code>/shopee_campanhas tudo</code> para ver todas as categorias.")
        client.send_text(chat_id, "\n".join(lines), disable_preview=True)
        return

    if re.match(r"^/shopee(?:@\w+)?(?:\s|$)", low):
        parts = text.split(maxsplit=1)
        if len(parts) < 2 or not parts[1].strip():
            client.send_text(chat_id, "Use: <code>/shopee air fryer mondial 4l</code>")
            return
        if not is_shopee_api_configured():
            client.send_text(
                chat_id,
                (
                    "⏳ <b>Shopee Open API ainda não configurada</b>\n\n"
                    "Assim que o suporte da Shopee liberar seu <b>App ID</b> e <b>App Secret</b>, "
                    "cole em <code>.env</code> (<code>SHOPEE_APP_ID</code> e <code>SHOPEE_APP_SECRET</code>) "
                    "que este comando já passa a buscar preço, comissão e link curto automático!"
                ),
            )
            return
        query = parts[1].strip()
        try:
            items = search_shopee_offers(query, limit=5)
        except Exception as exc:
            client.send_text(chat_id, f"❌ Erro na Shopee API: {html.escape(str(exc))}")
            return
        if not items:
            client.send_text(chat_id, f"Nenhuma oferta encontrada na Shopee para <b>{html.escape(query)}</b>.")
            return
        lines = [f"🛍 <b>Shopee API — {html.escape(query)}</b>", ""]
        for it in items:
            link = html.escape(it.get("offer_link") or it.get("product_link") or "", quote=True)
            preco_range = _format_shopee_price_range(it.get("preco_min"), it.get("preco_max"))
            extra_pct = float(it.get("comissao_extra_pct") or 0.0)
            com_val = float(it.get("comissao_valor") or 0.0)
            extra_seg = f" ({extra_pct:.1f}% extra" + (f" ≈ {format_brl(com_val)}" if com_val > 0 else "") + ")" if extra_pct > 0 else (f" (≈ {format_brl(com_val)})" if com_val > 0 else "")
            shop_txt = f" | 🏪 {html.escape(it['shop_name'])}" if it.get("shop_name") else ""
            lines.append(f"• <b>{html.escape(it['nome'])}</b>")
            lines.append(
                f"  {preco_range} | ⭐ {it['nota']:.1f} | 🛒 {it['vendas']} vendas{shop_txt}"
            )
            lines.append(f"  💰 Comissão: <b>{it['comissao_pct']:.1f}%</b>{html.escape(extra_seg)}")
            if link:
                lines.append(f'  🔗 <a href="{link}">Link de afiliado pronto</a>')
            lines.append("")
        client.send_text(chat_id, "\n".join(lines), disable_preview=True)
        return

    if low.startswith("/buscar_shopee"):
        if not is_shopee_api_configured():
            client.send_text(chat_id, "⏳ Shopee Open API não configurada no .env.")
            return
        parts = text.split(maxsplit=1)
        target_pid = parts[1].strip() if len(parts) > 1 and parts[1].strip() else None
        active_draft = _get_active_draft(db_path)
        is_draft = False
        if not target_pid and active_draft and active_draft.get("produto_id"):
            target_pid = str(active_draft["produto_id"])
            is_draft = True
        if not target_pid:
            comps = [c for c in listar_comparativos(db_path=db_path) if not c["is_exemplo"]]
            if comps:
                target_pid = str(comps[0]["id"])
        if not target_pid:
            client.send_text(chat_id, "Nenhum produto encontrado para buscar na Shopee.")
            return
        comps_target = listar_comparativos(produto_id=target_pid, db_path=db_path)
        if not comps_target:
            client.send_text(chat_id, f"Produto <code>{html.escape(target_pid)}</code> não encontrado.")
            return
        has_sh = any(o.get("marketplace") == "Shopee" for o in (comps_target[0].get("ofertas") or []))
        if has_sh:
            client.send_text(
                chat_id,
                f"⏳ Buscando opções na Shopee para substituir a oferta atual de <b>{html.escape(comps_target[0]['nome'])}</b>...",
            )
        else:
            client.send_text(
                chat_id,
                f"⏳ Buscando ofertas na Shopee para <b>{html.escape(comps_target[0]['nome'])}</b>...",
            )
        _send_shopee_suggestions_if_missing(
            client,
            chat_id,
            target_pid,
            draft_mode=is_draft,
            db_path=db_path,
            allow_replace=True,
        )
        return

    if low.startswith("/ciclo"):
        from src.pipeline import run_automation_cycle

        client.send_text(chat_id, "⏳ Executando ciclo completo (preços + site + GitHub)...")
        res = run_automation_cycle(
            force_record=False,
            notify_drops=False,
            git_push=True,
            db_path=db_path,
            output_dir=output_dir,
            site_data_dir=site_data_dir,
        )
        ref = res["refresh"]
        git_status = str(res.get("git_status", ""))
        lines = [
            "✅ <b>Ciclo concluído</b>",
            f"• Links verificados: {ref['verificados']}",
            f"• Atualizados/registrados: {len(ref['atualizados'])}",
            f"• Quedas: {len(ref['alertas_queda'])}",
            f"• Comparativos no site: {res['site_total']}",
            f"• Site no GitHub: {html.escape(git_status)}",
        ]
        lines.extend(_format_variacoes_manuais_lines(ref.get("variacoes_manuais") or []))
        if git_status == "publicado via git push":
            lines.append("\n🌐 O site no GitHub Pages atualiza no ar em ~30–60s.")
        client.send_text(chat_id, "\n".join(lines))
        return

    if low.startswith("/subir_site"):
        from src.pipeline import publish_site_to_github

        client.send_text(chat_id, "⏳ Atualizando arquivos do site e enviando para o GitHub...")
        res = publish_site_to_github(db_path=db_path, site_data_dir=site_data_dir)
        git_status = str(res.get("git_status", ""))
        lines = [
            "✅ <b>Publicação do site concluída</b>",
            f"• Comparativos no site: {res['site_total']}",
            f"• Site no GitHub: {html.escape(git_status)}",
        ]
        if git_status == "publicado via git push":
            lines.append("\n🌐 O site no GitHub Pages atualiza no ar em ~30–60s.")
        client.send_text(chat_id, "\n".join(lines))
        return

    if re.match(r"^/lojas\b", low):
        camps = listar_campanhas(apenas_ativos=True, db_path=db_path)
        if not camps:
            client.send_text(
                chat_id,
                (
                    "Nenhuma campanha de loja ativa ainda.\n\n"
                    "Exemplo de uso:\n"
                    "<code>/loja Loja Oficial WAP | Até 40% OFF em aspiradores e airfryers | https://meli.la/...</code>"
                ),
            )
            return
        lines = [f"🏪 <b>Lojas e campanhas ativas ({len(camps)}):</b>", ""]
        for c in camps[:15]:
            desc = f" — {html.escape(c['desconto_texto'])}" if c.get("desconto_texto") else ""
            cup = f" | Cupom: <code>{html.escape(c['cupom'])}</code>" if c.get("cupom") else ""
            lines.append(
                f"• <code>#{c['id']}</code> • <b>{html.escape(c['marketplace'])}</b>: {html.escape(c['titulo'])}{desc}{cup}"
            )
        lines.append("\n💡 Para editar: <code>/editar_loja ID | Texto: ...</code> (ou responda à prévia).")
        client.send_text(
            chat_id,
            "\n".join(lines),
            reply_markup={
                "inline_keyboard": [
                    [{"text": "🗑 Desativar campanhas", "callback_data": "menu_del_camp"}]
                ]
            },
        )
        return

    if re.match(r"^/(?:editar_loja|editar_campanha)\b", low):
        body = re.sub(r"^/(?:editar_loja|editar_campanha)(?:@\w+)?\b", "", text, flags=re.IGNORECASE).strip()
        if not body:
            camps = listar_campanhas(apenas_ativos=True, db_path=db_path)
            if not camps:
                client.send_text(chat_id, "Nenhuma campanha ativa para editar.")
                return
            lines = ["✏️ <b>Editar campanha de loja</b>", ""]
            for c in camps[:10]:
                lines.append(f"• <code>#{c['id']}</code> — {html.escape(c['titulo'])}")
            lines.extend(
                [
                    "",
                    "<b>Como usar:</b>",
                    "<code>/editar_loja 2 | Texto: Novo texto aqui...</code>",
                    "ou com vários campos:",
                    "<code>/editar_loja 2\nTítulo: Loja Oficial WAP\nDesconto: Até 40% OFF\nTexto: Linha 1\nLinha 2</code>",
                ]
            )
            client.send_text(chat_id, "\n".join(lines))
            return

        m_id = re.match(r"^#?(\d+)\s*(?:\||:|\r?\n|\s)\s*(.+)$", body, re.DOTALL)
        if m_id:
            target_cid = int(m_id.group(1))
            edit_body = m_id.group(2).strip()
        else:
            camps = listar_campanhas(apenas_ativos=True, db_path=db_path)
            if len(camps) == 1:
                target_cid = int(camps[0]["id"])
                edit_body = body
            elif not camps:
                client.send_text(chat_id, "Nenhuma campanha ativa encontrada.")
                return
            else:
                client.send_text(
                    chat_id,
                    "⚠️ Há mais de uma campanha ativa. Informe o ID, ex.: <code>/editar_loja 2 | Texto: ...</code> (veja os IDs em /lojas).",
                )
                return

        _apply_campaign_edit(client, chat_id, target_cid, edit_body, db_path, site_data_dir)
        return

    if re.match(r"^/(?:editar|editar_produto)(?:@\w+)?(?:\s|$)", low):
        body = re.sub(
            r"^/(?:editar|editar_produto)(?:@\w+)?\b",
            "",
            text,
            flags=re.IGNORECASE,
        ).strip()
        if not body:
            _send_edit_products_menu(client, chat_id, db_path)
            return

        m_edit = re.match(
            r"^([a-zA-Z0-9_-]+)(?:\s*\|\s*|\s*\r?\n\s*|\s+)(.+)$",
            body,
            re.DOTALL,
        )
        if m_edit:
            target_pid = m_edit.group(1).strip()
            edit_payload = m_edit.group(2).strip()
            if not listar_comparativos(produto_id=target_pid, db_path=db_path):
                client.send_text(
                    chat_id,
                    f"Produto <code>{html.escape(target_pid)}</code> não encontrado. Veja os IDs em /produtos.",
                )
                return
            _set_active_edit(None, db_path)
            _handle_quick_offer(
                client,
                chat_id,
                edit_payload,
                db_path,
                output_dir,
                site_data_dir,
                target_produto_id=target_pid,
                draft_mode=False,
                edit_mode=True,
            )
            return

        _send_product_edit_panel(client, chat_id, body.strip(), db_path)
        return

    if re.match(r"^/(?:loja|campanha)\b", low):
        parsed_camp = parse_store_campaign_message(text)
        if not parsed_camp.get("titulo") or not parsed_camp.get("link"):
            client.send_text(
                chat_id,
                (
                    "⚠️ <b>Informe pelo menos o título e o seu link de afiliado.</b>\n\n"
                    "<b>Exemplo:</b>\n"
                    "<code>/loja Loja Oficial WAP | Até 40% OFF em aspiradores e airfryers | https://meli.la/SEU_LINK</code>\n\n"
                    "<b>Com cupom e validade opcional:</b>\n"
                    "<code>/loja Casa &amp; Cozinha ML | Até 30% OFF | Cupom: DESCONTO30 | Até 01/01 | https://meli.la/SEU_LINK</code>"
                ),
            )
            return

        link_final = str(parsed_camp["link"])
        mkt_final = str(parsed_camp["marketplace"])

        if is_shopee_api_configured() and (
            mkt_final == "Shopee"
            or any(k in link_final.lower() for k in ("shopee", "shope.ee", "shp.ee", "bit.ly"))
        ):
            conv = convert_shopee_url_to_affiliate(link_final)
            if conv:
                link_final = conv
                mkt_final = "Shopee"

        is_aff, reason = classify_affiliate_link(link_final, mkt_final if mkt_final != "Loja" else None)
        if not is_aff:
            client.send_text(
                chat_id,
                (
                    f"⚠️ <b>Link recusado ({html.escape(reason)}).</b>\n\n"
                    "Links <code>bit.ly</code> ou sem tag pessoal não geram comissão.\n"
                    "Abra a página logado no marketplace, gere o seu <code>meli.la/...</code> (ou link afiliado da Shopee/Magalu) e envie novamente."
                ),
            )
            return

        cid = criar_campanha(
            marketplace=mkt_final,
            titulo=str(parsed_camp["titulo"]),
            link_afiliado=link_final,
            desconto_texto=parsed_camp.get("desconto_texto"),
            descricao=parsed_camp.get("descricao"),
            cupom=parsed_camp.get("cupom"),
            validade=parsed_camp.get("validade"),
            db_path=db_path,
        )
        build_site_data(db_path=db_path, site_data_dir=site_data_dir)
        camp = obter_campanha(cid, db_path=db_path)
        if camp:
            _send_campaign_preview(client, chat_id, camp, db_path=db_path)
        return

    if low.startswith("/novo"):
        parts = text.split(maxsplit=1)
        cat_arg = parts[1].strip() if len(parts) > 1 and parts[1].strip() else None
        _set_active_edit(None, db_path)
        _set_active_obs_edit(None, db_path)
        _set_active_coupon_action(None, db_path)
        _set_active_draft({"produto_id": None, "categoria": cat_arg}, db_path)
        cat_line = f"\n📂 Categoria padrão: <b>{html.escape(cat_arg)}</b>" if cat_arg else ""
        client.send_text(
            chat_id,
            (
                "🧩 <b>Modo montagem iniciado!</b>"
                + cat_line
                + "\n\nEnvie uma loja por mensagem:\n"
                "• ML: só o link <code>https://meli.la/...</code>\n"
                "• Shopee/Magalu: <code>265,10 | No Pix | https://...</code>\n\n"
                "Quando terminar, envie /fechar (ou clique no botão)."
            ),
        )
        return

    if low.startswith("/fechar"):
        _finalize_draft(client, chat_id, db_path, output_dir, site_data_dir)
        return

    if low.startswith("/cancelar"):
        had_draft = bool(_get_active_draft(db_path))
        had_edit = bool(_get_active_edit(db_path))
        had_obs = bool(_get_active_obs_edit(db_path))
        had_coupon = bool(_get_active_coupon_action(db_path))
        if had_draft:
            _set_active_draft(None, db_path)
        if had_edit:
            _set_active_edit(None, db_path)
        if had_obs:
            _set_active_obs_edit(None, db_path)
        if had_coupon:
            _set_active_coupon_action(None, db_path)
        active_count = sum((had_draft, had_edit, had_obs, had_coupon))
        if active_count > 1:
            client.send_text(chat_id, "❌ Ação em andamento encerrada.")
        elif had_draft:
            client.send_text(chat_id, "❌ Montagem cancelada.")
        elif had_edit:
            client.send_text(chat_id, "❌ Edição encerrada.")
        elif had_obs:
            client.send_text(chat_id, "❌ Edição de observação cancelada.")
        elif had_coupon:
            client.send_text(chat_id, "❌ Vínculo/edição de cupom cancelado.")
        else:
            client.send_text(chat_id, "Não havia nenhuma montagem, edição ou vínculo em andamento.")
        return

    # Mensagem livre ou encaminhada: 1) Reply a anúncio de loja pendente; 2) Reply a produto; 3) Rascunho ativo (/novo); 4) Cupom vs. Campanha vs. Produto
    pending_camp = _resolve_replied_pending_campaign(msg, db_path)
    if pending_camp:
        reply_mid, camp_draft = pending_camp
        m_url = re.search(r"https?://\S+", text)
        if m_url:
            url_final = m_url.group(0).rstrip(".,;)>]")
            mkt_pending = camp_draft.get("marketplace")
            if is_shopee_api_configured() and (
                mkt_pending == "Shopee"
                or any(k in url_final.lower() for k in ("shopee", "shope.ee", "shp.ee", "bit.ly"))
            ):
                conv = convert_shopee_url_to_affiliate(url_final)
                if conv:
                    url_final = conv
                    mkt_pending = "Shopee"

            inferred_mkt = detect_marketplace(url_final)
            mkt_check = inferred_mkt or (mkt_pending if mkt_pending != "Loja" else None)
            is_aff, reason = classify_affiliate_link(url_final, mkt_check)
            if not is_aff:
                client.send_text(
                    chat_id,
                    (
                        f"⚠️ <b>Link ainda inválido ({html.escape(reason)}).</b>\n\n"
                        "Gere seu <code>meli.la/...</code> logado no marketplace e responda novamente à mensagem anterior."
                    ),
                )
                return

            titulo_final = str(camp_draft.get("titulo") or "Campanha em oferta")
            desconto_final = camp_draft.get("desconto_texto")
            m_t = re.search(r"^(?:t[ií]tulo|titulo)\s*:\s*(.+)$", text, re.IGNORECASE | re.MULTILINE)
            if m_t:
                titulo_final = m_t.group(1).strip()
            m_d = re.search(r"^desconto\s*:\s*(.+)$", text, re.IGNORECASE | re.MULTILINE)
            if m_d:
                desconto_final = m_d.group(1).strip()

            mkt_final = inferred_mkt or mkt_pending or "Loja"
            cid = criar_campanha(
                marketplace=mkt_final,
                titulo=titulo_final,
                link_afiliado=url_final,
                desconto_texto=desconto_final,
                descricao=camp_draft.get("descricao"),
                validade=camp_draft.get("validade"),
                db_path=db_path,
            )
            _delete_pending_campaign(reply_mid, db_path)
            build_site_data(db_path=db_path, site_data_dir=site_data_dir)
            camp = obter_campanha(cid, db_path=db_path)
            if camp:
                _send_campaign_preview(client, chat_id, camp, db_path=db_path)
            return

    replied_camp_id = _resolve_replied_campaign_id(msg, db_path)
    if replied_camp_id is not None:
        _apply_campaign_edit(client, chat_id, replied_camp_id, text, db_path, site_data_dir)
        return

    replied_pid = _resolve_replied_produto_id(msg, db_path)
    quick = parse_quick_offer_message(text)
    if replied_pid and (
        quick["ofertas"]
        or any(quick[k] is not None for k in ("nome", "categoria", "marca", "destaque", "notas", "imagem_url"))
    ):
        _handle_quick_offer(
            client,
            chat_id,
            text,
            db_path,
            output_dir,
            site_data_dir,
            target_produto_id=replied_pid,
            draft_mode=False,
        )
        return

    active_coupon = _get_active_coupon_action(db_path)
    if active_coupon and not text.startswith("/"):
        cid_cp = int(active_coupon["cupom_id"])
        mode_cp = str(active_coupon.get("mode") or "link")
        cp_obj = obter_cupom(cid_cp, db_path=db_path)
        if not cp_obj:
            _set_active_coupon_action(None, db_path)
            client.send_text(chat_id, "Cupom não encontrado. Use /cupons.")
            return

        if mode_cp == "label":
            raw_lbl = text.strip()
            new_lbl = "" if raw_lbl.lower() in {"-", "limpar", "remover", "nenhum"} else raw_lbl[:80]
            atualizar_cupom_por_id(cid_cp, titulo=new_lbl, db_path=db_path)
            _set_active_coupon_action(None, db_path)
            build_site_data(db_path=db_path, site_data_dir=site_data_dir)
            updated_cp = obter_cupom(cid_cp, db_path=db_path)
            client.send_text(chat_id, "✅ Rótulo do cupom atualizado!")
            if updated_cp:
                _send_single_coupon_preview(client, chat_id, updated_cp)
            return

        if mode_cp == "validity":
            raw_val = text.strip()
            if raw_val.lower() in {"-", "limpar", "remover", "nenhum", "nenhuma"}:
                atualizar_cupom_por_id(cid_cp, validade="", expira_em="", db_path=db_path)
                _set_active_coupon_action(None, db_path)
                build_site_data(db_path=db_path, site_data_dir=site_data_dir)
                updated_cp = obter_cupom(cid_cp, db_path=db_path)
                client.send_text(chat_id, "🧹 Validade do cupom removida!")
                if updated_cp:
                    _send_single_coupon_preview(client, chat_id, updated_cp)
                return

            val_txt, exp_iso = parse_coupon_validity_input(raw_val)
            if not val_txt:
                client.send_text(
                    chat_id,
                    (
                        "⚠️ Não entendi essa data. Envie por exemplo:\n"
                        "• <code>31/12</code>\n"
                        "• <code>hoje</code>\n"
                        "• <code>mês de dezembro</code>\n"
                        "• <code>limpar</code> (para remover) ou /cancelar"
                    ),
                )
                return

            atualizar_cupom_por_id(
                cid_cp,
                validade=val_txt,
                expira_em=exp_iso or "",
                db_path=db_path,
            )
            _set_active_coupon_action(None, db_path)
            build_site_data(db_path=db_path, site_data_dir=site_data_dir)
            updated_cp = obter_cupom(cid_cp, db_path=db_path)
            val_lbl = _format_coupon_validity_label(val_txt) or val_txt
            client.send_text(
                chat_id,
                f"✅ Validade atualizada: <b>{html.escape(val_lbl)}</b>",
            )
            if updated_cp:
                _send_single_coupon_preview(client, chat_id, updated_cp)
            return

        m_url = re.search(r"https?://\S+", text)
        if not m_url:
            client.send_text(
                chat_id,
                f"⚠️ Cole um link válido para o cupom <code>{html.escape(cp_obj['codigo'])}</code> (ou envie /cancelar).",
            )
            return
        url_final = m_url.group(0).rstrip(".,;)>]")
        titulo_opt: str | None = None
        if "|" in text:
            left_p, right_p = text.split("|", 1)
            if m_url.group(0) in left_p and right_p.strip():
                titulo_opt = right_p.strip()[:80]
            elif m_url.group(0) in right_p and left_p.strip():
                titulo_opt = left_p.strip()[:80]
        else:
            after_url = (text[: m_url.start()] + " " + text[m_url.end() :]).strip(" -|:,")
            if after_url:
                titulo_opt = after_url[:80]

        if is_shopee_api_configured() and (
            cp_obj.get("marketplace") == "Shopee"
            or any(k in url_final.lower() for k in ("shopee", "shope.ee", "shp.ee", "bit.ly"))
        ):
            conv = convert_shopee_url_to_affiliate(url_final)
            if conv:
                url_final = conv

        is_aff, reason = classify_affiliate_link(url_final, cp_obj.get("marketplace"))
        if not is_aff:
            client.send_text(
                chat_id,
                (
                    f"⚠️ <b>Link bloqueado ({html.escape(reason)}).</b>\n\n"
                    f"Gere seu link afiliado (<code>meli.la/...</code>) para <code>{html.escape(cp_obj['codigo'])}</code> "
                    "e envie novamente (ou /cancelar)."
                ),
            )
            return

        atualizar_cupom_por_id(cid_cp, link=url_final, titulo=titulo_opt, db_path=db_path)
        _set_active_coupon_action(None, db_path)
        build_site_data(db_path=db_path, site_data_dir=site_data_dir)
        updated_cp = obter_cupom(cid_cp, db_path=db_path)
        client.send_text(
            chat_id,
            f"✅ Cupom <code>{html.escape(cp_obj['codigo'])}</code> vinculado e liberado para o site!",
        )
        if updated_cp:
            _send_single_coupon_preview(client, chat_id, updated_cp)
        return

    active_obs = _get_active_obs_edit(db_path)
    if active_obs and not text.startswith("/"):
        comps_obs = listar_comparativos(produto_id=active_obs, db_path=db_path)
        if not comps_obs:
            _set_active_obs_edit(None, db_path)
            client.send_text(
                chat_id,
                f"Produto <code>{html.escape(active_obs)}</code> não encontrado.",
            )
            return
        comp_obs = comps_obs[0]
        cleaned = re.sub(
            r"^(?:obs|observa[cç][aã]o|notas)\s*:\s*",
            "",
            text.strip(),
            flags=re.IGNORECASE,
        ).strip()
        is_clear = cleaned.lower() in {"-", "limpar", "remover", "nenhum", "nenhuma", ""}
        notas_new = "" if is_clear else cleaned[:180]
        upsert_produto(
            produto_id=comp_obs["id"],
            nome=comp_obs["nome"],
            categoria=comp_obs["categoria"],
            marca=comp_obs.get("marca"),
            destaque=comp_obs.get("destaque"),
            imagem_url=comp_obs.get("imagem_url"),
            notas=notas_new,
            is_exemplo=bool(comp_obs.get("is_exemplo")),
            db_path=db_path,
        )
        _set_active_obs_edit(None, db_path)
        comps_upd = listar_comparativos(produto_id=comp_obs["id"], db_path=db_path)
        if comps_upd and comps_upd[0].get("ofertas"):
            generate_content_for_product(comps_upd[0], output_dir=output_dir)
            generate_cards_for_product(comps_upd[0], output_dir=output_dir)
        build_site_data(db_path=db_path, site_data_dir=site_data_dir)
        client.send_text(
            chat_id,
            "🧹 Observação removida!" if is_clear else "✅ Observação atualizada!",
        )
        _send_product_preview(client, chat_id, comp_obs["id"], db_path, output_dir)
        return

    active_edit = _get_active_edit(db_path)
    if active_edit and (
        quick["ofertas"]
        or any(quick[k] is not None for k in ("nome", "categoria", "marca", "destaque", "notas", "imagem_url"))
    ):
        _set_active_edit(None, db_path)
        _handle_quick_offer(
            client,
            chat_id,
            text,
            db_path,
            output_dir,
            site_data_dir,
            target_produto_id=active_edit,
            draft_mode=False,
            edit_mode=True,
        )
        return

    active_draft = _get_active_draft(db_path)
    if active_draft is not None and quick["ofertas"]:
        _handle_quick_offer(
            client,
            chat_id,
            text,
            db_path,
            output_dir,
            site_data_dir,
            target_produto_id=active_draft.get("produto_id"),
            draft_mode=True,
            draft_categoria=active_draft.get("categoria"),
        )
        return

    origem = _extract_forward_origin(msg)
    distinct_stores = {o["marketplace"] for o in quick["ofertas"] if o["marketplace"]}
    looks_like_product_intake = bool(quick["nome"] or len(distinct_stores) >= 2 or "categoria:" in low)

    coupons = parse_forwarded_coupons(text, origem=origem)
    if coupons and not looks_like_product_intake:
        saved_ok: list[dict[str, Any]] = []
        saved_blocked: list[dict[str, Any]] = []
        shopee_api_on = is_shopee_api_configured()

        for cp in coupons:
            raw_link = cp.get("link")
            link_to_save: str | None = raw_link
            obs: str | None = None
            shopee_converted = False
            blocked_reason: str | None = None

            if raw_link:
                if shopee_api_on and (
                    cp["marketplace"] == "Shopee"
                    or any(k in raw_link.lower() for k in ("shopee", "shope.ee", "shp.ee", "bit.ly"))
                ):
                    conv = convert_shopee_url_to_affiliate(raw_link)
                    if conv:
                        link_to_save = conv
                        shopee_converted = True

                is_aff, reason = classify_affiliate_link(link_to_save, cp["marketplace"])
                if not is_aff:
                    link_to_save = None
                    obs = f"LINK_ORIGEM: {raw_link}"
                    blocked_reason = reason

            cid_saved = upsert_cupom(
                marketplace=cp["marketplace"],
                codigo=cp["codigo"],
                desconto_texto=cp.get("desconto_texto"),
                compra_minima=cp.get("compra_minima"),
                desconto_maximo=cp.get("desconto_maximo"),
                validade=cp.get("validade"),
                link=link_to_save,
                origem=cp.get("origem"),
                observacoes=obs,
                titulo=cp.get("titulo"),
                expira_em=cp.get("expira_em"),
                db_path=db_path,
            )
            saved_row = obter_cupom(cid_saved, db_path=db_path) or {}
            has_valid_link = bool(
                saved_row.get("link")
                and classify_affiliate_link(saved_row.get("link"), saved_row.get("marketplace"))[0]
            )
            entry = {
                **cp,
                "id": cid_saved,
                "link_final": saved_row.get("link") or link_to_save,
                "raw_link": raw_link,
                "shopee_converted": shopee_converted,
                "blocked_reason": blocked_reason,
            }
            if has_valid_link:
                saved_ok.append(entry)
            else:
                saved_blocked.append(entry)

        build_site_data(db_path=db_path, site_data_dir=site_data_dir)
        if saved_ok:
            lines = [f"✅ <b>{len(saved_ok)} cupom(ns) pronto(s) para postar e no site:</b>", ""]
            for cp in saved_ok:
                desc = f" ({html.escape(cp['desconto_texto'])})" if cp.get("desconto_texto") else ""
                tag = " • ✅ <i>Link Shopee convertido!</i>" if cp.get("shopee_converted") else ""
                lines.append(
                    f"• <b>{html.escape(cp['marketplace'])}</b>: <code>{html.escape(cp['codigo'])}</code>{desc}{tag}"
                )
            lines.append("\n💡 Use /postar_cupom ou /postar_cupons para publicar no canal.")
            client.send_text(chat_id, "\n".join(lines), disable_preview=True)

        if saved_blocked:
            _send_pending_coupons_triage(client, chat_id, saved_blocked)
        return

    if not looks_like_product_intake:
        fwd_camp = parse_forwarded_campaign_message(text, origem=origem)
        if fwd_camp:
            _handle_forwarded_campaign(client, chat_id, fwd_camp, db_path, site_data_dir)
            return

    if quick["ofertas"]:
        _handle_quick_offer(client, chat_id, text, db_path, output_dir, site_data_dir)
        return

    client.send_text(
        chat_id,
        "Não identifiquei cupons nem links de produto nessa mensagem. Envie /ajuda para ver os formatos.",
    )


def _handle_callback(
    client: TelegramBotClient,
    cb: dict[str, Any],
    db_path: Path,
    output_dir: Path,
    site_data_dir: Path,
) -> None:
    cb_id = str(cb["id"])
    data = str(cb.get("data") or "")
    msg = cb.get("message") or {}
    chat_id = int(msg["chat"]["id"])
    message_id = int(msg["message_id"])

    if data == "menu_del_p":
        client.answer_callback(cb_id)
        _send_delete_products_menu(client, chat_id, db_path)
        return

    if data == "menu_ed_p":
        client.answer_callback(cb_id)
        _send_edit_products_menu(client, chat_id, db_path)
        return

    if data.startswith("ed_obs:"):
        pid = data.split(":", 1)[1]
        comps = listar_comparativos(produto_id=pid, db_path=db_path)
        if not comps:
            client.answer_callback(cb_id, "Produto não encontrado.")
            return
        comp = comps[0]
        _set_active_edit(None, db_path)
        _set_active_draft(None, db_path)
        _set_active_coupon_action(None, db_path)
        _set_active_obs_edit(pid, db_path)
        client.answer_callback(cb_id)
        obs_atual = str(comp.get("notas") or "").strip()
        atual_txt = f"\nAtual: <i>{html.escape(obs_atual)}</i>\n" if obs_atual else "\nAtual: <i>nenhuma</i>\n"
        client.send_text(
            chat_id,
            (
                f"📌 <b>Editar observação de:</b> {html.escape(comp['nome'])}"
                f"{atual_txt}\n"
                "Envie agora o texto da observação direto (ex.: <code>Preço válido para 220V</code>).\n"
                "• Para remover, envie <code>limpar</code>\n"
                "• Para cancelar, envie /cancelar"
            ),
        )
        return

    if data == "push_site":
        from src.pipeline import publish_site_to_github

        client.answer_callback(cb_id, "Publicando site no GitHub...")
        client.send_text(chat_id, "⏳ Atualizando arquivos do site e enviando para o GitHub...")
        try:
            res = publish_site_to_github(db_path=db_path, site_data_dir=site_data_dir)
            git_status = str(res.get("git_status", ""))
            lines = [
                "✅ <b>Publicação do site concluída</b>",
                f"• Comparativos no site: {res['site_total']}",
                f"• Site no GitHub: {html.escape(git_status)}",
            ]
            if git_status == "publicado via git push":
                lines.append("\n🌐 O site no GitHub Pages atualiza no ar em ~30–60s.")
            client.send_text(chat_id, "\n".join(lines))
        except Exception as exc:
            client.send_text(
                chat_id,
                f"❌ Falha ao atualizar o site no GitHub: {html.escape(str(exc))}",
            )
        return

    if data.startswith("ed_p:"):
        pid = data.split(":", 1)[1]
        client.answer_callback(cb_id)
        _send_product_edit_panel(client, chat_id, pid, db_path)
        return

    if data.startswith("menu_cp_p:"):
        pid = data.split(":", 1)[1]
        client.answer_callback(cb_id)
        _send_link_coupon_to_product_menu(client, chat_id, pid, db_path)
        return

    if data.startswith("lk_of_c:"):
        parts = data.split(":")
        if len(parts) != 3:
            client.answer_callback(cb_id, "Seleção inválida.")
            return
        try:
            oid = int(parts[1])
            cid = int(parts[2])
        except ValueError:
            client.answer_callback(cb_id, "Parâmetros inválidos.")
            return
        cp = obter_cupom(cid, db_path=db_path)
        if not cp or not cp.get("ativo"):
            client.answer_callback(cb_id, "Cupom não encontrado ou inativo.")
            return
        updated_of = atualizar_cupom_oferta(oid, str(cp["codigo"]), db_path=db_path)
        if not updated_of:
            client.answer_callback(cb_id, "Oferta não encontrada ou inativa.")
            return
        pid = str(updated_of["produto_id"])
        if _get_active_edit(db_path) == pid:
            _set_active_edit(None, db_path)
        if _get_active_obs_edit(db_path) == pid:
            _set_active_obs_edit(None, db_path)
        client.clear_buttons(chat_id, message_id)
        comps = listar_comparativos(produto_id=pid, db_path=db_path)
        if comps and comps[0].get("ofertas"):
            generate_content_for_product(comps[0], output_dir=output_dir)
            generate_cards_for_product(comps[0], output_dir=output_dir)
        build_site_data(db_path=db_path, site_data_dir=site_data_dir)
        calc = calculate_coupon_discount(float(updated_of["preco"]), cp)
        client.answer_callback(cb_id, f"Cupom {cp['codigo']} vinculado!")
        if calc["aplicavel"]:
            client.send_text(
                chat_id,
                (
                    f"🎟 Cupom <code>{html.escape(str(cp['codigo']))}</code> vinculado à oferta da loja "
                    f"<b>{html.escape(str(updated_of['marketplace']))}</b>!\n"
                    f"💰 Preço estimado com cupom: <b>{format_brl(calc['preco_com_cupom'])}</b> "
                    f"(cheio {format_brl(updated_of['preco'])})"
                ),
            )
        else:
            motivo = calc.get("motivo_nao_aplicavel") or "regra da loja"
            client.send_text(
                chat_id,
                (
                    f"🎟 Cupom <code>{html.escape(str(cp['codigo']))}</code> vinculado à loja "
                    f"<b>{html.escape(str(updated_of['marketplace']))}</b>, mas não aplicável ao preço atual ({html.escape(str(motivo))})."
                ),
            )
        _send_product_preview(client, chat_id, pid, db_path, output_dir)
        return

    if data.startswith("rm_of_c:"):
        raw_oid = data.split(":", 1)[1]
        try:
            oid = int(raw_oid)
        except ValueError:
            client.answer_callback(cb_id, "Oferta inválida.")
            return
        updated_of = atualizar_cupom_oferta(oid, None, db_path=db_path)
        client.clear_buttons(chat_id, message_id)
        if not updated_of:
            client.answer_callback(cb_id, "Oferta não encontrada.")
            return
        pid = str(updated_of["produto_id"])
        comps = listar_comparativos(produto_id=pid, db_path=db_path)
        if comps and comps[0].get("ofertas"):
            generate_content_for_product(comps[0], output_dir=output_dir)
            generate_cards_for_product(comps[0], output_dir=output_dir)
        build_site_data(db_path=db_path, site_data_dir=site_data_dir)
        client.answer_callback(cb_id, "Cupom removido da oferta!")
        client.send_text(
            chat_id,
            f"🧹 Cupom removido da loja <b>{html.escape(str(updated_of['marketplace']))}</b>.",
        )
        _send_product_edit_panel(client, chat_id, pid, db_path)
        return

    if data.startswith("ed_done:"):
        pid = data.split(":", 1)[1]
        if _get_active_edit(db_path) == pid:
            _set_active_edit(None, db_path)
        if _get_active_obs_edit(db_path) == pid:
            _set_active_obs_edit(None, db_path)
        client.clear_buttons(chat_id, message_id)
        comps = listar_comparativos(produto_id=pid, db_path=db_path)
        if comps and comps[0].get("ofertas"):
            generate_content_for_product(comps[0], output_dir=output_dir)
            generate_cards_for_product(comps[0], output_dir=output_dir)
        build_site_data(db_path=db_path, site_data_dir=site_data_dir)
        client.answer_callback(cb_id, "Edição concluída!")
        _send_product_preview(client, chat_id, pid, db_path, output_dir)
        return

    if data.startswith("rm_of:"):
        raw_oid = data.split(":", 1)[1]
        try:
            oid = int(raw_oid)
        except ValueError:
            client.answer_callback(cb_id, "Oferta inválida.")
            return
        removed_of = desativar_oferta_por_id(
            oid, limpar_historico_hoje=True, db_path=db_path
        )
        client.clear_buttons(chat_id, message_id)
        if not removed_of:
            client.answer_callback(cb_id, "Oferta já removida.")
            return
        pid = str(removed_of["produto_id"])
        comps = listar_comparativos(produto_id=pid, db_path=db_path)
        if comps and comps[0].get("ofertas"):
            generate_content_for_product(comps[0], output_dir=output_dir)
            generate_cards_for_product(comps[0], output_dir=output_dir)
        build_site_data(db_path=db_path, site_data_dir=site_data_dir)
        client.answer_callback(cb_id, f"{removed_of['marketplace']} removida!")
        client.send_text(
            chat_id,
            f"🗑 Oferta <b>{html.escape(str(removed_of['marketplace']))}</b> ({format_brl(removed_of['preco'])}) removida.",
        )
        _send_product_edit_panel(client, chat_id, pid, db_path)
        return

    if data.startswith("ed_sh:"):
        pid = data.split(":", 1)[1]
        client.answer_callback(cb_id, "Buscando na Shopee...")
        _send_shopee_suggestions_if_missing(
            client, chat_id, pid, draft_mode=False, db_path=db_path, allow_replace=True
        )
        return

    if data.startswith("ed_img:"):
        pid = data.split(":", 1)[1]
        comps = listar_comparativos(produto_id=pid, db_path=db_path)
        if not comps:
            client.answer_callback(cb_id, "Produto não encontrado.")
            return
        comp = comps[0]
        ofertas = comp.get("ofertas") or []
        prio = {"Mercado Livre": 0, "Shopee": 1, "Magalu": 2, "Amazon": 3}
        ofertas_ord = sorted(ofertas, key=lambda o: prio.get(str(o.get("marketplace")), 9))
        nova_img: str | None = None
        for of in ofertas_ord:
            meta = extract_link_metadata(str(of["link_afiliado"]))
            if meta.get("imagem_url"):
                nova_img = str(meta["imagem_url"])
                break
        if not nova_img:
            client.answer_callback(cb_id, "Foto não encontrada nos links.")
            client.send_text(
                chat_id,
                "⚠️ Não encontrei foto nos links cadastrados. Envie manualmente:\n<code>Imagem: https://...</code>",
            )
            return
        atualizar_imagem_produto(pid, nova_img, db_path=db_path)
        if _get_active_edit(db_path) == pid:
            _set_active_edit(None, db_path)
        if _get_active_obs_edit(db_path) == pid:
            _set_active_obs_edit(None, db_path)
        client.clear_buttons(chat_id, message_id)
        comps = listar_comparativos(produto_id=pid, db_path=db_path)
        if comps and comps[0].get("ofertas"):
            generate_content_for_product(comps[0], output_dir=output_dir)
            generate_cards_for_product(comps[0], output_dir=output_dir)
        build_site_data(db_path=db_path, site_data_dir=site_data_dir)
        client.answer_callback(cb_id, "Foto atualizada!")
        client.send_text(chat_id, "🖼 Foto do produto atualizada!")
        _send_product_preview(client, chat_id, pid, db_path, output_dir)
        return

    if data == "menu_del_c":
        client.answer_callback(cb_id)
        _send_delete_coupons_menu(client, chat_id, db_path)
        return

    if data == "menu_pub_c":
        client.answer_callback(cb_id)
        _send_publish_single_coupon_menu(client, chat_id, db_path)
        return

    if data == "menu_pend_c":
        client.answer_callback(cb_id)
        pendentes = listar_cupons(
            apenas_ativos=True,
            apenas_pendentes=True,
            ocultar_expirados=True,
            db_path=db_path,
        )
        _send_pending_coupons_triage(client, chat_id, pendentes)
        return

    if data == "preview_coupons_all":
        client.answer_callback(cb_id)
        cupons = listar_cupons(
            apenas_ativos=True,
            apenas_com_link=True,
            ocultar_expirados=True,
            db_path=db_path,
        )
        if not cupons:
            client.send_text(chat_id, "Nenhum cupom ativo pronto para postar.")
            return
        digest = _format_coupons_digest(cupons)
        client.send_text(
            chat_id,
            digest,
            reply_markup={
                "inline_keyboard": [
                    [
                        {
                            "text": f"🚀 Publicar cupons no {BRAND_HANDLE}",
                            "callback_data": "pub_coupons:todos",
                        },
                        {"text": "❌ Cancelar", "callback_data": "cancel:coupons"},
                    ],
                    [
                        {
                            "text": "📲 Texto p/ WhatsApp",
                            "callback_data": "wa_coupons:todos",
                        }
                    ],
                ]
            },
            disable_preview=True,
        )
        return

    if data.startswith("lk_c:"):
        raw_cid = data.split(":", 1)[1]
        try:
            cid = int(raw_cid)
        except ValueError:
            client.answer_callback(cb_id, "Cupom inválido.")
            return
        cp = obter_cupom(cid, db_path=db_path)
        if not cp:
            client.answer_callback(cb_id, "Cupom não encontrado.")
            return
        _set_active_edit(None, db_path)
        _set_active_obs_edit(None, db_path)
        _set_active_draft(None, db_path)
        _set_active_coupon_action({"cupom_id": cid, "mode": "link"}, db_path)
        client.answer_callback(cb_id)
        obs = str(cp.get("observacoes") or "")
        raw_link = obs.replace("LINK_ORIGEM:", "", 1).strip() if obs.startswith("LINK_ORIGEM:") else ""
        open_hint = (
            f'\n🔗 <a href="{html.escape(raw_link, quote=True)}">Abrir lista original</a>\n'
            if raw_link
            else ""
        )
        client.send_text(
            chat_id,
            (
                f"🔗 <b>Vincular cupom <code>{html.escape(cp['codigo'])}</code></b>"
                f"{open_hint}\n"
                "Envie agora o seu link afiliado (ex.: <code>https://meli.la/...</code>).\n"
                "💡 Opcional: adicione um rótulo curto após <code>|</code>, ex.:\n"
                "<code>https://meli.la/SEU_LINK | Casa e Eletroportáteis</code>"
            ),
            disable_preview=True,
        )
        return

    if data.startswith("ed_c_val:"):
        raw_cid = data.split(":", 1)[1]
        try:
            cid = int(raw_cid)
        except ValueError:
            client.answer_callback(cb_id, "Cupom inválido.")
            return
        cp = obter_cupom(cid, db_path=db_path)
        if not cp:
            client.answer_callback(cb_id, "Cupom não encontrado.")
            return
        _set_active_edit(None, db_path)
        _set_active_obs_edit(None, db_path)
        _set_active_draft(None, db_path)
        _set_active_coupon_action({"cupom_id": cid, "mode": "validity"}, db_path)
        client.answer_callback(cb_id)
        atual_raw = _format_coupon_validity_label(cp.get("validade"))
        atual = f"\nAtual: <i>{html.escape(atual_raw)}</i>" if atual_raw else "\nAtual: <i>nenhuma</i>"
        client.send_text(
            chat_id,
            (
                f"📅 <b>Validade para cupom <code>{html.escape(cp['codigo'])}</code></b>{atual}\n\n"
                "Envie a data de validade:\n"
                "• <code>31/12</code> ou <code>15/01/2027</code>\n"
                "• <code>hoje</code>\n"
                "• <code>mês de dezembro</code>\n"
                "• <code>limpar</code> (para remover) ou /cancelar"
            ),
        )
        return

    if data.startswith("ed_c:"):
        raw_cid = data.split(":", 1)[1]
        try:
            cid = int(raw_cid)
        except ValueError:
            client.answer_callback(cb_id, "Cupom inválido.")
            return
        cp = obter_cupom(cid, db_path=db_path)
        if not cp:
            client.answer_callback(cb_id, "Cupom não encontrado.")
            return
        _set_active_edit(None, db_path)
        _set_active_obs_edit(None, db_path)
        _set_active_draft(None, db_path)
        _set_active_coupon_action({"cupom_id": cid, "mode": "label"}, db_path)
        client.answer_callback(cb_id)
        atual = f"\nAtual: <i>{html.escape(str(cp['titulo']))}</i>" if cp.get("titulo") else ""
        client.send_text(
            chat_id,
            (
                f"✏️ <b>Rótulo para cupom <code>{html.escape(cp['codigo'])}</code></b>{atual}\n\n"
                "Envie o texto curto (ex.: <code>Eletros selecionados</code> ou <code>Assinantes Meli+</code>), "
                "ou envie <code>limpar</code> para remover."
            ),
        )
        return

    if data.startswith("prev_c:"):
        raw_cid = data.split(":", 1)[1]
        try:
            cid = int(raw_cid)
        except ValueError:
            client.answer_callback(cb_id, "Cupom inválido.")
            return
        cp = obter_cupom(cid, db_path=db_path)
        if not cp or not cp.get("ativo"):
            client.answer_callback(cb_id, "Cupom não encontrado.")
            return
        client.answer_callback(cb_id)
        _send_single_coupon_preview(client, chat_id, cp)
        return

    if data.startswith("wa_p:"):
        pid = data.split(":", 1)[1]
        comps = listar_comparativos(produto_id=pid, db_path=db_path)
        if not comps:
            client.answer_callback(cb_id, "Produto não encontrado.")
            return
        client.answer_callback(cb_id, "Texto WhatsApp pronto para copiar!")
        client.send_text(
            chat_id,
            build_whatsapp_product_text(comps[0]),
            parse_mode=None,
            disable_preview=True,
        )
        return

    if data.startswith("wa_c:"):
        raw_cid = data.split(":", 1)[1]
        try:
            cid = int(raw_cid)
        except ValueError:
            client.answer_callback(cb_id, "Cupom inválido.")
            return
        cp = obter_cupom(cid, db_path=db_path)
        if not cp:
            client.answer_callback(cb_id, "Cupom não encontrado.")
            return
        client.answer_callback(cb_id, "Texto WhatsApp pronto para copiar!")
        client.send_text(
            chat_id,
            build_whatsapp_single_coupon_text(cp),
            parse_mode=None,
            disable_preview=True,
        )
        return

    if data.startswith("wa_coupons:"):
        raw_filter = data.split(":", 1)[1]
        filtro = None if raw_filter == "todos" else raw_filter
        cupons = listar_cupons(
            marketplace=filtro,
            apenas_ativos=True,
            apenas_com_link=True,
            ocultar_expirados=True,
            db_path=db_path,
        )
        if not cupons:
            client.answer_callback(cb_id, "Sem cupons ativos prontos.")
            return
        client.answer_callback(cb_id, "Texto WhatsApp pronto para copiar!")
        client.send_text(
            chat_id,
            build_whatsapp_coupons_digest(cupons, filtro_loja=filtro),
            parse_mode=None,
            disable_preview=True,
        )
        return

    if data.startswith("wa_camp:"):
        raw_cid = data.split(":", 1)[1]
        try:
            cid = int(raw_cid)
        except ValueError:
            client.answer_callback(cb_id, "Campanha inválida.")
            return
        camp = obter_campanha(cid, db_path=db_path)
        if not camp:
            client.answer_callback(cb_id, "Campanha não encontrada.")
            return
        client.answer_callback(cb_id, "Texto WhatsApp pronto para copiar!")
        client.send_text(
            chat_id,
            build_whatsapp_campaign_text(camp),
            parse_mode=None,
            disable_preview=True,
        )
        return

    if data.startswith("wa_top:"):
        raw_n = data.split(":", 1)[1]
        try:
            n_items = max(1, min(8, int(raw_n)))
        except ValueError:
            n_items = 3
        top_comps = _get_top_comparativos(n_items, db_path=db_path)
        if not top_comps:
            client.answer_callback(cb_id, "Sem comparativos para montar Top.")
            return
        client.answer_callback(cb_id, "Texto WhatsApp pronto para copiar!")
        client.send_text(
            chat_id,
            build_whatsapp_top_text(top_comps, get_site_url()),
            parse_mode=None,
            disable_preview=True,
        )
        return

    if data.startswith("pub_c:"):
        raw_cid = data.split(":", 1)[1]
        try:
            cid = int(raw_cid)
        except ValueError:
            client.answer_callback(cb_id, "Cupom inválido.")
            return
        cp = obter_cupom(cid, db_path=db_path)
        if not cp or not cp.get("ativo"):
            client.answer_callback(cb_id, "Cupom não encontrado.")
            return
        if not classify_affiliate_link(cp.get("link"), cp.get("marketplace"))[0]:
            client.answer_callback(cb_id, "Vincule o link afiliado antes.")
            return
        body, channel_kb = _format_single_coupon_post(cp)
        env = load_env()
        target_channel = env.get("TELEGRAM_CHAT_ID") or BRAND_HANDLE
        try:
            if _visible_html_length(body) <= PHOTO_CAPTION_LIMIT:
                card_path = generate_coupon_card(cp, output_dir=output_dir)
                res = client.send_photo(
                    target_channel,
                    card_path,
                    body,
                    reply_markup=channel_kb,
                )
            else:
                res = client.send_text(
                    target_channel,
                    body,
                    parse_mode="HTML",
                    reply_markup=channel_kb,
                    disable_preview=True,
                )
            msg_id = (res.get("result") or {}).get("message_id", "")
            client.clear_buttons(chat_id, message_id)
            client.answer_callback(cb_id, "Cupom publicado!")
            client.send_text(
                chat_id,
                f"🚀 Cupom <code>{html.escape(cp['codigo'])}</code> publicado em <b>{html.escape(target_channel)}</b>! (message_id={msg_id})",
                reply_markup={
                    "inline_keyboard": [
                        [{"text": "📲 Texto p/ WhatsApp", "callback_data": f"wa_c:{cid}"}]
                    ]
                },
            )
        except Exception as exc:
            client.answer_callback(cb_id, "Erro ao publicar cupom")
            client.send_text(chat_id, f"❌ Falha ao publicar cupom: {html.escape(str(exc))}")
        return

    if data == "menu_del_camp":
        client.answer_callback(cb_id)
        _send_delete_campaigns_menu(client, chat_id, db_path)
        return

    if data.startswith("del_p:"):
        pid = data.split(":", 1)[1]
        comps = listar_comparativos(produto_id=pid, db_path=db_path)
        nome = comps[0]["nome"] if comps else pid
        client.answer_callback(cb_id)
        client.send_text(
            chat_id,
            f"⚠️ Confirmar exclusão de <b>{html.escape(nome)}</b> (<code>{html.escape(pid)}</code>)?",
            reply_markup={
                "inline_keyboard": [
                    [
                        {"text": "✅ Sim, excluir", "callback_data": f"del_p_ok:{pid[:48]}"},
                        {"text": "❌ Cancelar", "callback_data": "cancel:del"},
                    ]
                ]
            },
        )
        return

    if data.startswith("del_p_ok:"):
        pid = data.split(":", 1)[1]
        removed = remover_produto(pid, db_path=db_path)
        client.clear_buttons(chat_id, message_id)
        if removed:
            if _get_active_edit(db_path) == pid:
                _set_active_edit(None, db_path)
            if _get_active_obs_edit(db_path) == pid:
                _set_active_obs_edit(None, db_path)
            shutil.rmtree(output_dir / pid, ignore_errors=True)
            build_site_data(db_path=db_path, site_data_dir=site_data_dir)
            client.answer_callback(cb_id, "Produto excluído!")
            client.send_text(
                chat_id,
                f"🗑 Produto <code>{html.escape(pid)}</code> excluído.\n💡 Envie /subir_site (ou /ciclo) quando quiser atualizar o site público.",
            )
        else:
            client.answer_callback(cb_id, "Produto não encontrado.")
        return

    if data.startswith("del_c:"):
        raw_cid = data.split(":", 1)[1]
        try:
            cid = int(raw_cid)
        except ValueError:
            client.answer_callback(cb_id, "Cupom inválido.")
            return
        cp_before = obter_cupom(cid, db_path=db_path)
        affected_pids = (
            listar_produtos_com_cupom(cp_before["codigo"], db_path=db_path)
            if cp_before
            else []
        )
        ok = desativar_cupom_por_id(cid, db_path=db_path)
        cur_cp = _get_active_coupon_action(db_path)
        if cur_cp and int(cur_cp.get("cupom_id") or 0) == cid:
            _set_active_coupon_action(None, db_path)
        client.clear_buttons(chat_id, message_id)
        if ok:
            for pid_aff in affected_pids:
                comps_aff = listar_comparativos(produto_id=pid_aff, db_path=db_path)
                if comps_aff and comps_aff[0].get("ofertas"):
                    generate_content_for_product(comps_aff[0], output_dir=output_dir)
                    generate_cards_for_product(comps_aff[0], output_dir=output_dir)
            build_site_data(db_path=db_path, site_data_dir=site_data_dir)
            client.answer_callback(cb_id, "Cupom desativado!")
            client.send_text(chat_id, "✅ Cupom desativado e removido do site local.")
        else:
            client.answer_callback(cb_id, "Cupom já estava inativo.")
        return

    if data == "del_c_all":
        client.answer_callback(cb_id)
        client.send_text(
            chat_id,
            "⚠️ Desativar <b>TODOS</b> os cupons ativos agora?",
            reply_markup={
                "inline_keyboard": [
                    [
                        {"text": "✅ Sim, desativar todos", "callback_data": "del_c_all_ok"},
                        {"text": "❌ Cancelar", "callback_data": "cancel:del"},
                    ]
                ]
            },
        )
        return

    if data == "del_c_all_ok":
        affected_pids = listar_produtos_com_cupom(db_path=db_path)
        count = desativar_todos_cupons(db_path=db_path)
        client.clear_buttons(chat_id, message_id)
        for pid_aff in affected_pids:
            comps_aff = listar_comparativos(produto_id=pid_aff, db_path=db_path)
            if comps_aff and comps_aff[0].get("ofertas"):
                generate_content_for_product(comps_aff[0], output_dir=output_dir)
                generate_cards_for_product(comps_aff[0], output_dir=output_dir)
        build_site_data(db_path=db_path, site_data_dir=site_data_dir)
        client.answer_callback(cb_id, f"{count} desativado(s)!")
        client.send_text(chat_id, f"🧹 <b>{count}</b> cupom(ns) desativado(s).")
        return

    if data.startswith("del_camp:"):
        raw_cid = data.split(":", 1)[1]
        try:
            cid = int(raw_cid)
        except ValueError:
            client.answer_callback(cb_id, "Campanha inválida.")
            return
        ok = desativar_campanha_por_id(cid, db_path=db_path)
        client.clear_buttons(chat_id, message_id)
        if ok:
            build_site_data(db_path=db_path, site_data_dir=site_data_dir)
            client.answer_callback(cb_id, "Campanha removida!")
            client.send_text(
                chat_id,
                "✅ Campanha desativada e removida do site local.\n💡 Envie /subir_site para atualizar o site no ar.",
            )
        else:
            client.answer_callback(cb_id, "Campanha já estava inativa.")
        return

    if data == "del_camp_all":
        client.answer_callback(cb_id)
        client.send_text(
            chat_id,
            "⚠️ Desativar <b>TODAS</b> as campanhas de loja ativas agora?",
            reply_markup={
                "inline_keyboard": [
                    [
                        {"text": "✅ Sim, desativar todas", "callback_data": "del_camp_all_ok"},
                        {"text": "❌ Cancelar", "callback_data": "cancel:del"},
                    ]
                ]
            },
        )
        return

    if data == "del_camp_all_ok":
        count = desativar_todas_campanhas(db_path=db_path)
        client.clear_buttons(chat_id, message_id)
        build_site_data(db_path=db_path, site_data_dir=site_data_dir)
        client.answer_callback(cb_id, f"{count} desativada(s)!")
        client.send_text(
            chat_id,
            f"🧹 <b>{count}</b> campanha(s) desativada(s).\n💡 Envie /subir_site para atualizar o site no ar.",
        )
        return

    if data.startswith("skip_sh:"):
        client.clear_buttons(chat_id, message_id)
        client.answer_callback(cb_id, "Shopee pulada.")
        return

    if data.startswith("add_sh:"):
        parts = data.split(":")
        if len(parts) != 3:
            client.answer_callback(cb_id, "Sugestão inválida.")
            return
        _, skey, raw_idx = parts
        sug = _get_shopee_suggestion(skey, db_path)
        if not sug:
            client.answer_callback(cb_id, "Sugestão expirada.")
            return
        try:
            idx = int(raw_idx)
            item = (sug.get("items") or [])[idx]
        except (ValueError, IndexError):
            client.answer_callback(cb_id, "Item não encontrado.")
            return

        pid = str(sug["produto_id"])
        comps_before = listar_comparativos(produto_id=pid, db_path=db_path)
        had_shopee = bool(
            comps_before
            and any(o.get("marketplace") == "Shopee" for o in (comps_before[0].get("ofertas") or []))
        )
        link = item.get("offer_link") or ""
        if not link and item.get("product_link"):
            try:
                link = generate_shopee_short_link(item["product_link"])
            except Exception:
                link = str(item["product_link"])
        if not link:
            client.answer_callback(cb_id, "Link indisponível.")
            return

        registrar_oferta(
            produto_id=pid,
            marketplace="Shopee",
            preco=float(item["preco_min"]),
            link_afiliado=str(link),
            substituir_historico_hoje=had_shopee,
            db_path=db_path,
        )
        if _get_active_edit(db_path) == pid:
            _set_active_edit(None, db_path)
        comps = listar_comparativos(produto_id=pid, db_path=db_path)
        if comps and not comps[0].get("imagem_url") and item.get("imagem_url"):
            upsert_produto(
                produto_id=pid,
                nome=comps[0]["nome"],
                categoria=comps[0]["categoria"],
                imagem_url=item["imagem_url"],
                is_exemplo=False,
                db_path=db_path,
            )
            comps = listar_comparativos(produto_id=pid, db_path=db_path)

        client.clear_buttons(chat_id, message_id)
        client.answer_callback(cb_id, "Shopee adicionada!")

        active_draft = _get_active_draft(db_path)
        has_sig_var = _has_significant_price_variation(item.get("preco_min"), item.get("preco_max"))
        if sug.get("draft_mode") and active_draft and active_draft.get("produto_id") == pid:
            _send_draft_status(client, chat_id, pid, db_path)
        else:
            if comps:
                generate_content_for_product(comps[0], output_dir=output_dir)
                generate_cards_for_product(comps[0], output_dir=output_dir)
            build_site_data(db_path=db_path, site_data_dir=site_data_dir)
            _send_product_preview(client, chat_id, pid, db_path, output_dir)
        if has_sig_var:
            client.send_text(
                chat_id,
                (
                    f"⚠️ <b>Atenção às variações da Shopee!</b>\n"
                    f"Esse anúncio varia de <b>{format_brl(item['preco_min'])}</b> a "
                    f"<b>{format_brl(item['preco_max'])}</b> e foi salvo provisoriamente pelo mínimo.\n"
                    f"Se a variação exata tiver outro preço, responda à prévia com:\n"
                    f"<code>PRECO | {html.escape(str(link))}</code>\n"
                    f"<i>(O /atualizar não sobrescreverá o preço manual que você definir.)</i>"
                ),
                disable_preview=True,
            )
        return

    if data == "close_draft":
        client.clear_buttons(chat_id, message_id)
        client.answer_callback(cb_id, "Gerando prévia...")
        _finalize_draft(client, chat_id, db_path, output_dir, site_data_dir)
        return

    if data == "cancel_draft":
        _set_active_draft(None, db_path)
        client.clear_buttons(chat_id, message_id)
        client.answer_callback(cb_id, "Montagem cancelada.")
        client.send_text(chat_id, "❌ Montagem encerrada.")
        return

    if data.startswith("cancel:"):
        if data == "cancel:pending_camp":
            _delete_pending_campaign(str(message_id), db_path)
        elif data == "cancel:edit":
            _set_active_edit(None, db_path)
            _set_active_obs_edit(None, db_path)
        elif data == "cancel:coupon":
            _set_active_coupon_action(None, db_path)
        client.clear_buttons(chat_id, message_id)
        if data == "cancel:edit":
            client.answer_callback(cb_id, "Edição encerrada.")
            client.send_text(chat_id, "❌ Edição encerrada.")
        else:
            client.answer_callback(cb_id, "Cancelado.")
            client.send_text(chat_id, "❌ Ação cancelada.")
        return

    if data.startswith("pub:"):
        produto_id = data.split(":", 1)[1]
        try:
            res = publish_to_telegram(
                produto_id=produto_id,
                send=True,
                allow_example=False,
                db_path=db_path,
                output_dir=output_dir,
            )
            client.clear_buttons(chat_id, message_id)
            client.answer_callback(cb_id, "Publicado no canal!")
            client.send_text(
                chat_id,
                f"🚀 Publicado no <b>{html.escape(res['chat_id'])}</b>! (message_id={res['message_id']})",
                reply_markup={
                    "inline_keyboard": [
                        [
                            {
                                "text": "📲 Texto p/ WhatsApp",
                                "callback_data": f"wa_p:{produto_id[:50]}",
                            },
                            {
                                "text": "🌐 Atualizar site",
                                "callback_data": "push_site",
                            },
                        ]
                    ]
                },
            )
        except Exception as exc:
            client.answer_callback(cb_id, "Erro ao publicar")
            client.send_text(chat_id, f"❌ Falha ao publicar: {html.escape(str(exc))}")
        return

    if data.startswith("pub_coupons:"):
        raw_filter = data.split(":", 1)[1]
        filtro = None if raw_filter == "todos" else raw_filter
        cupons = listar_cupons(
            marketplace=filtro,
            apenas_ativos=True,
            apenas_com_link=True,
            ocultar_expirados=True,
            db_path=db_path,
        )
        if not cupons:
            client.answer_callback(cb_id, "Sem cupons ativos prontos.")
            return
        env = load_env()
        target_channel = env.get("TELEGRAM_CHAT_ID") or BRAND_HANDLE
        digest = _format_coupons_digest(cupons, filtro_loja=filtro)
        try:
            res = client.send_text(
                target_channel,
                digest,
                parse_mode="HTML",
                disable_preview=True,
            )
            msg_id = (res.get("result") or {}).get("message_id", "")
            client.clear_buttons(chat_id, message_id)
            client.answer_callback(cb_id, "Cupons publicados!")
            client.send_text(
                chat_id,
                f"🚀 Cupons publicados em <b>{html.escape(target_channel)}</b>! (message_id={msg_id})",
                reply_markup={
                    "inline_keyboard": [
                        [
                            {
                                "text": "📲 Texto p/ WhatsApp",
                                "callback_data": f"wa_coupons:{raw_filter[:32]}",
                            }
                        ]
                    ]
                },
            )
        except Exception as exc:
            client.answer_callback(cb_id, "Erro ao publicar cupons")
            client.send_text(chat_id, f"❌ Falha ao publicar cupons: {html.escape(str(exc))}")
        return

    if data.startswith("pub_camp:"):
        raw_cid = data.split(":", 1)[1]
        try:
            cid = int(raw_cid)
        except ValueError:
            client.answer_callback(cb_id, "Campanha inválida.")
            return
        camp = obter_campanha(cid, db_path=db_path)
        if not camp or not camp.get("ativo"):
            client.answer_callback(cb_id, "Campanha não encontrada.")
            return
        env = load_env()
        target_channel = env.get("TELEGRAM_CHAT_ID") or BRAND_HANDLE
        body = _format_campaign_post(camp)
        keyboard = {
            "inline_keyboard": [
                [
                    {
                        "text": f"🛍 Ver loja em oferta ({camp['marketplace']})",
                        "url": str(camp["link_afiliado"]),
                    }
                ]
            ]
        }
        try:
            res = client.send_text(
                target_channel,
                body,
                parse_mode="HTML",
                reply_markup=keyboard,
                disable_preview=True,
            )
            msg_id = (res.get("result") or {}).get("message_id", "")
            client.clear_buttons(chat_id, message_id)
            client.answer_callback(cb_id, "Campanha publicada!")
            client.send_text(
                chat_id,
                f"🚀 Campanha publicada em <b>{html.escape(target_channel)}</b>! (message_id={msg_id})",
                reply_markup={
                    "inline_keyboard": [
                        [{"text": "📲 Texto p/ WhatsApp", "callback_data": f"wa_camp:{cid}"}]
                    ]
                },
            )
        except Exception as exc:
            client.answer_callback(cb_id, "Erro ao publicar campanha")
            client.send_text(chat_id, f"❌ Falha ao publicar campanha: {html.escape(str(exc))}")
        return

    if data.startswith("pub_top:"):
        raw_n = data.split(":", 1)[1]
        try:
            n_items = max(1, min(8, int(raw_n)))
        except ValueError:
            n_items = 3
        top_comps = _get_top_comparativos(n_items, db_path=db_path)
        if not top_comps:
            client.answer_callback(cb_id, "Sem comparativos para publicar.")
            return
        digest, channel_kb = _format_top_digest(top_comps, get_site_url())
        env = load_env()
        target_channel = env.get("TELEGRAM_CHAT_ID") or BRAND_HANDLE
        try:
            res = client.send_text(
                target_channel,
                digest,
                parse_mode="HTML",
                reply_markup=channel_kb,
                disable_preview=True,
            )
            msg_id = (res.get("result") or {}).get("message_id", "")
            client.clear_buttons(chat_id, message_id)
            client.answer_callback(cb_id, f"Top {len(top_comps)} publicado!")
            client.send_text(
                chat_id,
                f"🚀 Top {len(top_comps)} publicado em <b>{html.escape(target_channel)}</b>! (message_id={msg_id})",
                reply_markup={
                    "inline_keyboard": [
                        [
                            {
                                "text": "📲 Texto p/ WhatsApp",
                                "callback_data": f"wa_top:{len(top_comps)}",
                            }
                        ]
                    ]
                },
            )
        except Exception as exc:
            client.answer_callback(cb_id, "Erro ao publicar Top")
            client.send_text(chat_id, f"❌ Falha ao publicar Top: {html.escape(str(exc))}")
        return

    if data.startswith("ref_top:"):
        raw_n = data.split(":", 1)[1]
        try:
            n_items = max(1, min(8, int(raw_n)))
        except ValueError:
            n_items = 3
        client.answer_callback(cb_id, "Atualizando preços...")
        client.clear_buttons(chat_id, message_id)
        client.send_text(chat_id, "⏳ Atualizando preços antes de montar o Top...")
        refresh_monitored_prices(
            force_record=False,
            db_path=db_path,
            output_dir=output_dir,
            site_data_dir=site_data_dir,
        )
        _send_top_preview(client, chat_id, n_items, db_path)
        return


def process_update(
    client: TelegramBotClient,
    update: dict[str, Any],
    admin_user_id: str,
    db_path: Path = DB_PATH,
    output_dir: Path = OUTPUT_DIR,
    site_data_dir: Path = SITE_DATA_DIR,
) -> None:
    """Processa uma atualização do Telegram garantindo autorização estrita."""
    if "callback_query" in update:
        cb = update["callback_query"]
        from_id = str((cb.get("from") or {}).get("id") or "")
        msg = cb.get("message") or {}
        chat_type = (msg.get("chat") or {}).get("type")
        if not admin_user_id or from_id != admin_user_id or chat_type != "private":
            return
        _handle_callback(client, cb, db_path, output_dir, site_data_dir)
        return

    msg = update.get("message")
    if not msg:
        return
    chat = msg.get("chat") or {}
    if chat.get("type") != "private":
        return

    from_user = msg.get("from") or {}
    from_id = str(from_user.get("id") or "")
    chat_id = int(chat["id"])

    if not admin_user_id:
        client.send_text(
            chat_id,
            (
                "🔐 <b>Configuração inicial de segurança</b>\n\n"
                f"Seu ID numérico no Telegram é: <code>{html.escape(from_id)}</code>\n\n"
                "Adicione no arquivo <code>.env</code>:\n"
                f"<code>TELEGRAM_ADMIN_USER_ID={html.escape(from_id)}</code>\n\n"
                "Depois reinicie o bot para liberar o painel privado."
            ),
        )
        return

    if from_id != admin_user_id:
        return

    _handle_admin_message(client, msg, db_path, output_dir, site_data_dir)


def run_bot(
    once: bool = False,
    poll_timeout: int = 25,
    db_path: Path = DB_PATH,
    output_dir: Path = OUTPUT_DIR,
    site_data_dir: Path = SITE_DATA_DIR,
) -> int:
    """Executa o polling do assistente privado no Telegram."""
    init_db(db_path)
    env = load_env()
    token = env.get("TELEGRAM_BOT_TOKEN") or ""
    admin_user_id = (env.get("TELEGRAM_ADMIN_USER_ID") or "").strip()

    client = TelegramBotClient(token)
    last_raw = get_bot_state("last_update_id", default=None, db_path=db_path)
    offset: int | None = int(last_raw) + 1 if last_raw is not None else None

    if not admin_user_id:
        print(
            "[AVISO] TELEGRAM_ADMIN_USER_ID vazio no .env. "
            "Envie /meu_id para o bot no privado para descobrir seu ID e travar o acesso."
        )
    else:
        print(f"Bot privado ativo para admin ID {admin_user_id}. Ctrl+C para encerrar.")

    while True:
        try:
            params: dict[str, Any] = {"timeout": 1 if once else poll_timeout}
            if offset is not None:
                params["offset"] = offset
            resp = client.call("getUpdates", data=params, timeout=(10 if once else poll_timeout + 10))
            updates = resp.get("result") or []
            for upd in updates:
                uid = int(upd["update_id"])
                process_update(
                    client,
                    upd,
                    admin_user_id=admin_user_id,
                    db_path=db_path,
                    output_dir=output_dir,
                    site_data_dir=site_data_dir,
                )
                offset = uid + 1
                set_bot_state("last_update_id", str(uid), db_path=db_path)

            if once:
                print(f"Polling único concluído ({len(updates)} atualização(ões) processada(s)).")
                return 0
        except KeyboardInterrupt:
            print("\nBot encerrado pelo usuário.")
            return 0
        except RuntimeError as exc:
            print(f"[ERRO] {exc}")
            if once:
                return 1
            time.sleep(5)
