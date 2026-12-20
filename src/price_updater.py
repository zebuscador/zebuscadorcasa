"""Atualizador automático de preços e histórico diário para links monitoráveis."""

from __future__ import annotations

import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.build_site import build_site_data
from src.card_gen import generate_cards_for_product
from src.config import DB_PATH, OUTPUT_DIR, SITE_DATA_DIR
from src.content_gen import generate_content_for_product
from src.db import listar_comparativos, registrar_oferta
from src.link_extractor import extract_link_metadata
from src.shopee_api import is_shopee_api_configured


def refresh_monitored_prices(
    force_record: bool = False,
    db_path: Path = DB_PATH,
    output_dir: Path = OUTPUT_DIR,
    site_data_dir: Path = SITE_DATA_DIR,
) -> dict[str, Any]:
    """Consulta links monitoráveis (ML e Shopee com API) e grava histórico diário."""
    comparativos = listar_comparativos(db_path=db_path)
    today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    shopee_ready = is_shopee_api_configured()

    atualizados: list[dict[str, Any]] = []
    sem_alteracao: list[dict[str, Any]] = []
    alertas_queda: list[dict[str, Any]] = []
    variacoes_manuais: list[dict[str, Any]] = []
    erros: list[dict[str, Any]] = []
    pulados_sem_api = 0
    produtos_afetados: set[str] = set()

    checked_count = 0
    for comp in comparativos:
        if comp.get("is_exemplo"):
            continue
        pid = comp["id"]
        for oferta in comp.get("ofertas") or []:
            mkt = oferta["marketplace"]
            link = oferta["link_afiliado"]
            is_ml = mkt == "Mercado Livre" or "meli.la" in link.lower()
            is_shopee = mkt == "Shopee" or "shopee" in link.lower()
            if is_shopee and not shopee_ready:
                pulados_sem_api += 1
                continue
            if not is_ml and not is_shopee:
                continue

            if checked_count > 0:
                time.sleep(1.5)
            checked_count += 1

            meta = extract_link_metadata(link)
            novo_preco = meta.get("preco")
            if meta.get("erro") or novo_preco is None or float(novo_preco) <= 0:
                erros.append(
                    {
                        "produto_id": pid,
                        "marketplace": mkt,
                        "erro": meta.get("erro") or "Preço não retornado no link",
                    }
                )
                continue

            preco_ant = float(oferta["preco"])
            novo_val = float(novo_preco)

            if is_shopee and meta.get("tem_variacao_preco"):
                p_min = float(meta.get("preco_min") or novo_val)
                p_max = float(meta.get("preco_max") or novo_val)
                if abs(preco_ant - p_min) >= 0.01:
                    fora_da_faixa = bool(preco_ant < p_min - 0.01 or preco_ant > p_max + 0.01)
                    variacoes_manuais.append(
                        {
                            "produto_id": pid,
                            "nome": comp["nome"],
                            "marketplace": mkt,
                            "preco_salvo": round(preco_ant, 2),
                            "preco_min": round(p_min, 2),
                            "preco_max": round(p_max, 2),
                            "fora_da_faixa": fora_da_faixa,
                        }
                    )
                    continue

            diff = round(novo_val - preco_ant, 2)
            last_date = str(oferta.get("coletado_em") or "")[:10]

            old_frete = (oferta.get("frete_info") or "").strip()
            new_frete = old_frete or None
            if is_ml:
                meta_frete = (meta.get("frete_info") or "").strip()
                if meta_frete:
                    new_frete = meta_frete
                elif re.fullmatch(r"R\$\s*[\d.,]+\s+no\s+Pix", old_frete, re.IGNORECASE):
                    new_frete = None

            frete_changed = (new_frete or "") != old_frete
            should_record = (
                force_record
                or abs(diff) >= 0.01
                or last_date != today_str
                or frete_changed
            )

            if should_record:
                registrar_oferta(
                    produto_id=pid,
                    marketplace=mkt,
                    preco=novo_val,
                    link_afiliado=link,
                    preco_anterior=preco_ant if diff < 0 else oferta.get("preco_anterior"),
                    cupom=oferta.get("cupom"),
                    vendedor=oferta.get("vendedor"),
                    frete_info=new_frete,
                    substituir_historico_hoje=(last_date == today_str),
                    db_path=db_path,
                )
                produtos_afetados.add(pid)
                entry = {
                    "produto_id": pid,
                    "nome": comp["nome"],
                    "marketplace": mkt,
                    "preco_anterior": preco_ant,
                    "preco_novo": novo_val,
                    "diferenca": diff,
                }
                atualizados.append(entry)
                if diff < 0:
                    alertas_queda.append(entry)
            else:
                sem_alteracao.append(
                    {
                        "produto_id": pid,
                        "marketplace": mkt,
                        "preco": novo_val,
                    }
                )

    if produtos_afetados:
        updated_comps = listar_comparativos(db_path=db_path)
        for comp in updated_comps:
            if comp["id"] in produtos_afetados:
                generate_content_for_product(comp, output_dir=output_dir)
                generate_cards_for_product(comp, output_dir=output_dir)
        build_site_data(db_path=db_path, site_data_dir=site_data_dir)

    return {
        "verificados": checked_count,
        "atualizados": atualizados,
        "sem_alteracao": sem_alteracao,
        "alertas_queda": alertas_queda,
        "variacoes_manuais": variacoes_manuais,
        "pulados_sem_api": pulados_sem_api,
        "erros": erros,
    }
