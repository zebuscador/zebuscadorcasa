"""Publicador seguro no Telegram via Bot API oficial com suporte a dry-run."""

from __future__ import annotations

import html
import json
import re
from pathlib import Path
from typing import Any

import requests

from src.card_gen import generate_cards_for_product
from src.config import BRAND_HANDLE, DB_PATH, OUTPUT_DIR, load_env
from src.content_gen import applied_coupon_list_link, format_brl, generate_content_for_product
from src.db import listar_comparativos, registrar_publicacao

PHOTO_CAPTION_LIMIT = 1024


def _visible_html_length(text: str) -> int:
    """Retorna o tamanho do texto visível no Telegram (sem tags HTML/URLs ocultas)."""
    without_tags = re.sub(r"<[^>]+>", "", text)
    return len(html.unescape(without_tags))


def _build_inline_keyboard(comp: dict[str, Any]) -> dict[str, Any] | None:
    """Monta botões clicáveis (Inline URL Buttons) abaixo do post do Telegram."""
    ofertas = comp.get("ofertas") or []
    rows: list[list[dict[str, str]]] = []
    secondary_row: list[dict[str, str]] = []

    for idx, oferta in enumerate(ofertas):
        link = (oferta.get("link_afiliado") or "").strip()
        if not link.startswith(("http://", "https://")):
            continue
        mkt = oferta["marketplace"]
        preco_val = (
            oferta["preco_final"]
            if oferta.get("preco_final") is not None
            else oferta["preco"]
        )
        preco_txt = format_brl(preco_val)
        ci = oferta.get("cupom_info")
        cup_tag = (
            f" (c/ cupom {ci['codigo']})"
            if isinstance(ci, dict) and ci.get("aplicavel") and float(preco_val) < float(oferta["preco"])
            else ""
        )
        if idx == 0:
            rows.append([{"text": f"🥇 {mkt} — {preco_txt}{cup_tag}", "url": link}])
        else:
            secondary_row.append({"text": f"{mkt} • {preco_txt}{cup_tag}", "url": link})
            if len(secondary_row) == 2:
                rows.append(secondary_row)
                secondary_row = []

    if secondary_row:
        rows.append(secondary_row)

    coupon_buttons: list[tuple[str, str]] = []
    seen_coupon_links: set[str] = set()
    for oferta in ofertas:
        cup_link = applied_coupon_list_link(oferta)
        ci = oferta.get("cupom_info")
        if cup_link and isinstance(ci, dict) and cup_link not in seen_coupon_links:
            seen_coupon_links.add(cup_link)
            coupon_buttons.append((str(ci.get("codigo") or "").strip(), cup_link))

    for cod, cup_link in coupon_buttons:
        btn_label = (
            "🎟 Ver outros produtos deste cupom"
            if len(coupon_buttons) == 1 or not cod
            else f"🎟 Outros produtos ({cod})"
        )
        rows.append([{"text": btn_label, "url": cup_link}])

    return {"inline_keyboard": rows} if rows else None


