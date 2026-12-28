"""Backend web local (FastAPI) para operar o Zé Buscador Casa no navegador."""

from __future__ import annotations

import json
import shutil
import threading
import webbrowser
from datetime import date, datetime
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from src.ai_matcher import is_gemini_configured
from src.build_site import build_site_data
from src.card_gen import generate_cards_for_product, generate_coupon_card
from src.curation_ai import curate_items_with_gemini, list_niche_profiles
from src.config import (
    BASE_DIR,
    BRAND_HANDLE,
    BRAND_NAME,
    DB_PATH,
    OUTPUT_DIR,
    SITE_DATA_DIR,
    SITE_DIR,
    TELEGRAM_URL,
    WHATSAPP_URL,
    get_site_url,
    load_env,
)
from src.content_gen import (
    _build_social_caption,
    _build_telegram_html,
    build_whatsapp_campaign_text,
    build_whatsapp_coupons_digest,
    build_whatsapp_product_text,
    build_whatsapp_single_coupon_text,
    build_whatsapp_top_text,
    generate_content_for_product,
)
from src.coupon_parser import (
    calculate_coupon_discount,
    parse_coupon_validity_input,
    parse_forwarded_coupons,
    parse_quick_offer_message,
)
from src.db import (
    atualizar_campanha,
    atualizar_cupom_oferta,
    atualizar_cupom_por_id,
    atualizar_curadoria_ia_lote,
    atualizar_curadoria_item_status,
    criar_campanha,
    desativar_campanha_por_id,
    desativar_cupom_por_id,
    desativar_oferta_por_id,
    get_bot_state,
    init_db,
    limpar_curadoria_cupom,
    listar_campanhas,
    listar_comparativos,
    listar_cupons,
    listar_curadoria_itens,
    listar_curadoria_resumo,
    listar_produtos_com_cupom,
    listar_publicacoes_do_dia,
    obter_campanha,
    obter_cupom,
    obter_cupom_por_codigo,
    obter_curadoria_item,
    obter_oferta,
    registrar_oferta,
    remover_produto,
    set_bot_state,
    upsert_cupom,
    upsert_curadoria_itens,
    upsert_produto,
)
from src.link_extractor import (
    classify_affiliate_link,
    detect_marketplace,
    extract_link_metadata,
    slugify,
)
from src.pipeline import publish_site_to_github, run_automation_cycle
from src.price_updater import refresh_monitored_prices
from src.scoring import calcular_score_comparativo
from src.shopee_api import (
    convert_shopee_url_to_affiliate,
    find_matching_shopee_offers_detailed,
    is_shopee_api_configured,
    list_shopee_campaigns,
    search_shopee_extra_commission,
    search_shopee_offers,
    search_shopee_shops,
)
from src.telegram_bot import (
    FILTER_ALIASES,
    TelegramBotClient,
    _format_campaign_post,
    _format_coupons_digest,
    _format_single_coupon_post,
    _format_top_digest,
    _get_top_comparativos,
    _has_significant_price_variation,
)
from src.telegram_publisher import (
    PHOTO_CAPTION_LIMIT,
    _visible_html_length,
    publish_to_telegram,
)

ADMIN_DIR = BASE_DIR / "admin"

_CARD_FILES = {
    "telegram": "card_telegram.png",
    "feed": "card_feed.png",
    "story": "card_story.png",
}


class ProductImportPayload(BaseModel):
    texto: str | None = None
    produto_id: str | None = None
    nome: str | None = None
    categoria: str | None = None
    marca: str | None = None
    destaque: str | None = None
    notas: str | None = None
    imagem_url: str | None = None
    url: str | None = None
    preco: float | None = None
    marketplace: str | None = None
    frete_info: str | None = None
    cupom: str | None = None


class ProductPatchPayload(BaseModel):
    nome: str | None = None
    categoria: str | None = None
    marca: str | None = None
    destaque: str | None = None
    notas: str | None = None
    imagem_url: str | None = None


class OfferCouponPayload(BaseModel):
    cupom_codigo: str | None = None


class AddShopeeOfferPayload(BaseModel):
    preco: float
    link_afiliado: str
    imagem_url: str | None = None
    substituir_historico_hoje: bool = False


class CouponImportPayload(BaseModel):
    texto: str


class CouponPatchPayload(BaseModel):
    link: str | None = None
    titulo: str | None = None
    validade: str | None = None


class CouponDigestPublishPayload(BaseModel):
    loja: str | None = None


class CampaignCreatePayload(BaseModel):
    marketplace: str | None = None
    titulo: str
    desconto_texto: str | None = None
    descricao: str | None = None
    cupom: str | None = None
    validade: str | None = None


class CapturedItemPayload(BaseModel):
    titulo: str
    url_produto: str
    preco: float | None = None
    preco_anterior: float | None = None
    desconto_pct: int | None = None
    imagem_url: str | None = None
    vendedor: str | None = None
    avaliacao: float | None = None
    total_avaliacoes: int | None = None
    frete_info: str | None = None


class CaptureBatchPayload(BaseModel):
    cupom_codigo: str
    marketplace: str = "Mercado Livre"
    pagina_origem: str | None = None
    itens: list[CapturedItemPayload]


class RunCurationPayload(BaseModel):
    cupom_codigo: str | None = None
    nicho: str = "casa"
    nicho_custom: str | None = None
    reavaliar_todos: bool = False
    min_score: int = 65
    max_itens: int = 150


class UpdateCuradoriaStatusPayload(BaseModel):
    status: str


class RegisterCuratedProductPayload(BaseModel):
    link_afiliado: str
    categoria: str | None = None
    nome: str | None = None
    notas: str | None = None
    preco: float | None = None
    vincular_cupom: bool = True
    link_afiliado: str


class CampaignPatchPayload(BaseModel):
    marketplace: str | None = None
    titulo: str | None = None
    desconto_texto: str | None = None
    descricao: str | None = None
    cupom: str | None = None
    validade: str | None = None
    link_afiliado: str | None = None


class ShopeeCadastrarPayload(BaseModel):
    nome: str
    categoria: str = "Cozinha & Organização"
    preco: float
    link_afiliado: str
    imagem_url: str | None = None
    notas: str | None = None


class TopPublishPayload(BaseModel):
    limit: int = 3


class CalendarTogglePayload(BaseModel):
    data: str
    bloco_id: str
    campo: str
    valor: bool | str


class CalendarResetPayload(BaseModel):
    data: str


_DIAS_SEMANA_PT = (
    "Segunda-feira",
    "Terça-feira",
    "Quarta-feira",
    "Quinta-feira",
    "Sexta-feira",
    "Sábado",
    "Domingo",
)

_SHOPEE_ROTATION_QUERIES = (
    "pote hermetico",
    "organizador cozinha",
    "mop giratorio",
    "chaleira eletrica",
    "mini processador alimentos",
    "escorredor louca",
    "utensilios silicone cozinha",
)


def _parse_calendar_date(raw: str | None) -> date:
    if not raw or not raw.strip():
        return date.today()
    try:
        return datetime.strptime(raw.strip()[:10], "%Y-%m-%d").date()
    except ValueError as exc:
        raise HTTPException(
            status_code=422, detail="Data inválida. Use o formato YYYY-MM-DD."
        ) from exc


def _slim_product_suggestion(comp: dict[str, Any] | None) -> dict[str, Any] | None:
    if not comp:
        return None
    melhor = comp.get("melhor_oferta") or {}
    eff = melhor.get("preco_final") if melhor.get("preco_final") is not None else melhor.get("preco")
    return {
        "id": comp["id"],
        "nome": comp["nome"],
        "categoria": comp["categoria"],
        "marketplace": melhor.get("marketplace") or "",
        "preco_efetivo": float(eff) if eff is not None else 0.0,
        "preco_cheio": float(melhor.get("preco") or 0.0),
        "cupom": melhor.get("cupom"),
        "economia_reais": float(comp.get("economia_reais") or 0.0),
        "economia_pct": float(comp.get("economia_pct") or 0.0),
        "score": int((comp.get("score_info") or {}).get("score") or 0),
        "imagem_url": comp.get("imagem_url"),
        "notas": comp.get("notas"),
        "num_lojas": len(comp.get("ofertas") or []),
    }


def _slim_coupon_suggestion(cp: dict[str, Any] | None) -> dict[str, Any] | None:
    if not cp:
        return None
    return {
        "id": cp["id"],
        "codigo": cp["codigo"],
        "marketplace": cp.get("marketplace"),
        "desconto_texto": cp.get("desconto_texto"),
        "titulo": cp.get("titulo"),
        "validade": cp.get("validade"),
        "expira_em": cp.get("expira_em"),
    }


def _slim_campaign_suggestion(camp: dict[str, Any] | None) -> dict[str, Any] | None:
    if not camp:
        return None
    return {
        "id": camp["id"],
        "titulo": camp.get("titulo"),
        "marketplace": camp.get("marketplace"),
        "desconto_texto": camp.get("desconto_texto"),
        "cupom": camp.get("cupom"),
        "validade": camp.get("validade"),
    }


