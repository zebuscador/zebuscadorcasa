(() => {
  "use strict";

  function cleanText(node) {
    return (node && node.textContent ? node.textContent : "").replace(/\s+/g, " ").trim();
  }

  function parseMoneyAmount(container) {
    if (!container) return null;
    const fracEl = container.querySelector(".andes-money-amount__fraction");
    if (!fracEl) return null;
    const frac = cleanText(fracEl).replace(/\./g, "").replace(/[^\d]/g, "");
    if (!frac) return null;
    const centsEl = container.querySelector(".andes-money-amount__cents");
    const cents = centsEl ? cleanText(centsEl).replace(/[^\d]/g, "").slice(0, 2) : "00";
    const num = Number(`${frac}.${cents.padEnd(2, "0")}`);
    return Number.isFinite(num) && num > 0 ? Math.round(num * 100) / 100 : null;
  }

  function isInsideInstallmentOrPrevious(el, card) {
    if (el.closest("s, del, .andes-money-amount--previous, .poly-price__installments, .ui-search-installments")) {
      return true;
    }
    const parent = el.parentElement;
    if (parent && parent !== card) {
      const pText = cleanText(parent).toLowerCase();
      if (/\b\d+\s*x\b|\bsem juros\b|\bparcelas?\b/.test(pText) && !parent.classList.contains("poly-price__current")) {
        return true;
      }
    }
    return false;
  }

  function cleanProductUrl(rawHref) {
    if (!rawHref) return "";
    try {
      const u = new URL(rawHref, location.href);
      if (!u.hostname.includes("mercadolivre.com.br") && !u.hostname.includes("mercadolibre.com")) {
        return "";
      }
      if (
        u.pathname.includes("/social/") ||
        u.pathname.includes("/cupons") ||
        u.pathname.includes("/ofertas") && !u.pathname.includes("/p/") && !u.pathname.includes("MLB")
      ) {
        return "";
      }
      if (u.hostname.startsWith("click1.mercadolivre.com.br")) {
        return "";
      }
      u.hash = "";
      u.search = "";
      return u.toString().replace(/\/+$/, "");
    } catch {
      return "";
    }
  }

  function pickProductLink(card) {
    const preferred = [
      "a.poly-component__title",
      "a.ui-search-item__group__element",
      "a.ui-search-link",
      "a.promotion-item__link-container",
      "h2 a",
      "h3 a",
    ];
    for (const sel of preferred) {
      const a = card.querySelector(sel);
      if (a && a.href) {
        const cleaned = cleanProductUrl(a.href);
        if (cleaned) return cleaned;
      }
    }
    const links = Array.from(card.querySelectorAll("a[href]"));
    for (const a of links) {
      const href = a.href || "";
      if (/\/p\/MLB\d+|MLB-?\d+/i.test(href)) {
        const cleaned = cleanProductUrl(href);
        if (cleaned) return cleaned;
      }
    }
    for (const a of links) {
      const cleaned = cleanProductUrl(a.href);
      if (cleaned) return cleaned;
    }
    return "";
  }

  function pickImage(card) {
    const img = card.querySelector("img.poly-component__picture, img.ui-search-result-image__element, img.promotion-item__img, img");
    if (!img) return null;
    const candidates = [
      img.getAttribute("data-src"),
      img.getAttribute("data-lazy-src"),
      img.currentSrc,
      img.getAttribute("src"),
    ];
    for (const c of candidates) {
      const val = String(c || "").trim();
      if (val.startsWith("https://") || val.startsWith("http://")) {
        return val;
      }
    }
    return null;
  }

  function parseDiscountPct(card, preco, precoAnterior) {
    const discEl = card.querySelector(
      ".poly-price__disc_label, .ui-search-price__discount, .andes-money-amount__discount, .promotion-item__discount-text"
    );
    if (discEl) {
      const m = cleanText(discEl).match(/(\d{1,2})\s*%/);
      if (m) {
        const n = Number(m[1]);
        if (n > 0 && n < 100) return n;
      }
    }
    if (preco && precoAnterior && precoAnterior > preco) {
      return Math.round((1 - preco / precoAnterior) * 100);
    }
    return null;
  }

  function parseReviews(card) {
    let avaliacao = null;
    let totalAvaliacoes = null;

    const ratingEl = card.querySelector(".poly-reviews__rating, .ui-search-reviews__rating-number");
    if (ratingEl) {
      const rNum = Number(cleanText(ratingEl).replace(",", "."));
      if (Number.isFinite(rNum) && rNum > 0 && rNum <= 5) {
        avaliacao = rNum;
      }
    }

    const totalEl = card.querySelector(".poly-reviews__total, .ui-search-reviews__amount");
    if (totalEl) {
      const tDigits = cleanText(totalEl).replace(/[^\d]/g, "");
      if (tDigits) {
        const tNum = Number(tDigits);
        if (Number.isFinite(tNum) && tNum >= 0) totalAvaliacoes = tNum;
      }
    }
    return { avaliacao, totalAvaliacoes };
  }

  const cardSelector = [
    "li.ui-search-layout__item",
    ".ui-search-layout__item",
    ".poly-card",
    ".promotion-item",
    ".andes-card",
  ].join(",");

  const rawCandidates = Array.from(document.querySelectorAll(cardSelector));
  // Remove containers pais quando já contêm um card filho mais específico
  const cards = rawCandidates.filter((el) => {
    if (el.classList.contains("andes-card") && el.querySelector(".poly-card, .ui-search-layout__item, .promotion-item")) {
      return false;
    }
    if (el.matches(".ui-search-layout__item") && el.querySelector(".poly-card")) {
      return false;
    }
    return true;
  });

  const seenUrls = new Set();
  const itens = [];

  for (const card of cards) {
    const urlProduto = pickProductLink(card);
    if (!urlProduto || seenUrls.has(urlProduto)) continue;

    const titleEl = card.querySelector(
      ".poly-component__title, .ui-search-item__title, .promotion-item__title, h2 a, h3 a, h2, h3"
    );
    const titulo = cleanText(titleEl);
    if (!titulo || titulo.length < 4) continue;

    // Preço atual
    let preco = null;
    const currentBox = card.querySelector(
      ".poly-price__current, .ui-search-price__second-line, .promotion-item__price-additional-info, .andes-money-amount--cents-superscript"
    );
    if (currentBox && currentBox.classList.contains("andes-money-amount")) {
      if (!isInsideInstallmentOrPrevious(currentBox, card)) {
        preco = parseMoneyAmount(currentBox);
      }
    } else if (currentBox) {
      const mEl = currentBox.querySelector(".andes-money-amount");
      if (mEl && !isInsideInstallmentOrPrevious(mEl, card)) {
        preco = parseMoneyAmount(mEl);
      }
    }
    if (preco === null) {
      const moneyEls = Array.from(card.querySelectorAll(".andes-money-amount"));
      for (const el of moneyEls) {
        if (isInsideInstallmentOrPrevious(el, card)) continue;
        const val = parseMoneyAmount(el);
        if (val !== null) {
          preco = val;
          break;
        }
      }
    }

    // Preço anterior
    let precoAnterior = null;
    const prevEl = card.querySelector(
      "s.andes-money-amount, .andes-money-amount--previous, s .andes-money-amount, del .andes-money-amount"
    );
    if (prevEl) {
      precoAnterior = parseMoneyAmount(prevEl);
      if (precoAnterior !== null && preco !== null && precoAnterior <= preco) {
        precoAnterior = null;
      }
    }

    const descontoPct = parseDiscountPct(card, preco, precoAnterior);
    const imagemUrl = pickImage(card);
    const sellerEl = card.querySelector(
      ".poly-component__seller, .ui-search-official-store-label, .ui-search-item__brand-discoverability, .promotion-item__seller"
    );
    const vendedor = cleanText(sellerEl).replace(/^por\s+/i, "") || null;

    const shipEl = card.querySelector(
      ".poly-component__shipping, .ui-search-item__shipping, .poly-shipping, .promotion-item__shipping"
    );
    const freteInfo = cleanText(shipEl) || null;
    const { avaliacao, totalAvaliacoes } = parseReviews(card);

    seenUrls.add(urlProduto);
    itens.push({
      titulo,
      url_produto: urlProduto,
      preco,
      preco_anterior: precoAnterior,
      desconto_pct: descontoPct,
      imagem_url: imagemUrl,
      vendedor,
      avaliacao,
      total_avaliacoes: totalAvaliacoes,
      frete_info: freteInfo,
    });
  }

  return {
    ok: true,
    marketplace: "Mercado Livre",
    pageUrl: location.href.split("#")[0],
    pageTitle: document.title || "",
    itens,
  };
})();
