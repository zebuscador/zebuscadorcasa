"""Curadoria multi-nicho de produtos elegíveis de cupons via Google Gemini API."""

from __future__ import annotations

import json
import re
from typing import Any

from google import genai
from pydantic import BaseModel, Field

from src.config import load_env

DEFAULT_CURATION_MODEL = "gemini-helium"

NICHE_PROFILES: dict[str, dict[str, Any]] = {
    "casa": {
        "id": "casa",
        "label": "Casa, Cozinha & Eletroportáteis",
        "subcategorias": [
            "Cozinha & Eletroportáteis",
            "Organização & Utilidades",
            "Limpeza & Lavanderia",
            "Ferramentas & Casa",
            "Iluminação & Casa Inteligente",
            "Banho & Cama",
            "Móveis & Decoração",
        ],
        "incluir": (
            "Utensílios e eletroportáteis de cozinha (airfryer, panelas, potes herméticos, "
            "chaleira, processador, escorredor, cafeteira, liquidificador, talheres), "
            "organização doméstica, limpeza/lavanderia (mop, aspirador, lavadora de alta pressão, "
            "extratora, varal), ferramentas e bricolagem para casa (parafusadeira, furadeira, kit "
            "de chaves), iluminação e casa inteligente (lâmpadas LED, spots, luminárias, tomadas e "
            "interruptores Wi-Fi, fechadura digital), banho/cama/mesa (ducha, torneira, toalha, "
            "edredom) e móveis/decoração úteis."
        ),
        "excluir": (
            "Roupas, calçados, tênis, bolsas, bijuterias, maquiagem, perfumes, cosméticos, "
            "suplementos, alimentos/bebidas, remédios, brinquedos infantis sem ligação com casa, "
            "celulares/capinhas/películas, peças avulsas de reposição obscuras (ex.: junta, parafuso "
            "avulso, borracha, resistência) e produtos automotivos."
        ),
    },
    "iluminacao": {
        "id": "iluminacao",
        "label": "Iluminação & Casa Inteligente",
        "subcategorias": [
            "Iluminação LED",
            "Spots & Embutidos",
            "Luminárias & Pendentes",
            "Casa Inteligente (Wi-Fi)",
            "Emergência & Segurança",
        ],
        "incluir": (
            "Lâmpadas LED, spots, painéis de embutir, refletores, fitas LED, luminárias de mesa/"
            "teto/emergência, tomadas e interruptores inteligentes Wi-Fi, controles universais IR, "
            "sensores de presença, fechaduras digitais e dispositivos compatíveis com Alexa/Google Home."
        ),
        "excluir": (
            "Produtos fora de iluminação ou automação residencial (roupas, calçados, cozinha sem "
            "conexão smart, cosméticos, peças industriais pesadas ou acessórios automotivos)."
        ),
    },
    "ferramentas": {
        "id": "ferramentas",
        "label": "Ferramentas, Reforma & Bricolagem",
        "subcategorias": [
            "Ferramentas Elétricas",
            "Ferramentas Manuais",
            "Lavadoras & Compressores",
            "Hidráulica & Elétrica",
            "Medição & EPI",
        ],
        "incluir": (
            "Parafusadeiras, furadeiras, serras, lixadeiras, lavadoras de alta pressão, kits de "
            "ferramentas, alicates, chaves, trenas a laser, níveis, tomadas/disjuntores, torneiras, "
            "duchas, misturadores e acessórios práticos de manutenção residencial."
        ),
        "excluir": (
            "Vestuário comum, calçados sociais/esportivos, cosméticos, alimentos, utensílios "
            "culinários, brinquedos ou eletrônicos pessoais."
        ),
    },
    "tech": {
        "id": "tech",
        "label": "Tecnologia & Informática",
        "subcategorias": [
            "Periféricos & Escritório",
            "Áudio & Fones",
            "Rede & Wi-Fi",
            "Acessórios de Notebook",
            "Smart Home & Gadgets",
        ],
        "incluir": (
            "Mouse, teclado, headset, fone bluetooth, roteador Wi-Fi, hub USB, webcam, suporte de "
            "monitor/notebook, carregadores certificados, power bank, caixa de som e gadgets úteis."
        ),
        "excluir": (
            "Roupas, calçados, cosméticos, cozinha tradicional, móveis sem relação com escritório, "
            "capinhas genéricas baratas ou peças internas avulsas de reparo."
        ),
    },
}