def _load_calendar_state(data_iso: str, db_path: Path) -> dict[str, Any]:
    raw = get_bot_state(f"calendar_{data_iso}", default="{}", db_path=db_path) or "{}"
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except ValueError:
        return {}


def _save_calendar_state(data_iso: str, state: dict[str, Any], db_path: Path) -> None:
    set_bot_state(
        f"calendar_{data_iso}",
        json.dumps(state, ensure_ascii=False),
        db_path=db_path,
    )


def _build_daily_calendar(data_iso: str | None, db_path: Path) -> dict[str, Any]:
    d_obj = _parse_calendar_date(data_iso)
    iso = d_obj.isoformat()
    wd = d_obj.weekday()  # 0=Seg .. 6=Dom
    dia_semana = _DIAS_SEMANA_PT[wd]
    eh_dia_top = wd in (4, 6)  # sexta ou domingo
    eh_payday = (1 <= d_obj.day <= 10) or (15 <= d_obj.day <= 20)

    produtos = [
        _enrich_product(c)
        for c in listar_comparativos(db_path=db_path)
        if not c["is_exemplo"] and c.get("ofertas")
    ]
    cupons_prontos = _list_valid_ready_coupons(db_path)
    cupons_prontos.sort(key=lambda c: (str(c.get("expira_em") or "9999-12-31"), c.get("id") or 0))
    cupons_pendentes = listar_cupons(
        apenas_ativos=True,
        apenas_pendentes=True,
        ocultar_expirados=True,
        db_path=db_path,
    )
    campanhas = listar_campanhas(apenas_ativos=True, db_path=db_path)
    publicados_hoje = listar_publicacoes_do_dia(iso, db_path=db_path)
    saved = _load_calendar_state(iso, db_path)

    # Alertas contextuais
    alertas: list[dict[str, str]] = []
    if cupons_pendentes:
        alertas.append(
            {
                "tipo": "warn",
                "texto": f"{len(cupons_pendentes)} cupom(ns) pendente(s) aguardando link afiliado na aba Cupons.",
            }
        )
    expirando_hoje: list[str] = []
    for cp in cupons_prontos:
        exp_str = str(cp.get("expira_em") or "").strip()
        if not exp_str:
            continue
        try:
            exp_date = datetime.strptime(exp_str[:10], "%Y-%m-%d").date()
            diff_days = (exp_date - d_obj).days
            if diff_days == 0:
                expirando_hoje.append(str(cp["codigo"]))
                alertas.append(
                    {
                        "tipo": "urgent",
                        "texto": f"Cupom {cp['codigo']} ({cp.get('desconto_texto') or cp['marketplace']}) vence HOJE! Faça chamada de urgência à noite.",
                    }
                )
            elif 1 <= diff_days <= 3:
                alertas.append(
                    {
                        "tipo": "warn",
                        "texto": f"Cupom {cp['codigo']} vence em {diff_days} dia(s) ({cp.get('validade')}).",
                    }
                )
        except ValueError:
            continue

    if eh_payday:
        alertas.append(
            {
                "tipo": "info",
                "texto": "Janela de Payday (alto volume de compra no Brasil): priorize cupons ativos e itens de ticket médio!",
            }
        )
    if eh_dia_top:
        alertas.append(
            {
                "tipo": "info",
                "texto": f"Hoje ({dia_semana}) é dia de postar o 🏆 Top da Semana + Plantão do Zé nas redes!",
            }
        )

    # Seleção dinâmica de sugestões sem repetir produtos quando possível
    used_pids: set[str] = set()

    def _pick(candidates: list[dict[str, Any]]) -> dict[str, Any] | None:
        for item in candidates:
            if item["id"] not in used_pids:
                used_pids.add(item["id"])
                return item
        return candidates[0] if candidates else None

    def _best_price(c: dict[str, Any]) -> float:
        m = c.get("melhor_oferta") or {}
        v = m.get("preco_final") if m.get("preco_final") is not None else m.get("preco")
        return float(v) if v is not None else 99999.0

    # Almoço: comparativo forte (2+ lojas, maior economia / score)
    comparativos_fortes = sorted(
        [
            c
            for c in produtos
            if len(c.get("ofertas") or []) >= 2
            and (float(c.get("economia_pct") or 0) >= 12 or float(c.get("economia_reais") or 0) >= 35)
        ],
        key=lambda c: (-(c.get("score_info") or {}).get("score", 0), -float(c.get("economia_reais") or 0)),
    )
    if not comparativos_fortes:
        comparativos_fortes = sorted(
            produtos,
            key=lambda c: (-(c.get("score_info") or {}).get("score", 0), -float(c.get("economia_reais") or 0)),
        )
    prod_almoco = _pick(comparativos_fortes)

    # Manhã: isca barata Shopee (<= 150) ou qualquer item barato
    shopee_baratos = sorted(
        [
            c
            for c in produtos
            if (c.get("melhor_oferta") or {}).get("marketplace") == "Shopee"
            and _best_price(c) <= 150
        ],
        key=lambda c: _best_price(c),
    )
    prod_manha = _pick(shopee_baratos)

    # Início da noite: produto com cupom aplicado (ou 2º melhor score)
    com_cupom = sorted(
        [c for c in produtos if (c.get("melhor_oferta") or {}).get("cupom")],
        key=lambda c: (-(c.get("score_info") or {}).get("score", 0), _best_price(c)),
    )
    prod_noite_inicio = _pick(com_cupom or comparativos_fortes)

    # Impulso noite: item acessível (<= 120)
    acessiveis = sorted(
        [c for c in produtos if _best_price(c) <= 120],
        key=lambda c: (-(c.get("score_info") or {}).get("score", 0), _best_price(c)),
    )
    prod_impulso = _pick(acessiveis)

    q_manha = _SHOPEE_ROTATION_QUERIES[d_obj.toordinal() % len(_SHOPEE_ROTATION_QUERIES)]
    q_tarde = _SHOPEE_ROTATION_QUERIES[(d_obj.toordinal() + 2) % len(_SHOPEE_ROTATION_QUERIES)]
    q_noite = _SHOPEE_ROTATION_QUERIES[(d_obj.toordinal() + 4) % len(_SHOPEE_ROTATION_QUERIES)]

    cupom_destaque = cupons_prontos[0] if cupons_prontos else None
    campanha_destaque = campanhas[d_obj.toordinal() % len(campanhas)] if campanhas else None

    specs: list[dict[str, Any]] = [
        {
            "id": "bloco_manha",
            "horario": "08h30 – 09h30",
            "hora_inicio": 8,
            "hora_fim": 10,
            "periodo": "Manhã",
            "titulo": "Abertura do dia + Higiene + Isca Shopee Extra",
            "objetivo": "Garantir preços atualizados no site, destravar cupons novos e abrir os canais com 1 item barato de alto giro.",
            "dica": "Confira preço e estoque em 5 segundos antes de postar. Priorize Comissão Extra (15%–23%) com nota ≥ 4,7★.",
            "sugestao_produto": _slim_product_suggestion(prod_manha),
            "sugestao_cupom": None,
            "sugestao_campanha": None,
            "shopee_query": q_manha,
            "acao_tipo": "ciclo",
            "destaque_hoje": False,
            "checks": [
                {"key": "ciclo", "label": "Rodar Ciclo completo (atualizar preços + site)"},
                {"key": "triar", "label": "Revisar cupons pendentes (aba Cupons)"},
                {"key": "tg", "label": "Postar isca da manhã no Telegram"},
                {"key": "wa", "label": "Espelhar no Canal do WhatsApp"},
            ],
        },
        {
            "id": "bloco_almoco",
            "horario": "12h00 – 13h30",
            "hora_inicio": 12,
            "hora_fim": 14,
            "periodo": "Almoço (pico celular)",
            "titulo": "Comparativo forte ou ticket médio campeão",
            "objetivo": "Aproveitar o pico do almoço com a maior economia inquestionável do catálogo (≥ 15% ou ≥ R$ 35–40).",
            "dica": "Se o anúncio tiver voltagem ou variação específica (ex.: 220V), reforce no campo Obs.: antes de publicar.",
            "sugestao_produto": _slim_product_suggestion(prod_almoco),
            "sugestao_cupom": None,
            "sugestao_campanha": None,
            "shopee_query": None,
            "acao_tipo": "produto",
            "destaque_hoje": False,
            "checks": [
                {"key": "conferido", "label": "Conferir preço, voltagem e estoque no link"},
                {"key": "tg", "label": "Publicar no Telegram (@zebuscadorcasa)"},
                {"key": "wa", "label": "Postar no Canal do WhatsApp (card + texto)"},
            ],
        },
        {
            "id": "bloco_tarde",
            "horario": "16h00 – 17h00",
            "hora_inicio": 16,
            "hora_fim": 17,
            "periodo": "Tarde",
            "titulo": "Vitrine de loja / campanha ou garimpo Shopee",
            "objetivo": "Movimentar o canal com 1 campanha oficial de marca (estratégia Isca + Vitrine) ou achado novo de Casa & Cozinha.",
            "dica": "Use a seção Lojas / Campanhas para vitrines inteiras (ex.: WAP, Avant) com cupom e data de validade.",
            "sugestao_produto": None,
            "sugestao_cupom": None,
            "sugestao_campanha": _slim_campaign_suggestion(campanha_destaque),
            "shopee_query": q_tarde,
            "acao_tipo": "campanha",
            "destaque_hoje": False,
            "checks": [
                {"key": "tg", "label": "Publicar campanha/achado no Telegram"},
                {"key": "wa", "label": "Espelhar no Canal do WhatsApp"},
            ],
        },
        {
            "id": "bloco_noite_inicio",
            "horario": "19h30 – 20h30",
            "hora_inicio": 19,
            "hora_fim": 21,
            "periodo": "Início da noite",
            "titulo": "Estratégia Isca + Vitrine (Cupom + Produto elegível)",
            "objetivo": "Maior taxa de fechamento de carrinho do dia: soltar o cupom ativo e, ~10 min depois, 1 produto campeão elegível.",
            "dica": "Sempre reforce: copie o código e cole na área de cupons do carrinho antes de finalizar!",
            "sugestao_produto": _slim_product_suggestion(prod_noite_inicio),
            "sugestao_cupom": _slim_coupon_suggestion(cupom_destaque),
            "sugestao_campanha": None,
            "shopee_query": None,
            "acao_tipo": "cupom",
            "destaque_hoje": False,
            "checks": [
                {"key": "cupom_tg", "label": "Postar cupom no Telegram + WhatsApp"},
                {"key": "prod_tg", "label": "Postar produto elegível (~10 min depois)"},
                {"key": "story", "label": "Story rápido 'Cupom do Dia' com Sticker de Link"},
            ],
        },
        {
            "id": "bloco_noite_impulso",
            "horario": "21h00 – 21h30",
            "hora_inicio": 21,
            "hora_fim": 23,
            "periodo": "Noite",
            "titulo": "Compra por impulso + Última chamada",
            "objetivo": "Fechar o dia com 1 item barato desejado (R$ 20–R$ 100) e lembrar se algum cupom forte vence à meia-noite.",
            "dica": (
                f"URGENTE: lembrar dos cupons que vencem hoje: {', '.join(expirando_hoje)}!"
                if expirando_hoje
                else "Itens de baixo atrito ativam o cookie do marketplace (especialmente 7 dias na Shopee)."
            ),
            "sugestao_produto": _slim_product_suggestion(prod_impulso),
            "sugestao_cupom": None,
            "sugestao_campanha": None,
            "shopee_query": q_noite,
            "acao_tipo": "shopee",
            "destaque_hoje": bool(expirando_hoje),
            "checks": [
                {"key": "tg", "label": "Publicar oferta de impulso no Telegram"},
                {"key": "wa", "label": "Espelhar no Canal do WhatsApp"},
            ],
        },
        {
            "id": "bloco_semanal",
            "horario": "Sexta / Domingo",
            "hora_inicio": -1,
            "hora_fim": -1,
            "periodo": "Especial semanal",
            "titulo": "🏆 Top da Semana + Plantão do Zé (Redes)",
            "objetivo": "Publicar o ranking das maiores economias da semana nos canais + Carrossel/Reels com o Zé Buscador levando tráfego novo.",
            "dica": "Lembre de manter #publi logo no início e ativar o selo nativo de conteúdo gerado por IA quando usar o Zé.",
            "sugestao_produto": None,
            "sugestao_cupom": None,
            "sugestao_campanha": None,
            "shopee_query": None,
            "acao_tipo": "top",
            "destaque_hoje": eh_dia_top,
            "checks": [
                {"key": "top_tg", "label": "Publicar Top da Semana no Telegram + WhatsApp"},
                {"key": "social", "label": "Postar Reels / TikTok / Carrossel da semana"},
            ],
        },
    ]

    checks_done = 0
    checks_total = 0
    blocos_concluidos = 0
    for b in specs:
        b_state = saved.get(b["id"]) if isinstance(saved.get(b["id"]), dict) else {}
        b_checks = b_state.get("checks") if isinstance(b_state.get("checks"), dict) else {}
        done_in_block = 0
        for ch in b["checks"]:
            is_done = bool(b_checks.get(ch["key"], False))
            ch["done"] = is_done
            checks_total += 1
            if is_done:
                checks_done += 1
                done_in_block += 1
        b["checks_done"] = done_in_block
        b["checks_total"] = len(b["checks"])
        b["concluido"] = done_in_block == len(b["checks"]) and len(b["checks"]) > 0
        if b["concluido"]:
            blocos_concluidos += 1
        b["nota_usuario"] = str(b_state.get("nota") or "")

    return {
        "data": iso,
        "dia_semana": dia_semana,
        "eh_dia_top": eh_dia_top,
        "eh_payday": eh_payday,
        "checks_done": checks_done,
        "checks_total": checks_total,
        "blocos_concluidos": blocos_concluidos,
        "blocos_total": len(specs),
        "alertas": alertas,
        "publicados_hoje": publicados_hoje,
        "blocos": specs,
    }