def check_telegram_connection() -> dict[str, Any]:
    """Valida o token do bot e verifica se ele pode postar no canal configurado."""
    env = load_env()
    token = env.get("TELEGRAM_BOT_TOKEN") or ""
    chat_id = env.get("TELEGRAM_CHAT_ID") or BRAND_HANDLE

    if not token:
        raise ValueError("TELEGRAM_BOT_TOKEN não configurado no arquivo .env.")

    base_api = f"https://api.telegram.org/bot{token}"

    def _api_get(method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        try:
            resp = requests.get(f"{base_api}/{method}", params=params, timeout=15)
        except requests.RequestException as exc:
            raise RuntimeError(
                f"Falha de conexão com a API do Telegram ao chamar {method}."
            ) from exc

        try:
            body = resp.json()
        except ValueError:
            return {"ok": False, "description": f"HTTP {resp.status_code}"}

        if resp.status_code >= 400 or not body.get("ok"):
            return {
                "ok": False,
                "description": str(body.get("description") or f"HTTP {resp.status_code}"),
            }
        return body

    me_resp = _api_get("getMe")
    if not me_resp.get("ok"):
        desc = me_resp.get("description", "erro desconhecido")
        raise RuntimeError(f"Token inválido no Telegram ({desc}).")

    me = me_resp.get("result") or {}
    bot_id = me["id"]
    bot_username = me.get("username", "")
    bot_name = me.get("first_name", "")

    chat_resp = _api_get("getChat", {"chat_id": chat_id})
    chat_ok = bool(chat_resp.get("ok"))
    chat_result = chat_resp.get("result") or {}
    chat_title = chat_result.get("title", "")
    chat_type = chat_result.get("type", "")
    chat_error = None if chat_ok else str(chat_resp.get("description") or "Canal não encontrado")

    member_status = None
    can_post_messages = False
    if chat_ok:
        member_resp = _api_get(
            "getChatMember", {"chat_id": chat_id, "user_id": bot_id}
        )
        if member_resp.get("ok"):
            member = member_resp.get("result") or {}
            member_status = member.get("status")
            if member_status == "creator":
                can_post_messages = True
            elif member_status == "administrator":
                can_post_messages = bool(member.get("can_post_messages", False))
        else:
            chat_error = str(
                member_resp.get("description") or "Não foi possível verificar permissões no canal"
            )

    ready = bool(
        chat_ok
        and member_status in {"administrator", "creator"}
        and can_post_messages
    )

    return {
        "bot_id": bot_id,
        "bot_username": bot_username,
        "bot_name": bot_name,
        "chat_id": chat_id,
        "chat_ok": chat_ok,
        "chat_title": chat_title,
        "chat_type": chat_type,
        "chat_error": chat_error,
        "member_status": member_status,
        "can_post_messages": can_post_messages,
        "ready": ready,
    }


def publish_to_telegram(
    produto_id: str,
    send: bool = False,
    allow_example: bool = False,
    db_path: Path = DB_PATH,
    output_dir: Path = OUTPUT_DIR,
) -> dict[str, Any]:
    """Prepara e (se send=True) publica o card e a legenda HTML no Telegram."""
    comparativos = listar_comparativos(produto_id=produto_id, db_path=db_path)
    if not comparativos:
        raise ValueError(f"Produto '{produto_id}' não encontrado no banco.")
    comp = comparativos[0]

    if send and comp["is_exemplo"] and not allow_example:
        raise ValueError(
            "Produto marcado como is_exemplo=True. Atualize com dados reais antes de enviar "
            "(ou passe --allow-example para teste consciente)."
        )

    prod_dir = output_dir / produto_id
    telegram_file = prod_dir / "telegram.txt"
    photo_file = prod_dir / "card_telegram.png"

    generate_content_for_product(comp, output_dir=output_dir)
    generate_cards_for_product(comp, output_dir=output_dir)
    if not photo_file.exists():
        photo_file = prod_dir / "card_feed.png"

    caption = telegram_file.read_text(encoding="utf-8")
    visible_len = _visible_html_length(caption)
    keyboard = _build_inline_keyboard(comp)
    env = load_env()
    chat_id = env.get("TELEGRAM_CHAT_ID") or BRAND_HANDLE
    token = env.get("TELEGRAM_BOT_TOKEN") or ""
    use_send_message = visible_len > PHOTO_CAPTION_LIMIT

    if not send:
        return {
            "mode": "dry-run",
            "produto_id": produto_id,
            "chat_id": chat_id,
            "method": "sendMessage" if use_send_message else "sendPhoto",
            "photo_path": str(photo_file),
            "caption_length": visible_len,
            "raw_caption_length": len(caption),
            "caption": caption,
            "buttons": keyboard["inline_keyboard"] if keyboard else [],
        }

    if not token:
        raise ValueError(
            "TELEGRAM_BOT_TOKEN não configurado no arquivo .env."
        )

    base_api = f"https://api.telegram.org/bot{token}"
    if use_send_message:
        payload: dict[str, Any] = {
            "chat_id": chat_id,
            "text": caption,
            "parse_mode": "HTML",
            "disable_web_page_preview": "false",
        }
        if keyboard:
            payload["reply_markup"] = json.dumps(keyboard)
        resp = requests.post(
            f"{base_api}/sendMessage",
            data=payload,
            timeout=20,
        )
    else:
        photo_data: dict[str, Any] = {
            "chat_id": chat_id,
            "caption": caption,
            "parse_mode": "HTML",
        }
        if keyboard:
            photo_data["reply_markup"] = json.dumps(keyboard)
        with photo_file.open("rb") as fh:
            resp = requests.post(
                f"{base_api}/sendPhoto",
                data=photo_data,
                files={"photo": fh},
                timeout=30,
            )

    resp.raise_for_status()
    body = resp.json()
    if not body.get("ok"):
        raise RuntimeError(f"Erro na API do Telegram: {body}")

    msg_id = str(body.get("result", {}).get("message_id", ""))
    registrar_publicacao(
        produto_id=produto_id,
        canal="telegram",
        status="enviado",
        mensagem_id=msg_id,
        db_path=db_path,
    )
    return {
        "mode": "sent",
        "produto_id": produto_id,
        "chat_id": chat_id,
        "method": "sendMessage" if use_send_message else "sendPhoto",
        "message_id": msg_id,
    }
