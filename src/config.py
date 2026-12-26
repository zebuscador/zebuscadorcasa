"""Configurações centrais da marca, caminhos e leitor leve de .env."""

from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DB_PATH = DATA_DIR / "ofertas.db"
SEED_PATH = DATA_DIR / "seed_produtos.json"
OUTPUT_DIR = BASE_DIR / "output"
SITE_DIR = BASE_DIR / "site"
SITE_DATA_DIR = SITE_DIR / "data"
ENV_PATH = BASE_DIR / ".env"

BRAND_NAME = "Zé Buscador Casa"
BRAND_HANDLE = "@zebuscadorcasa"
BRAND_EMAIL = "zebuscador@gmail.com"
TELEGRAM_URL = "https://t.me/zebuscadorcasa"
WHATSAPP_URL = "https://whatsapp.com/channel/0029VbEXmamJkK7Dyl9bg30i"
DEFAULT_SITE_URL = "https://zebuscador.github.io/zebuscadorcasa/"
BRAND_ICON_PATH = BASE_DIR / "brand" / "avatars" / "avatar_icone.png"

PALETTE = {
    "terracota": "#C85A32",
    "terracota_escura": "#9E401E",
    "verde": "#1E7A55",
    "verde_claro": "#E6F4EE",
    "creme": "#FAF6F1",
    "superficie": "#FFFFFF",
    "borda": "#E5DDD3",
    "carvao": "#1F1D1A",
    "cinza": "#5E5850",
    "ambar": "#D97706",
    "ambar_claro": "#FEF3C7",
}

MARKETPLACE_ORDER = (
    "Mercado Livre",
    "Shopee",
    "Magalu",
    "Amazon",
)


def load_env(env_path: Path = ENV_PATH) -> dict[str, str]:
    """Lê variáveis de um arquivo .env (stdlib apenas) e combina com os.environ."""
    values: dict[str, str] = {}
    if env_path.exists():
        for raw_line in env_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, val = line.partition("=")
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            if key:
                values[key] = val

    merged = dict(values)
    for key, val in os.environ.items():
        if val != "" or key not in merged:
            merged[key] = val
    return merged


def get_site_url() -> str:
    """Retorna a URL configurada do site ou o valor padrão."""
    env = load_env()
    return env.get("SITE_URL") or DEFAULT_SITE_URL
