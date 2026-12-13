"""Orquestrador completo do ciclo diário de automação (preços, site, alertas e git)."""

from __future__ import annotations

import html
import subprocess
from pathlib import Path
from typing import Any

from src.build_site import build_site_data
from src.config import BASE_DIR, DB_PATH, OUTPUT_DIR, SITE_DATA_DIR, load_env
from src.content_gen import format_brl
from src.price_updater import refresh_monitored_prices


def _run_git_push(repo_dir: Path = BASE_DIR) -> str:
    if not (repo_dir / ".git").exists():
        return "ignorado (repositório Git ainda não inicializado)"

    remote_check = subprocess.run(
        ["git", "remote", "get-url", "origin"],
        cwd=str(repo_dir),
        capture_output=True,
        text=True,
        check=False,
    )
    if remote_check.returncode != 0 or not remote_check.stdout.strip():
        return "ignorado (remote 'origin' ainda não configurado)"

    status = subprocess.run(
        ["git", "status", "--porcelain", "site/data"],
        cwd=str(repo_dir),
        capture_output=True,
        text=True,
        check=False,
    )
    if not status.stdout.strip():
        return "sem alterações em site/data"

    subprocess.run(["git", "add", "site/data"], cwd=str(repo_dir), check=True)
    commit = subprocess.run(
        ["git", "commit", "-m", "Atualiza ofertas e cupons"],
        cwd=str(repo_dir),
        capture_output=True,
        text=True,
        check=False,
    )
    if commit.returncode != 0:
        err = (commit.stderr or commit.stdout or "").strip()
        return f"falha no commit: {err}"

    push = subprocess.run(
        ["git", "push"],
        cwd=str(repo_dir),
        capture_output=True,
        text=True,
        check=False,
    )
    if push.returncode != 0:
        err = (push.stderr or push.stdout or "").strip()
        return f"falha no git push: {err}"
    return "publicado via git push"


def run_automation_cycle(
    force_record: bool = False,
    notify_drops: bool = False,
    git_push: bool = False,
    db_path: Path = DB_PATH,
    output_dir: Path = OUTPUT_DIR,
    site_data_dir: Path = SITE_DATA_DIR,
) -> dict[str, Any]:
    """Executa atualização de preços, rebuild do site, alerta privado de quedas e git push."""
    refresh_res = refresh_monitored_prices(
        force_record=force_record,
        db_path=db_path,
        output_dir=output_dir,
        site_data_dir=site_data_dir,
    )
    _, _, site_total = build_site_data(db_path=db_path, site_data_dir=site_data_dir)

    notificado_admin = False
    drops = refresh_res.get("alertas_queda") or []
    if notify_drops and drops:
        env = load_env()
        token = (env.get("TELEGRAM_BOT_TOKEN") or "").strip()
        admin_id = (env.get("TELEGRAM_ADMIN_USER_ID") or "").strip()
        if token and admin_id:
            from src.telegram_bot import TelegramBotClient

            client = TelegramBotClient(token)
            lines = ["📉 <b>Queda(s) de preço detectada(s) no ciclo automático:</b>", ""]
            for d in drops:
                lines.append(
                    f"• <b>{html.escape(d['nome'])}</b> ({html.escape(d['marketplace'])}): "
                    f"{format_brl(d['preco_anterior'])} → <b>{format_brl(d['preco_novo'])}</b>"
                )
            top_slug = drops[0]["produto_id"]
            keyboard = {
                "inline_keyboard": [
                    [
                        {
                            "text": f"🚀 Publicar {top_slug}",
                            "callback_data": f"pub:{top_slug}",
                        },
                        {"text": "❌ Ignorar", "callback_data": f"cancel:{top_slug}"},
                    ]
                ]
            }
            try:
                client.send_text(int(admin_id), "\n".join(lines), reply_markup=keyboard)
                notificado_admin = True
            except Exception:
                notificado_admin = False

    git_status = "não solicitado"
    if git_push:
        try:
            git_status = _run_git_push(BASE_DIR)
        except Exception as exc:
            git_status = f"erro no git: {exc}"

    return {
        "refresh": refresh_res,
        "site_total": site_total,
        "notificado_admin": notificado_admin,
        "git_status": git_status,
    }