class CuratedItemEvaluation(BaseModel):
    """Avaliação estruturada de um produto elegível de cupom."""

    id: int = Field(description="ID numérico exato do item enviado na entrada.")
    relevante: bool = Field(
        description="True se o produto pertence claramente ao nicho solicitado; False caso contrário."
    )
    score: int = Field(
        ge=0,
        le=100,
        description=(
            "Nota de 0 a 100 de potencial para grupo de ofertas neste nicho "
            "(0-39 fora do nicho/fraco, 40-64 razoável, 65-79 bom, 80-100 excelente oportunidade)."
        ),
    )
    categoria: str = Field(
        description="Subcategoria curta em português (ex.: Cozinha & Eletroportáteis)."
    )
    motivo: str = Field(
        description="Justificativa curta e objetiva em português (até ~85 caracteres)."
    )


class CurationBatchResult(BaseModel):
    """Resultado consolidado de um lote avaliado pelo Gemini."""

    evaluations: list[CuratedItemEvaluation] = Field(
        description="Um veredito para cada item recebido no lote."
    )


def list_niche_profiles() -> list[dict[str, Any]]:
    """Lista os perfis de nicho disponíveis para curadoria no painel."""
    return [
        {
            "id": profile["id"],
            "label": profile["label"],
            "subcategorias": list(profile["subcategorias"]),
        }
        for profile in NICHE_PROFILES.values()
    ]


def get_curation_gemini_config() -> tuple[str, str]:
    """Lê GEMINI_API_KEY e o modelo de curadoria do ambiente/.env."""
    env = load_env()
    api_key = (env.get("GEMINI_API_KEY") or "").strip()
    env_model = (env.get("GEMINI_MODEL") or "").strip()
    # Evita modelos legados/descontinuados caso estejam em .env antigo
    if not env_model or env_model.startswith(("gemini-2.5", "gemini-2.0", "gemini-1.5")):
        model = DEFAULT_CURATION_MODEL
    else:
        model = env_model
    return api_key, model


def _strip_json_fences(raw_text: str) -> str:
    cleaned = (raw_text or "").strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    return cleaned.strip()


def _resolve_niche(nicho: str, nicho_custom: str | None = None) -> tuple[str, str, str, str, list[str]]:
    key = (nicho or "casa").strip().lower()
    if key == "custom" and (nicho_custom or "").strip():
        label = (nicho_custom or "").strip()
        return (
            f"custom:{label.lower()[:40]}",
            label,
            f"Produtos claramente pertencentes à categoria/nicho: {label}.",
            f"Qualquer produto sem relação direta com '{label}', peças avulsas obscuras ou itens genéricos ruins.",
            [label],
        )
    profile = NICHE_PROFILES.get(key) or NICHE_PROFILES["casa"]
    return (
        profile["id"],
        profile["label"],
        profile["incluir"],
        profile["excluir"],
        list(profile["subcategorias"]),
    )


def _build_system_instruction(
    nicho_label: str, incluir: str, excluir: str, subcategorias: list[str]
) -> str:
    sub_txt = ", ".join(subcategorias) if subcategorias else nicho_label
    return (
        "Você é um curador sênior de ofertas de e-commerce brasileiro para canais de promoções "
        "(Telegram e WhatsApp).\n"
        f"Nicho alvo da curadoria: {nicho_label}.\n"
        f"Subcategorias preferenciais: {sub_txt}.\n\n"
        f"INCLUIR (relevante=true): {incluir}\n"
        f"EXCLUIR (relevante=false, score <= 30): {excluir}\n\n"
        "Critérios para a nota 'score' (0 a 100):\n"
        "1. Aderência real ao nicho (se não pertencer ao nicho, relevante=false e score <= 30).\n"
        "2. Apelo comercial em grupos de oferta: utilidade clara no dia a dia, marca conhecida "
        "ou boa reputação (avaliação/número de avaliações quando informado).\n"
        "3. Atratividade do preço e desconto real com o cupom (quando informado).\n"
        "4. Ticket acessível ou custo-benefício forte que incentive compra imediata.\n\n"
        "Avalie TODOS os itens do lote e devolva exatamente um objeto por 'id' recebido, com "
        "'motivo' direto em português (máx. 85 caracteres)."
    )


