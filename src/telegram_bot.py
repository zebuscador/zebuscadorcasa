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
from src.card_gen import generate_cards_for_product
from src.config import BRAND_HANDLE, BRAND_NAME, DB_PATH, OUTPUT_DIR, SITE_DATA_DIR, load_env
from src.content_gen import format_brl, generate_content_for_product
from src.coupon_parser import (
    parse_campaign_edit_payload,
    parse_forwarded_campaign_message,
    parse_forwarded_coupons,
    parse_quick_offer_message,
    parse_store_campaign_message,
)
from src.db import (
    atualizar_campanha,
    atualizar_link_cupom,
    criar_campanha,
    desativar_campanha_por_id,
    desativar_cupom_por_id,
    desativar_todas_campanhas,
    desativar_todos_cupons,
    get_bot_state,
    init_db,
    listar_campanhas,
    listar_comparativos,
    listar_cupons,
    obter_campanha,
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
    search_shopee_offers,
)
from src.telegram_publisher import publish_to_telegram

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


def _format_coupons_digest(
    cupons: list[dict[str, Any]], filtro_loja: str | None = None
) -> str:
    titulo = (
        f"🎟 <b>Cupons ativos — {html.escape(filtro_loja)}</b>"
        if filtro_loja
        else "🎟 <b>Cupons ativos de hoje</b>"
    )
    lines = [titulo, ""]

    for cupom in cupons[:12]:
        mkt = html.escape(cupom["marketplace"])
        cod = html.escape(cupom["codigo"])
        desc = f" 👉 <b>{html.escape(cupom['desconto_texto'])}</b>" if cupom.get("desconto_texto") else ""
        lines.append(f"🏷 <b>{mkt}</b> | <code>{cod}</code>{desc}")

        regras: list[str] = []
        if cupom.get("compra_minima"):
            regras.append(f"Mín.: {html.escape(cupom['compra_minima'])}")
        if cupom.get("desconto_maximo"):
            regras.append(f"Máx.: {html.escape(cupom['desconto_maximo'])}")
        if cupom.get("validade"):
            regras.append(f"Até {html.escape(cupom['validade'])}")
        if regras:
            lines.append(" • ".join(regras))
        if cupom.get("link"):
            is_aff, _ = classify_affiliate_link(cupom["link"], cupom.get("marketplace"))
            if is_aff:
                href = html.escape(cupom["link"], quote=True)
                lines.append(f'🔗 <a href="{href}">Ativar cupom ({mkt})</a>')
        lines.append("")

    lines.append(
        f"<i>{html.escape(BRAND_NAME)} ({html.escape(BRAND_HANDLE)}) • "
        "Regras e estoque sujeitos à loja.</i>"
    )
    return "\n".join(lines)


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


