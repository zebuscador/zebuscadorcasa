"""Motor de pontuação e classificação de oportunidades de oferta (0 a 100)."""

from __future__ import annotations

from typing import Any

from src.content_gen import format_brl


def calcular_score_comparativo(comp: dict[str, Any]) -> dict[str, Any]:
    """Calcula um score 0-100 e classificação para um comparativo de ofertas."""
    ofertas = comp.get("ofertas") or []
    melhor = comp.get("melhor_oferta")
    economia_reais = float(comp.get("economia_reais") or 0.0)
    economia_pct = float(comp.get("economia_pct") or 0.0)
    eh_menor_hist = bool(comp.get("eh_menor_historico"))
    media_hist = comp.get("media_historica")

    motivos: list[str] = []

    # 1. Spread entre lojas (0-45 pts)
    pts_pct = min(35, round(economia_pct * 1.75))
    if economia_reais >= 50:
        pts_reais = 10
    elif economia_reais >= 25:
        pts_reais = 6
    elif economia_reais >= 10:
        pts_reais = 3
    else:
        pts_reais = 0
    pts_spread = min(45, pts_pct + pts_reais)
    if economia_reais > 0:
        motivos.append(
            f"Spread entre lojas: {format_brl(economia_reais)} ({economia_pct:.1f}%) -> {pts_spread}/45 pts"
        )
    else:
        motivos.append("Sem diferença entre lojas (ou apenas 1 loja) -> 0/45 pts")

    # 2. Cobertura de marketplaces (0-20 pts)
    num_lojas = len(ofertas)
    if num_lojas >= 3:
        pts_cobertura = 20
    elif num_lojas == 2:
        pts_cobertura = 12
    else:
        pts_cobertura = 0
    motivos.append(f"Cobertura: {num_lojas} marketplace(s) -> {pts_cobertura}/20 pts")

    # 3. Histórico de preços (0-25 pts)
    if eh_menor_hist:
        pts_hist = 25
        motivos.append("Histórico: menor preço registrado (2+ dias) -> 25/25 pts")
    elif media_hist and melhor and float(media_hist) > 0:
        media_val = float(media_hist)
        melhor_val = float(melhor["preco"])
        if melhor_val < media_val:
            pts_hist = min(20, 8 + round(((media_val - melhor_val) / media_val) * 80))
            motivos.append(
                f"Histórico: abaixo da média ({format_brl(media_val)}) -> {pts_hist}/25 pts"
            )
        else:
            pts_hist = 5
            motivos.append(
                f"Histórico: igual ou acima da média ({format_brl(media_val)}) -> 5/25 pts"
            )
    else:
        pts_hist = 10
        motivos.append("Histórico: coleta inicial (Dia 1, neutro) -> 10/25 pts")

    # 4. Atratividade comercial (0-10 pts)
    pts_atrat = 0
    if melhor:
        if melhor.get("cupom"):
            pts_atrat += 5
            motivos.append(f"Cupom ativo ({melhor['cupom']}) -> +5 pts")
        melhor_preco = float(
            melhor["preco_final"] if melhor.get("preco_final") is not None else melhor["preco"]
        )
        if 50 <= melhor_preco <= 450:
            pts_atrat += 5
            motivos.append("Ticket ideal de conversão (R$ 50–450) -> +5 pts")
        elif melhor_preco <= 800:
            pts_atrat += 3
            motivos.append("Ticket intermediário (até R$ 800) -> +3 pts")
        else:
            pts_atrat += 1
            motivos.append("Ticket alto (> R$ 800) -> +1 pt")
    pts_atrat = min(10, pts_atrat)

    total = max(0, min(100, pts_spread + pts_cobertura + pts_hist + pts_atrat))
    if total >= 75:
        classificacao = "EXCELENTE"
    elif total >= 55:
        classificacao = "BOA"
    elif total >= 35:
        classificacao = "REGULAR"
    else:
        classificacao = "FRACA"

    return {
        "score": total,
        "classificacao": classificacao,
        "motivos": motivos,
        "detalhes": {
            "spread": pts_spread,
            "cobertura": pts_cobertura,
            "historico": pts_hist,
            "atratividade": pts_atrat,
        },
    }


def calcular_score_pesquisa(ofertas_resumo: list[dict[str, Any]]) -> dict[str, Any]:
    """Monta um comparativo sintético a partir de ofertas pesquisadas e calcula o score."""
    validas = [
        o for o in ofertas_resumo if o.get("preco") is not None and float(o["preco"]) > 0
    ]
    ordenadas = sorted(validas, key=lambda o: float(o["preco"]))

    melhor = ordenadas[0] if ordenadas else None
    maior_preco = max((float(o["preco"]) for o in ordenadas), default=None)

    economia_reais = 0.0
    economia_pct = 0.0
    if melhor and maior_preco and maior_preco > float(melhor["preco"]):
        economia_reais = round(maior_preco - float(melhor["preco"]), 2)
        economia_pct = round((economia_reais / maior_preco) * 100, 1)

    comp = {
        "ofertas": ordenadas,
        "melhor_oferta": melhor,
        "maior_preco": maior_preco,
        "economia_reais": economia_reais,
        "economia_pct": economia_pct,
        "eh_menor_historico": False,
        "media_historica": None,
    }
    score_info = calcular_score_comparativo(comp)
    score_info["economia_reais"] = economia_reais
    score_info["economia_pct"] = economia_pct
    score_info["melhor_oferta"] = melhor
    score_info["maior_preco"] = maior_preco
    return score_info