def _normalize_store_filter(loja: str | None) -> str | None:
    if not loja or not loja.strip():
        return None
    raw = loja.strip()
    if raw.lower() in {"todos", "todas", "all"}:
        return None
    return FILTER_ALIASES.get(raw.lower(), raw)


def _enrich_product(comp: dict[str, Any]) -> dict[str, Any]:
    data = dict(comp)
    data["score_info"] = calcular_score_comparativo(comp)
    data["card_url"] = f"/api/produtos/{comp['id']}/card/telegram"
    return data


def _regenerate_product_artifacts(
    produto_id: str, db_path: Path, output_dir: Path
) -> dict[str, Any] | None:
    comps = listar_comparativos(produto_id=produto_id, db_path=db_path)
    if not comps:
        return None
    comp = comps[0]
    if comp.get("ofertas"):
        generate_content_for_product(comp, output_dir=output_dir)
        generate_cards_for_product(comp, output_dir=output_dir)
    return comp


def _get_telegram_client_and_channel() -> tuple[TelegramBotClient, str]:
    env = load_env()
    token = (env.get("TELEGRAM_BOT_TOKEN") or "").strip()
    if not token:
        raise HTTPException(
            status_code=400,
            detail="TELEGRAM_BOT_TOKEN não configurado no arquivo .env.",
        )
    channel = (env.get("TELEGRAM_CHAT_ID") or BRAND_HANDLE).strip()
    return TelegramBotClient(token), channel


def _try_convert_shopee(url: str, marketplace_hint: str | None = None) -> tuple[str, bool]:
    clean = url.strip()
    low = clean.lower()
    should_try = is_shopee_api_configured() and (
        marketplace_hint == "Shopee"
        or any(k in low for k in ("shopee", "shope.ee", "shp.ee", "bit.ly"))
    )
    if not should_try:
        return clean, False
    conv = convert_shopee_url_to_affiliate(clean)
    if conv:
        return conv, True
    return clean, False


def _enrich_coupon(cp: dict[str, Any]) -> dict[str, Any]:
    item = dict(cp)
    obs = str(item.get("observacoes") or "")
    item["raw_link"] = (
        obs.replace("LINK_ORIGEM:", "", 1).strip()
        if obs.startswith("LINK_ORIGEM:")
        else None
    )
    return item


def _list_valid_ready_coupons(db_path: Path, loja: str | None = None) -> list[dict[str, Any]]:
    raw = listar_cupons(
        marketplace=loja,
        apenas_ativos=True,
        apenas_com_link=True,
        ocultar_expirados=True,
        db_path=db_path,
    )
    return [
        _enrich_coupon(c)
        for c in raw
        if classify_affiliate_link(c.get("link"), c.get("marketplace"))[0]
    ]


