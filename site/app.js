(function () {
  "use strict";

  const state = {
    produtos: [],
    campanhas: [],
    cupons: [],
    categoria: "Todas",
    busca: "",
    ordenacao: "economia",
  };

  const els = {
    banner: document.getElementById("example-banner"),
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

  function buildSummaryText(prod) {
    const lines = [prod.nome];
    if (prod.melhor_oferta) {
      lines.push(
        "Menor preço hoje: " +
          formatBRL(prod.melhor_oferta.preco) +
          " (" +
          prod.melhor_oferta.marketplace +
          ")"
      );
    }
    (prod.ofertas || []).forEach(function (of) {
      const notes = [];
      if (of.frete_info) notes.push(of.frete_info);
      if (of.cupom) notes.push("Cupom: " + of.cupom);
      const noteSuffix = notes.length > 0 ? " (" + notes.join(" • ") + ")" : "";
      lines.push("- " + of.marketplace + ": " + formatBRL(of.preco) + noteSuffix + " | " + of.link_afiliado);
    });
    lines.push("Comparativo pelo preço cheio; descontos no Pix e cupons podem ser aplicados na loja.");
    return lines.join("\n");
  }

  function renderCategories() {
    const cats = ["Todas"];
    state.produtos.forEach(function (p) {
      if (p.categoria && cats.indexOf(p.categoria) === -1) {
        cats.push(p.categoria);
      }
    });

    els.categories.replaceChildren();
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

  function getFilteredProducts() {
    const query = state.busca.trim().toLowerCase();
    const list = state.produtos.filter(function (p) {
      const matchCat = state.categoria === "Todas" || p.categoria === state.categoria;
      if (!matchCat) return false;
      if (!query) return true;
      const hay = [p.nome, p.marca || "", p.categoria || "", p.notas || ""]
        .join(" ")
        .toLowerCase();
      return hay.indexOf(query) !== -1;
    });

    list.sort(function (a, b) {
      if (state.ordenacao === "menor-preco") {
        const pa = a.melhor_oferta ? a.melhor_oferta.preco : Number.MAX_SAFE_INTEGER;
        const pb = b.melhor_oferta ? b.melhor_oferta.preco : Number.MAX_SAFE_INTEGER;
        return pa - pb;
      }
      if (state.ordenacao === "recente") {
        return String(b.atualizado_em || "").localeCompare(String(a.atualizado_em || ""));
      }
      return (b.economia_reais || 0) - (a.economia_reais || 0);
    });

    return list;
  }

  function renderCard(prod) {
    const article = createEl("article", "card");

    const header = createEl("header");
    const badges = createEl("div", "card-badges");
    badges.appendChild(createEl("span", "badge badge-cat", prod.categoria));
    if (prod.eh_menor_historico) {
      badges.appendChild(createEl("span", "badge badge-best", "Menor histórico"));
    } else if (prod.destaque) {
      badges.appendChild(createEl("span", "badge badge-best", prod.destaque));
    }
    if (prod.is_exemplo) {
      badges.appendChild(createEl("span", "badge badge-example", "EXEMPLO"));
    }
    header.appendChild(badges);
    header.appendChild(createEl("h3", null, prod.nome));
    if (prod.notas) {
      header.appendChild(createEl("p", "card-notes", prod.notas));
    }
    article.appendChild(header);

    const body = createEl("div", "card-body");

    if (prod.economia_reais > 0 && prod.melhor_oferta) {
      const econBox = createEl("div", "economy-box");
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
          "Melhor opção hoje: " +
            prod.melhor_oferta.marketplace +
            " por " +
            formatBRL(prod.melhor_oferta.preco)
        )
      );
      body.appendChild(econBox);
    }

    const offerList = createEl("ul", "offer-list");
    (prod.ofertas || []).forEach(function (of, idx) {
      const li = createEl("li", "offer-row" + (idx === 0 ? " is-cheapest" : ""));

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
      if (of.cupom) metaParts.push("Cupom: " + of.cupom);
      if (metaParts.length > 0) {
        storeDiv.appendChild(createEl("span", "offer-meta", metaParts.join(" • ")));
      }

      const actionDiv = createEl("div", "offer-action");
      actionDiv.appendChild(createEl("span", "offer-price", formatBRL(of.preco)));

      const link = createEl("a", "offer-link", "Ver oferta");
      link.href = of.link_afiliado;
      link.target = "_blank";
      link.rel = "noopener noreferrer nofollow sponsored";
      link.setAttribute(
        "aria-label",
        "Ver oferta de " + prod.nome + " em " + of.marketplace + " por " + formatBRL(of.preco)
      );
      actionDiv.appendChild(link);

      li.appendChild(storeDiv);
      li.appendChild(actionDiv);
      offerList.appendChild(li);
    });
    body.appendChild(offerList);
    article.appendChild(body);

    const footer = createEl("footer");
    const histLabel = prod.media_historica
      ? "Média histórica: " + formatBRL(prod.media_historica)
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

    filtered.forEach(function (prod) {
      els.grid.appendChild(renderCard(prod));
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
          ? "1 cupom ativo verificado"
          : cupons.length + " cupons ativos verificados";
    }

    cupons.forEach(function (cupom, idx) {
      const card = createEl("article", "coupon-card");

      const top = createEl("div", "coupon-top");
      top.appendChild(createEl("span", "badge badge-cat", cupom.marketplace || "Loja"));
      if (cupom.desconto_texto) {
        top.appendChild(createEl("span", "badge badge-discount", cupom.desconto_texto));
      }
      card.appendChild(top);

      if (cupom.titulo) {
        card.appendChild(createEl("p", "coupon-title", cupom.titulo));
      }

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
      card.appendChild(codeRow);

      const rules = [];
      if (cupom.compra_minima) rules.push("Compra mín.: " + cupom.compra_minima);
      if (cupom.desconto_maximo) rules.push("Desc. máx.: " + cupom.desconto_maximo);
      if (cupom.validade) {
        const valStr = String(cupom.validade).trim();
        rules.push(/^(?:somente|apenas|s[oó]|hoje)/i.test(valStr) ? "Válido " + valStr : "Válido até " + valStr);
      }
      if (rules.length > 0) {
        card.appendChild(createEl("p", "coupon-meta", rules.join(" • ")));
      } else {
        card.appendChild(createEl("p", "coupon-meta", "Aplicável na lista de produtos elegíveis."));
      }

      const footer = createEl("div", "coupon-footer");
      footer.appendChild(createEl("span", null, cupom.origem ? "Fonte oficial" : "Cupom monitorado"));
      if (cupom.link) {
        const link = createEl("a", "coupon-link", "Ver produtos com cupom");
        link.href = cupom.link;
        link.target = "_blank";
        link.rel = "noopener noreferrer nofollow sponsored";
        footer.appendChild(link);
      }
      card.appendChild(footer);

      els.couponsGrid.appendChild(card);
    });
  }

  function hydrate(payload) {
    state.produtos = Array.isArray(payload.produtos) ? payload.produtos : [];
    state.campanhas = Array.isArray(payload.campanhas) ? payload.campanhas : [];
    state.cupons = Array.isArray(payload.cupons) ? payload.cupons : [];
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
