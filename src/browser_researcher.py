"""Pesquisador assistido via Playwright (Chrome/Edge local) para páginas públicas de busca."""

from __future__ import annotations

import json
import re
import time
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

from src.config import DATA_DIR
from src.link_extractor import DESKTOP_USER_AGENT, parse_brl_price, slugify
from src.scoring import calcular_score_pesquisa

ACCESSORY_BLOCKLIST = {
    "cesto",
    "peca",
    "pecas",
    "reposicao",
    "capa",
    "filtro",
    "refil",
    "suporte",
    "forma",
    "papel",
    "manteiga",
    "borracha",
    "tampa",
    "cabo",
    "grade",
    "alca",
    "puxador",
    "bico",
    "mangueira",
    "silicone",
    "grelha",
    "kit",
}

PT_STOPWORDS = {
    "de",
    "da",
    "do",
    "das",
    "dos",
    "com",
    "para",
    "em",
    "e",
    "a",
    "o",
    "na",
    "no",
    "por",
    "sem",
}

BLOCK_KEYWORDS = (
    "não é possível acessar",
    "nao e possivel acessar",
    "verify you are human",
    "verifique que você é humano",
    "verifique se você é humano",
    "just a moment",
    "access denied",
    "captcha",
    "recaptcha",
    "cloudflare",
)


def _normalize_text(text: str) -> str:
    norm = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"\s+", " ", norm.lower()).strip()


def _tokenize(text: str) -> list[str]:
    norm = _normalize_text(text)
    tokens = re.findall(r"[a-z0-9]+", norm)
    return [t for t in tokens if len(t) >= 2 and t not in PT_STOPWORDS]


def _is_relevant_result(query: str, title: str) -> bool:
    """Filtra acessórios irrelevantes e exige aderência mínima aos termos da busca."""
    if not title or len(title.strip()) < 4:
        return False

    q_norm = _normalize_text(query)
    t_norm = _normalize_text(title)

    q_words = set(_tokenize(q_norm))
    t_words = set(_tokenize(t_norm))
    if not q_words or not t_words:
        return False

    for acc in ACCESSORY_BLOCKLIST:
        if acc in t_words and acc not in q_words:
            return False

    # Tokens de modelo/SKU (misturam letras e números, ex: afn40bi, l99fb, 1350w)
    q_sku_parts = [
        tok for tok in re.findall(r"[a-z0-9-]+", q_norm) if re.search(r"[a-z]", tok) and re.search(r"\d", tok) and len(tok) >= 4
    ]
    for sku in q_sku_parts:
        sku_compact = sku.replace("-", "")
        t_compact = t_norm.replace("-", "").replace(" ", "")
        if sku_compact in t_compact:
            return True

    overlap = sum(1 for tok in q_words if tok in t_words)
    ratio = overlap / len(q_words)
    return ratio >= 0.5


def _detect_block(status: int | None, title: str, url: str, body_snippet: str) -> str | None:
    """Detecta bloqueio anti-bot, CAPTCHA ou parede de login sem tentar contornar."""
    if status in {403, 429, 503}:
        return f"HTTP {status} (bloqueio anti-bot ou limite de taxa)"

    lower_url = url.lower()
    for marker in ("/login", "/account-verification", "/captcha", "/verify", "challenge"):
        if marker in lower_url:
            return f"Redirecionado para verificação/login ({marker})"

    combined = f"{title}\n{body_snippet}".lower()
    for kw in BLOCK_KEYWORDS:
        if kw in combined:
            return f"Página exibiu verificação/bloqueio ('{kw}')"

    return None


