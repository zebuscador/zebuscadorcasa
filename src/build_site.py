"""Exporta os comparativos do SQLite para site/data/ofertas.json e site/data/ofertas.js."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.config import BRAND_EMAIL, BRAND_HANDLE, BRAND_NAME, DB_PATH, SITE_DATA_DIR, TELEGRAM_URL
from src.db import init_db, listar_campanhas, listar_comparativos, listar_cupons
from src.link_extractor import classify_affiliate_link


def build_site_data(
    db_path: Path = DB_PATH, site_data_dir: Path = SITE_DATA_DIR
) -> tuple[Path, Path, int]:
    """Gera ofertas.json e ofertas.js para o site estático funcionar via HTTP ou file://."""
    init_db(db_path)
    comparativos = [c for c in listar_comparativos(db_path=db_path) if c.get("ofertas")]

    cupons_sanitizados: list[dict[str, Any]] = []
    for c in listar_cupons(
        apenas_ativos=True,
        apenas_com_link=True,
        ocultar_expirados=True,
        db_path=db_path,
    ):
        c_copy = dict(c)
        ok, _ = classify_affiliate_link(c_copy.get("link"), c_copy.get("marketplace"))
        if not ok:
            continue
        if str(c_copy.get("observacoes") or "").startswith("LINK_ORIGEM:"):
            c_copy["observacoes"] = None
        cupons_sanitizados.append(c_copy)

    campanhas_validas: list[dict[str, Any]] = []
    for camp in listar_campanhas(apenas_ativos=True, db_path=db_path):
        ok, _ = classify_affiliate_link(camp.get("link_afiliado"), camp.get("marketplace"))
        if ok:
            campanhas_validas.append(dict(camp))

    payload: dict[str, Any] = {
        "gerado_em": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "marca": {
            "nome": BRAND_NAME,
            "handle": BRAND_HANDLE,
            "email": BRAND_EMAIL,
            "telegram": TELEGRAM_URL,
        },
        "produtos": comparativos,
        "campanhas": campanhas_validas,
        "cupons": cupons_sanitizados,
    }

    site_data_dir.mkdir(parents=True, exist_ok=True)
    json_path = site_data_dir / "ofertas.json"
    js_path = site_data_dir / "ofertas.js"

    json_text = json.dumps(payload, ensure_ascii=False, indent=2)
    json_path.write_text(json_text, encoding="utf-8")
    js_path.write_text(f"window.__OFERTAS_DATA__ = {json_text};\n", encoding="utf-8")
    return json_path, js_path, len(comparativos)