def _send_shopee_suggestions_if_missing(
    client: TelegramBotClient,
    admin_chat_id: int,
    produto_id: str,
    draft_mode: bool,
    db_path: Path,
) -> None:
    if not is_shopee_api_configured():
        return
    comps = listar_comparativos(produto_id=produto_id, db_path=db_path)
    if not comps:
        return
    comp = comps[0]
    ofertas = comp.get("ofertas") or []
    if any(o.get("marketplace") == "Shopee" for o in ofertas):
        return

    ref_price = (
        float(comp["melhor_oferta"]["preco"]) if comp.get("melhor_oferta") else None
    )
    _log_bot(f"Buscando Shopee para '{comp['nome']}' (ref={ref_price})")
    try:
        info = find_matching_shopee_offers_detailed(
            comp["nome"], reference_price=ref_price, limit=3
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

    _log_bot(
        f"Shopee resultado: queries={queries} | brutos={raw_total} | "
        f"compativeis={len(matches)} | filtros={filtered} | erros={len(errors)}"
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

        diag = [
            f"🔎 <b>Busca automática na Shopee para:</b> {html.escape(comp['nome'])}",
            f"• Consultas tentadas: {q_txt}",
            f"• Anúncios analisados: {raw_total} → <b>0 compatíveis</b>",
        ]
        if reasons:
            diag.append("• Descartados: " + ", ".join(reasons))
        if errors:
            diag.append("⚠️ Erro na API Shopee: " + html.escape(errors[0]))
        suggested_q = queries[0] if queries else " ".join(comp["nome"].split()[:3])
        diag.append(
            f"\n💡 Teste manual: <code>/shopee {html.escape(suggested_q)}</code>"
        )
        client.send_text(admin_chat_id, "\n".join(diag))
        return

    skey = _save_shopee_suggestion(produto_id, matches, draft_mode, db_path)
    lines = [
        f"🛍 <b>Encontrei na Shopee para:</b> {html.escape(comp['nome'])}",
        "Confira o modelo exato e adicione com 1 clique:",
        "",
    ]
    rows: list[list[dict[str, str]]] = []
    for idx, it in enumerate(matches):
        preco_txt = format_brl(it["preco_min"])
        link = it.get("offer_link") or it.get("product_link") or ""
        lines.append(f"<b>{idx + 1})</b> {html.escape(it['nome'])}")
        lines.append(
            f"   💰 <b>{preco_txt}</b> • 🛒 {it['vendas']} vendas • ⭐ {it['nota']:.1f} • Comissão {it['comissao_pct']:.1f}%"
        )
        if link:
            lines.append(f'   🔗 <a href="{html.escape(str(link), quote=True)}">Ver oferta na Shopee</a>')
        lines.append("")
        rows.append(
            [
                {
                    "text": f"✅ {idx + 1}) {preco_txt} • {it['vendas']} vendas • {it['comissao_pct']:.1f}%",
                    "callback_data": f"add_sh:{skey}:{idx}",
                }
            ]
        )
    q_first = html.escape(queries[0]) if queries else ""
    lines.append(
        f"🔎 <i>Log: busca \"{q_first}\" • {raw_total} analisados → {len(matches)} compatível(is).</i>"
    )
    rows.append([{"text": "⏭️ Pular Shopee", "callback_data": f"skip_sh:{skey}"}])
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
    lines = [f"🏪 <b>{titulo}</b>", f"🏷 {mkt}"]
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
    score_info = calcular_score_comparativo(comp)
    prod_dir = output_dir / produto_id
    card_path = prod_dir / "card_telegram.png"
    caption_path = prod_dir / "telegram.txt"

    if not caption_path.exists():
        generate_content_for_product(comp, output_dir=output_dir)
    if not card_path.exists():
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
                    "text": "🗑 Excluir produto",
                    "callback_data": f"del_p:{produto_id[:48]}",
                }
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
    res_photo = client.send_photo(admin_chat_id, card_path, caption, reply_markup=keyboard)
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
        lines.append(f"• <b>{html.escape(of['marketplace'])}:</b> {format_brl(of['preco'])}")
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
        if existing_comp and any(parsed[k] for k in ("nome", "categoria", "marca", "destaque", "notas")):
            upsert_produto(
                produto_id=existing_comp["id"],
                nome=parsed["nome"] or existing_comp["nome"],
                categoria=parsed["categoria"] or existing_comp["categoria"],
                marca=parsed["marca"] or existing_comp.get("marca"),
                destaque=parsed["destaque"] or existing_comp.get("destaque"),
                imagem_url=existing_comp.get("imagem_url"),
                notas=parsed["notas"] or existing_comp.get("notas"),
                is_exemplo=False,
                db_path=db_path,
            )
            comps = listar_comparativos(produto_id=existing_comp["id"], db_path=db_path)
            if comps:
                generate_content_for_product(comps[0], output_dir=output_dir)
                generate_cards_for_product(comps[0], output_dir=output_dir)
            build_site_data(db_path=db_path, site_data_dir=site_data_dir)
            _send_product_preview(client, admin_chat_id, existing_comp["id"], db_path, output_dir)
            return existing_comp["id"]
        client.send_text(admin_chat_id, "Não encontrei links válidos na mensagem.")
        return None

    resolved: list[dict[str, Any]] = []
    missing_prices: list[str] = []
    best_name = parsed["nome"] or (existing_comp["nome"] if existing_comp else None)
    best_image: str | None = existing_comp.get("imagem_url") if existing_comp else None

    for item in ofertas_raw:
        meta = extract_link_metadata(item["url"])
        mkt = item["marketplace"] or meta.get("marketplace")
        preco = item["preco"] if item["preco"] is not None else meta.get("preco")
        _log_bot(f"Link extraido: loja={mkt} | preco={preco} | nome={meta.get('nome')}")
        if not best_name and meta.get("nome"):
            best_name = meta["nome"]
        if not best_image and meta.get("imagem_url"):
            best_image = meta["imagem_url"]

        if not mkt:
            missing_prices.append(f"Loja não identificada para {item['url']}")
        elif preco is None:
            missing_prices.append(f"<b>{html.escape(mkt)}</b> sem preço automático")

        resolved.append(
            {
                "marketplace": mkt,
                "url": item["url"],
                "preco": preco,
                "cupom": item["cupom"],
                "frete_info": item["frete_info"],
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
        notas=parsed["notas"] or (existing_comp.get("notas") if existing_comp else None),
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
    if comps:
        generate_content_for_product(comps[0], output_dir=output_dir)
        generate_cards_for_product(comps[0], output_dir=output_dir)
    build_site_data(db_path=db_path, site_data_dir=site_data_dir)
    _send_product_preview(client, admin_chat_id, produto_id, db_path, output_dir)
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
            "/cupons • /postar_cupons [loja] • /apagar_cupons — gerenciar cupons\n"
            "/link_cupom CODIGO URL — vincular seu link afiliado a um cupom\n"
            "/produtos • /apagar • /publicar &lt;slug&gt; — produtos salvos\n"
            "/shopee &lt;busca&gt; • /buscar_shopee [slug] — buscar na Shopee API\n"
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
        cupons = listar_cupons(marketplace=filtro, apenas_ativos=True, db_path=db_path)
        if not cupons:
            client.send_text(chat_id, "Nenhum cupom ativo salvo ainda. Encaminhe uma mensagem de cupom para mim!")
            return
        lines = [f"🎟 <b>Cupons ativos ({len(cupons)}):</b>", ""]
        has_missing_link = False
        for c in cupons[:15]:
            desc = f" — {html.escape(c['desconto_texto'])}" if c.get("desconto_texto") else ""
            val = f" (até {html.escape(c['validade'])})" if c.get("validade") else ""
            is_aff, _ = classify_affiliate_link(c.get("link"), c.get("marketplace"))
            link_tag = "" if is_aff else " • ⚠️ <i>sem link afiliado</i>"
            if not is_aff:
                has_missing_link = True
            lines.append(
                f"• <b>{html.escape(c['marketplace'])}</b>: <code>{html.escape(c['codigo'])}</code>{desc}{val}{link_tag}"
            )
        if has_missing_link:
            lines.append("\n💡 Use <code>/link_cupom CODIGO https://meli.la/...</code> para adicionar seu link.")
        client.send_text(
            chat_id,
            "\n".join(lines),
            reply_markup={
                "inline_keyboard": [
                    [{"text": "🗑 Desativar cupons", "callback_data": "menu_del_c"}]
                ]
            },
        )
        return

    if low.startswith("/link_cupom"):
        parts = text.split(maxsplit=2)
        if len(parts) < 3:
            client.send_text(
                chat_id,
                "Use: <code>/link_cupom CODIGO https://meli.la/...</code>",
            )
            return
        codigo = parts[1].strip().upper()
        raw_url = parts[2].strip()
        m_url = re.search(r"https?://\S+", raw_url)
        if not m_url:
            client.send_text(chat_id, "⚠️ Informe uma URL válida junto com o código.")
            return
        url_final = m_url.group(0).rstrip(".,;)>]")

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

        updated = atualizar_link_cupom(codigo, url_final, db_path=db_path)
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
            (
                f"✅ Link afiliado vinculado ao cupom <code>{html.escape(codigo)}</code>{conv_note}!\n"
                "💡 Envie /postar_cupons para postar no canal ou /subir_site para atualizar o site."
            ),
        )
        return

    if low.startswith("/postar_cupons"):
        parts = text.split(maxsplit=1)
        raw_arg = parts[1].strip().lower() if len(parts) > 1 else "todos"
        filtro = FILTER_ALIASES.get(raw_arg, None if raw_arg == "todos" else parts[1].strip())
        cupons = listar_cupons(marketplace=filtro, apenas_ativos=True, db_path=db_path)
        if not cupons:
            client.send_text(chat_id, "Nenhum cupom ativo encontrado para montar a postagem.")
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
                ]
            ]
        }
        client.send_text(chat_id, digest, reply_markup=keyboard, disable_preview=True)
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
            best_txt = (
                f"{format_brl(melhor['preco'])} ({html.escape(melhor['marketplace'])})"
                if melhor
                else "sem ofertas"
            )
            lines.append(
                f"• <code>{html.escape(comp['id'])}</code> — {best_txt} | Score <b>{sc['score']}/100</b>"
            )
        client.send_text(
            chat_id,
            "\n".join(lines),
            reply_markup={
                "inline_keyboard": [
                    [{"text": "🗑 Apagar algum produto", "callback_data": "menu_del_p"}]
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

    if low.startswith("/shopee"):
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
            lines.append(f"• <b>{html.escape(it['nome'])}</b>")
            lines.append(
                f"  {format_brl(it['preco_min'])} | Comissão: {it['comissao_pct']:.1f}% | Vendas: {it['vendas']}"
            )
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
        if any(o.get("marketplace") == "Shopee" for o in (comps_target[0].get("ofertas") or [])):
            client.send_text(
                chat_id,
                f"ℹ️ O produto <code>{html.escape(target_pid)}</code> já possui oferta da Shopee.",
            )
            return
        client.send_text(
            chat_id,
            f"⏳ Buscando ofertas na Shopee para <b>{html.escape(comps_target[0]['nome'])}</b>...",
        )
        _send_shopee_suggestions_if_missing(
            client, chat_id, target_pid, draft_mode=is_draft, db_path=db_path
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
        if _get_active_draft(db_path):
            _set_active_draft(None, db_path)
            client.send_text(chat_id, "❌ Montagem cancelada.")
        else:
            client.send_text(chat_id, "Não havia nenhuma montagem em andamento.")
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
        quick["ofertas"] or any(quick[k] for k in ("nome", "categoria", "marca", "destaque", "notas"))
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

            upsert_cupom(
                marketplace=cp["marketplace"],
                codigo=cp["codigo"],
                desconto_texto=cp.get("desconto_texto"),
                compra_minima=cp.get("compra_minima"),
                desconto_maximo=cp.get("desconto_maximo"),
                validade=cp.get("validade"),
                link=link_to_save,
                origem=cp.get("origem"),
                observacoes=obs,
                db_path=db_path,
            )
            entry = {
                **cp,
                "link_final": link_to_save,
                "raw_link": raw_link,
                "shopee_converted": shopee_converted,
                "blocked_reason": blocked_reason,
            }
            if blocked_reason:
                saved_blocked.append(entry)
            else:
                saved_ok.append(entry)

        build_site_data(db_path=db_path, site_data_dir=site_data_dir)
        lines = [f"✅ <b>{len(coupons)} cupom(ns) salvo(s)!</b>", ""]
        for cp in saved_ok:
            desc = f" ({html.escape(cp['desconto_texto'])})" if cp.get("desconto_texto") else ""
            tag = " • ✅ <i>Link Shopee convertido!</i>" if cp.get("shopee_converted") else ""
            lines.append(
                f"• <b>{html.escape(cp['marketplace'])}</b>: <code>{html.escape(cp['codigo'])}</code>{desc}{tag}"
            )
        if saved_blocked:
            lines.append("")
            lines.append("⚠️ <b>Links genéricos bloqueados (não geram comissão):</b>")
            for cp in saved_blocked:
                desc = f" ({html.escape(cp['desconto_texto'])})" if cp.get("desconto_texto") else ""
                lines.append(
                    f"• <b>{html.escape(cp['marketplace'])}</b>: <code>{html.escape(cp['codigo'])}</code>{desc}"
                )
                if cp.get("raw_link"):
                    lines.append(f"  1) Abra logado: {html.escape(cp['raw_link'])}")
                lines.append(
                    f"  2) Gere seu <code>meli.la</code> e envie:\n"
                    f"  <code>/link_cupom {html.escape(cp['codigo'])} https://meli.la/SEU_LINK</code>"
                )
        lines.append("\nEnvie /postar_cupons para prévia ou /subir_site para publicar no site.")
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
        if any(o.get("marketplace") == "Shopee" for o in (comps_target[0].get("ofertas") or [])):
            client.send_text(
                chat_id,
                f"ℹ️ O produto <code>{html.escape(target_pid)}</code> já possui oferta da Shopee.",
            )
            return
        client.send_text(
            chat_id,
            f"⏳ Buscando ofertas na Shopee para <b>{html.escape(comps_target[0]['nome'])}</b>...",
        )
        _send_shopee_suggestions_if_missing(
            client, chat_id, target_pid, draft_mode=is_draft, db_path=db_path
        )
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

    if data == "menu_del_c":
        client.answer_callback(cb_id)
        _send_delete_coupons_menu(client, chat_id, db_path)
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
        ok = desativar_cupom_por_id(cid, db_path=db_path)
        client.clear_buttons(chat_id, message_id)
        if ok:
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
        count = desativar_todos_cupons(db_path=db_path)
        client.clear_buttons(chat_id, message_id)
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
            db_path=db_path,
        )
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
        if sug.get("draft_mode") and active_draft and active_draft.get("produto_id") == pid:
            _send_draft_status(client, chat_id, pid, db_path)
        else:
            if comps:
                generate_content_for_product(comps[0], output_dir=output_dir)
                generate_cards_for_product(comps[0], output_dir=output_dir)
            build_site_data(db_path=db_path, site_data_dir=site_data_dir)
            _send_product_preview(client, chat_id, pid, db_path, output_dir)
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
        client.clear_buttons(chat_id, message_id)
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
            )
        except Exception as exc:
            client.answer_callback(cb_id, "Erro ao publicar")
            client.send_text(chat_id, f"❌ Falha ao publicar: {html.escape(str(exc))}")
        return

    if data.startswith("pub_coupons:"):
        raw_filter = data.split(":", 1)[1]
        filtro = None if raw_filter == "todos" else raw_filter
        cupons = listar_cupons(marketplace=filtro, apenas_ativos=True, db_path=db_path)
        if not cupons:
            client.answer_callback(cb_id, "Sem cupons ativos.")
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
            )
        except Exception as exc:
            client.answer_callback(cb_id, "Erro ao publicar campanha")
            client.send_text(chat_id, f"❌ Falha ao publicar campanha: {html.escape(str(exc))}")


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