def _search_mercado_livre(page: Any, query: str, max_results: int) -> dict[str, Any]:
    slug_query = quote(re.sub(r"\s+", "-", query.strip()))
    search_url = f"https://lista.mercadolivre.com.br/{slug_query}"
    resp = page.goto(search_url, wait_until="domcontentloaded", timeout=25000)
    status = resp.status if resp else None
    title = page.title() or ""
    snippet = page.evaluate("() => (document.body && document.body.innerText || '').slice(0, 1200)")

    block_reason = _detect_block(status, title, page.url, snippet)
    if block_reason:
        return {
            "marketplace": "Mercado Livre",
            "search_url": search_url,
            "blocked": True,
            "block_reason": block_reason,
            "resultados": [],
        }

    try:
        page.wait_for_selector(".ui-search-layout__item, .poly-card", timeout=8000)
    except Exception:
        pass

    raw_items: list[dict[str, Any]] = page.evaluate(
        """
        () => {
          const cards = Array.from(document.querySelectorAll('.ui-search-layout__item, .poly-card'));
          return cards.slice(0, 30).map((card) => {
            const titleEl = card.querySelector('.poly-component__title, .ui-search-item__title, h2 a, h3 a, h2');
            const linkEl = card.querySelector('a.poly-component__title, a.ui-search-link, h2 a, h3 a, a[href*="mercadolivre.com.br/"], a[href*="produto.mercadolivre.com.br/"]');
            let priceText = '';
            const currentBox = card.querySelector('.poly-price__current, .ui-search-price__second-line');
            const priceScope = currentBox || card;
            const moneyEls = Array.from(priceScope.querySelectorAll('.andes-money-amount'));
            for (const el of moneyEls) {
              if (el.closest('s, del, .andes-money-amount--previous')) continue;
              const frac = el.querySelector('.andes-money-amount__fraction');
              const cents = el.querySelector('.andes-money-amount__cents');
              if (frac) {
                priceText = 'R$ ' + frac.textContent.trim() + ',' + (cents ? cents.textContent.trim() : '00');
                break;
              }
            }
            const shipEl = card.querySelector('.poly-component__shipping, .ui-search-item__shipping, .poly-shipping');
            return {
              titulo: titleEl ? titleEl.textContent.trim() : '',
              url: linkEl ? linkEl.href : '',
              preco_texto: priceText,
              frete_info: shipEl ? shipEl.textContent.trim() : ''
            };
          });
        }
        """
    )

    seen_urls: set[str] = set()
    resultados: list[dict[str, Any]] = []
    for item in raw_items:
        titulo = (item.get("titulo") or "").strip()
        url = (item.get("url") or "").split("#")[0].strip()
        preco = parse_brl_price(item.get("preco_texto"))
        if not titulo or not url or preco is None or preco <= 0:
            continue
        if not _is_relevant_result(query, titulo):
            continue
        base_url = url.split("?")[0]
        if base_url in seen_urls:
            continue
        seen_urls.add(base_url)
        resultados.append(
            {
                "marketplace": "Mercado Livre",
                "titulo": titulo,
                "preco": preco,
                "frete_info": (item.get("frete_info") or "").strip() or None,
                "url": base_url,
            }
        )

    resultados.sort(key=lambda r: r["preco"])
    return {
        "marketplace": "Mercado Livre",
        "search_url": search_url,
        "blocked": False,
        "block_reason": None,
        "resultados": resultados[:max_results],
    }


def _search_magalu(page: Any, query: str, max_results: int) -> dict[str, Any]:
    search_url = f"https://www.magazineluiza.com.br/busca/{quote(query.strip())}/"
    resp = page.goto(search_url, wait_until="domcontentloaded", timeout=25000)
    status = resp.status if resp else None
    title = page.title() or ""
    snippet = page.evaluate("() => (document.body && document.body.innerText || '').slice(0, 1200)")

    block_reason = _detect_block(status, title, page.url, snippet)
    if block_reason:
        return {
            "marketplace": "Magalu",
            "search_url": search_url,
            "blocked": True,
            "block_reason": block_reason,
            "resultados": [],
        }

    try:
        page.wait_for_selector('[data-testid="product-card-container"], a[href*="/p/"]', timeout=8000)
    except Exception:
        pass

    # Recheca se houve redirect ou bloqueio tardio após hidratação JS
    title = page.title() or ""
    snippet = page.evaluate("() => (document.body && document.body.innerText || '').slice(0, 1200)")
    block_reason = _detect_block(None, title, page.url, snippet)
    if block_reason:
        return {
            "marketplace": "Magalu",
            "search_url": search_url,
            "blocked": True,
            "block_reason": block_reason,
            "resultados": [],
        }

    raw_items: list[dict[str, Any]] = page.evaluate(
        """
        () => {
          const links = Array.from(document.querySelectorAll('a[href*="/p/"]'));
          return links.slice(0, 35).map((anchor) => {
            const card = anchor.closest('[data-testid="product-card-container"], li, article') || anchor;
            const titleEl = card.querySelector('[data-testid="product-title"], h2, h3');
            const priceEl = card.querySelector('[data-testid="price-value"], [data-testid="price-default"]');
            return {
              titulo: titleEl ? titleEl.textContent.trim() : anchor.textContent.trim(),
              url: anchor.getAttribute('href') || '',
              preco_texto: priceEl ? priceEl.textContent.trim() : card.textContent
            };
          });
        }
        """
    )

    seen_urls: set[str] = set()
    resultados: list[dict[str, Any]] = []
    for item in raw_items:
        titulo = (item.get("titulo") or "").strip()
        raw_url = (item.get("url") or "").strip()
        if not raw_url:
            continue
        if raw_url.startswith("/"):
            raw_url = f"https://www.magazineluiza.com.br{raw_url}"
        base_url = raw_url.split("?")[0].split("#")[0]
        preco = parse_brl_price(item.get("preco_texto"))
        if not titulo or preco is None or preco <= 0:
            continue
        if not _is_relevant_result(query, titulo):
            continue
        if base_url in seen_urls:
            continue
        seen_urls.add(base_url)
        resultados.append(
            {
                "marketplace": "Magalu",
                "titulo": titulo,
                "preco": preco,
                "frete_info": None,
                "url": base_url,
            }
        )

    resultados.sort(key=lambda r: r["preco"])
    return {
        "marketplace": "Magalu",
        "search_url": search_url,
        "blocked": False,
        "block_reason": None,
        "resultados": resultados[:max_results],
    }