def create_app(
    db_path: Path = DB_PATH,
    output_dir: Path = OUTPUT_DIR,
    site_data_dir: Path = SITE_DATA_DIR,
    admin_dir: Path = ADMIN_DIR,
    site_dir: Path = SITE_DIR,
) -> FastAPI:
    """Cria a aplicação FastAPI local compartilhando o mesmo SQLite e módulos de src/."""
    init_db(db_path)

    app = FastAPI(title=f"{BRAND_NAME} — Painel Local", docs_url="/api/docs")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://127.0.0.1:8765",
            "http://localhost:8765",
        ],
        allow_origin_regex=r"^chrome-extension://.*$",
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    if admin_dir.exists():
        app.mount("/static", StaticFiles(directory=str(admin_dir)), name="static")
    assets_dir = site_dir / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/", include_in_schema=False)
    def serve_index() -> FileResponse:
        index_path = admin_dir / "index.html"
        if not index_path.exists():
            raise HTTPException(status_code=404, detail="admin/index.html não encontrado.")
        return FileResponse(index_path)

    @app.get("/api/status")
    def api_status() -> dict[str, Any]:
        env = load_env()
        produtos = [c for c in listar_comparativos(db_path=db_path) if not c["is_exemplo"]]
        prontos = _list_valid_ready_coupons(db_path)
        pendentes = listar_cupons(
            apenas_ativos=True,
            apenas_pendentes=True,
            ocultar_expirados=True,
            db_path=db_path,
        )
        campanhas = listar_campanhas(apenas_ativos=True, db_path=db_path)
        return {
            "marca": BRAND_NAME,
            "handle": BRAND_HANDLE,
            "produtos": len(produtos),
            "cupons_prontos": len(prontos),
            "cupons_pendentes": len(pendentes),
            "campanhas": len(campanhas),
            "shopee_api": is_shopee_api_configured(),
            "telegram_bot": bool((env.get("TELEGRAM_BOT_TOKEN") or "").strip()),
            "gemini_api": is_gemini_configured(),
            "site_url": get_site_url(),
            "telegram_url": TELEGRAM_URL,
            "whatsapp_url": WHATSAPP_URL,
        }

    # --- PRODUTOS ---

    @app.get("/api/produtos")
    def api_list_produtos() -> dict[str, Any]:
        comps = [
            _enrich_product(c)
            for c in listar_comparativos(db_path=db_path)
            if not c["is_exemplo"]
        ]
        prontos = _list_valid_ready_coupons(db_path)
        return {"produtos": comps, "cupons_prontos": prontos}

    @app.post("/api/produtos/importar")
    def api_importar_produto(payload: ProductImportPayload) -> dict[str, Any]:
        init_db(db_path)
        if payload.texto and payload.texto.strip():
            parsed = parse_quick_offer_message(payload.texto)
        else:
            parsed = {
                "id": None,
                "nome": None,
                "categoria": None,
                "marca": None,
                "destaque": None,
                "notas": None,
                "imagem_url": None,
                "ofertas": [],
            }

        forced_id = (payload.produto_id or parsed.get("id") or "").strip() or None
        nome_in = (payload.nome or parsed.get("nome") or "").strip() or None
        cat_in = (payload.categoria or parsed.get("categoria") or "").strip() or None
        marca_in = (payload.marca if payload.marca is not None else parsed.get("marca"))
        dest_in = (payload.destaque if payload.destaque is not None else parsed.get("destaque"))
        notas_in = (payload.notas if payload.notas is not None else parsed.get("notas"))
        img_in = (payload.imagem_url or parsed.get("imagem_url") or "").strip() or None

        ofertas_raw = list(parsed.get("ofertas") or [])
        if payload.url and payload.url.strip():
            ofertas_raw.append(
                {
                    "url": payload.url.strip(),
                    "preco": payload.preco,
                    "marketplace": (payload.marketplace or "").strip() or detect_marketplace(payload.url.strip()),
                    "frete_info": (payload.frete_info or "").strip() or None,
                    "cupom": (payload.cupom or "").strip().upper() or None,
                }
            )

        existing_comp: dict[str, Any] | None = None
        if forced_id:
            found = listar_comparativos(produto_id=forced_id, db_path=db_path)
            if found:
                existing_comp = found[0]

        if not ofertas_raw:
            raise HTTPException(
                status_code=422,
                detail="Informe pelo menos um link válido de produto.",
            )

        resolved_offers: list[dict[str, Any]] = []
        best_name = nome_in or (existing_comp["nome"] if existing_comp else None)
        best_image = img_in or (existing_comp.get("imagem_url") if existing_comp else None)

        for item in ofertas_raw:
            raw_url = str(item["url"]).strip()
            url_item, _ = _try_convert_shopee(raw_url, item.get("marketplace"))
            meta = extract_link_metadata(url_item)
            mkt = item.get("marketplace") or meta.get("marketplace")
            is_aff, aff_reason = classify_affiliate_link(url_item, mkt)
            if not is_aff:
                raise HTTPException(
                    status_code=422,
                    detail=f"Link recusado ({aff_reason}): {raw_url}",
                )

            preco = item.get("preco") if item.get("preco") is not None else meta.get("preco")
            if (
                item.get("preco") is None
                and mkt == "Shopee"
                and _has_significant_price_variation(meta.get("preco_min"), meta.get("preco_max"))
            ):
                raise HTTPException(
                    status_code=422,
                    detail=(
                        f"Esse anúncio da Shopee tem variações de R$ {meta['preco_min']:.2f} "
                        f"a R$ {meta['preco_max']:.2f}. Informe o preço manual da variação desejada."
                    ),
                )
            if not mkt:
                raise HTTPException(
                    status_code=422,
                    detail=f"Loja não identificada para o link: {raw_url}",
                )
            if preco is None or float(preco) <= 0:
                raise HTTPException(
                    status_code=422,
                    detail=f"Não foi possível obter o preço automaticamente para {mkt}. Informe o preço manual.",
                )
            if not best_name and meta.get("nome"):
                best_name = str(meta["nome"]).strip()
            if not best_image and meta.get("imagem_url"):
                best_image = str(meta["imagem_url"]).strip()

            resolved_offers.append(
                {
                    "marketplace": str(mkt),
                    "url": url_item,
                    "preco": float(preco),
                    "cupom": item.get("cupom"),
                    "frete_info": item.get("frete_info") or meta.get("frete_info"),
                }
            )

        if not best_name:
            raise HTTPException(
                status_code=422,
                detail="Não foi possível detectar o nome do produto. Preencha o campo Nome.",
            )

        produto_id = forced_id or slugify(best_name)
        categoria_final = (
            cat_in
            or (existing_comp["categoria"] if existing_comp else None)
            or "Casa & Cozinha"
        )
        upsert_produto(
            produto_id=produto_id,
            nome=best_name,
            categoria=categoria_final,
            marca=marca_in if marca_in is not None else (existing_comp.get("marca") if existing_comp else None),
            destaque=dest_in if dest_in is not None else (existing_comp.get("destaque") if existing_comp else None),
            imagem_url=best_image,
            notas=notas_in if notas_in is not None else (existing_comp.get("notas") if existing_comp else None),
            is_exemplo=False,
            db_path=db_path,
        )
        for of in resolved_offers:
            registrar_oferta(
                produto_id=produto_id,
                marketplace=of["marketplace"],
                preco=of["preco"],
                link_afiliado=of["url"],
                cupom=of["cupom"],
                frete_info=of["frete_info"],
                substituir_historico_hoje=bool(existing_comp),
                db_path=db_path,
            )

        comp = _regenerate_product_artifacts(produto_id, db_path, output_dir)
        build_site_data(db_path=db_path, site_data_dir=site_data_dir)
        return {"ok": True, "produto": _enrich_product(comp) if comp else None}

    @app.patch("/api/produtos/{slug}")
    def api_patch_produto(slug: str, payload: ProductPatchPayload) -> dict[str, Any]:
        found = listar_comparativos(produto_id=slug, db_path=db_path)
        if not found:
            raise HTTPException(status_code=404, detail="Produto não encontrado.")
        cur = found[0]
        upsert_produto(
            produto_id=slug,
            nome=(payload.nome.strip() if payload.nome and payload.nome.strip() else cur["nome"]),
            categoria=(
                payload.categoria.strip()
                if payload.categoria and payload.categoria.strip()
                else cur["categoria"]
            ),
            marca=(payload.marca.strip() if payload.marca is not None else cur.get("marca")),
            destaque=(
                payload.destaque.strip() if payload.destaque is not None else cur.get("destaque")
            ),
            imagem_url=(
                payload.imagem_url.strip()
                if payload.imagem_url is not None and payload.imagem_url.strip()
                else cur.get("imagem_url")
            ),
            notas=(payload.notas.strip() if payload.notas is not None else cur.get("notas")),
            is_exemplo=False,
            db_path=db_path,
        )
        comp = _regenerate_product_artifacts(slug, db_path, output_dir)
        build_site_data(db_path=db_path, site_data_dir=site_data_dir)
        return {"ok": True, "produto": _enrich_product(comp) if comp else None}

    @app.delete("/api/produtos/{slug}")
    def api_delete_produto(slug: str) -> dict[str, Any]:
        removed = remover_produto(slug, db_path=db_path)
        if not removed:
            raise HTTPException(status_code=404, detail="Produto não encontrado.")
        shutil.rmtree(output_dir / slug, ignore_errors=True)
        build_site_data(db_path=db_path, site_data_dir=site_data_dir)
        return {"ok": True, "produto_id": slug}

    @app.delete("/api/ofertas/{offer_id}")
    def api_delete_oferta(offer_id: int) -> dict[str, Any]:
        removed = desativar_oferta_por_id(
            offer_id, limpar_historico_hoje=True, db_path=db_path
        )
        if not removed:
            raise HTTPException(status_code=404, detail="Oferta não encontrada.")
        pid = str(removed["produto_id"])
        comp = _regenerate_product_artifacts(pid, db_path, output_dir)
        build_site_data(db_path=db_path, site_data_dir=site_data_dir)
        return {"ok": True, "produto": _enrich_product(comp) if comp else None}

    @app.post("/api/ofertas/{offer_id}/cupom")
    def api_set_offer_coupon(
        offer_id: int, payload: OfferCouponPayload
    ) -> dict[str, Any]:
        of = obter_oferta(offer_id, db_path=db_path)
        if not of or not of.get("ativa"):
            raise HTTPException(status_code=404, detail="Oferta não encontrada.")

        codigo_raw = (payload.cupom_codigo or "").strip().upper()
        calculo: dict[str, Any] | None = None
        if codigo_raw:
            cp = obter_cupom_por_codigo(codigo_raw, db_path=db_path)
            if not cp or not cp.get("ativo"):
                raise HTTPException(status_code=404, detail="Cupom não encontrado ou inativo.")
            is_aff, reason = classify_affiliate_link(cp.get("link"), cp.get("marketplace"))
            if not is_aff:
                raise HTTPException(
                    status_code=422,
                    detail=f"Cupom ainda sem link afiliado válido ({reason}).",
                )
            if str(cp.get("marketplace") or "").lower() != str(of.get("marketplace") or "").lower():
                raise HTTPException(
                    status_code=422,
                    detail=f"O cupom {codigo_raw} é de {cp['marketplace']}, mas a oferta é de {of['marketplace']}.",
                )
            calculo = calculate_coupon_discount(float(of["preco"]), cp)
            atualizar_cupom_oferta(offer_id, codigo_raw, db_path=db_path)
        else:
            atualizar_cupom_oferta(offer_id, None, db_path=db_path)

        pid = str(of["produto_id"])
        comp = _regenerate_product_artifacts(pid, db_path, output_dir)
        build_site_data(db_path=db_path, site_data_dir=site_data_dir)
        return {
            "ok": True,
            "calculo": calculo,
            "produto": _enrich_product(comp) if comp else None,
        }

    @app.post("/api/produtos/{slug}/buscar-shopee")
    def api_buscar_shopee_produto(slug: str) -> dict[str, Any]:
        if not is_shopee_api_configured():
            raise HTTPException(
                status_code=400, detail="Shopee Affiliate Open API não configurada no .env."
            )
        found = listar_comparativos(produto_id=slug, db_path=db_path)
        if not found:
            raise HTTPException(status_code=404, detail="Produto não encontrado.")
        comp = found[0]
        ofertas = comp.get("ofertas") or []
        non_shopee = [o for o in ofertas if o.get("marketplace") != "Shopee"]
        if non_shopee:
            ref_price: float | None = min(float(o["preco"]) for o in non_shopee)
        else:
            ref_price = (
                float(comp["melhor_oferta"]["preco"]) if comp.get("melhor_oferta") else None
            )
        return find_matching_shopee_offers_detailed(
            comp["nome"],
            reference_price=ref_price,
            limit=5,
            reference_image_url=comp.get("imagem_url"),
            reference_category=comp.get("categoria"),
        )

    @app.post("/api/produtos/{slug}/adicionar-shopee")
    def api_adicionar_shopee_produto(
        slug: str, payload: AddShopeeOfferPayload
    ) -> dict[str, Any]:
        found = listar_comparativos(produto_id=slug, db_path=db_path)
        if not found:
            raise HTTPException(status_code=404, detail="Produto não encontrado.")
        comp = found[0]
        link_final, _ = _try_convert_shopee(payload.link_afiliado, "Shopee")
        is_aff, reason = classify_affiliate_link(link_final, "Shopee")
        if not is_aff:
            raise HTTPException(
                status_code=422, detail=f"Link Shopee recusado ({reason})."
            )
        if payload.preco <= 0:
            raise HTTPException(status_code=422, detail="Preço deve ser maior que zero.")

        had_shopee = any(o.get("marketplace") == "Shopee" for o in (comp.get("ofertas") or []))
        registrar_oferta(
            produto_id=slug,
            marketplace="Shopee",
            preco=float(payload.preco),
            link_afiliado=link_final,
            substituir_historico_hoje=(had_shopee or payload.substituir_historico_hoje),
            db_path=db_path,
        )
        if not comp.get("imagem_url") and payload.imagem_url:
            upsert_produto(
                produto_id=slug,
                nome=comp["nome"],
                categoria=comp["categoria"],
                imagem_url=payload.imagem_url.strip(),
                is_exemplo=False,
                db_path=db_path,
            )
        updated = _regenerate_product_artifacts(slug, db_path, output_dir)
        build_site_data(db_path=db_path, site_data_dir=site_data_dir)
        return {"ok": True, "produto": _enrich_product(updated) if updated else None}

    @app.get("/api/produtos/{slug}/card/{tipo}")
    def api_produto_card(
        slug: str, tipo: str, refresh: int = Query(default=0)
    ) -> FileResponse:
        filename = _CARD_FILES.get(tipo.lower())
        if not filename:
            raise HTTPException(status_code=404, detail="Tipo de card inválido.")
        comps = listar_comparativos(produto_id=slug, db_path=db_path)
        if not comps or not comps[0].get("ofertas"):
            raise HTTPException(status_code=404, detail="Produto sem ofertas.")
        card_path = output_dir / slug / filename
        if refresh or not card_path.exists():
            generate_cards_for_product(comps[0], output_dir=output_dir)
        if not card_path.exists():
            raise HTTPException(status_code=404, detail="Card não encontrado.")
        return FileResponse(
            card_path,
            media_type="image/png",
            headers={"Cache-Control": "no-store"},
        )

    @app.get("/api/produtos/{slug}/textos")
    def api_produto_textos(slug: str) -> dict[str, Any]:
        comps = listar_comparativos(produto_id=slug, db_path=db_path)
        if not comps:
            raise HTTPException(status_code=404, detail="Produto não encontrado.")
        comp = comps[0]
        site_url = get_site_url()
        return {
            "produto_id": slug,
            "whatsapp": build_whatsapp_product_text(comp, site_url),
            "telegram_html": _build_telegram_html(comp, site_url),
            "social": _build_social_caption(comp),
            "card_url": f"/api/produtos/{slug}/card/telegram?refresh=1",
        }

    @app.post("/api/produtos/{slug}/publicar-telegram")
    def api_publicar_produto_telegram(slug: str) -> dict[str, Any]:
        try:
            return publish_to_telegram(
                produto_id=slug,
                send=True,
                allow_example=False,
                db_path=db_path,
                output_dir=output_dir,
            )
        except Exception as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    # --- CUPONS ---

    @app.get("/api/cupons")
    def api_list_cupons() -> dict[str, Any]:
        prontos = _list_valid_ready_coupons(db_path)
        pendentes = [
            _enrich_coupon(c)
            for c in listar_cupons(
                apenas_ativos=True,
                apenas_pendentes=True,
                ocultar_expirados=True,
                db_path=db_path,
            )
        ]
        return {"prontos": prontos, "pendentes": pendentes}

    @app.post("/api/cupons/importar")
    def api_importar_cupons(payload: CouponImportPayload) -> dict[str, Any]:
        raw_text = (payload.texto or "").strip()
        if not raw_text:
            raise HTTPException(status_code=422, detail="Cole o texto da mensagem de cupons.")
        cupons = parse_forwarded_coupons(raw_text, origem="Painel Web Local")
        if not cupons:
            raise HTTPException(
                status_code=422, detail="Nenhum cupom reconhecido no texto informado."
            )

        salvos_prontos: list[dict[str, Any]] = []
        salvos_pendentes: list[dict[str, Any]] = []
        for cp in cupons:
            raw_link = cp.get("link")
            link_to_save: str | None = raw_link
            obs: str | None = None
            if raw_link:
                link_to_save, _ = _try_convert_shopee(raw_link, cp.get("marketplace"))
                is_aff, _ = classify_affiliate_link(link_to_save, cp.get("marketplace"))
                if not is_aff:
                    link_to_save = None
                    obs = f"LINK_ORIGEM: {raw_link}"

            cid = upsert_cupom(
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
            saved = obter_cupom(cid, db_path=db_path)
            if saved:
                enriched = _enrich_coupon(saved)
                if saved.get("link") and classify_affiliate_link(
                    saved.get("link"), saved.get("marketplace")
                )[0]:
                    salvos_prontos.append(enriched)
                else:
                    salvos_pendentes.append(enriched)

        build_site_data(db_path=db_path, site_data_dir=site_data_dir)
        return {
            "ok": True,
            "salvos_prontos": salvos_prontos,
            "salvos_pendentes": salvos_pendentes,
        }

    @app.get("/api/cupons/resumo/textos")
    def api_cupons_resumo_textos(loja: str | None = Query(default=None)) -> dict[str, Any]:
        filtro = _normalize_store_filter(loja)
        cupons = _list_valid_ready_coupons(db_path, loja=filtro)
        if not cupons:
            raise HTTPException(
                status_code=404, detail="Nenhum cupom pronto com link afiliado encontrado."
            )
        return {
            "count": len(cupons),
            "loja": filtro,
            "whatsapp": build_whatsapp_coupons_digest(cupons, filtro_loja=filtro),
            "telegram_html": _format_coupons_digest(cupons, filtro_loja=filtro),
        }

    @app.post("/api/cupons/resumo/publicar-telegram")
    def api_cupons_resumo_publicar(payload: CouponDigestPublishPayload) -> dict[str, Any]:
        filtro = _normalize_store_filter(payload.loja)
        cupons = _list_valid_ready_coupons(db_path, loja=filtro)
        if not cupons:
            raise HTTPException(
                status_code=404, detail="Nenhum cupom pronto com link afiliado para publicar."
            )
        client, channel = _get_telegram_client_and_channel()
        digest = _format_coupons_digest(cupons, filtro_loja=filtro)
        try:
            res = client.send_text(
                channel, digest, parse_mode="HTML", disable_preview=True
            )
        except Exception as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        return {
            "ok": True,
            "chat_id": channel,
            "message_id": str((res.get("result") or {}).get("message_id", "")),
        }

    @app.patch("/api/cupons/{cid}")
    def api_patch_cupom(cid: int, payload: CouponPatchPayload) -> dict[str, Any]:
        cp = obter_cupom(cid, db_path=db_path)
        if not cp:
            raise HTTPException(status_code=404, detail="Cupom não encontrado.")

        link_to_save: str | None = None
        if payload.link is not None:
            raw_link = payload.link.strip()
            if not raw_link:
                raise HTTPException(status_code=422, detail="Informe uma URL de afiliado válida.")
            link_conv, _ = _try_convert_shopee(raw_link, cp.get("marketplace"))
            is_aff, reason = classify_affiliate_link(link_conv, cp.get("marketplace"))
            if not is_aff:
                raise HTTPException(
                    status_code=422,
                    detail=f"Link recusado ({reason}). Gere seu link pessoal de afiliado.",
                )
            link_to_save = link_conv

        val_to_save: str | None = None
        exp_to_save: str | None = None
        if payload.validade is not None:
            raw_val = payload.validade.strip()
            if raw_val.lower() in {"", "-", "limpar", "remover", "nenhum", "nenhuma"}:
                val_to_save = ""
                exp_to_save = ""
            else:
                parsed_val, parsed_exp = parse_coupon_validity_input(raw_val)
                if not parsed_val:
                    raise HTTPException(
                        status_code=422,
                        detail="Validade não reconhecida. Use ex.: 31/12, 2026-12-31, hoje ou 'mês de dezembro'.",
                    )
                val_to_save = parsed_val
                exp_to_save = parsed_exp or ""

        atualizar_cupom_por_id(
            cid,
            link=link_to_save,
            titulo=payload.titulo,
            validade=val_to_save,
            expira_em=exp_to_save,
            db_path=db_path,
        )
        for pid in listar_produtos_com_cupom(cp["codigo"], db_path=db_path):
            _regenerate_product_artifacts(pid, db_path, output_dir)
        build_site_data(db_path=db_path, site_data_dir=site_data_dir)
        updated = obter_cupom(cid, db_path=db_path)
        return {"ok": True, "cupom": _enrich_coupon(updated) if updated else None}

    @app.delete("/api/cupons/{cid}")
    def api_delete_cupom(cid: int) -> dict[str, Any]:
        cp = obter_cupom(cid, db_path=db_path)
        if not cp:
            raise HTTPException(status_code=404, detail="Cupom não encontrado.")
        affected = listar_produtos_com_cupom(cp["codigo"], db_path=db_path)
        desativar_cupom_por_id(cid, db_path=db_path)
        for pid in affected:
            _regenerate_product_artifacts(pid, db_path, output_dir)
        build_site_data(db_path=db_path, site_data_dir=site_data_dir)
        return {"ok": True, "cupom_id": cid}

    @app.get("/api/cupons/{cid}/card")
    def api_cupom_card(cid: int, refresh: int = Query(default=0)) -> FileResponse:
        cp = obter_cupom(cid, db_path=db_path)
        if not cp:
            raise HTTPException(status_code=404, detail="Cupom não encontrado.")
        card_path = generate_coupon_card(cp, output_dir=output_dir)
        return FileResponse(
            card_path,
            media_type="image/png",
            filename=f"cupom-{cp['codigo']}.png",
            headers={"Cache-Control": "no-store"},
        )

    @app.get("/api/cupons/{cid}/textos")
    def api_cupom_textos(cid: int) -> dict[str, Any]:
        cp = obter_cupom(cid, db_path=db_path)
        if not cp:
            raise HTTPException(status_code=404, detail="Cupom não encontrado.")
        body_html, _ = _format_single_coupon_post(cp)
        return {
            "cupom_id": cid,
            "codigo": cp["codigo"],
            "whatsapp": build_whatsapp_single_coupon_text(cp),
            "telegram_html": body_html,
            "card_url": f"/api/cupons/{cid}/card?refresh=1",
        }

    @app.post("/api/cupons/{cid}/publicar-telegram")
    def api_cupom_publicar(cid: int) -> dict[str, Any]:
        cp = obter_cupom(cid, db_path=db_path)
        if not cp or not cp.get("ativo"):
            raise HTTPException(status_code=404, detail="Cupom não encontrado.")
        is_aff, reason = classify_affiliate_link(cp.get("link"), cp.get("marketplace"))
        if not is_aff:
            raise HTTPException(
                status_code=422, detail=f"Vincule um link afiliado válido antes ({reason})."
            )
        body_html, kb = _format_single_coupon_post(cp)
        client, channel = _get_telegram_client_and_channel()
        try:
            if _visible_html_length(body_html) <= PHOTO_CAPTION_LIMIT:
                card_path = generate_coupon_card(cp, output_dir=output_dir)
                res = client.send_photo(
                    channel,
                    card_path,
                    body_html,
                    reply_markup=kb,
                )
            else:
                res = client.send_text(
                    channel,
                    body_html,
                    parse_mode="HTML",
                    reply_markup=kb,
                    disable_preview=True,
                )
        except Exception as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        return {
            "ok": True,
            "chat_id": channel,
            "message_id": str((res.get("result") or {}).get("message_id", "")),
        }

    # --- CAMPANHAS / LOJAS ---

    @app.get("/api/campanhas")
    def api_list_campanhas() -> dict[str, Any]:
        return {"campanhas": listar_campanhas(apenas_ativos=True, db_path=db_path)}

    @app.post("/api/campanhas")
    def api_create_campanha(payload: CampaignCreatePayload) -> dict[str, Any]:
        titulo = payload.titulo.strip()
        if not titulo:
            raise HTTPException(status_code=422, detail="Informe o título da loja ou campanha.")
        raw_link = payload.link_afiliado.strip()
        link_final, conv = _try_convert_shopee(raw_link, payload.marketplace)
        mkt = "Shopee" if conv else (payload.marketplace or detect_marketplace(link_final) or "Loja")
        is_aff, reason = classify_affiliate_link(link_final, mkt if mkt != "Loja" else None)
        if not is_aff:
            raise HTTPException(
                status_code=422, detail=f"Link recusado ({reason})."
            )
        cid = criar_campanha(
            marketplace=mkt,
            titulo=titulo,
            link_afiliado=link_final,
            desconto_texto=(payload.desconto_texto or "").strip() or None,
            descricao=(payload.descricao or "").strip() or None,
            cupom=(payload.cupom or "").strip().upper() or None,
            validade=(payload.validade or "").strip() or None,
            db_path=db_path,
        )
        build_site_data(db_path=db_path, site_data_dir=site_data_dir)
        return {"ok": True, "campanha": obter_campanha(cid, db_path=db_path)}

    @app.patch("/api/campanhas/{cid}")
    def api_patch_campanha(cid: int, payload: CampaignPatchPayload) -> dict[str, Any]:
        camp = obter_campanha(cid, db_path=db_path)
        if not camp:
            raise HTTPException(status_code=404, detail="Campanha não encontrada.")

        link_final: str | None = None
        mkt_final = payload.marketplace
        if payload.link_afiliado is not None and payload.link_afiliado.strip():
            cand, conv = _try_convert_shopee(payload.link_afiliado, payload.marketplace or camp.get("marketplace"))
            mkt_chk = "Shopee" if conv else (payload.marketplace or detect_marketplace(cand) or camp.get("marketplace"))
            is_aff, reason = classify_affiliate_link(cand, mkt_chk if mkt_chk != "Loja" else None)
            if not is_aff:
                raise HTTPException(status_code=422, detail=f"Link recusado ({reason}).")
            link_final = cand
            if conv:
                mkt_final = "Shopee"

        atualizar_campanha(
            campanha_id=cid,
            titulo=payload.titulo,
            desconto_texto=payload.desconto_texto,
            descricao=payload.descricao,
            cupom=(payload.cupom.strip().upper() if payload.cupom is not None else None),
            validade=payload.validade,
            link_afiliado=link_final,
            marketplace=mkt_final,
            db_path=db_path,
        )
        build_site_data(db_path=db_path, site_data_dir=site_data_dir)
        return {"ok": True, "campanha": obter_campanha(cid, db_path=db_path)}

    @app.delete("/api/campanhas/{cid}")
    def api_delete_campanha(cid: int) -> dict[str, Any]:
        ok = desativar_campanha_por_id(cid, db_path=db_path)
        if not ok:
            raise HTTPException(status_code=404, detail="Campanha não encontrada.")
        build_site_data(db_path=db_path, site_data_dir=site_data_dir)
        return {"ok": True, "campanha_id": cid}

    @app.get("/api/campanhas/{cid}/textos")
    def api_campanha_textos(cid: int) -> dict[str, Any]:
        camp = obter_campanha(cid, db_path=db_path)
        if not camp:
            raise HTTPException(status_code=404, detail="Campanha não encontrada.")
        return {
            "campanha_id": cid,
            "whatsapp": build_whatsapp_campaign_text(camp),
            "telegram_html": _format_campaign_post(camp),
        }

    @app.post("/api/campanhas/{cid}/publicar-telegram")
    def api_campanha_publicar(cid: int) -> dict[str, Any]:
        camp = obter_campanha(cid, db_path=db_path)
        if not camp or not camp.get("ativo"):
            raise HTTPException(status_code=404, detail="Campanha não encontrada.")
        body_html = _format_campaign_post(camp)
        kb = {
            "inline_keyboard": [
                [
                    {
                        "text": f"🛍 Ver loja em oferta ({camp['marketplace']})",
                        "url": str(camp["link_afiliado"]),
                    }
                ]
            ]
        }
        client, channel = _get_telegram_client_and_channel()
        try:
            res = client.send_text(
                channel,
                body_html,
                parse_mode="HTML",
                reply_markup=kb,
                disable_preview=True,
            )
        except Exception as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        return {
            "ok": True,
            "chat_id": channel,
            "message_id": str((res.get("result") or {}).get("message_id", "")),
        }

    # --- GARIMPO SHOPEE ---

    @app.get("/api/shopee/buscar")
    def api_shopee_buscar(
        q: str = Query(..., min_length=1),
        extra: bool = Query(default=True),
        limit: int = Query(default=8, ge=1, le=20),
    ) -> dict[str, Any]:
        if not is_shopee_api_configured():
            raise HTTPException(
                status_code=400, detail="Shopee Affiliate Open API não configurada no .env."
            )
        try:
            items = (
                search_shopee_extra_commission(q.strip(), limit=limit)
                if extra
                else search_shopee_offers(q.strip(), limit=limit)
            )
            return {"query": q.strip(), "extra": extra, "items": items}
        except Exception as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @app.get("/api/shopee/lojas")
    def api_shopee_lojas(
        q: str = Query(default="cozinha"),
        limit: int = Query(default=8, ge=1, le=20),
    ) -> dict[str, Any]:
        if not is_shopee_api_configured():
            raise HTTPException(
                status_code=400, detail="Shopee Affiliate Open API não configurada no .env."
            )
        try:
            shops = search_shopee_shops(q.strip() or "cozinha", limit=limit)
            return {"query": q.strip() or "cozinha", "shops": shops}
        except Exception as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @app.get("/api/shopee/campanhas")
    def api_shopee_campanhas(
        filtro: str | None = Query(default=None),
        limit: int = Query(default=20, ge=1, le=50),
    ) -> dict[str, Any]:
        if not is_shopee_api_configured():
            raise HTTPException(
                status_code=400, detail="Shopee Affiliate Open API não configurada no .env."
            )
        try:
            camps = list_shopee_campaigns(
                filtro=(filtro.strip() if filtro else None), limit=limit
            )
            return {"filtro": filtro, "campanhas": camps}
        except Exception as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @app.post("/api/shopee/cadastrar")
    def api_shopee_cadastrar(payload: ShopeeCadastrarPayload) -> dict[str, Any]:
        nome = payload.nome.strip()
        if not nome:
            raise HTTPException(status_code=422, detail="Nome do produto é obrigatório.")
        if payload.preco <= 0:
            raise HTTPException(status_code=422, detail="Preço deve ser maior que zero.")
        link_final, _ = _try_convert_shopee(payload.link_afiliado, "Shopee")
        is_aff, reason = classify_affiliate_link(link_final, "Shopee")
        if not is_aff:
            raise HTTPException(
                status_code=422, detail=f"Link Shopee recusado ({reason})."
            )
        pid = slugify(nome)
        upsert_produto(
            produto_id=pid,
            nome=nome,
            categoria=payload.categoria.strip() or "Cozinha & Organização",
            imagem_url=(payload.imagem_url or "").strip() or None,
            notas=(payload.notas or "").strip() or None,
            is_exemplo=False,
            db_path=db_path,
        )
        registrar_oferta(
            produto_id=pid,
            marketplace="Shopee",
            preco=float(payload.preco),
            link_afiliado=link_final,
            db_path=db_path,
        )
        comp = _regenerate_product_artifacts(pid, db_path, output_dir)
        build_site_data(db_path=db_path, site_data_dir=site_data_dir)
        return {"ok": True, "produto": _enrich_product(comp) if comp else None}

    # --- AÇÕES GLOBAIS & TOP ---

    @app.post("/api/acoes/atualizar-precos")
    def api_atualizar_precos() -> dict[str, Any]:
        res = refresh_monitored_prices(
            force_record=False,
            db_path=db_path,
            output_dir=output_dir,
            site_data_dir=site_data_dir,
        )
        return {"ok": True, **res}

    @app.post("/api/acoes/subir-site")
    def api_subir_site() -> dict[str, Any]:
        res = publish_site_to_github(db_path=db_path, site_data_dir=site_data_dir)
        return {"ok": True, **res}

    @app.post("/api/acoes/ciclo")
    def api_ciclo_completo() -> dict[str, Any]:
        res = run_automation_cycle(
            force_record=False,
            notify_drops=False,
            git_push=True,
            db_path=db_path,
            output_dir=output_dir,
            site_data_dir=site_data_dir,
        )
        return {"ok": True, **res}

    @app.get("/api/top/textos")
    def api_top_textos(limit: int = Query(default=3, ge=1, le=8)) -> dict[str, Any]:
        top_comps = _get_top_comparativos(limit, db_path=db_path)
        if not top_comps:
            raise HTTPException(
                status_code=404,
                detail="Ainda não há produtos com 2+ lojas e diferença de preço para montar o Top.",
            )
        site_url = get_site_url()
        body_html, _ = _format_top_digest(top_comps, site_url)
        return {
            "count": len(top_comps),
            "whatsapp": build_whatsapp_top_text(top_comps, site_url),
            "telegram_html": body_html,
        }

    @app.post("/api/top/publicar-telegram")
    def api_top_publicar(payload: TopPublishPayload) -> dict[str, Any]:
        n = max(1, min(8, int(payload.limit)))
        top_comps = _get_top_comparativos(n, db_path=db_path)
        if not top_comps:
            raise HTTPException(
                status_code=404,
                detail="Sem comparativos elegíveis para publicar o Top.",
            )
        body_html, kb = _format_top_digest(top_comps, get_site_url())
        client, channel = _get_telegram_client_and_channel()
        try:
            res = client.send_text(
                channel,
                body_html,
                parse_mode="HTML",
                reply_markup=kb,
                disable_preview=True,
            )
        except Exception as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        return {
            "ok": True,
            "chat_id": channel,
            "message_id": str((res.get("result") or {}).get("message_id", "")),
        }

    # --- CALENDÁRIO DIÁRIO (ROTINA DO DIA) ---

    @app.get("/api/calendario")
    def api_calendario(data: str | None = Query(default=None)) -> dict[str, Any]:
        return _build_daily_calendar(data, db_path=db_path)

    @app.post("/api/calendario/marcar")
    def api_calendario_marcar(payload: CalendarTogglePayload) -> dict[str, Any]:
        d_obj = _parse_calendar_date(payload.data)
        iso = d_obj.isoformat()
        state = _load_calendar_state(iso, db_path)
        bloco = state.get(payload.bloco_id)
        if not isinstance(bloco, dict):
            bloco = {"checks": {}, "nota": ""}
        if payload.campo == "nota":
            bloco["nota"] = str(payload.valor or "")[:240]
        else:
            checks = bloco.get("checks")
            if not isinstance(checks, dict):
                checks = {}
            checks[payload.campo] = bool(payload.valor)
            bloco["checks"] = checks
        state[payload.bloco_id] = bloco
        _save_calendar_state(iso, state, db_path)
        return _build_daily_calendar(iso, db_path=db_path)

    @app.post("/api/calendario/resetar")
    def api_calendario_resetar(payload: CalendarResetPayload) -> dict[str, Any]:
        d_obj = _parse_calendar_date(payload.data)
        iso = d_obj.isoformat()
        _save_calendar_state(iso, {}, db_path)
        return _build_daily_calendar(iso, db_path=db_path)

    # --- CURADORIA DE PRODUTOS ELEGÍVEIS DE CUPONS (FASE 2) ---

    @app.get("/api/curadoria/cupons")
    def api_curadoria_cupons() -> dict[str, Any]:
        cupons_ativos = listar_cupons(
            apenas_ativos=True,
            apenas_com_link=False,
            ocultar_expirados=True,
            db_path=db_path,
        )
        resumos = listar_curadoria_resumo(db_path=db_path)
        return {
            "cupons_ativos": cupons_ativos,
            "resumos": resumos,
            "nichos": list_niche_profiles(),
        }

    @app.post("/api/curadoria/capturar")
    def api_curadoria_capturar(payload: CaptureBatchPayload) -> dict[str, Any]:
        codigo = (payload.cupom_codigo or "").strip().upper()
        if not codigo:
            raise HTTPException(status_code=400, detail="Informe o código do cupom.")
        if not payload.itens:
            raise HTTPException(status_code=400, detail="Nenhum produto enviado para captura.")
        try:
            res = upsert_curadoria_itens(
                cupom_codigo=codigo,
                itens=[item.model_dump() for item in payload.itens],
                marketplace=payload.marketplace or "Mercado Livre",
                pagina_origem=payload.pagina_origem,
                db_path=db_path,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return res

    @app.get("/api/curadoria/itens")
    def api_curadoria_itens(
        cupom_codigo: str | None = Query(default=None),
        status: str | None = Query(default=None),
        busca: str | None = Query(default=None),
        preco_min: float | None = Query(default=None),
        preco_max: float | None = Query(default=None),
        ordenacao: str = Query(default="score"),
        limit: int = Query(default=300, ge=1, le=1000),
    ) -> dict[str, Any]:
        itens = listar_curadoria_itens(
            cupom_codigo=cupom_codigo,
            status=status,
            busca=busca,
            preco_min=preco_min,
            preco_max=preco_max,
            ordenacao=ordenacao,
            limit=limit,
            db_path=db_path,
        )
        return {"itens": itens, "total": len(itens)}

    @app.post("/api/curadoria/executar-ia")
    def api_curadoria_executar_ia(payload: RunCurationPayload) -> dict[str, Any]:
        if not is_gemini_configured():
            raise HTTPException(
                status_code=400,
                detail="GEMINI_API_KEY não configurada no arquivo .env.",
            )

        codigo = (payload.cupom_codigo or "").strip().upper()
        if codigo == "TODOS":
            codigo = ""
        nicho = (payload.nicho or "casa").strip().lower()
        nicho_custom = (payload.nicho_custom or "").strip() or None
        nicho_key = (
            f"custom:{nicho_custom.lower()[:40]}"
            if nicho == "custom" and nicho_custom
            else nicho
        )
        min_score = max(0, min(100, int(payload.min_score or 65)))
        max_itens = max(1, min(300, int(payload.max_itens or 150)))

        candidatos = listar_curadoria_itens(
            cupom_codigo=codigo or None,
            status="todos",
            ordenacao="recente",
            limit=1000,
            db_path=db_path,
        )
        if payload.reavaliar_todos:
            elegiveis = [
                it for it in candidatos if it.get("status") not in ("cadastrado", "descartado")
            ]
        else:
            elegiveis = [
                it
                for it in candidatos
                if it.get("status") not in ("cadastrado", "descartado")
                and (it.get("ia_score") is None or it.get("nicho_avaliado") != nicho_key)
            ]

        elegiveis = elegiveis[:max_itens]
        if not elegiveis:
            return {
                "ok": True,
                "avaliados": 0,
                "aprovados": 0,
                "rejeitados": 0,
                "preservados": 0,
                "mensagem": "Nenhum item pendente de avaliação para este filtro.",
                "resumos": listar_curadoria_resumo(db_path=db_path),
            }

        cupom_info = None
        if codigo:
            cupom_info = obter_cupom_por_codigo(codigo, db_path=db_path)

        try:
            ia_res = curate_items_with_gemini(
                items=elegiveis,
                nicho=nicho,
                nicho_custom=nicho_custom,
                cupom_info=cupom_info,
                batch_size=35,
            )
        except Exception as exc:
            raise HTTPException(
                status_code=502,
                detail=f"Falha ao executar curadoria com Gemini: {exc}",
            ) from exc

        counts = atualizar_curadoria_ia_lote(
            updates=ia_res["evaluations"],
            nicho_avaliado=ia_res["nicho_key"],
            min_score=min_score,
            db_path=db_path,
        )
        return {
            "ok": True,
            "avaliados": ia_res["total_avaliados"],
            "lotes": ia_res["lotes"],
            "model": ia_res["model"],
            "nicho_label": ia_res["nicho_label"],
            **counts,
            "resumos": listar_curadoria_resumo(db_path=db_path),
        }

    @app.patch("/api/curadoria/itens/{item_id}")
    def api_curadoria_patch_item(
        item_id: int, payload: UpdateCuradoriaStatusPayload
    ) -> dict[str, Any]:
        item = obter_curadoria_item(item_id, db_path=db_path)
        if not item:
            raise HTTPException(status_code=404, detail="Item não encontrado.")
        try:
            updated = atualizar_curadoria_item_status(
                item_id, payload.status, db_path=db_path
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"ok": True, "item": updated}

    @app.post("/api/curadoria/itens/{item_id}/cadastrar")
    def api_curadoria_cadastrar_item(
        item_id: int, payload: RegisterCuratedProductPayload
    ) -> dict[str, Any]:
        item = obter_curadoria_item(item_id, db_path=db_path)
        if not item:
            raise HTTPException(status_code=404, detail="Item não encontrado.")

        link_afiliado = (payload.link_afiliado or "").strip()
        marketplace = item.get("marketplace") or detect_marketplace(link_afiliado)
        ok_link, reason_link = classify_affiliate_link(link_afiliado, marketplace)
        if not ok_link:
            raise HTTPException(
                status_code=400,
                detail=f"Link de afiliado inválido para {marketplace}: {reason_link}",
            )

        meta: dict[str, Any] = {}
        try:
            meta = extract_link_metadata(link_afiliado) or {}
        except Exception:
            meta = {}

        nome_final = (
            (payload.nome or "").strip()
            or str(meta.get("titulo") or "").strip()
            or str(item.get("titulo") or "").strip()
        )
        if not nome_final:
            raise HTTPException(status_code=400, detail="Não foi possível determinar o nome do produto.")

        categoria_final = (
            (payload.categoria or "").strip()
            or str(item.get("ia_categoria") or "").strip()
            or "Casa & Cozinha"
        )
        preco_final = payload.preco
        if preco_final is None or preco_final <= 0:
            preco_meta = meta.get("preco")
            if preco_meta and float(preco_meta) > 0:
                preco_final = float(preco_meta)
            elif item.get("preco") and float(item["preco"]) > 0:
                preco_final = float(item["preco"])
        if preco_final is None or preco_final <= 0:
            raise HTTPException(
                status_code=400,
                detail="Informe o preço do produto (não foi possível detectar automaticamente).",
            )

        imagem_final = str(meta.get("imagem_url") or item.get("imagem_url") or "").strip() or None
        notas_final = (payload.notas or "").strip() or None
        frete_final = str(meta.get("frete_info") or item.get("frete_info") or "").strip() or None
        vendedor_final = str(item.get("vendedor") or "").strip() or None

        slug = slugify(nome_final)
        upsert_produto(
            produto_id=slug,
            nome=nome_final,
            categoria=categoria_final,
            marca=str(meta.get("marca") or "").strip() or None,
            imagem_url=imagem_final,
            notas=notas_final,
            db_path=db_path,
        )

        cupom_vinculado = None
        if payload.vincular_cupom and item.get("cupom_codigo"):
            codigo_cp = str(item["cupom_codigo"]).strip().upper()
            cupom_row = obter_cupom_por_codigo(codigo_cp, db_path=db_path)
            if cupom_row:
                cupom_vinculado = codigo_cp

        oferta_id = registrar_oferta(
            produto_id=slug,
            marketplace=marketplace,
            preco=round(float(preco_final), 2),
            link_afiliado=link_afiliado,
            preco_anterior=float(item["preco_anterior"]) if item.get("preco_anterior") else None,
            cupom=cupom_vinculado,
            vendedor=vendedor_final,
            frete_info=frete_final,
            db_path=db_path,
        )

        atualizar_curadoria_item_status(
            item_id=item_id,
            status="cadastrado",
            produto_cadastrado_id=slug,
            db_path=db_path,
        )
        build_site_data(db_path=db_path, site_data_dir=site_data_dir)
        return {
            "ok": True,
            "produto_id": slug,
            "oferta_id": oferta_id,
            "nome": nome_final,
            "preco": round(float(preco_final), 2),
            "categoria": categoria_final,
            "cupom_vinculado": cupom_vinculado,
        }

    @app.delete("/api/curadoria/cupons/{cupom_codigo}")
    def api_curadoria_limpar_cupom(
        cupom_codigo: str,
        apenas_rejeitados: bool = Query(default=False),
    ) -> dict[str, Any]:
        removidos = limpar_curadoria_cupom(
            cupom_codigo=cupom_codigo,
            apenas_rejeitados=apenas_rejeitados,
            db_path=db_path,
        )
        return {
            "ok": True,
            "cupom_codigo": cupom_codigo.strip().upper(),
            "removidos": removidos,
        }

    return app


def run_web_admin(
    host: str = "127.0.0.1",
    port: int = 8765,
    open_browser: bool = True,
    db_path: Path = DB_PATH,
) -> int:
    """Inicia o servidor local Uvicorn e abre o navegador no painel administrativo."""
    import uvicorn

    url = f"http://{host}:{port}"
    print(f"Zé Buscador Casa — Painel Web Local em {url}")
    print("Pressione Ctrl+C para encerrar.")
    if open_browser:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    app = create_app(db_path=db_path)
    uvicorn.run(app, host=host, port=port, log_level="info")
    return 0
