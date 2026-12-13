"""Exporta os comparativos do SQLite para site/data/ofertas.json e site/data/ofertas.js."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.config import BRAND_EMAIL, BRAND_HANDLE, BRAND_NAME, DB_PATH, SITE_DATA_DIR, TELEGRAM_URL
from src.db import init_db, listar_comparativos, listar_cupons


def build_site_data(
    db_path: Path = DB_PATH, site_data_dir: Path = SITE_DATA_DIR
) -> tuple[Path, Path, int]:
    """Gera ofertas.json e ofertas.js para o site estático funcionar via HTTP ou file://."""
    init_db(db_path)
    comparativos = listar_comparativos(db_path=db_path)
    cupons = listar_cupons(apenas_ativos=True, db_path=db_path)
    payload: dict[str, Any] = {
        "gerado_em": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "marca": {
            "nome": BRAND_NAME,
            "handle": BRAND_HANDLE,
            "email": BRAND_EMAIL,
            "telegram": TELEGRAM_URL,
        },
        "produtos": comparativos,
        "cupons": cupons,
    }

    site_data_dir.mkdir(parents=True, exist_ok=True)
    json_path = site_data_dir / "ofertas.json"
    js_path = site_data_dir / "ofertas.js"

    json_text = json.dumps(payload, ensure_ascii=False, indent=2)
    json_path.write_text(json_text, encoding="utf-8")
    js_path.write_text(f"window.__OFERTAS_DATA__ = {json_text};\n", encoding="utf-8")
    return json_path, js_path, len(comparativos)
