"""Validação multimodal de correspondência de produtos via Google Gemini API."""

from __future__ import annotations

import base64
import io
import re
from typing import Any, Literal

import requests
from google import genai
from PIL import Image
from pydantic import BaseModel, Field

from src.config import load_env
from src.link_extractor import DESKTOP_USER_AGENT

DEFAULT_GEMINI_MODEL = "gemini-4-hydrogen"
_MAX_IMAGE_BYTES = 5 * 1024 * 1024
_MAX_CANDIDATES = 8

_VERIFIER_SYSTEM_INSTRUCTION = (
    "Você é um auditor rigoroso de correspondência de produtos de e-commerce brasileiro "
    "(nicho Casa, Cozinha e Eletroportáteis). Sua tarefa é comparar um PRODUTO DE REFERÊNCIA "
    "contra candidatos da Shopee e decidir se cada candidato é EXATAMENTE o mesmo produto.\n\n"
    "Política de ZERO FALSOS POSITIVOS: na dúvida entre dois modelos parecidos, marque como "
    "'different'. Nunca aprove um modelo apenas por ser da mesma marca ou categoria.\n\n"
    "Critérios obrigatórios de comparação:\n"
    "1. Marca e linha/modelo exato (ex.: AFN-40-BI != AFN-50-BI, WL 1800 != WL 2600).\n"
    "2. Capacidade, tamanho, litragem ou dimensões (ex.: 4L != 5L, 127V/220V OK como variação).\n"
    "3. Potência, material e especificações técnicas.\n"
    "4. Quantidade de peças / kit vs. unidade avulsa.\n"
    "5. Acessórios, cestos, filtros, tampas, capas, mangueiras ou peças de reposição são SEMPRE 'different'.\n"
    "6. Aparência visual nas fotos (quando fornecidas): formato, painel, botões, tampa e proporções devem corresponder.\n\n"
    "Valores permitidos para 'verdict':\n"
    "- 'exact': exatamente o mesmo produto, modelo e especificação.\n"
    "- 'variant': exatamente o mesmo modelo/capacidade/potência, variando apenas cor ou voltagem (110V/127V/220V).\n"
    "- 'different': modelo diferente, tamanho/potência diferente, kit vs. unidade, acessório ou dúvida."
)


class CandidateVerdict(BaseModel):
    """Veredito estruturado para um candidato da Shopee."""

    index: int = Field(description="Índice 1-based do candidato avaliado.")
    verdict: Literal["exact", "variant", "different"] = Field(
        description="exact = mesmo produto; variant = mesma linha/modelo mudando só cor ou voltagem; different = outro produto/modelo/acessório."
    )
    confidence: int = Field(
        ge=0,
        le=100,
        description="Confiança de 0 a 100 na classificação.",
    )
    reason: str = Field(
        description="Justificativa curta em português (até ~90 caracteres)."
    )


class MatchVerificationResult(BaseModel):
    """Resultado consolidado da auditoria de candidatos."""

    reference_summary: str = Field(
        description="Resumo curto do produto de referência (marca, tipo, modelo e especificação principal)."
    )
    verdicts: list[CandidateVerdict] = Field(
        description="Lista de vereditos para os candidatos avaliados."
    )


def get_gemini_config() -> tuple[str, str]:
    """Lê GEMINI_API_KEY e GEMINI_MODEL do ambiente/.env."""
    env = load_env()
    api_key = (env.get("GEMINI_API_KEY") or "").strip()
    model = (env.get("GEMINI_MODEL") or DEFAULT_GEMINI_MODEL).strip() or DEFAULT_GEMINI_MODEL
    return api_key, model


def is_gemini_configured() -> bool:
    """Indica se GEMINI_API_KEY está configurada."""
    api_key, _ = get_gemini_config()
    return bool(api_key)


def _fetch_thumbnail_jpeg_b64(
    url: str, max_size: int = 384, timeout: int = 6
) -> str | None:
    """Baixa uma imagem de produto e converte para miniatura JPEG em base64."""
    clean_url = (url or "").strip()
    if not clean_url.startswith(("http://", "https://")):
        return None
    try:
        resp = requests.get(
            clean_url,
            headers={"User-Agent": DESKTOP_USER_AGENT},
            timeout=timeout,
            stream=True,
        )
        if resp.status_code >= 400:
            return None

        chunks: list[bytes] = []
        total = 0
        for chunk in resp.iter_content(chunk_size=65536):
            if not chunk:
                continue
            total += len(chunk)
            if total > _MAX_IMAGE_BYTES:
                return None
            chunks.append(chunk)
        raw_bytes = b"".join(chunks)
        if not raw_bytes:
            return None

        with Image.open(io.BytesIO(raw_bytes)) as img:
            rgb = img.convert("RGB")
            rgb.thumbnail((max_size, max_size))
            out = io.BytesIO()
            rgb.save(out, format="JPEG", quality=75, optimize=True)
            return base64.b64encode(out.getvalue()).decode("ascii")
    except Exception:
        return None


def _strip_json_fences(raw_text: str) -> str:
    cleaned = (raw_text or "").strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    return cleaned.strip()