def curate_items_with_gemini(
    items: list[dict[str, Any]],
    nicho: str = "casa",
    nicho_custom: str | None = None,
    cupom_info: dict[str, Any] | None = None,
    batch_size: int = 35,
) -> dict[str, Any]:
    """Avalia itens capturados em lotes usando Gemini Interactions API + structured output."""
    api_key, model = get_curation_gemini_config()
    if not api_key:
        raise ValueError("GEMINI_API_KEY não configurada no arquivo .env.")

    nicho_key, nicho_label, incluir, excluir, subcategorias = _resolve_niche(
        nicho, nicho_custom
    )
    if not items:
        return {
            "evaluations": [],
            "model": model,
            "nicho_key": nicho_key,
            "nicho_label": nicho_label,
            "total_avaliados": 0,
            "lotes": 0,
        }

    system_instruction = _build_system_instruction(
        nicho_label, incluir, excluir, subcategorias
    )
    cupom_header = ""
    if cupom_info:
        partes = [f"Cupom: {cupom_info.get('codigo') or ''}"]
        if cupom_info.get("desconto_texto"):
            partes.append(f"Desconto: {cupom_info['desconto_texto']}")
        if cupom_info.get("compra_minima"):
            partes.append(f"Mín.: {cupom_info['compra_minima']}")
        if cupom_info.get("desconto_maximo"):
            partes.append(f"Máx.: {cupom_info['desconto_maximo']}")
        cupom_header = "Contexto do cupom — " + " | ".join(partes) + "\n\n"

    safe_batch = max(1, min(int(batch_size or 35), 50))
    client = genai.Client(api_key=api_key)
    all_evals: list[dict[str, Any]] = []
    total_lotes = 0

    for start in range(0, len(items), safe_batch):
        chunk = items[start : start + safe_batch]
        total_lotes += 1
        compact_items = []
        for it in chunk:
            row: dict[str, Any] = {
                "id": int(it["id"]),
                "titulo": str(it.get("titulo") or "")[:160],
            }
            if it.get("preco") is not None:
                row["preco"] = round(float(it["preco"]), 2)
            if it.get("preco_com_cupom") is not None:
                row["preco_com_cupom"] = round(float(it["preco_com_cupom"]), 2)
            if it.get("desconto_pct") is not None:
                row["desconto_pct"] = int(it["desconto_pct"])
            if it.get("vendedor"):
                row["vendedor"] = str(it["vendedor"])[:50]
            if it.get("avaliacao") is not None:
                row["avaliacao"] = round(float(it["avaliacao"]), 2)
            if it.get("total_avaliacoes") is not None:
                row["total_avaliacoes"] = int(it["total_avaliacoes"])
            compact_items.append(row)

        prompt = (
            f"{cupom_header}"
            f"Avalie os {len(compact_items)} produtos abaixo para o nicho '{nicho_label}' "
            "e retorne o JSON exatamente conforme o schema solicitado:\n"
            + json.dumps(compact_items, ensure_ascii=False)
        )

        interaction = client.interactions.create(
            model=model,
            system_instruction=system_instruction,
            input=prompt,
            generation_config={"thinking_level": "low"},
            response_format={
                "type": "text",
                "mime_type": "application/json",
                "schema": CurationBatchResult.model_json_schema(),
            },
            store=False,
        )

        raw_json = _strip_json_fences(interaction.output_text or "")
        parsed = CurationBatchResult.model_validate_json(raw_json)
        for ev in parsed.evaluations:
            all_evals.append(
                {
                    "id": int(ev.id),
                    "relevante": bool(ev.relevante),
                    "score": max(0, min(100, int(ev.score))),
                    "categoria": (ev.categoria or "").strip()[:60] or nicho_label,
                    "motivo": (ev.motivo or "").strip()[:90],
                }
            )

    return {
        "evaluations": all_evals,
        "model": model,
        "nicho_key": nicho_key,
        "nicho_label": nicho_label,
        "total_avaliados": len(all_evals),
        "lotes": total_lotes,
    }