def _launch_local_browser(playwright: Any, headless: bool) -> Any:
    """Abre Chrome ou Edge já instalado no Windows sem baixar Chromium extra."""
    last_exc: Exception | None = None
    for channel in ("chrome", "msedge"):
        try:
            return playwright.chromium.launch(channel=channel, headless=headless)
        except Exception as exc:
            last_exc = exc
    raise RuntimeError(
        f"Não foi possível iniciar o Chrome nem o Edge via Playwright: {last_exc}"
    )


def research_product(
    query: str,
    marketplaces: tuple[str, ...] = ("Mercado Livre", "Magalu"),
    max_results: int = 3,
    headless: bool = False,
    save_dir: Path | None = None,
) -> dict[str, Any]:
    """Pesquisa um produto nas páginas públicas dos marketplaces selecionados."""
    from playwright.sync_api import sync_playwright

    handlers = {
        "Mercado Livre": _search_mercado_livre,
        "Magalu": _search_magalu,
    }

    lojas_resultado: list[dict[str, Any]] = []
    with sync_playwright() as p:
        browser = _launch_local_browser(p, headless=headless)
        try:
            context = browser.new_context(
                locale="pt-BR",
                user_agent=DESKTOP_USER_AGENT,
                viewport={"width": 1366, "height": 840},
            )
            page = context.new_page()

            for idx, mkt in enumerate(marketplaces):
                if idx > 0:
                    time.sleep(2.5)
                fn = handlers.get(mkt)
                if not fn:
                    lojas_resultado.append(
                        {
                            "marketplace": mkt,
                            "search_url": None,
                            "blocked": False,
                            "block_reason": f"Marketplace '{mkt}' não suportado no pesquisador.",
                            "resultados": [],
                        }
                    )
                    continue
                try:
                    lojas_resultado.append(fn(page, query, max_results))
                except Exception as exc:
                    lojas_resultado.append(
                        {
                            "marketplace": mkt,
                            "search_url": None,
                            "blocked": True,
                            "block_reason": f"Erro ao consultar {mkt}: {exc}",
                            "resultados": [],
                        }
                    )
        finally:
            browser.close()

    resumo_melhores: list[dict[str, Any]] = []
    for loja in lojas_resultado:
        itens = loja.get("resultados") or []
        if itens:
            resumo_melhores.append(itens[0])

    score_info = calcular_score_pesquisa(resumo_melhores)

    target_dir = save_dir or (DATA_DIR / "pesquisas")
    target_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    report_path = target_dir / f"{slugify(query)}-{ts}.json"

    payload: dict[str, Any] = {
        "query": query,
        "pesquisado_em": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "marketplaces": list(marketplaces),
        "lojas": lojas_resultado,
        "resumo_melhores": resumo_melhores,
        "score": score_info,
        "arquivo_relatorio": str(report_path),
    }
    report_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return payload