def check_gemini_api() -> dict[str, Any]:
    """Valida a chave GEMINI_API_KEY com uma chamada leve à Interactions API."""
    api_key, model = get_gemini_config()
    if not api_key:
        raise ValueError("GEMINI_API_KEY não configurada no arquivo .env.")
    client = genai.Client(api_key=api_key)
    interaction = client.interactions.create(
        model=model,
        input="Responda apenas OK.",
        generation_config={"thinking_level": "low"},
        store=False,
    )
    return {
        "ok": True,
        "model": model,
        "reply": (interaction.output_text or "").strip(),
    }


def verify_shopee_candidates_with_ai(
    reference_name: str,
    candidates: list[dict[str, Any]],
    reference_price: float | None = None,
    reference_image_url: str | None = None,
    reference_category: str | None = None,
    min_confidence: int = 70,
    use_images: bool = True,
) -> dict[str, Any]:
    """Valida via Gemini quais candidatos da Shopee são exatamente o produto de referência."""
    api_key, model = get_gemini_config()
    if not api_key:
        raise ValueError("GEMINI_API_KEY não configurada no arquivo .env.")

    pool = [dict(c) for c in candidates[:_MAX_CANDIDATES]]
    if not pool:
        return {
            "matches": [],
            "rejected": [],
            "reference_summary": reference_name,
            "model": model,
            "images_used": 0,
        }

    ref_lines = [f"PRODUTO DE REFERÊNCIA: {reference_name.strip()}"]
    if reference_category:
        ref_lines.append(f"Categoria: {reference_category.strip()}")
    if reference_price and reference_price > 0:
        ref_lines.append(f"Preço de referência em outra loja: R$ {reference_price:.2f}")

    input_parts: list[dict[str, Any]] = [
        {"type": "text", "text": "\n".join(ref_lines)}
    ]
    images_count = 0

    if use_images and reference_image_url:
        ref_b64 = _fetch_thumbnail_jpeg_b64(reference_image_url)
        if ref_b64:
            images_count += 1
            input_parts.append({"type": "text", "text": "Foto do produto de referência:"})
            input_parts.append(
                {"type": "image", "data": ref_b64, "mime_type": "image/jpeg"}
            )

    for idx, item in enumerate(pool, start=1):
        preco = float(item.get("preco_min") or 0.0)
        vendas = int(item.get("vendas") or 0)
        nome = str(item.get("nome") or "").strip()
        input_parts.append(
            {
                "type": "text",
                "text": f"CANDIDATO #{idx}: {nome} | Preço: R$ {preco:.2f} | Vendas: {vendas}",
            }
        )
        if use_images and item.get("imagem_url"):
            cand_b64 = _fetch_thumbnail_jpeg_b64(str(item["imagem_url"]))
            if cand_b64:
                images_count += 1
                input_parts.append(
                    {"type": "image", "data": cand_b64, "mime_type": "image/jpeg"}
                )

    input_parts.append(
        {
            "type": "text",
            "text": (
                f"Avalie todos os {len(pool)} candidatos (#1 a #{len(pool)}) e retorne os "
                "vereditos no schema JSON solicitado, com 'reason' curto em português."
            ),
        }
    )

    client = genai.Client(api_key=api_key)
    interaction = client.interactions.create(
        model=model,
        system_instruction=_VERIFIER_SYSTEM_INSTRUCTION,
        input=input_parts,
        generation_config={"thinking_level": "low"},
        response_format={
            "type": "text",
            "mime_type": "application/json",
            "schema": MatchVerificationResult.model_json_schema(),
        },
        store=False,
    )

    raw_json = _strip_json_fences(interaction.output_text or "")
    parsed = MatchVerificationResult.model_validate_json(raw_json)

    approved_pairs: list[tuple[tuple[int, int, float], dict[str, Any]]] = []
    rejected_details: list[dict[str, Any]] = []
    seen_indices: set[int] = set()

    for v in parsed.verdicts:
        if v.index in seen_indices or v.index < 1 or v.index > len(pool):
            continue
        seen_indices.add(v.index)
        item = dict(pool[v.index - 1])
        reason_clean = v.reason.strip()[:90]
        if v.verdict in ("exact", "variant") and v.confidence >= min_confidence:
            item["ai_verified"] = True
            item["ai_verdict"] = v.verdict
            item["ai_confidence"] = int(v.confidence)
            item["ai_reason"] = reason_clean
            sort_key = (
                0 if v.verdict == "exact" else 1,
                -int(v.confidence),
                float(item.get("preco_min") or 0.0),
            )
            approved_pairs.append((sort_key, item))
        else:
            rejected_details.append(
                {
                    "index": v.index,
                    "nome": item.get("nome"),
                    "verdict": v.verdict,
                    "confidence": int(v.confidence),
                    "reason": reason_clean,
                }
            )

    for idx, item in enumerate(pool, start=1):
        if idx not in seen_indices:
            rejected_details.append(
                {
                    "index": idx,
                    "nome": item.get("nome"),
                    "verdict": "different",
                    "confidence": 0,
                    "reason": "Não avaliado no retorno da IA.",
                }
            )

    approved_pairs.sort(key=lambda pair: pair[0])
    return {
        "matches": [pair[1] for pair in approved_pairs],
        "rejected": rejected_details,
        "reference_summary": parsed.reference_summary.strip(),
        "model": model,
        "images_used": images_count,
    }
