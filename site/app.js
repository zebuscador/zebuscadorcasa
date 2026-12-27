(function () {
  "use strict";

  const state = {
    produtos: [],
    campanhas: [],
    cupons: [],
    categoria: "Todas",
    somenteCupom: false,
    busca: "",
    ordenacao: "economia",
  };

  const els = {
    banner: document.getElementById("example-banner"),
    quickNav: document.getElementById("quick-nav"),
    qnavOffers: document.getElementById("qnav-offers"),
    qnavOffersCount: document.getElementById("qnav-offers-count"),
    qnavCoupons: document.getElementById("qnav-coupons"),
    qnavCouponsCount: document.getElementById("qnav-coupons-count"),
    qnavCampaigns: document.getElementById("qnav-campaigns"),
    qnavCampaignsCount: document.getElementById("qnav-campaigns-count"),
    searchInput: document.getElementById("search-input"),
    sortSelect: document.getElementById("sort-select"),
    filterForm: document.getElementById("filter-form"),
    categories: document.getElementById("category-filters"),
    status: document.getElementById("results-status"),
    grid: document.getElementById("offers-grid"),
    campaignsSection: document.getElementById("campaigns-section"),
    campaignsStatus: document.getElementById("campaigns-status"),
    campaignsGrid: document.getElementById("campaigns-grid"),
    couponsSection: document.getElementById("coupons-section"),
    couponsStatus: document.getElementById("coupons-status"),
    couponsGrid: document.getElementById("coupons-grid"),
    generatedAt: document.getElementById("generated-at"),
  };

  const copyTimers = new WeakMap();
  let lastCopyMessage = "";

  function legacyCopyText(text) {
    const previousFocus = document.activeElement;
    const field = Object.assign(document.createElement("textarea"), { value: text });
    field.setAttribute("readonly", "");
    field.style.cssText = "position:fixed;inset-block-start:0;opacity:0";
    document.body.append(field);
    field.select();
    try {
      return document.execCommand("copy");
    } finally {
      field.remove();
      if (previousFocus && typeof previousFocus.focus === "function") {
        previousFocus.focus({ preventScroll: true });
      }
    }
  }

  function reportCopyFeedback(button, ok) {
    const tip = button.nextElementSibling;
    clearTimeout(copyTimers.get(button));
    button.removeAttribute("data-copied");
    button.removeAttribute("data-failed");
    let message = ok ? "Copiado!" : "Falha ao copiar";
    if (message === lastCopyMessage) {
      message += "\u00A0";
    }
    lastCopyMessage = message;
    if (tip) {
      tip.textContent = "";
    }
    void button.offsetWidth;
    button.setAttribute(ok ? "data-copied" : "data-failed", "");
    if (tip) {
      requestAnimationFrame(function () {
        tip.textContent = message;
      });
    }
    copyTimers.set(
      button,
      setTimeout(function () {
        button.removeAttribute("data-copied");
        button.removeAttribute("data-failed");
        if (tip) {
          tip.textContent = "";
        }
      }, 2000)
    );
  }

  async function copyFromTarget(button, target) {
    if (!target) return;
    const text = target.matches("input, textarea")
      ? target.value
      : target.innerText.trim();
    if (!text) return;
    try {
      await navigator.clipboard.writeText(text);
      reportCopyFeedback(button, true);
    } catch {
      const ok = legacyCopyText(text);
      reportCopyFeedback(button, Boolean(ok));
    }
  }

  function createSvgIcon(kind) {
    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns, "svg");
    svg.setAttribute("width", "15");
    svg.setAttribute("height", "15");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("fill", "none");
    svg.setAttribute("stroke", "currentColor");
    svg.setAttribute("stroke-width", "2.2");
    svg.setAttribute("stroke-linecap", "round");
    svg.setAttribute("stroke-linejoin", "round");
    svg.setAttribute("aria-hidden", "true");
    svg.setAttribute("class", kind === "check" ? "icon-check" : "icon-copy");

    if (kind === "check") {
      const poly = document.createElementNS(ns, "polyline");
      poly.setAttribute("points", "20 6 9 17 4 12");
      svg.appendChild(poly);
    } else {
      const rect = document.createElementNS(ns, "rect");
      rect.setAttribute("x", "9");
      rect.setAttribute("y", "9");
      rect.setAttribute("width", "13");
      rect.setAttribute("height", "13");
      rect.setAttribute("rx", "2");
      const path = document.createElementNS(ns, "path");
      path.setAttribute("d", "M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1");
      svg.appendChild(rect);
      svg.appendChild(path);
    }
    return svg;
  }

  function formatBRL(value) {
    if (value === null || value === undefined || Number.isNaN(Number(value))) {
      return "—";
    }
    return Number(value).toLocaleString("pt-BR", {
      style: "currency",
      currency: "BRL",
    });
  }

  function createEl(tag, className, textContent) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (textContent !== undefined && textContent !== null) {
      node.textContent = String(textContent);
    }
    return node;
  }

  let inlineCopySeq = 0;

  function buildCopyControl(targetId) {
    const copyWrap = createEl("span", "copy-wrap");
    const copyBtn = createEl("button", "coupon-copy-btn");
    copyBtn.type = "button";
    copyBtn.setAttribute("command", "--copy");
    copyBtn.setAttribute("commandfor", targetId);
    copyBtn.appendChild(createSvgIcon("copy"));
    copyBtn.appendChild(createSvgIcon("check"));
    copyBtn.appendChild(createEl("span", null, "Copiar"));
    copyWrap.appendChild(copyBtn);

    const tip = createEl("span", "copy-tip");
    tip.setAttribute("role", "status");
    copyWrap.appendChild(tip);
    return copyWrap;
  }

  function getTodayPlainISO() {
    if (typeof Temporal !== "undefined" && Temporal.Now && Temporal.Now.plainDateISO) {
      return Temporal.Now.plainDateISO().toString();
    }
    const now = new Date();
    const y = String(now.getFullYear());
    const m = String(now.getMonth() + 1).padStart(2, "0");
    const d = String(now.getDate()).padStart(2, "0");
    return y + "-" + m + "-" + d;
  }

  function isDateExpired(expiraEm) {
    if (!expiraEm) return false;
    const raw = String(expiraEm).trim();
    if (!/^\d{4}-\d{2}-\d{2}$/.test(raw)) return false;
    if (typeof Temporal !== "undefined" && Temporal.PlainDate) {
      try {
        const expDate = Temporal.PlainDate.from(raw);
        const today = Temporal.Now.plainDateISO();
        return Temporal.PlainDate.compare(expDate, today) < 0;
      } catch {
        return raw < getTodayPlainISO();
      }
    }
    return raw < getTodayPlainISO();
  }

  function effectivePrice(of) {
    if (!of) return 0;
    const val = of.preco_final !== undefined && of.preco_final !== null ? of.preco_final : of.preco;
    return Number(val);
  }

  function appliedCoupon(of) {
    if (!of || !of.cupom_info || !of.cupom_info.aplicavel) return null;
    if (isDateExpired(of.cupom_info.expira_em)) return null;
    return effectivePrice(of) < Number(of.preco) ? of.cupom_info : null;
  }

  function getBestExclusiveCoupon(prod) {
    if (!prod || !Array.isArray(prod.ofertas)) return null;
    let best = null;
    prod.ofertas.forEach(function (of) {
      const ci = appliedCoupon(of);
      if (!ci) return;
      if (!best || Number(ci.desconto_reais || 0) > Number(best.desconto_reais || 0)) {
        best = ci;
      }
    });
    return best;
  }

  function formatShortBRDate(isoDate) {
    const m = String(isoDate || "").trim().match(/^(\d{4})-(\d{2})-(\d{2})$/);
    if (!m) return "";
    return m[3] + "/" + m[2];
  }

  function formatLowestHistoryBadge(prod) {
    const dias = Number((prod && prod.dias_monitorados) || 0);
    if (dias >= 7) {
      return "📉 Menor preço em " + dias + " dias";
    }
    return "📉 Menor preço monitorado";
  }

  function formatCouponRules(cupom) {
    const rules = [];
    if (cupom.compra_minima) rules.push("Compra mín.: " + cupom.compra_minima);
    if (cupom.desconto_maximo) rules.push("Desc. máx.: " + cupom.desconto_maximo);
    if (cupom.validade) {
      const valStr = String(cupom.validade).trim();
      rules.push(/^(?:somente|apenas|s[oó]|hoje)/i.test(valStr) ? "Válido " + valStr : "Válido até " + valStr);
    }
    return rules;
  }

  function normalizeProduct(prod) {
    const clone = Object.assign({}, prod);
    const ofertas = (Array.isArray(prod.ofertas) ? prod.ofertas : []).map(function (rawOf) {
      const of = Object.assign({}, rawOf);
      const basePrice = Number(of.preco);
      let ci = of.cupom_info && typeof of.cupom_info === "object" ? Object.assign({}, of.cupom_info) : null;
      if (ci && isDateExpired(ci.expira_em)) {
        ci = null;
        of.cupom = null;
      }
      of.cupom_info = ci;
      if (ci && ci.aplicavel && Number(ci.preco_com_cupom) < basePrice) {
        of.preco_final = Number(ci.preco_com_cupom);
      } else {
        of.preco_final = basePrice;
      }
      return of;
    });

    ofertas.sort(function (a, b) {
      const diffEff = effectivePrice(a) - effectivePrice(b);
      if (diffEff !== 0) return diffEff;
      const diffBase = Number(a.preco) - Number(b.preco);
      if (diffBase !== 0) return diffBase;
      return Number(b.id || 0) - Number(a.id || 0);
    });

    clone.ofertas = ofertas;
    clone.melhor_oferta = ofertas.length > 0 ? ofertas[0] : null;
    clone.maior_preco = ofertas.reduce(function (mx, of) {
      const p = effectivePrice(of);
      return mx === null || p > mx ? p : mx;
    }, null);

    if (clone.melhor_oferta && clone.maior_preco !== null && clone.maior_preco > effectivePrice(clone.melhor_oferta)) {
      clone.economia_reais = Math.round((clone.maior_preco - effectivePrice(clone.melhor_oferta)) * 100) / 100;
      clone.economia_pct = Math.round((clone.economia_reais / clone.maior_preco) * 1000) / 10;
    } else {
      clone.economia_reais = 0;
      clone.economia_pct = 0;
    }
    return clone;
  }

  function buildSummaryText(prod) {
    const lines = [prod.nome];
    if (prod.melhor_oferta) {
      const effBest = effectivePrice(prod.melhor_oferta);
      const ciBest = appliedCoupon(prod.melhor_oferta);
      lines.push(
        (ciBest ? "Menor preço estimado hoje: " : "Menor preço hoje: ") +
          formatBRL(effBest) +
          " (" +
          prod.melhor_oferta.marketplace +
          (ciBest ? " • com cupom " + ciBest.codigo : "") +
          ")"
      );
    }
    (prod.ofertas || []).forEach(function (of) {
      const notes = [];
      const eff = effectivePrice(of);
      const ci = appliedCoupon(of);
      if (ci) notes.push("de " + formatBRL(of.preco) + " c/ cupom " + ci.codigo + " no carrinho");
      else if (of.cupom) notes.push("Cupom: " + of.cupom);
      if (of.frete_info) notes.push(of.frete_info);
      const noteSuffix = notes.length > 0 ? " (" + notes.join(" • ") + ")" : "";
      lines.push("- " + of.marketplace + ": " + formatBRL(eff) + noteSuffix + " | " + of.link_afiliado);
    });
    lines.push("Comparativo pelo preço cheio; descontos no Pix e cupons podem ser aplicados na loja.");
    return lines.join("\n");
  }

  function renderCategories() {
    const cats = ["Todas"];
    let couponCount = 0;
    state.produtos.forEach(function (p) {
      if (p.categoria && cats.indexOf(p.categoria) === -1) {
        cats.push(p.categoria);
      }
      if (getBestExclusiveCoupon(p)) {
        couponCount += 1;
      }
    });

    els.categories.replaceChildren();
    if (couponCount > 0) {
      const cpBtn = createEl(
        "button",
        "chip-btn chip-coupon",
        "🎟️ Com Cupom Exclusivo (" + couponCount + ")"
      );
      cpBtn.type = "button";
      cpBtn.setAttribute("aria-pressed", String(state.somenteCupom));
      cpBtn.addEventListener("click", function () {
        state.somenteCupom = !state.somenteCupom;
        renderCategories();
        renderGrid();
      });
      els.categories.appendChild(cpBtn);
    }

    cats.forEach(function (cat) {
      const btn = createEl("button", "chip-btn", cat);
      btn.type = "button";
      btn.setAttribute("aria-pressed", String(state.categoria === cat));
      btn.addEventListener("click", function () {
        state.categoria = cat;
        renderCategories();
        renderGrid();
      });
      els.categories.appendChild(btn);
    });
  }

  function displayedEconomyReais(prod) {
    const interStore = Number(prod.economia_reais || 0);
    if (interStore > 0) return interStore;
    const ci = prod.melhor_oferta ? appliedCoupon(prod.melhor_oferta) : null;
    return ci && ci.desconto_reais ? Number(ci.desconto_reais) : 0;
  }

  function getFilteredProducts() {
    const query = state.busca.trim().toLowerCase();
    const list = state.produtos.filter(function (p) {
      const matchCat = state.categoria === "Todas" || p.categoria === state.categoria;
      if (!matchCat) return false;
      if (state.somenteCupom && !getBestExclusiveCoupon(p)) return false;
      if (!query) return true;
      const hay = [p.nome, p.marca || "", p.categoria || "", p.notas || ""]
        .join(" ")
        .toLowerCase();
      return hay.indexOf(query) !== -1;
    });

    list.sort(function (a, b) {
      if (state.ordenacao === "cupom") {
        const ca = getBestExclusiveCoupon(a);
        const cb = getBestExclusiveCoupon(b);
        const hasA = ca ? 1 : 0;
        const hasB = cb ? 1 : 0;
        if (hasB !== hasA) return hasB - hasA;
        const diffEcon = displayedEconomyReais(b) - displayedEconomyReais(a);
        if (diffEcon !== 0) return diffEcon;
        if (ca && cb) {
          const diffCp = Number(cb.desconto_reais || 0) - Number(ca.desconto_reais || 0);
          if (diffCp !== 0) return diffCp;
        }
        return (b.economia_pct || 0) - (a.economia_pct || 0);
      }
      if (state.ordenacao === "menor-preco") {
        const pa = a.melhor_oferta ? effectivePrice(a.melhor_oferta) : Number.MAX_SAFE_INTEGER;
        const pb = b.melhor_oferta ? effectivePrice(b.melhor_oferta) : Number.MAX_SAFE_INTEGER;
        return pa - pb;
      }
      if (state.ordenacao === "recente") {
        return String(b.atualizado_em || "").localeCompare(String(a.atualizado_em || ""));
      }
      const diff = displayedEconomyReais(b) - displayedEconomyReais(a);
      if (diff !== 0) return diff;
      return (b.economia_pct || 0) - (a.economia_pct || 0);
    });

    return list;
  }

  function getProductImageCandidates(url) {
    const clean = String(url || "").trim();
    if (!/^https?:\/\//i.test(clean)) return [];
    const candidates = [];
    if (clean.toLowerCase().indexOf("mlstatic.com") !== -1) {
      const upgraded = clean.replace(/-[PIVO]\.(webp|jpe?g)(\?.*)?$/i, "-F.$1$2");
      if (upgraded && upgraded !== clean) {
        candidates.push(upgraded);
      }
    }
    if (candidates.indexOf(clean) === -1) {
      candidates.push(clean);
    }
    return candidates;
  }

  function renderCard(prod, cardIndex) {
    const exclusiveCoupon = getBestExclusiveCoupon(prod);
    const article = createEl("article", "card" + (exclusiveCoupon ? " has-exclusive-coupon" : ""));

    const header = createEl("header");
    const badges = createEl("div", "card-badges");
    badges.appendChild(createEl("span", "badge badge-cat", prod.categoria));
    if (exclusiveCoupon) {
      badges.appendChild(
        createEl(
          "span",
          "badge badge-exclusive-coupon",
          exclusiveCoupon.desconto_texto
            ? "🎟️ Cupom Exclusivo • " + exclusiveCoupon.desconto_texto
            : "🎟️ Cupom Exclusivo"
        )
      );
    }
    if (prod.eh_menor_historico) {
      badges.appendChild(
        createEl("span", "badge badge-lowest-history", formatLowestHistoryBadge(prod))
      );
    } else if (prod.destaque) {
      badges.appendChild(createEl("span", "badge badge-best", prod.destaque));
    }
    if (prod.is_exemplo) {
      badges.appendChild(createEl("span", "badge badge-example", "EXEMPLO"));
    }
    header.appendChild(badges);

    const imgCandidates = getProductImageCandidates(prod.imagem_url);
    if (imgCandidates.length > 0) {
      const mediaBox = createEl("div", "card-media");
      const img = document.createElement("img");
      img.className = "card-img";
      img.alt = prod.nome || "Imagem do produto";
      img.width = 360;
      img.height = 210;
      img.decoding = "async";
      img.referrerPolicy = "no-referrer";
      if (cardIndex === 0) {
        img.fetchPriority = "high";
      } else if (cardIndex >= 3) {
        img.loading = "lazy";
      }
      let candIdx = 0;
      img.addEventListener("error", function () {
        candIdx += 1;
        if (candIdx < imgCandidates.length) {
          img.src = imgCandidates[candIdx];
        } else {
          mediaBox.remove();
        }
      });
      img.src = imgCandidates[0];
      mediaBox.appendChild(img);
      header.appendChild(mediaBox);
    }

    header.appendChild(createEl("h3", null, prod.nome));
    if (prod.notas && String(prod.notas).trim()) {
      const notesEl = createEl("p", "card-notes");
      notesEl.appendChild(createEl("strong", null, "Obs.: "));
      notesEl.appendChild(document.createTextNode(String(prod.notas).trim()));
      header.appendChild(notesEl);
    }
    article.appendChild(header);

    const body = createEl("div", "card-body");

    if (prod.economia_reais > 0 && prod.melhor_oferta) {
      const econBox = createEl("div", "economy-box");
      const ciBest = appliedCoupon(prod.melhor_oferta);
      econBox.appendChild(
        createEl(
          "strong",
          null,
          "Economize até " +
            formatBRL(prod.economia_reais) +
            " (" +
            Math.round(prod.economia_pct) +
            "%)"
        )
      );
      econBox.appendChild(
        createEl(
          "span",
          null,
          (ciBest ? "Melhor opção estimada: " : "Melhor opção hoje: ") +
            prod.melhor_oferta.marketplace +
            " por " +
            formatBRL(effectivePrice(prod.melhor_oferta)) +
            (ciBest ? " (com cupom " + ciBest.codigo + ")" : "")
        )
      );
      body.appendChild(econBox);
    } else if (prod.melhor_oferta && appliedCoupon(prod.melhor_oferta)) {
      const ciBest = appliedCoupon(prod.melhor_oferta);
      const econBox = createEl("div", "economy-box");
      econBox.appendChild(
        createEl(
          "strong",
          null,
          "🎟️ Economize " + formatBRL(ciBest.desconto_reais) + " com Cupom Exclusivo"
        )
      );
      econBox.appendChild(
        createEl(
          "span",
          null,
          "Preço estimado com " +
            ciBest.codigo +
            ": " +
            formatBRL(effectivePrice(prod.melhor_oferta)) +
            (prod.melhor_oferta.marketplace === "Mercado Livre" ? " no " : " na ") +
            prod.melhor_oferta.marketplace
        )
      );
      body.appendChild(econBox);
    }

    if (prod.eh_menor_historico && prod.melhor_oferta) {
      const dias = Number(prod.dias_monitorados || 0);
      const sinceStr = formatShortBRDate(prod.primeiro_registro_em);
      const baseBest = Number(prod.melhor_oferta.preco);
      const histCallout = createEl("div", "history-callout");
      histCallout.appendChild(
        createEl(
          "strong",
          null,
          dias >= 7
            ? "📉 Oportunidade: menor preço nos últimos " + dias + " dias"
            : "📉 Oportunidade: menor preço monitorado"
        )
      );
      const mediaHist = prod.media_historica !== null && prod.media_historica !== undefined
        ? Number(prod.media_historica)
        : null;
      const maiorHist = prod.maior_historico !== null && prod.maior_historico !== undefined
        ? Number(prod.maior_historico)
        : null;
      const diffMedia = mediaHist !== null ? mediaHist - baseBest : 0;
      if (mediaHist !== null && diffMedia >= 0.5) {
        const pctMedia = Math.round((diffMedia / mediaHist) * 100);
        histCallout.appendChild(
          createEl(
            "span",
            null,
            "Está " +
              formatBRL(diffMedia) +
              " (" +
              pctMedia +
              "%) abaixo da média monitorada (" +
              formatBRL(mediaHist) +
              ")" +
              (sinceStr ? " desde " + sinceStr : "") +
              "."
          )
        );
      } else if (maiorHist !== null && maiorHist > baseBest) {
        histCallout.appendChild(
          createEl(
            "span",
            null,
            "No menor valor registrado" +
              (sinceStr ? " desde " + sinceStr : "") +
              " (chegou a " +
              formatBRL(maiorHist) +
              ")."
          )
        );
      }
      body.appendChild(histCallout);
    }

    const offerList = createEl("ul", "offer-list");
    (prod.ofertas || []).forEach(function (of, idx) {
      const ci = of.cupom_info && !isDateExpired(of.cupom_info.expira_em) ? of.cupom_info : null;
      const isApplied = Boolean(ci && ci.aplicavel && effectivePrice(of) < Number(of.preco));
      const eff = effectivePrice(of);

      const li = createEl("li", "offer-row" + (idx === 0 ? " is-cheapest" : "") + (ci ? " has-coupon" : ""));
      const mainRow = createEl("div", "offer-row-main");

      const storeDiv = createEl("div", "offer-store");
      storeDiv.appendChild(
        createEl(
          "span",
          "offer-store-name",
          (idx === 0 ? "Menor preço • " : "") + of.marketplace
        )
      );

      const metaParts = [];
      if (of.frete_info) metaParts.push(of.frete_info);
      if (of.cupom && !ci) metaParts.push("Cupom: " + of.cupom);
      if (metaParts.length > 0) {
        storeDiv.appendChild(createEl("span", "offer-meta", metaParts.join(" • ")));
      }

      const actionDiv = createEl("div", "offer-action");
      if (isApplied) {
        const priceStack = createEl("div", "offer-price-stack");
        priceStack.appendChild(createEl("span", "offer-price-old", "de " + formatBRL(of.preco)));
        priceStack.appendChild(createEl("span", "offer-price", formatBRL(eff)));
        priceStack.appendChild(createEl("span", "offer-price-tag", "com cupom"));
        actionDiv.appendChild(priceStack);
      } else {
        actionDiv.appendChild(createEl("span", "offer-price", formatBRL(eff)));
      }

      const link = createEl("a", "offer-link", "Ver oferta");
      link.href = of.link_afiliado;
      link.target = "_blank";
      link.rel = "noopener noreferrer nofollow sponsored";
      link.setAttribute(
        "aria-label",
        "Ver oferta de " + prod.nome + " em " + of.marketplace + " por " + formatBRL(eff)
      );
      actionDiv.appendChild(link);

      mainRow.appendChild(storeDiv);
      mainRow.appendChild(actionDiv);
      li.appendChild(mainRow);

      if (ci) {
        const cpBox = createEl("div", "offer-coupon-box");
        const cpTop = createEl("div", "offer-coupon-top");
        cpTop.appendChild(
          createEl(
            "span",
            "badge badge-coupon-active",
            ci.desconto_texto ? "🎟️ Cupom Exclusivo • " + ci.desconto_texto : "🎟️ Cupom Exclusivo"
          )
        );
        if (ci.titulo) {
          cpTop.appendChild(createEl("span", "offer-coupon-label", ci.titulo));
        }
        cpBox.appendChild(cpTop);

        const codeRow = createEl("div", "coupon-code-row offer-coupon-code-row");
        const codeId = "prod-coupon-" + ++inlineCopySeq;
        const codeEl = createEl("code", "coupon-code", ci.codigo);
        codeEl.id = codeId;
        codeRow.appendChild(codeEl);
        codeRow.appendChild(buildCopyControl(codeId));
        cpBox.appendChild(codeRow);

        const rules = formatCouponRules(ci);
        if (!isApplied && ci.motivo_nao_aplicavel) {
          cpBox.appendChild(createEl("p", "offer-coupon-rules", ci.motivo_nao_aplicavel));
        } else if (rules.length > 0) {
          cpBox.appendChild(createEl("p", "offer-coupon-rules", rules.join(" • ")));
        }

        cpBox.appendChild(
          createEl(
            "p",
            "offer-coupon-hint",
            "💡 Copie o código e aplique no carrinho antes de finalizar para ativar o desconto."
          )
        );
        li.appendChild(cpBox);
      }

      offerList.appendChild(li);
    });
    body.appendChild(offerList);
    article.appendChild(body);

    const footer = createEl("footer");
    const diasHist = Number(prod.dias_monitorados || 0);
    const histLabel = prod.media_historica
      ? diasHist >= 7
        ? "Média em " + diasHist + " dias: " + formatBRL(prod.media_historica)
        : "Média monitorada: " + formatBRL(prod.media_historica)
      : "Monitoramento contínuo";
    footer.appendChild(createEl("span", "hist-text", histLabel));

    const copyBtn = createEl("button", "copy-btn", "Copiar resumo");
    copyBtn.type = "button";
    copyBtn.addEventListener("click", function () {
      const txt = buildSummaryText(prod);
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(txt).then(
          function () {
            copyBtn.textContent = "Copiado!";
            setTimeout(function () {
              copyBtn.textContent = "Copiar resumo";
            }, 1800);
          },
          function () {
            copyBtn.textContent = "Selecione manualmente";
          }
        );
      }
    });
    footer.appendChild(copyBtn);
    article.appendChild(footer);

    return article;
  }

  function renderGrid() {
    const filtered = getFilteredProducts();
    els.grid.replaceChildren();

    if (filtered.length === 0) {
      els.status.textContent = "Nenhum comparativo encontrado com os filtros atuais.";
      const empty = createEl(
        "p",
        "empty-state",
        "Tente limpar a busca ou selecionar outra categoria."
      );
      els.grid.appendChild(empty);
      return;
    }

    els.status.textContent =
      filtered.length === 1
        ? "Mostrando 1 comparativo ativo."
        : "Mostrando " + filtered.length + " comparativos ativos.";

    filtered.forEach(function (prod, idx) {
      els.grid.appendChild(renderCard(prod, idx));
    });
  }

  function renderCampaigns() {
    if (!els.campaignsSection || !els.campaignsGrid) return;
    const campanhas = state.campanhas;
    els.campaignsGrid.replaceChildren();

    if (!campanhas || campanhas.length === 0) {
      els.campaignsSection.hidden = true;
      return;
    }

    els.campaignsSection.hidden = false;
    if (els.campaignsStatus) {
      els.campaignsStatus.textContent =
        campanhas.length === 1
          ? "1 loja ou campanha ativa"
          : campanhas.length + " lojas e campanhas ativas";
    }

    campanhas.forEach(function (camp, idx) {
      const card = createEl("article", "campaign-card");

      const top = createEl("div", "coupon-top");
      top.appendChild(createEl("span", "badge badge-cat", camp.marketplace || "Loja"));
      if (camp.desconto_texto) {
        top.appendChild(createEl("span", "badge badge-discount", camp.desconto_texto));
      }
      card.appendChild(top);

      card.appendChild(createEl("h3", "campaign-title", camp.titulo || "Campanha em oferta"));

      if (camp.descricao) {
        card.appendChild(createEl("p", "campaign-desc", camp.descricao));
      }

      if (camp.cupom) {
        const codeRow = createEl("div", "coupon-code-row");
        const codeId = "campaign-code-" + idx;
        const codeEl = createEl("code", "coupon-code", camp.cupom);
        codeEl.id = codeId;
        codeRow.appendChild(codeEl);

        const copyWrap = createEl("span", "copy-wrap");
        const copyBtn = createEl("button", "coupon-copy-btn");
        copyBtn.type = "button";
        copyBtn.setAttribute("command", "--copy");
        copyBtn.setAttribute("commandfor", codeId);
        copyBtn.appendChild(createSvgIcon("copy"));
        copyBtn.appendChild(createSvgIcon("check"));
        copyBtn.appendChild(createEl("span", null, "Copiar"));
        copyWrap.appendChild(copyBtn);

        const tip = createEl("span", "copy-tip");
        tip.setAttribute("role", "status");
        copyWrap.appendChild(tip);

        codeRow.appendChild(copyWrap);
        card.appendChild(codeRow);
      }

      const footer = createEl("div", "coupon-footer");
      footer.appendChild(
        createEl(
          "span",
          null,
          camp.validade ? "Válido até " + camp.validade : "Oferta por tempo limitado"
        )
      );
      if (camp.link_afiliado) {
        const link = createEl("a", "coupon-link", "Ver loja em oferta");
        link.href = camp.link_afiliado;
        link.target = "_blank";
        link.rel = "noopener noreferrer nofollow sponsored";
        footer.appendChild(link);
      }
      card.appendChild(footer);

      els.campaignsGrid.appendChild(card);
    });
  }

  function renderCoupons() {
    if (!els.couponsSection || !els.couponsGrid) return;
    const cupons = state.cupons;
    els.couponsGrid.replaceChildren();

    if (!cupons || cupons.length === 0) {
      els.couponsSection.hidden = true;
      return;
    }

    els.couponsSection.hidden = false;
    if (els.couponsStatus) {
      els.couponsStatus.textContent =
        cupons.length === 1
          ? "1 cupom exclusivo verificado"
          : cupons.length + " cupons exclusivos verificados";
    }

    cupons.forEach(function (cupom, idx) {
      const card = createEl("article", "coupon-card");

      const head = createEl("header", "coupon-ticket-head");
      const top = createEl("div", "coupon-top");
      top.appendChild(createEl("span", "badge badge-cat", cupom.marketplace || "Loja"));
      top.appendChild(createEl("span", "badge badge-coupon-active", "CUPOM EXCLUSIVO"));
      head.appendChild(top);

      head.appendChild(
        createEl(
          "h3",
          "coupon-hero-discount",
          cupom.desconto_texto || "Cupom de desconto"
        )
      );

      if (cupom.titulo) {
        head.appendChild(createEl("p", "coupon-title", cupom.titulo));
      }
      card.appendChild(head);

      const body = createEl("div", "coupon-ticket-body");

      const codeBox = createEl("div", "coupon-code-box");
      codeBox.appendChild(createEl("span", "coupon-code-label", "Código do cupom"));

      const codeRow = createEl("div", "coupon-code-row");
      const codeId = "coupon-code-" + idx;
      const codeEl = createEl("code", "coupon-code", cupom.codigo);
      codeEl.id = codeId;
      codeRow.appendChild(codeEl);

      const copyWrap = createEl("span", "copy-wrap");
      const copyBtn = createEl("button", "coupon-copy-btn");
      copyBtn.type = "button";
      copyBtn.setAttribute("command", "--copy");
      copyBtn.setAttribute("commandfor", codeId);
      copyBtn.appendChild(createSvgIcon("copy"));
      copyBtn.appendChild(createSvgIcon("check"));
      copyBtn.appendChild(createEl("span", null, "Copiar"));
      copyWrap.appendChild(copyBtn);

      const tip = createEl("span", "copy-tip");
      tip.setAttribute("role", "status");
      copyWrap.appendChild(tip);

      codeRow.appendChild(copyWrap);
      codeBox.appendChild(codeRow);
      body.appendChild(codeBox);

      const rules = formatCouponRules(cupom);
      if (rules.length > 0) {
        body.appendChild(createEl("p", "coupon-meta", rules.join(" • ")));
      } else {
        body.appendChild(createEl("p", "coupon-meta", "Aplicável na lista de produtos elegíveis."));
      }

      body.appendChild(
        createEl(
          "p",
          "coupon-cart-note",
          "💡 Copie o código e aplique no carrinho antes de finalizar para ativar o desconto."
        )
      );
      card.appendChild(body);

      const footer = createEl("footer", "coupon-footer");
      footer.appendChild(createEl("span", null, cupom.origem ? "Fonte oficial" : "Cupom monitorado"));
      if (cupom.link) {
        const link = createEl("a", "coupon-link", "Ver produtos elegíveis");
        link.href = cupom.link;
        link.target = "_blank";
        link.rel = "noopener noreferrer nofollow sponsored";
        footer.appendChild(link);
      }
      card.appendChild(footer);

      els.couponsGrid.appendChild(card);
    });
  }

  function renderQuickNav() {
    if (!els.quickNav) return;
    const totalOffers = state.produtos.length;
    const totalCoupons = state.cupons.length;
    const totalCampaigns = state.campanhas.length;

    if (els.qnavOffersCount) els.qnavOffersCount.textContent = String(totalOffers);
    if (els.qnavCouponsCount) els.qnavCouponsCount.textContent = String(totalCoupons);
    if (els.qnavCampaignsCount) els.qnavCampaignsCount.textContent = String(totalCampaigns);

    if (els.qnavOffers) els.qnavOffers.hidden = totalOffers === 0;
    if (els.qnavCoupons) els.qnavCoupons.hidden = totalCoupons === 0;
    if (els.qnavCampaigns) els.qnavCampaigns.hidden = totalCampaigns === 0;

    els.quickNav.hidden = totalCoupons === 0 && totalCampaigns === 0;
  }

  function hydrate(payload) {
    const rawProds = Array.isArray(payload.produtos) ? payload.produtos : [];
    state.produtos = rawProds.map(normalizeProduct);
    state.campanhas = Array.isArray(payload.campanhas) ? payload.campanhas : [];
    const rawCupons = Array.isArray(payload.cupons) ? payload.cupons : [];
    state.cupons = rawCupons.filter(function (c) {
      return !isDateExpired(c.expira_em);
    });
    const hasExample = state.produtos.some(function (p) {
      return Boolean(p.is_exemplo);
    });
    els.banner.hidden = !hasExample;

    if (payload.gerado_em && els.generatedAt) {
      const dt = new Date(payload.gerado_em);
      if (!Number.isNaN(dt.getTime())) {
        els.generatedAt.textContent =
          "Atualizado em " +
          dt.toLocaleString("pt-BR") +
          " • Divulgação por meio de links de afiliado.";
      }
    }

    renderQuickNav();
    renderCategories();
    renderGrid();
    renderCampaigns();
    renderCoupons();
  }

  function init() {
    if ("CommandEvent" in window) {
      document.addEventListener(
        "command",
        function (ev) {
          if (ev.command === "--copy") {
            copyFromTarget(ev.source, ev.target);
          }
        },
        true
      );
    } else {
      document.addEventListener("click", function (ev) {
        if (ev.defaultPrevented) return;
        const btn = ev.target.closest('button[command="--copy"]');
        if (!btn) return;
        const target = document.getElementById(btn.getAttribute("commandfor"));
        if (target) copyFromTarget(btn, target);
      });
    }
    if (els.filterForm) {
      els.filterForm.addEventListener("submit", function (ev) {
        ev.preventDefault();
      });
    }
    if (els.searchInput) {
      els.searchInput.addEventListener("input", function (ev) {
        state.busca = ev.target.value;
        renderGrid();
      });
    }
    if (els.sortSelect) {
      els.sortSelect.addEventListener("change", function (ev) {
        state.ordenacao = ev.target.value;
        renderGrid();
      });
    }

    fetch("data/ofertas.json")
      .then(function (resp) {
        if (!resp.ok) throw new Error("HTTP " + resp.status);
        return resp.json();
      })
      .then(hydrate)
      .catch(function () {
        if (window.__OFERTAS_DATA__) {
          hydrate(window.__OFERTAS_DATA__);
        } else {
          els.status.textContent =
            "Execute `python -m src.cli build-site` para gerar os dados do comparador.";
        }
      });
  }

  init();
})();
