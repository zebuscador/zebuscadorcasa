(function () {
  "use strict";

  const state = {
    produtos: [],
    cuponsProntos: [],
    cuponsPendentes: [],
    campanhas: [],
    calendario: null,
    calendarioData: null,
    curadoriaCupom: "TODOS",
    curadoriaResumos: [],
    curadoriaItens: [],
    currentPreviewSlug: null,
    currentPreviewCouponCode: null,
    currentShareCouponCode: null,
    currentShopeeTargetSlug: null,
    sharePublishFn: null,
    lastCopyMsg: "",
  };

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function formatBRL(val) {
    const num = Number(val);
    if (!Number.isFinite(num)) return "—";
    return num.toLocaleString("pt-BR", { style: "currency", currency: "BRL" });
  }

  function showStatus(msg, kind = "info") {
    const box = document.getElementById("global-status");
    if (!box) return;
    box.hidden = false;
    box.className = "global-status " + kind;
    box.textContent = msg;
  }

  async function api(url, opts = {}) {
    const headers = Object.assign({}, opts.headers || {});
    const init = Object.assign({}, opts, { headers });
    if (init.body && typeof init.body !== "string") {
      headers["Content-Type"] = "application/json";
      init.body = JSON.stringify(init.body);
    }
    const resp = await fetch(url, init);
    let data = null;
    try {
      data = await resp.json();
    } catch {
      data = null;
    }
    if (!resp.ok) {
      const detail = (data && data.detail) || `Erro HTTP ${resp.status}`;
      throw new Error(detail);
    }
    return data;
  }

  function legacyCopy(text, hostEl = null) {
    const prev = document.activeElement;
    const container =
      (hostEl && typeof hostEl.closest === "function" && hostEl.closest("dialog")) ||
      document.body;
    const field = Object.assign(document.createElement("textarea"), { value: text });
    field.setAttribute("readonly", "");
    field.style.cssText = "position:fixed;inset-block-start:0;opacity:0";
    container.append(field);
    field.select();
    try {
      return document.execCommand("copy");
    } finally {
      field.remove();
      prev?.focus({ preventScroll: true });
    }
  }

  function extractCouponCodeFromText(text) {
    const raw = String(text || "");
    const matches = Array.from(raw.matchAll(/\*?Cupom(?:\s+exclusivo)?:\*?\s*`([A-Z0-9_-]{3,40})`/gi));
    const unique = Array.from(new Set(matches.map((m) => m[1].toUpperCase())));
    return unique.length === 1 ? unique[0] : "";
  }

  const copyTimers = new WeakMap();
  async function copyText(button, text) {
    const clean = String(text || "").trim();
    if (!clean) return;
    let ok = false;
    try {
      await navigator.clipboard.writeText(clean);
      ok = true;
    } catch {
      ok = legacyCopy(clean, button);
    }
    const tip = button.nextElementSibling;
    clearTimeout(copyTimers.get(button));
    button.removeAttribute("data-copied");
    button.removeAttribute("data-failed");
    let msg = ok ? "Copiado!" : "Falha ao copiar";
    if (msg === state.lastCopyMsg) msg += "\u00A0";
    state.lastCopyMsg = msg;
    if (tip && tip.matches('[role="status"]')) {
      tip.textContent = "";
      void button.offsetWidth;
      button.setAttribute(ok ? "data-copied" : "data-failed", "");
      requestAnimationFrame(() => {
        tip.textContent = msg;
      });
      copyTimers.set(
        button,
        setTimeout(() => {
          button.removeAttribute("data-copied");
          button.removeAttribute("data-failed");
          tip.textContent = "";
        }, 2000)
      );
    } else {
      showStatus(ok ? "Texto copiado para a área de transferência!" : "Não foi possível copiar.", ok ? "ok" : "error");
    }
  }

  function setBusy(button, busy, busyLabel) {
    if (!button) return;
    if (busy) {
      if (!button.dataset.origLabel) button.dataset.origLabel = button.textContent;
      button.disabled = true;
      if (busyLabel) button.textContent = busyLabel;
    } else {
      button.disabled = false;
      if (button.dataset.origLabel) {
        button.textContent = button.dataset.origLabel;
        delete button.dataset.origLabel;
      }
    }
  }

  // Fallback light-dismiss for closedby="any"
  function initDialogBehavior() {
    if (!("closedBy" in HTMLDialogElement.prototype)) {
      const outside = (e, dialog) => {
        const r = dialog.getBoundingClientRect();
        return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
      };
      for (const dialog of document.querySelectorAll('dialog[closedby="any"]')) {
        let pressedOutside = false;
        dialog.addEventListener("pointerdown", (e) => {
          pressedOutside = outside(e, dialog);
        });
        dialog.addEventListener("pointerup", (e) => {
          if (pressedOutside && outside(e, dialog)) dialog.close();
        });
      }
    }
    document.addEventListener("click", (e) => {
      const btn = e.target.closest("[data-close-dialog]");
      if (!btn) return;
      const dlg = document.getElementById(btn.getAttribute("data-close-dialog"));
      if (dlg && dlg.open) dlg.close();
    });
    for (const dlg of document.querySelectorAll("dialog")) {
      dlg.addEventListener("close", () => {
        if (dlg.id !== "dialog-confirm") dlg.returnValue = "";
      });
    }
  }

  function confirmAction(title, message, okLabel = "Confirmar") {
    const dlg = document.getElementById("dialog-confirm");
    document.getElementById("dlg-confirm-title").textContent = title;
    document.getElementById("dlg-confirm-msg").textContent = message;
    document.getElementById("btn-confirm-ok").textContent = okLabel;
    return new Promise((resolve) => {
      const onClose = () => {
        const accepted = dlg.returnValue === "confirm";
        dlg.returnValue = "";
        dlg.removeEventListener("close", onClose);
        resolve(accepted);
      };
      dlg.addEventListener("close", onClose);
      dlg.showModal();
    });
  }

  // Tabs
  function initTabs() {
    const tabs = Array.from(document.querySelectorAll('[role="tab"]'));
    const panels = tabs.map((t) => document.getElementById(t.id.replace("tab-", "panel-")));

    function activate(targetTab, focusTab = false) {
      tabs.forEach((t, i) => {
        const active = t === targetTab;
        t.setAttribute("aria-selected", String(active));
        t.tabIndex = active ? 0 : -1;
        panels[i].hidden = !active;
      });
      if (focusTab) targetTab.focus();
      if (targetTab.id === "tab-rotina") loadCalendario(state.calendarioData);
      if (targetTab.id === "tab-cupons") loadCupons();
      if (targetTab.id === "tab-curadoria") {
        loadCuradoriaResumo();
        loadCuradoriaItens();
      }
      if (targetTab.id === "tab-campanhas") loadCampanhas();
    }

    tabs.forEach((tab, idx) => {
      tab.addEventListener("click", () => activate(tab));
      tab.addEventListener("keydown", (e) => {
        let next = null;
        if (e.key === "ArrowRight") next = tabs[(idx + 1) % tabs.length];
        if (e.key === "ArrowLeft") next = tabs[(idx - 1 + tabs.length) % tabs.length];
        if (next) {
          e.preventDefault();
          activate(next, true);
        }
      });
    });

    if (window.location.hash === "#curadoria") {
      const curTab = document.getElementById("tab-curadoria");
      if (curTab) activate(curTab, false);
    }
  }

  // Status strip
  async function loadStatus() {
    try {
      const s = await api("/api/status");
      document.getElementById("stat-produtos").textContent = `Produtos: ${s.produtos}`;
      document.getElementById("stat-cupons").textContent = `Cupons prontos: ${s.cupons_prontos}`;
      const pendEl = document.getElementById("stat-pendentes");
      pendEl.textContent = `Pendentes: ${s.cupons_pendentes}`;
      pendEl.className = "status-pill" + (s.cupons_pendentes > 0 ? " warn" : " ok");
      document.getElementById("stat-campanhas").textContent = `Campanhas: ${s.campanhas}`;

      const setFlag = (id, label, ok) => {
        const node = document.getElementById(id);
        node.textContent = `${label}: ${ok ? "OK" : "Não config."}`;
        node.className = "status-pill " + (ok ? "ok" : "warn");
      };
      setFlag("stat-shopee", "Shopee API", s.shopee_api);
      setFlag("stat-gemini", "Gemini IA", s.gemini_api);
      setFlag("stat-telegram", "Telegram", s.telegram_bot);

      if (s.site_url) {
        document.getElementById("link-public-site").href = s.site_url;
      }
    } catch (err) {
      showStatus("Erro ao carregar status: " + err.message, "error");
    }
  }

  function switchToTab(tabId) {
    const tab = document.getElementById(tabId);
    if (tab) tab.click();
  }

  function todayLocalISO() {
    const now = new Date();
    const y = String(now.getFullYear());
    const m = String(now.getMonth() + 1).padStart(2, "0");
    const d = String(now.getDate()).padStart(2, "0");
    return `${y}-${m}-${d}`;
  }

  async function runShopeeQuickSearch(query) {
    switchToTab("tab-shopee");
    const inp = document.getElementById("shopee-q");
    const chk = document.getElementById("shopee-extra");
    inp.value = query;
    chk.checked = true;
    showStatus(`Garimpando Shopee Comissão Extra: "${query}"...`, "info");
    try {
      const res = await api(`/api/shopee/buscar?q=${encodeURIComponent(query)}&extra=true&limit=9`);
      renderShopeeItems(res.items);
      showStatus(`${(res.items || []).length} produto(s) com Comissão Extra encontrados para "${query}".`, "ok");
    } catch (err) {
      showStatus(err.message, "error");
    }
  }

  // Calendário Diário (Rotina do Dia)
  async function loadCalendario(dateIso = null) {
    const target = dateIso || state.calendarioData || todayLocalISO();
    state.calendarioData = target;
    const dateInput = document.getElementById("cal-date");
    if (dateInput && dateInput.value !== target) dateInput.value = target;
    try {
      const data = await api(`/api/calendario?data=${encodeURIComponent(target)}`);
      state.calendario = data;
      renderCalendario(data);
    } catch (err) {
      showStatus("Erro ao carregar rotina do dia: " + err.message, "error");
    }
  }

  function formatDateBR(iso) {
    const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(iso || ""));
    return m ? `${m[3]}/${m[2]}/${m[1]}` : String(iso || "");
  }

  function renderCalendario(cal) {
    if (!cal) return;
    document.getElementById("cal-heading").textContent = `Rotina do Dia — ${cal.dia_semana} (${formatDateBR(cal.data)})`;
    const tags = [];
    if (cal.eh_payday) tags.push("Janela de Payday");
    if (cal.eh_dia_top) tags.push("Dia de Top da Semana");
    document.getElementById("cal-subtitle").textContent =
      `Blocos concluídos: ${cal.blocos_concluidos}/${cal.blocos_total}` +
      (tags.length ? ` • ${tags.join(" • ")}` : " • Meta ideal: 4 a 6 ofertas verificadas por dia");

    const pct = cal.checks_total > 0 ? Math.round((cal.checks_done / cal.checks_total) * 100) : 0;
    const bar = document.getElementById("cal-progress-bar");
    bar.setAttribute("aria-valuenow", String(pct));
    document.getElementById("cal-progress-fill").style.width = `${pct}%`;
    document.getElementById("cal-progress-text").textContent = `${cal.checks_done}/${cal.checks_total} tarefas (${pct}%)`;

    const alertsBox = document.getElementById("cal-alerts");
    alertsBox.replaceChildren();
    const alertas = cal.alertas || [];
    if (alertas.length) {
      alertsBox.hidden = false;
      for (const al of alertas) {
        alertsBox.appendChild(el("div", `cal-alert ${al.tipo || "info"}`, al.texto));
      }
    } else {
      alertsBox.hidden = true;
    }

    const timeline = document.getElementById("cal-timeline");
    timeline.replaceChildren();
    const isToday = cal.data === todayLocalISO();
    const nowHour = new Date().getHours();

    for (const b of cal.blocos || []) {
      const isNow = isToday && b.hora_inicio >= 0 && nowHour >= b.hora_inicio && nowHour < b.hora_fim;
      const cls = ["cal-block"];
      if (b.concluido) cls.push("is-done");
      else if (isNow) cls.push("is-now");
      else if (b.destaque_hoje) cls.push("is-highlight");

      const block = el("article", cls.join(" "));
      const head = el("div", "cal-block-head");
      const titleWrap = el("div", "cal-block-title");
      const badges = el("div", "badges-row");
      const timeLabel = b.concluido ? `✅ ${b.horario}` : isNow ? `🔴 AGORA • ${b.horario}` : b.horario;
      badges.appendChild(el("span", "cal-time-badge", timeLabel));
      badges.appendChild(el("span", "badge badge-gray", b.periodo));
      if (b.destaque_hoje && !b.concluido) badges.appendChild(el("span", "badge badge-amber", "Prioridade hoje"));
      titleWrap.appendChild(badges);
      titleWrap.appendChild(el("h3", null, b.titulo));
      titleWrap.appendChild(el("p", "muted", b.objetivo));
      head.appendChild(titleWrap);

      const quickActs = el("div", "form-actions");
      if (b.acao_tipo === "ciclo") {
        const btnC = el("button", "btn btn-primary btn-sm", "⚡ Ciclo completo");
        btnC.type = "button";
        btnC.addEventListener("click", () => document.getElementById("btn-run-cycle").click());
        quickActs.appendChild(btnC);
        const btnTri = el("button", "btn btn-secondary btn-sm", "🎟 Ir para Cupons");
        btnTri.type = "button";
        btnTri.addEventListener("click", () => switchToTab("tab-cupons"));
        quickActs.appendChild(btnTri);
      } else if (b.acao_tipo === "top") {
        const btnTop = el("button", "btn btn-primary btn-sm", "🏆 Abrir Top da Semana");
        btnTop.type = "button";
        btnTop.addEventListener("click", () => document.getElementById("btn-top-week").click());
        quickActs.appendChild(btnTop);
      }
      if (b.shopee_query) {
        const btnSh = el("button", "btn btn-secondary btn-sm", `💸 Garimpar "${b.shopee_query}"`);
        btnSh.type = "button";
        btnSh.addEventListener("click", () => runShopeeQuickSearch(b.shopee_query));
        quickActs.appendChild(btnSh);
      }
      head.appendChild(quickActs);
      block.appendChild(head);

      if (b.dica) {
        block.appendChild(el("p", "cal-dica", b.dica));
      }

      const sugWrap = el("div", "cal-suggestions");
      if (b.sugestao_produto) {
        const sp = b.sugestao_produto;
        const box = el("div", "cal-suggestion-box");
        const main = el("div", "cal-sug-main");
        if (sp.imagem_url) {
          const im = el("img", "cal-sug-thumb");
          im.src = sp.imagem_url;
          im.alt = sp.nome;
          im.referrerPolicy = "no-referrer";
          im.addEventListener("error", () => im.remove());
          main.appendChild(im);
        }
        const info = el("div", "cal-sug-info");
        info.appendChild(el("strong", null, sp.nome));
        const bits = [`${sp.marketplace}: ${formatBRL(sp.preco_efetivo)}`];
        if (sp.cupom) bits.push(`cupom ${sp.cupom}`);
        if (sp.economia_reais > 0) bits.push(`econ. ${formatBRL(sp.economia_reais)} (${Math.round(sp.economia_pct)}%)`);
        if (sp.notas) bits.push(`Obs.: ${sp.notas}`);
        info.appendChild(el("span", "muted", bits.join(" • ")));
        main.appendChild(info);
        box.appendChild(main);

        const btnOpenProd = el("button", "btn btn-primary btn-sm", "👁 Prévia / WA / TG");
        btnOpenProd.type = "button";
        btnOpenProd.addEventListener("click", () => openProductPreview(sp));
        box.appendChild(btnOpenProd);
        sugWrap.appendChild(box);
      }

      if (b.sugestao_cupom) {
        const sc = b.sugestao_cupom;
        const box = el("div", "cal-suggestion-box");
        const info = el("div", "cal-sug-info");
        info.appendChild(el("strong", null, `🎟 Cupom sugerido: ${sc.codigo} (${sc.desconto_texto || sc.marketplace})`));
        const bits = [sc.marketplace];
        if (sc.titulo) bits.push(sc.titulo);
        if (sc.validade) bits.push(`válido até ${sc.validade}`);
        info.appendChild(el("span", "muted", bits.join(" • ")));
        box.appendChild(info);

        const btnOpenCp = el("button", "btn btn-secondary btn-sm", "📲 Abrir cupom");
        btnOpenCp.type = "button";
        btnOpenCp.addEventListener("click", async () => {
          try {
            const data = await api(`/api/cupons/${sc.id}/textos`);
            openTextShare(
              `Cupom ${sc.codigo}`,
              data.whatsapp,
              async () => {
                await api(`/api/cupons/${sc.id}/publicar-telegram`, { method: "POST" });
                showStatus(`Cupom ${sc.codigo} publicado no Telegram!`, "ok");
              },
              data.card_url ? { url: `${data.card_url}&t=${Date.now()}`, filename: `cupom-${sc.codigo}.png` } : null,
              sc.codigo
            );
          } catch (err) {
            showStatus(err.message, "error");
          }
        });
        box.appendChild(btnOpenCp);
        sugWrap.appendChild(box);
      }

      if (b.sugestao_campanha) {
        const sm = b.sugestao_campanha;
        const box = el("div", "cal-suggestion-box");
        const info = el("div", "cal-sug-info");
        info.appendChild(el("strong", null, `🏪 Vitrine sugerida: ${sm.titulo}`));
        const bits = [sm.marketplace];
        if (sm.desconto_texto) bits.push(sm.desconto_texto);
        if (sm.cupom) bits.push(`cupom ${sm.cupom}`);
        if (sm.validade) bits.push(`até ${sm.validade}`);
        info.appendChild(el("span", "muted", bits.join(" • ")));
        box.appendChild(info);

        const btnOpenCamp = el("button", "btn btn-secondary btn-sm", "📲 Abrir campanha");
        btnOpenCamp.type = "button";
        btnOpenCamp.addEventListener("click", async () => {
          try {
            const data = await api(`/api/campanhas/${sm.id}/textos`);
            openTextShare(
              sm.titulo,
              data.whatsapp,
              async () => {
                await api(`/api/campanhas/${sm.id}/publicar-telegram`, { method: "POST" });
                showStatus(`Campanha "${sm.titulo}" publicada no Telegram!`, "ok");
              },
              null,
              sm.cupom || null
            );
          } catch (err) {
            showStatus(err.message, "error");
          }
        });
        box.appendChild(btnOpenCamp);
        sugWrap.appendChild(box);
      }

      if (sugWrap.children.length) block.appendChild(sugWrap);

      const checksGrid = el("div", "cal-checks");
      for (const ch of b.checks || []) {
        const lbl = el("label", "cal-check-item" + (ch.done ? " checked" : ""));
        const cb = document.createElement("input");
        cb.type = "checkbox";
        cb.checked = Boolean(ch.done);
        cb.addEventListener("change", async () => {
          try {
            const updated = await api("/api/calendario/marcar", {
              method: "POST",
              body: {
                data: cal.data,
                bloco_id: b.id,
                campo: ch.key,
                valor: cb.checked,
              },
            });
            state.calendario = updated;
            renderCalendario(updated);
          } catch (err) {
            showStatus(err.message, "error");
            cb.checked = !cb.checked;
          }
        });
        lbl.append(cb, el("span", null, ch.label));
        checksGrid.appendChild(lbl);
      }
      block.appendChild(checksGrid);

      const noteInp = document.createElement("input");
      noteInp.type = "text";
      noteInp.className = "cal-note-input";
      noteInp.placeholder = "Anotação rápida deste horário (ex.: troquei por Mop Giratório, já agendei Story)...";
      noteInp.value = b.nota_usuario || "";
      const saveNote = async () => {
        if (noteInp.value === (b.nota_usuario || "")) return;
        try {
          const updated = await api("/api/calendario/marcar", {
            method: "POST",
            body: { data: cal.data, bloco_id: b.id, campo: "nota", valor: noteInp.value },
          });
          b.nota_usuario = noteInp.value;
          state.calendario = updated;
          showStatus("Anotação salva no calendário.", "ok");
        } catch (err) {
          showStatus(err.message, "error");
        }
      };
      noteInp.addEventListener("blur", saveNote);
      noteInp.addEventListener("keydown", (e) => {
        if (e.key === "Enter") {
          e.preventDefault();
          noteInp.blur();
        }
      });
      block.appendChild(noteInp);

      timeline.appendChild(block);
    }

    const pubBox = document.getElementById("cal-published-today");
    pubBox.replaceChildren();
    const pubs = cal.publicados_hoje || [];
    if (!pubs.length) {
      pubBox.appendChild(el("p", "muted", "Nenhuma publicação registrada ainda nesta data."));
    } else {
      for (const pub of pubs) {
        const hhmm = String(pub.publicado_em || "").slice(11, 16) || "--:--";
        pubBox.appendChild(
          el("div", null, `• ${hhmm} UTC — ${pub.produto_nome || pub.produto_id} (${pub.canal})`)
        );
      }
    }
  }

  // Products tab
  async function loadProdutos() {
    try {
      const data = await api("/api/produtos");
      state.produtos = data.produtos || [];
      state.cuponsProntos = data.cupons_prontos || [];
      renderProdutos();
    } catch (err) {
      showStatus("Erro ao carregar produtos: " + err.message, "error");
    }
  }

  function renderProdutos() {
    const grid = document.getElementById("products-grid");
    grid.replaceChildren();
    const q = (document.getElementById("prod-search").value || "").trim().toLowerCase();
    const list = state.produtos.filter((p) => {
      if (!q) return true;
      const hay = [p.nome, p.categoria, p.marca || "", p.notas || "", p.id].join(" ").toLowerCase();
      return hay.includes(q);
    });

    if (!list.length) {
      grid.appendChild(el("div", "empty-state", "Nenhum produto encontrado."));
      return;
    }

    for (const p of list) {
      const card = el("article", "card");
      const head = el("div", "card-head");
      if (p.imagem_url) {
        const img = el("img", "card-thumb");
        img.src = p.imagem_url;
        img.alt = p.nome;
        img.referrerPolicy = "no-referrer";
        img.addEventListener("error", () => img.remove());
        head.appendChild(img);
      }

      const titleWrap = el("div", "card-title-wrap");
      const badges = el("div", "badges-row");
      badges.appendChild(el("span", "badge", p.categoria));
      const sc = p.score_info || {};
      badges.appendChild(el("span", "badge badge-gray", `Score ${sc.score ?? 0}/100`));
      if (p.economia_reais > 0) {
        badges.appendChild(
          el("span", "badge badge-green", `Economia ${formatBRL(p.economia_reais)} (${Math.round(p.economia_pct || 0)}%)`)
        );
      }
      titleWrap.appendChild(badges);
      titleWrap.appendChild(el("h3", null, p.nome));
      head.appendChild(titleWrap);
      card.appendChild(head);

      if (p.notas && String(p.notas).trim()) {
        const noteEl = el("p", "card-notes");
        noteEl.appendChild(el("strong", null, "Obs.: "));
        noteEl.appendChild(document.createTextNode(String(p.notas).trim()));
        card.appendChild(noteEl);
      }

      const offersList = el("div", "offers-list");
      const ofertas = p.ofertas || [];
      ofertas.forEach((of, idx) => {
        const row = el("div", "offer-row" + (idx === 0 ? " best" : ""));
        const top = el("div", "offer-top");
        const mktLink = el("a", null, of.marketplace);
        mktLink.href = of.link_afiliado;
        mktLink.target = "_blank";
        mktLink.rel = "noopener noreferrer";
        mktLink.style.fontWeight = "700";
        mktLink.style.color = "inherit";
        top.appendChild(mktLink);

        const eff = of.preco_final !== null && of.preco_final !== undefined ? Number(of.preco_final) : Number(of.preco);
        const priceSpan = el("span", "offer-price", formatBRL(eff));
        if (eff < Number(of.preco)) {
          priceSpan.title = `Preço cheio: ${formatBRL(of.preco)}`;
        }
        top.appendChild(priceSpan);
        row.appendChild(top);

        if (of.frete_info || (of.cupom && eff < Number(of.preco))) {
          const bits = [];
          if (eff < Number(of.preco)) bits.push(`de ${formatBRL(of.preco)} c/ ${of.cupom}`);
          if (of.frete_info) bits.push(of.frete_info);
          row.appendChild(el("span", "muted", bits.join(" • ")));
        }

        const ctrls = el("div", "offer-controls");
        const sel = document.createElement("select");
        sel.setAttribute("aria-label", `Cupom para ${of.marketplace}`);
        const optNone = document.createElement("option");
        optNone.value = "";
        optNone.textContent = "Sem cupom";
        sel.appendChild(optNone);
        const compat = state.cuponsProntos.filter(
          (c) => String(c.marketplace || "").toLowerCase() === String(of.marketplace || "").toLowerCase()
        );
        for (const cp of compat) {
          const opt = document.createElement("option");
          opt.value = cp.codigo;
          opt.textContent = `${cp.codigo}${cp.desconto_texto ? " (" + cp.desconto_texto + ")" : ""}`;
          if ((of.cupom || "").toUpperCase() === cp.codigo.toUpperCase()) opt.selected = true;
          sel.appendChild(opt);
        }
        sel.addEventListener("change", async () => {
          try {
            await api(`/api/ofertas/${of.id}/cupom`, {
              method: "POST",
              body: { cupom_codigo: sel.value || null },
            });
            showStatus(
              sel.value ? `Cupom ${sel.value} vinculado em ${of.marketplace}!` : `Cupom removido de ${of.marketplace}.`,
              "ok"
            );
            await loadProdutos();
          } catch (err) {
            showStatus(err.message, "error");
            await loadProdutos();
          }
        });
        ctrls.appendChild(sel);

        const rmBtn = el("button", "btn btn-danger-outline btn-sm", "Remover loja");
        rmBtn.type = "button";
        rmBtn.addEventListener("click", async () => {
          const ok = await confirmAction(
            "Remover oferta?",
            `Remover ${of.marketplace} (${formatBRL(of.preco)}) de "${p.nome}"?`,
            "Remover"
          );
          if (!ok) return;
          try {
            await api(`/api/ofertas/${of.id}`, { method: "DELETE" });
            showStatus(`Oferta ${of.marketplace} removida.`, "ok");
            await loadProdutos();
            await loadStatus();
          } catch (err) {
            showStatus(err.message, "error");
          }
        });
        ctrls.appendChild(rmBtn);
        row.appendChild(ctrls);
        offersList.appendChild(row);
      });
      card.appendChild(offersList);

      const actions = el("div", "card-actions");
      const btnPrev = el("button", "btn btn-primary btn-sm", "👁 Prévia / Publicar");
      btnPrev.type = "button";
      btnPrev.addEventListener("click", () => openProductPreview(p));

      const btnEdit = el("button", "btn btn-secondary btn-sm", "✏️ Editar");
      btnEdit.type = "button";
      btnEdit.addEventListener("click", () => openEditProduct(p));

      const btnShopee = el("button", "btn btn-secondary btn-sm", "🛍 Shopee");
      btnShopee.type = "button";
      btnShopee.addEventListener("click", () => openShopeeMatch(p));

      const btnDel = el("button", "btn btn-danger-outline btn-sm", "🗑 Excluir");
      btnDel.type = "button";
      btnDel.addEventListener("click", async () => {
        const ok = await confirmAction("Excluir produto?", `Excluir "${p.nome}" e todas as suas ofertas?`, "Excluir");
        if (!ok) return;
        try {
          await api(`/api/produtos/${encodeURIComponent(p.id)}`, { method: "DELETE" });
          showStatus("Produto excluído.", "ok");
          await loadProdutos();
          await loadStatus();
        } catch (err) {
          showStatus(err.message, "error");
        }
      });

      actions.append(btnPrev, btnEdit, btnShopee, btnDel);
      card.appendChild(actions);
      grid.appendChild(card);
    }
  }

  function openEditProduct(p) {
    document.getElementById("edit-prod-id").value = p.id;
    document.getElementById("edit-prod-nome").value = p.nome || "";
    document.getElementById("edit-prod-cat").value = p.categoria || "";
    document.getElementById("edit-prod-marca").value = p.marca || "";
    document.getElementById("edit-prod-destaque").value = p.destaque || "";
    document.getElementById("edit-prod-obs").value = p.notas || "";
    document.getElementById("edit-prod-img").value = p.imagem_url || "";
    document.getElementById("add-offer-url").value = "";
    document.getElementById("add-offer-preco").value = "";
    document.getElementById("add-offer-frete").value = "";
    document.getElementById("dialog-edit-product").showModal();
  }

  function syncCouponCopyButton(btnId, code) {
    const codeBtn = document.getElementById(btnId);
    if (!codeBtn) return;
    const clean = String(code || "").trim().toUpperCase();
    if (clean) {
      codeBtn.textContent = `🔑 Copiar código (${clean})`;
      codeBtn.hidden = false;
    } else {
      codeBtn.textContent = "🔑 Copiar só o código";
      codeBtn.hidden = true;
    }
  }

  async function openProductPreview(p) {
    state.currentPreviewSlug = p.id;
    const fullProd =
      (Array.isArray(p.ofertas) && p) ||
      state.produtos.find((x) => x.id === p.id) ||
      p;
    const foundCode = (Array.isArray(fullProd.ofertas) ? fullProd.ofertas : [])
      .map((of) => (of.cupom_info && of.cupom_info.codigo) || of.cupom || "")
      .find((c) => Boolean(String(c || "").trim())) || "";
    state.currentPreviewCouponCode = String(foundCode).trim().toUpperCase() || null;
    syncCouponCopyButton("btn-copy-preview-code", state.currentPreviewCouponCode);
    document.getElementById("dlg-preview-title").textContent = fullProd.nome || p.nome;
    document.getElementById("preview-wa-text").value = "Carregando...";
    document.getElementById("preview-card-img").src = `/api/produtos/${encodeURIComponent(p.id)}/card/telegram?refresh=1&t=${Date.now()}`;
    document.getElementById("dialog-preview").showModal();
    try {
      const data = await api(`/api/produtos/${encodeURIComponent(p.id)}/textos`);
      const waText = data.whatsapp || "";
      document.getElementById("preview-wa-text").value = waText;
      if (!state.currentPreviewCouponCode) {
        const extracted = extractCouponCodeFromText(waText);
        if (extracted) {
          state.currentPreviewCouponCode = extracted;
          syncCouponCopyButton("btn-copy-preview-code", extracted);
        }
      }
    } catch (err) {
      document.getElementById("preview-wa-text").value = "Erro: " + err.message;
    }
  }

  async function openShopeeMatch(p) {
    state.currentShopeeTargetSlug = p.id;
    document.getElementById("dlg-sh-match-title").textContent = `Buscar na Shopee — ${p.nome}`;
    const meta = document.getElementById("sh-match-meta");
    const list = document.getElementById("sh-match-list");
    meta.textContent = "Consultando Shopee Open API (e auditoria IA se configurada)...";
    list.replaceChildren();
    document.getElementById("dialog-shopee-match").showModal();

    try {
      const res = await api(`/api/produtos/${encodeURIComponent(p.id)}/buscar-shopee`, { method: "POST" });
      const aiNote = res.ai_used ? ` • IA: ${res.ai_model}` : res.ai_error ? ` • IA indisponível` : "";
      meta.textContent = `Consultas: ${(res.queries || []).join(", ")} • ${res.raw_total || 0} analisados → ${(res.matches || []).length} compatível(is)${aiNote}`;
      const matches = res.matches || [];
      if (!matches.length) {
        list.appendChild(el("div", "empty-state", "Nenhum anúncio compatível encontrado."));
        return;
      }
      for (const it of matches) {
        const row = el("div", "row-card");
        const head = el("div", "card-head");
        if (it.imagem_url) {
          const img = el("img", "card-thumb");
          img.src = it.imagem_url;
          img.alt = it.nome;
          img.referrerPolicy = "no-referrer";
          head.appendChild(img);
        }
        const info = el("div", "card-title-wrap");
        info.appendChild(el("h3", null, it.nome));
        const hasVar = Number(it.preco_max || 0) > Number(it.preco_min || 0) + 0.01;
        const pTxt = hasVar ? `${formatBRL(it.preco_min)} – ${formatBRL(it.preco_max)} (variações)` : formatBRL(it.preco_min);
        info.appendChild(
          el("span", "muted", `${pTxt} • ⭐ ${Number(it.nota || 0).toFixed(1)} • ${it.vendas || 0} vendas • Comissão ${Number(it.comissao_pct || 0).toFixed(1)}%`)
        );
        if (it.ai_verified) {
          info.appendChild(el("span", "badge badge-green", `IA ${it.ai_confidence || 0}%: ${it.ai_reason || it.ai_verdict}`));
        }
        head.appendChild(info);
        row.appendChild(head);

        const acts = el("div", "form-actions");
        const openLink = el("a", "btn btn-ghost btn-sm", "Ver anúncio ↗");
        openLink.href = it.offer_link || it.product_link;
        openLink.target = "_blank";
        openLink.rel = "noopener noreferrer";
        const addBtn = el("button", "btn btn-green btn-sm", "Adicionar ao comparativo");
        addBtn.type = "button";
        addBtn.addEventListener("click", async () => {
          setBusy(addBtn, true, "Salvando...");
          try {
            await api(`/api/produtos/${encodeURIComponent(p.id)}/adicionar-shopee`, {
              method: "POST",
              body: {
                preco: Number(it.preco_min),
                link_afiliado: it.offer_link || it.product_link,
                imagem_url: it.imagem_url || null,
              },
            });
            document.getElementById("dialog-shopee-match").close();
            showStatus("Oferta da Shopee adicionada ao comparativo!", "ok");
            await loadProdutos();
          } catch (err) {
            showStatus(err.message, "error");
            setBusy(addBtn, false);
          }
        });
        acts.append(openLink, addBtn);
        row.appendChild(acts);
        list.appendChild(row);
      }
    } catch (err) {
      meta.textContent = "Erro: " + err.message;
    }
  }

  // Coupons tab
  async function loadCupons() {
    try {
      const data = await api("/api/cupons");
      state.cuponsProntos = data.prontos || [];
      state.cuponsPendentes = data.pendentes || [];
      renderCupons();
    } catch (err) {
      showStatus("Erro ao carregar cupons: " + err.message, "error");
    }
  }

  function buildCouponRow(cp, isPending) {
    const row = el("div", "row-card" + (isPending ? " pending" : ""));
    const head = el("div", "row-card-head");
    const left = el("div", "badges-row");
    left.appendChild(el("span", "coupon-code", cp.codigo));
    left.appendChild(el("span", "badge", cp.marketplace));
    if (cp.desconto_texto) left.appendChild(el("span", "badge badge-green", cp.desconto_texto));
    if (cp.validade) left.appendChild(el("span", "badge badge-amber", `Até ${cp.validade}`));
    head.appendChild(left);

    const rules = [];
    if (cp.compra_minima) rules.push(`Mín.: ${cp.compra_minima}`);
    if (cp.desconto_maximo) rules.push(`Máx.: ${cp.desconto_maximo}`);
    if (cp.raw_link && isPending) {
      const origA = el("a", "btn btn-ghost btn-sm", "Abrir lista original ↗");
      origA.href = cp.raw_link;
      origA.target = "_blank";
      origA.rel = "noopener noreferrer";
      head.appendChild(origA);
    }
    row.appendChild(head);
    if (rules.length) row.appendChild(el("span", "muted", rules.join(" • ")));

    const inputs = el("div", "row-inline-inputs");
    const inpLink = document.createElement("input");
    inpLink.type = "url";
    inpLink.placeholder = "Cole seu link afiliado (https://meli.la/...)";
    inpLink.value = cp.link || "";
    const inpTit = document.createElement("input");
    inpTit.type = "text";
    inpTit.placeholder = "Rótulo curto (ex.: Iluminação)";
    inpTit.value = cp.titulo || "";
    const inpVal = document.createElement("input");
    inpVal.type = "text";
    inpVal.placeholder = "Validade (ex.: 31/12 ou mês de dezembro)";
    inpVal.value = cp.validade || "";
    inputs.append(inpLink, inpTit, inpVal);
    row.appendChild(inputs);

    const acts = el("div", "form-actions");
    const btnSave = el("button", "btn btn-primary btn-sm", isPending ? "Vincular e ativar" : "Salvar");
    btnSave.type = "button";
    btnSave.addEventListener("click", async () => {
      const body = { titulo: inpTit.value.trim(), validade: inpVal.value.trim() };
      if (inpLink.value.trim()) body.link = inpLink.value.trim();
      setBusy(btnSave, true, "Salvando...");
      try {
        await api(`/api/cupons/${cp.id}`, { method: "PATCH", body });
        showStatus(`Cupom ${cp.codigo} atualizado!`, "ok");
        await loadCupons();
        await loadProdutos();
        await loadStatus();
      } catch (err) {
        showStatus(err.message, "error");
        setBusy(btnSave, false);
      }
    });
    acts.appendChild(btnSave);

    if (!isPending) {
      const btnText = el("button", "btn btn-secondary btn-sm", "📲 WhatsApp / Telegram");
      btnText.type = "button";
      btnText.addEventListener("click", async () => {
        try {
          const data = await api(`/api/cupons/${cp.id}/textos`);
          openTextShare(
            `Cupom ${cp.codigo}`,
            data.whatsapp,
            async () => {
              await api(`/api/cupons/${cp.id}/publicar-telegram`, { method: "POST" });
              showStatus(`Cupom ${cp.codigo} publicado no Telegram!`, "ok");
            },
            data.card_url ? { url: `${data.card_url}&t=${Date.now()}`, filename: `cupom-${cp.codigo}.png` } : null,
            cp.codigo
          );
        } catch (err) {
          showStatus(err.message, "error");
        }
      });
      acts.appendChild(btnText);
    }

    const btnDel = el("button", "btn btn-danger-outline btn-sm", "Desativar");
    btnDel.type = "button";
    btnDel.addEventListener("click", async () => {
      const ok = await confirmAction("Desativar cupom?", `Desativar o cupom ${cp.codigo}?`, "Desativar");
      if (!ok) return;
      try {
        await api(`/api/cupons/${cp.id}`, { method: "DELETE" });
        showStatus(`Cupom ${cp.codigo} desativado.`, "ok");
        await loadCupons();
        await loadProdutos();
        await loadStatus();
      } catch (err) {
        showStatus(err.message, "error");
      }
    });
    acts.appendChild(btnDel);
    row.appendChild(acts);
    return row;
  }

  function renderCupons() {
    const pendBox = document.getElementById("coupons-pending-list");
    const readyBox = document.getElementById("coupons-ready-list");
    pendBox.replaceChildren();
    readyBox.replaceChildren();

    if (!state.cuponsPendentes.length) {
      pendBox.appendChild(el("div", "empty-state", "Nenhum cupom pendente."));
    } else {
      for (const cp of state.cuponsPendentes) pendBox.appendChild(buildCouponRow(cp, true));
    }

    if (!state.cuponsProntos.length) {
      readyBox.appendChild(el("div", "empty-state", "Nenhum cupom pronto com link afiliado."));
    } else {
      for (const cp of state.cuponsProntos) readyBox.appendChild(buildCouponRow(cp, false));
    }
  }

  // Campaigns tab
  async function loadCampanhas() {
    try {
      const data = await api("/api/campanhas");
      state.campanhas = data.campanhas || [];
      renderCampanhas();
    } catch (err) {
      showStatus("Erro ao carregar campanhas: " + err.message, "error");
    }
  }

  function renderCampanhas() {
    const grid = document.getElementById("campaigns-list");
    grid.replaceChildren();
    if (!state.campanhas.length) {
      grid.appendChild(el("div", "empty-state", "Nenhuma loja ou campanha ativa."));
      return;
    }
    for (const c of state.campanhas) {
      const card = el("article", "card");
      const badges = el("div", "badges-row");
      badges.appendChild(el("span", "badge", c.marketplace));
      if (c.desconto_texto) badges.appendChild(el("span", "badge badge-green", c.desconto_texto));
      if (c.cupom) badges.appendChild(el("span", "coupon-code", c.cupom));
      if (c.validade) badges.appendChild(el("span", "badge badge-amber", `Até ${c.validade}`));
      card.appendChild(badges);
      card.appendChild(el("h3", null, c.titulo));
      if (c.descricao) {
        const pDesc = el("p", "muted", c.descricao);
        pDesc.style.whiteSpace = "pre-line";
        card.appendChild(pDesc);
      }

      const acts = el("div", "card-actions");
      const link = el("a", "btn btn-ghost btn-sm", "Abrir loja ↗");
      link.href = c.link_afiliado;
      link.target = "_blank";
      link.rel = "noopener noreferrer";

      const btnShare = el("button", "btn btn-primary btn-sm", "📲 WhatsApp / Telegram");
      btnShare.type = "button";
      btnShare.addEventListener("click", async () => {
        try {
          const data = await api(`/api/campanhas/${c.id}/textos`);
          openTextShare(
            c.titulo,
            data.whatsapp,
            async () => {
              await api(`/api/campanhas/${c.id}/publicar-telegram`, { method: "POST" });
              showStatus(`Campanha "${c.titulo}" publicada no Telegram!`, "ok");
            },
            null,
            c.cupom || null
          );
        } catch (err) {
          showStatus(err.message, "error");
        }
      });

      const btnEdit = el("button", "btn btn-secondary btn-sm", "✏️ Editar");
      btnEdit.type = "button";
      btnEdit.addEventListener("click", () => {
        document.getElementById("camp-id").value = String(c.id);
        document.getElementById("camp-titulo").value = c.titulo || "";
        document.getElementById("camp-mkt").value = c.marketplace || "Mercado Livre";
        document.getElementById("camp-desconto").value = c.desconto_texto || "";
        document.getElementById("camp-cupom").value = c.cupom || "";
        document.getElementById("camp-validade").value = c.validade || "";
        document.getElementById("camp-link").value = c.link_afiliado || "";
        document.getElementById("camp-desc").value = c.descricao || "";
        document.getElementById("campaign-form-title").textContent = `Editando campanha #${c.id}`;
        document.getElementById("btn-cancel-campaign").hidden = false;
        document.getElementById("camp-titulo").focus();
      });

      const btnDel = el("button", "btn btn-danger-outline btn-sm", "Excluir");
      btnDel.type = "button";
      btnDel.addEventListener("click", async () => {
        const ok = await confirmAction("Excluir campanha?", `Remover "${c.titulo}"?`, "Excluir");
        if (!ok) return;
        try {
          await api(`/api/campanhas/${c.id}`, { method: "DELETE" });
          showStatus("Campanha removida.", "ok");
          await loadCampanhas();
          await loadStatus();
        } catch (err) {
          showStatus(err.message, "error");
        }
      });

      acts.append(link, btnShare, btnEdit, btnDel);
      card.appendChild(acts);
      grid.appendChild(card);
    }
  }

  function resetCampaignForm() {
    document.getElementById("form-campaign").reset();
    document.getElementById("camp-id").value = "";
    document.getElementById("campaign-form-title").textContent = "Nova loja / campanha em oferta";
    document.getElementById("btn-cancel-campaign").hidden = true;
  }

  // Shopee Garimpo tab
  function renderShopeeItems(items) {
    const grid = document.getElementById("shopee-results");
    grid.replaceChildren();
    if (!items || !items.length) {
      grid.appendChild(el("div", "empty-state", "Nenhum resultado encontrado."));
      return;
    }
    for (const it of items) {
      const card = el("article", "card");
      const head = el("div", "card-head");
      if (it.imagem_url) {
        const img = el("img", "card-thumb");
        img.src = it.imagem_url;
        img.alt = it.nome;
        img.referrerPolicy = "no-referrer";
        head.appendChild(img);
      }
      const wrap = el("div", "card-title-wrap");
      const badges = el("div", "badges-row");
      const comLbl = `Comissão ${Number(it.comissao_pct || 0).toFixed(1)}%`;
      badges.appendChild(el("span", "badge badge-green", comLbl));
      if (it.comissao_extra_pct > 0) {
        badges.appendChild(el("span", "badge badge-amber", `${Number(it.comissao_extra_pct).toFixed(1)}% extra ≈ ${formatBRL(it.comissao_valor)}`));
      }
      wrap.appendChild(badges);
      wrap.appendChild(el("h3", null, it.nome));
      const hasVar = Number(it.preco_max || 0) > Number(it.preco_min || 0) + 0.01;
      const pTxt = hasVar ? `${formatBRL(it.preco_min)} – ${formatBRL(it.preco_max)} (variações)` : formatBRL(it.preco_min);
      wrap.appendChild(el("span", "muted", `${pTxt} • ⭐ ${Number(it.nota || 0).toFixed(1)} • ${it.vendas || 0} vendas • ${it.shop_name || ""}`));
      head.appendChild(wrap);
      card.appendChild(head);

      const acts = el("div", "card-actions");
      const openA = el("a", "btn btn-ghost btn-sm", "Ver na Shopee ↗");
      openA.href = it.offer_link || it.product_link;
      openA.target = "_blank";
      openA.rel = "noopener noreferrer";

      const btnCad = el("button", "btn btn-primary btn-sm", "➕ Cadastrar produto");
      btnCad.type = "button";
      btnCad.addEventListener("click", async () => {
        setBusy(btnCad, true, "Cadastrando...");
        try {
          await api("/api/shopee/cadastrar", {
            method: "POST",
            body: {
              nome: it.nome,
              categoria: "Cozinha & Organização",
              preco: Number(it.preco_min),
              link_afiliado: it.offer_link || it.product_link,
              imagem_url: it.imagem_url || null,
              notas: hasVar ? `Preço inicial da variação (até ${formatBRL(it.preco_max)})` : null,
            },
          });
          showStatus(`"${it.nome}" cadastrado! Já disponível na aba Produtos.`, "ok");
          await loadProdutos();
          await loadStatus();
        } catch (err) {
          showStatus(err.message, "error");
        } finally {
          setBusy(btnCad, false);
        }
      });
      acts.append(openA, btnCad);
      card.appendChild(acts);
      grid.appendChild(card);
    }
  }

  function renderShopeeShops(shops) {
    const grid = document.getElementById("shopee-results");
    grid.replaceChildren();
    if (!shops || !shops.length) {
      grid.appendChild(el("div", "empty-state", "Nenhuma loja encontrada."));
      return;
    }
    for (const sh of shops) {
      const card = el("article", "card");
      const badges = el("div", "badges-row");
      badges.appendChild(el("span", "badge badge-green", `Comissão ${Number(sh.comissao_pct || 0).toFixed(1)}%`));
      if (sh.cobertura_extra_pct > 0) {
        badges.appendChild(el("span", "badge badge-amber", `Cobertura extra ${Number(sh.cobertura_extra_pct).toFixed(0)}%`));
      }
      if (sh.is_official) badges.appendChild(el("span", "badge", "Oficial"));
      card.appendChild(badges);
      card.appendChild(el("h3", null, sh.shop_name));
      card.appendChild(el("span", "muted", `⭐ ${Number(sh.nota || 0).toFixed(1)}`));
      const acts = el("div", "card-actions");
      const openA = el("a", "btn btn-primary btn-sm", "Abrir loja (link afiliado) ↗");
      openA.href = sh.offer_link || sh.original_link;
      openA.target = "_blank";
      openA.rel = "noopener noreferrer";
      acts.appendChild(openA);
      card.appendChild(acts);
      grid.appendChild(card);
    }
  }

  function renderShopeeCampaigns(camps) {
    const grid = document.getElementById("shopee-results");
    grid.replaceChildren();
    if (!camps || !camps.length) {
      grid.appendChild(el("div", "empty-state", "Nenhuma campanha/categoria encontrada."));
      return;
    }
    for (const cp of camps) {
      const card = el("article", "card");
      const badges = el("div", "badges-row");
      badges.appendChild(el("span", "badge", cp.offer_type === 1 ? "Campanha" : "Categoria"));
      badges.appendChild(el("span", "badge badge-green", `Comissão ${Number(cp.comissao_pct || 0).toFixed(1)}%`));
      card.appendChild(badges);
      card.appendChild(el("h3", null, cp.offer_name));
      const acts = el("div", "card-actions");
      const openA = el("a", "btn btn-primary btn-sm", "Link afiliado pronto ↗");
      openA.href = cp.offer_link || cp.original_link;
      openA.target = "_blank";
      openA.rel = "noopener noreferrer";
      acts.appendChild(openA);
      card.appendChild(acts);
      grid.appendChild(card);
    }
  }

  // Generic share modal
  function openTextShare(title, waText, onPublishTelegram, cardInfo = null, couponCode = null) {
    document.getElementById("dlg-share-title").textContent = title;
    document.getElementById("share-wa-text").value = waText || "";
    const resolvedCode =
      String(couponCode || "").trim().toUpperCase() ||
      extractCouponCodeFromText(waText);
    state.currentShareCouponCode = resolvedCode || null;
    syncCouponCopyButton("btn-copy-share-code", state.currentShareCouponCode);
    const wrap = document.getElementById("share-card-wrap");
    const img = document.getElementById("share-card-img");
    const dl = document.getElementById("share-card-download");
    if (cardInfo && cardInfo.url) {
      img.src = cardInfo.url;
      dl.href = cardInfo.url;
      dl.download = cardInfo.filename || "card-cupom.png";
      wrap.hidden = false;
    } else {
      img.removeAttribute("src");
      wrap.hidden = true;
    }
    state.sharePublishFn = onPublishTelegram;
    document.getElementById("dialog-text-share").showModal();
  }

  // Wire events
  function initEvents() {
    document.getElementById("cal-date").addEventListener("change", (e) => {
      if (e.target.value) loadCalendario(e.target.value);
    });
    document.getElementById("btn-cal-today").addEventListener("click", () => loadCalendario(todayLocalISO()));
    document.getElementById("btn-cal-refresh").addEventListener("click", () => loadCalendario(state.calendarioData));
    document.getElementById("btn-cal-reset").addEventListener("click", async () => {
      const ok = await confirmAction(
        "Zerar checklist do dia?",
        `Desmarcar todas as tarefas e anotações de ${formatDateBR(state.calendarioData)}?`,
        "Zerar"
      );
      if (!ok) return;
      try {
        const updated = await api("/api/calendario/resetar", {
          method: "POST",
          body: { data: state.calendarioData },
        });
        state.calendario = updated;
        renderCalendario(updated);
        showStatus("Checklist do dia zerado.", "ok");
      } catch (err) {
        showStatus(err.message, "error");
      }
    });

    document.getElementById("prod-search").addEventListener("input", renderProdutos);

    document.getElementById("btn-new-product").addEventListener("click", () => {
      document.getElementById("form-new-product").reset();
      document.getElementById("dialog-new-product").showModal();
    });

    document.getElementById("form-new-product").addEventListener("submit", async (e) => {
      e.preventDefault();
      const btn = e.target.querySelector('button[type="submit"]');
      setBusy(btn, true, "Extraindo e salvando...");
      try {
        await api("/api/produtos/importar", {
          method: "POST",
          body: {
            texto: document.getElementById("new-prod-texto").value,
            categoria: document.getElementById("new-prod-cat").value || null,
            notas: document.getElementById("new-prod-obs").value || null,
            nome: document.getElementById("new-prod-nome").value || null,
          },
        });
        document.getElementById("dialog-new-product").close();
        showStatus("Produto salvo com sucesso!", "ok");
        await loadProdutos();
        await loadStatus();
      } catch (err) {
        showStatus(err.message, "error");
      } finally {
        setBusy(btn, false);
      }
    });

    document.getElementById("form-edit-product").addEventListener("submit", async (e) => {
      e.preventDefault();
      const slug = document.getElementById("edit-prod-id").value;
      const btn = e.target.querySelector('button[type="submit"]');
      setBusy(btn, true, "Salvando...");
      try {
        await api(`/api/produtos/${encodeURIComponent(slug)}`, {
          method: "PATCH",
          body: {
            nome: document.getElementById("edit-prod-nome").value,
            categoria: document.getElementById("edit-prod-cat").value,
            marca: document.getElementById("edit-prod-marca").value,
            destaque: document.getElementById("edit-prod-destaque").value,
            notas: document.getElementById("edit-prod-obs").value,
            imagem_url: document.getElementById("edit-prod-img").value || null,
          },
        });
        document.getElementById("dialog-edit-product").close();
        showStatus("Produto e cards atualizados!", "ok");
        await loadProdutos();
      } catch (err) {
        showStatus(err.message, "error");
      } finally {
        setBusy(btn, false);
      }
    });

    document.getElementById("form-add-offer-existing").addEventListener("submit", async (e) => {
      e.preventDefault();
      const slug = document.getElementById("edit-prod-id").value;
      const precoRaw = document.getElementById("add-offer-preco").value;
      const btn = e.target.querySelector('button[type="submit"]');
      setBusy(btn, true, "Adicionando...");
      try {
        await api("/api/produtos/importar", {
          method: "POST",
          body: {
            produto_id: slug,
            url: document.getElementById("add-offer-url").value,
            preco: precoRaw ? Number(precoRaw) : null,
            frete_info: document.getElementById("add-offer-frete").value || null,
          },
        });
        document.getElementById("dialog-edit-product").close();
        showStatus("Loja adicionada/atualizada no produto!", "ok");
        await loadProdutos();
      } catch (err) {
        showStatus(err.message, "error");
      } finally {
        setBusy(btn, false);
      }
    });

    document.getElementById("btn-copy-preview-wa").addEventListener("click", (e) => {
      copyText(e.currentTarget, document.getElementById("preview-wa-text").value);
    });

    document.getElementById("btn-copy-preview-code").addEventListener("click", (e) => {
      if (state.currentPreviewCouponCode) {
        copyText(e.currentTarget, state.currentPreviewCouponCode);
      }
    });

    document.getElementById("btn-pub-preview-tg").addEventListener("click", async (e) => {
      const slug = state.currentPreviewSlug;
      if (!slug) return;
      const btn = e.currentTarget;
      setBusy(btn, true, "Publicando...");
      try {
        const res = await api(`/api/produtos/${encodeURIComponent(slug)}/publicar-telegram`, { method: "POST" });
        showStatus(`Publicado no Telegram (${res.chat_id}, msg ${res.message_id})!`, "ok");
        loadCalendario(state.calendarioData);
      } catch (err) {
        showStatus(err.message, "error");
      } finally {
        setBusy(btn, false);
      }
    });

    document.getElementById("btn-push-preview-site").addEventListener("click", (e) => {
      runPushSite(e.currentTarget);
    });

    document.getElementById("btn-copy-share-wa").addEventListener("click", (e) => {
      copyText(e.currentTarget, document.getElementById("share-wa-text").value);
    });

    document.getElementById("btn-copy-share-code").addEventListener("click", (e) => {
      if (state.currentShareCouponCode) {
        copyText(e.currentTarget, state.currentShareCouponCode);
      }
    });

    document.getElementById("btn-pub-share-tg").addEventListener("click", async (e) => {
      if (!state.sharePublishFn) return;
      const btn = e.currentTarget;
      setBusy(btn, true, "Publicando...");
      try {
        await state.sharePublishFn();
      } catch (err) {
        showStatus(err.message, "error");
      } finally {
        setBusy(btn, false);
      }
    });

    document.getElementById("form-import-coupons").addEventListener("submit", async (e) => {
      e.preventDefault();
      const btn = e.target.querySelector('button[type="submit"]');
      setBusy(btn, true, "Importando...");
      try {
        const res = await api("/api/cupons/importar", {
          method: "POST",
          body: { texto: document.getElementById("input-coupons-text").value },
        });
        document.getElementById("input-coupons-text").value = "";
        showStatus(
          `Importados: ${res.salvos_prontos.length} pronto(s) e ${res.salvos_pendentes.length} pendente(s) de link.`,
          "ok"
        );
        await loadCupons();
        await loadStatus();
      } catch (err) {
        showStatus(err.message, "error");
      } finally {
        setBusy(btn, false);
      }
    });

    document.getElementById("btn-coupons-digest").addEventListener("click", async () => {
      try {
        const data = await api("/api/cupons/resumo/textos");
        openTextShare(`Resumo de cupons (${data.count})`, data.whatsapp, async () => {
          await api("/api/cupons/resumo/publicar-telegram", { method: "POST", body: {} });
          showStatus("Resumo de cupons publicado no Telegram!", "ok");
        });
      } catch (err) {
        showStatus(err.message, "error");
      }
    });

    document.getElementById("form-campaign").addEventListener("submit", async (e) => {
      e.preventDefault();
      const cid = document.getElementById("camp-id").value;
      const body = {
        titulo: document.getElementById("camp-titulo").value,
        marketplace: document.getElementById("camp-mkt").value,
        desconto_texto: document.getElementById("camp-desconto").value,
        cupom: document.getElementById("camp-cupom").value,
        validade: document.getElementById("camp-validade").value,
        link_afiliado: document.getElementById("camp-link").value,
        descricao: document.getElementById("camp-desc").value,
      };
      const btn = document.getElementById("btn-save-campaign");
      setBusy(btn, true, "Salvando...");
      try {
        if (cid) {
          await api(`/api/campanhas/${cid}`, { method: "PATCH", body });
          showStatus(`Campanha #${cid} atualizada!`, "ok");
        } else {
          await api("/api/campanhas", { method: "POST", body });
          showStatus("Campanha criada!", "ok");
        }
        resetCampaignForm();
        await loadCampanhas();
        await loadStatus();
      } catch (err) {
        showStatus(err.message, "error");
      } finally {
        setBusy(btn, false);
      }
    });

    document.getElementById("btn-cancel-campaign").addEventListener("click", resetCampaignForm);

    document.getElementById("form-shopee-search").addEventListener("submit", async (e) => {
      e.preventDefault();
      const q = document.getElementById("shopee-q").value.trim();
      const extra = document.getElementById("shopee-extra").checked;
      const btn = e.target.querySelector('button[type="submit"]');
      setBusy(btn, true, "Buscando...");
      try {
        const res = await api(`/api/shopee/buscar?q=${encodeURIComponent(q)}&extra=${extra}&limit=9`);
        renderShopeeItems(res.items);
        showStatus(`${(res.items || []).length} produto(s) encontrado(s) na Shopee.`, "ok");
      } catch (err) {
        showStatus(err.message, "error");
      } finally {
        setBusy(btn, false);
      }
    });

    document.getElementById("btn-shopee-shops").addEventListener("click", async (e) => {
      const btn = e.currentTarget;
      setBusy(btn, true, "Buscando lojas...");
      try {
        const res = await api("/api/shopee/lojas?q=cozinha&limit=9");
        renderShopeeShops(res.shops);
        showStatus(`${(res.shops || []).length} loja(s) com comissão turbinada.`, "ok");
      } catch (err) {
        showStatus(err.message, "error");
      } finally {
        setBusy(btn, false);
      }
    });

    document.getElementById("btn-shopee-camps").addEventListener("click", async (e) => {
      const btn = e.currentTarget;
      setBusy(btn, true, "Buscando campanhas...");
      try {
        const res = await api("/api/shopee/campanhas?limit=15");
        renderShopeeCampaigns(res.campanhas);
        showStatus(`${(res.campanhas || []).length} campanha(s)/categoria(s) encontradas.`, "ok");
      } catch (err) {
        showStatus(err.message, "error");
      } finally {
        setBusy(btn, false);
      }
    });

    document.getElementById("btn-refresh-prices").addEventListener("click", async (e) => {
      const btn = e.currentTarget;
      setBusy(btn, true, "Verificando...");
      showStatus("Consultando preços ao vivo (ML + Shopee API)...", "info");
      try {
        const res = await api("/api/acoes/atualizar-precos", { method: "POST" });
        showStatus(
          `Preços atualizados: ${res.verificados} verificados, ${(res.atualizados || []).length} alterados, ${(res.alertas_queda || []).length} queda(s).`,
          "ok"
        );
        await loadProdutos();
        await loadStatus();
      } catch (err) {
        showStatus(err.message, "error");
      } finally {
        setBusy(btn, false);
      }
    });

    document.getElementById("btn-push-site").addEventListener("click", (e) => runPushSite(e.currentTarget));

    document.getElementById("btn-run-cycle").addEventListener("click", async (e) => {
      const btn = e.currentTarget;
      setBusy(btn, true, "Executando ciclo...");
      showStatus("Executando ciclo completo (preços + site + GitHub Pages)...", "info");
      try {
        const res = await api("/api/acoes/ciclo", { method: "POST" });
        showStatus(
          `Ciclo concluído! Verificados: ${res.refresh.verificados} • Site: ${res.site_total} produtos • Git: ${res.git_status}`,
          "ok"
        );
        await loadProdutos();
        await loadStatus();
      } catch (err) {
        showStatus(err.message, "error");
      } finally {
        setBusy(btn, false);
      }
    });

    document.getElementById("btn-top-week").addEventListener("click", async () => {
      try {
        const data = await api("/api/top/textos?limit=3");
        openTextShare(`Top ${data.count} da semana`, data.whatsapp, async () => {
          await api("/api/top/publicar-telegram", { method: "POST", body: { limit: 3 } });
          showStatus("Top da semana publicado no Telegram!", "ok");
        });
      } catch (err) {
        showStatus(err.message, "error");
      }
    });
  }

  async function runPushSite(btn) {
    setBusy(btn, true, "Publicando...");
    showStatus("Enviando pasta site/ para o GitHub Pages...", "info");
    try {
      const res = await api("/api/acoes/subir-site", { method: "POST" });
      showStatus(`Site atualizado (${res.site_total} produtos) — ${res.git_status}`, "ok");
    } catch (err) {
      showStatus(err.message, "error");
    } finally {
      setBusy(btn, false);
    }
  }

  // --- CURADORIA IA (FASE 2) ---
  const CUR_STATUS_LABELS = {
    capturado: "Aguardando IA",
    aprovado_ia: "Aprovado IA",
    selecionado: "Selecionado",
    cadastrado: "Cadastrado",
    rejeitado_ia: "Rejeitado IA",
    descartado: "Descartado",
  };

  async function loadCuradoriaResumo() {
    try {
      const data = await api("/api/curadoria/cupons");
      state.curadoriaResumos = Array.isArray(data.resumos) ? data.resumos : [];
      if (
        state.curadoriaCupom !== "TODOS" &&
        !state.curadoriaResumos.some((r) => r.cupom_codigo === state.curadoriaCupom)
      ) {
        state.curadoriaCupom = "TODOS";
      }
      renderCuradoriaPills();
    } catch (err) {
      showStatus("Erro ao carregar resumo da curadoria: " + err.message, "error");
    }
  }

  function renderCuradoriaPills() {
    const box = document.getElementById("cur-coupon-pills");
    if (!box) return;
    box.replaceChildren();

    const totalGeral = state.curadoriaResumos.reduce((acc, r) => acc + Number(r.total || 0), 0);
    const allBtn = el("button", "cur-pill", `Todos os cupons (${totalGeral})`);
    allBtn.type = "button";
    allBtn.setAttribute("aria-pressed", String(state.curadoriaCupom === "TODOS"));
    allBtn.addEventListener("click", () => {
      state.curadoriaCupom = "TODOS";
      renderCuradoriaPills();
      loadCuradoriaItens();
    });
    box.appendChild(allBtn);

    state.curadoriaResumos.forEach((r) => {
      const code = r.cupom_codigo;
      const desc = r.cupom_desconto_texto ? ` ${r.cupom_desconto_texto}` : "";
      const destaques = Number(r.aprovados_ia || 0) + Number(r.selecionados || 0);
      const label = `🎟 ${code}${desc} • ${r.total} itens${destaques > 0 ? ` (${destaques} ⭐)` : ""}`;
      const btn = el("button", "cur-pill", label);
      btn.type = "button";
      btn.setAttribute("aria-pressed", String(state.curadoriaCupom === code));
      btn.addEventListener("click", () => {
        state.curadoriaCupom = code;
        renderCuradoriaPills();
        loadCuradoriaItens();
      });
      box.appendChild(btn);
    });

    const isSingle = state.curadoriaCupom !== "TODOS";
    const cleanRejBtn = document.getElementById("btn-cur-clean-rejected");
    const cleanAllBtn = document.getElementById("btn-cur-clean-all");
    if (cleanRejBtn) cleanRejBtn.hidden = !isSingle;
    if (cleanAllBtn) cleanAllBtn.hidden = !isSingle;
  }

  async function loadCuradoriaItens() {
    const params = new URLSearchParams();
    if (state.curadoriaCupom && state.curadoriaCupom !== "TODOS") {
      params.set("cupom_codigo", state.curadoriaCupom);
    }
    const status = document.getElementById("cur-status")?.value || "todos";
    const busca = document.getElementById("cur-search")?.value.trim() || "";
    const pMin = document.getElementById("cur-preco-min")?.value.trim() || "";
    const pMax = document.getElementById("cur-preco-max")?.value.trim() || "";
    const order = document.getElementById("cur-order")?.value || "score";

    if (status) params.set("status", status);
    if (busca) params.set("busca", busca);
    if (pMin) params.set("preco_min", pMin);
    if (pMax) params.set("preco_max", pMax);
    if (order) params.set("ordenacao", order);

    try {
      const data = await api(`/api/curadoria/itens?${params.toString()}`);
      state.curadoriaItens = Array.isArray(data.itens) ? data.itens : [];
      renderCuradoriaItens();
    } catch (err) {
      showStatus("Erro ao carregar itens de curadoria: " + err.message, "error");
    }
  }

  function renderCuradoriaItens() {
    const grid = document.getElementById("curadoria-grid");
    const countEl = document.getElementById("cur-results-count");
    if (!grid) return;
    grid.replaceChildren();

    const list = state.curadoriaItens;
    if (countEl) {
      countEl.textContent =
        list.length === 1
          ? "Mostrando 1 produto capturado."
          : `Mostrando ${list.length} produtos capturados.`;
    }

    if (list.length === 0) {
      const empty = el("div", "panel-card");
      empty.appendChild(
        el(
          "p",
          "muted",
          "Nenhum produto capturado neste filtro ainda. Abra a lista de produtos elegíveis de um cupom no Mercado Livre e use a extensão Chrome (Alt+Shift+S)."
        )
      );
      grid.appendChild(empty);
      return;
    }

    list.forEach((it) => {
      const st = it.status || "capturado";
      const card = el("article", `cur-card status-${st}`);

      const top = el("div", "cur-card-top");
      if (it.imagem_url) {
        const img = document.createElement("img");
        img.className = "cur-thumb";
        img.src = it.imagem_url;
        img.alt = it.titulo || "Produto";
        img.loading = "lazy";
        img.referrerPolicy = "no-referrer";
        top.appendChild(img);
      } else {
        top.appendChild(el("div", "cur-thumb-placeholder", "📦"));
      }

      const info = el("div");
      const badges = el("div", "cur-card-badges");
      badges.appendChild(el("span", "status-pill", `${it.cupom_codigo}`));
      if (it.ia_score !== null && it.ia_score !== undefined) {
        const sc = Number(it.ia_score);
        const cls = sc >= 75 ? "high" : sc >= 50 ? "mid" : "low";
        badges.appendChild(el("span", `cur-score-badge ${cls}`, `IA ${sc}/100`));
      }
      badges.appendChild(el("span", "status-pill", CUR_STATUS_LABELS[st] || st));
      info.appendChild(badges);

      info.appendChild(el("h4", "cur-title", it.titulo || "Sem título"));

      const metaParts = [];
      if (it.ia_categoria) metaParts.push(it.ia_categoria);
      if (it.vendedor) metaParts.push(it.vendedor);
      if (it.avaliacao) {
        metaParts.push(
          `⭐ ${Number(it.avaliacao).toFixed(1)}${it.total_avaliacoes ? ` (${it.total_avaliacoes})` : ""}`
        );
      }
      if (it.desconto_pct) metaParts.push(`-${it.desconto_pct}% no anúncio`);
      if (metaParts.length > 0) {
        info.appendChild(el("p", "cur-meta", metaParts.join(" • ")));
      }
      top.appendChild(info);
      card.appendChild(top);

      const priceRow = el("div", "cur-price-row");
      if (it.preco_com_cupom && Number(it.preco_com_cupom) > 0 && it.preco) {
        priceRow.appendChild(el("span", "cur-price-main", `${formatBRL(it.preco_com_cupom)} c/ cupom`));
        priceRow.appendChild(el("span", "cur-price-base struck", formatBRL(it.preco)));
      } else if (it.preco) {
        priceRow.appendChild(el("span", "cur-price-main", formatBRL(it.preco)));
      } else {
        priceRow.appendChild(el("span", "muted", "Preço não detectado"));
      }
      if (it.frete_info) {
        priceRow.appendChild(el("span", "cur-meta", it.frete_info));
      }
      card.appendChild(priceRow);

      if (it.ia_motivo) {
        const cls = st === "rejeitado_ia" ? "cur-ia-reason rejected" : "cur-ia-reason";
        card.appendChild(el("p", cls, it.ia_motivo));
      }

      const actions = el("div", "cur-actions");
      const openLink = el("a", "btn btn-secondary btn-sm", "🔗 Abrir no ML ↗");
      openLink.href = it.url_produto;
      openLink.target = "_blank";
      openLink.rel = "noopener noreferrer";
      actions.appendChild(openLink);

      if (st !== "cadastrado") {
        const selBtn = el(
          "button",
          "btn btn-secondary btn-sm",
          st === "selecionado" ? "↺ Tirar seleção" : "⭐ Selecionar"
        );
        selBtn.type = "button";
        selBtn.addEventListener("click", async () => {
          const next = st === "selecionado" ? "aprovado_ia" : "selecionado";
          try {
            await api(`/api/curadoria/itens/${it.id}`, {
              method: "PATCH",
              body: { status: next },
            });
            await loadCuradoriaResumo();
            await loadCuradoriaItens();
          } catch (err) {
            showStatus(err.message, "error");
          }
        });
        actions.appendChild(selBtn);

        const discBtn = el(
          "button",
          "btn btn-ghost btn-sm",
          st === "descartado" ? "↺ Restaurar" : "✕ Descartar"
        );
        discBtn.type = "button";
        discBtn.addEventListener("click", async () => {
          const next = st === "descartado" ? "capturado" : "descartado";
          try {
            await api(`/api/curadoria/itens/${it.id}`, {
              method: "PATCH",
              body: { status: next },
            });
            await loadCuradoriaResumo();
            await loadCuradoriaItens();
          } catch (err) {
            showStatus(err.message, "error");
          }
        });
        actions.appendChild(discBtn);
      } else if (it.produto_cadastrado_id) {
        const pubBtn = el("button", "btn btn-primary btn-sm", "👁 Ver prévia");
        pubBtn.type = "button";
        pubBtn.addEventListener("click", () => {
          const found = state.produtos.find((p) => p.id === it.produto_cadastrado_id);
          if (found) {
            openProductPreview(found);
          } else {
            openProductPreview({ id: it.produto_cadastrado_id, nome: it.titulo });
          }
        });
        actions.appendChild(pubBtn);
      }
      card.appendChild(actions);

      if (st !== "cadastrado") {
        const form = el("form", "cur-reg-form");
        const input = el("input");
        input.type = "url";
        input.required = true;
        input.placeholder = "Cole seu link afiliado (https://meli.la/...)";
        const submit = el("button", "btn btn-primary btn-sm", "✅ Cadastrar + Cupom");
        submit.type = "submit";
        form.appendChild(input);
        form.appendChild(submit);

        form.addEventListener("submit", async (ev) => {
          ev.preventDefault();
          const link = input.value.trim();
          if (!link) return;
          setBusy(submit, true, "Cadastrando...");
          try {
            const res = await api(`/api/curadoria/itens/${it.id}/cadastrar`, {
              method: "POST",
              body: { link_afiliado: link, vincular_cupom: true },
            });
            showStatus(
              `Produto cadastrado: ${res.nome}${res.cupom_vinculado ? ` (cupom ${res.cupom_vinculado} vinculado!)` : ""}`,
              "ok"
            );
            await loadCuradoriaResumo();
            await loadCuradoriaItens();
            await loadProdutos();
            await loadStatus();
          } catch (err) {
            showStatus(err.message, "error");
          } finally {
            setBusy(submit, false);
          }
        });
        card.appendChild(form);
      }

      grid.appendChild(card);
    });
  }

  function initCuradoriaEvents() {
    const refreshBtn = document.getElementById("btn-cur-refresh");
    if (refreshBtn) {
      refreshBtn.addEventListener("click", async () => {
        await loadCuradoriaResumo();
        await loadCuradoriaItens();
      });
    }

    const nichoSel = document.getElementById("cur-nicho");
    const customWrap = document.getElementById("cur-nicho-custom-wrap");
    if (nichoSel && customWrap) {
      nichoSel.addEventListener("change", () => {
        customWrap.hidden = nichoSel.value !== "custom";
      });
    }

    const iaForm = document.getElementById("form-cur-ia");
    if (iaForm) {
      iaForm.addEventListener("submit", async (ev) => {
        ev.preventDefault();
        const btn = document.getElementById("btn-cur-run-ia");
        const nicho = document.getElementById("cur-nicho").value;
        const nichoCustom = document.getElementById("cur-nicho-custom").value.trim();
        const minScore = Number(document.getElementById("cur-min-score").value || 65);
        const reavaliar = document.getElementById("cur-reavaliar").checked;

        if (nicho === "custom" && !nichoCustom) {
          showStatus("Digite o nome do nicho personalizado.", "error");
          return;
        }
        setBusy(btn, true, "Analisando com Gemini...");
        showStatus("Enviando produtos capturados em lotes para curadoria com Gemini...", "info");
        try {
          const res = await api("/api/curadoria/executar-ia", {
            method: "POST",
            body: {
              cupom_codigo: state.curadoriaCupom === "TODOS" ? null : state.curadoriaCupom,
              nicho,
              nicho_custom: nicho === "custom" ? nichoCustom : null,
              reavaliar_todos: reavaliar,
              min_score: minScore,
            },
          });
          if (res.avaliados === 0) {
            showStatus(res.mensagem || "Nenhum item pendente para avaliar.", "info");
          } else {
            showStatus(
              `Curadoria concluída (${res.nicho_label} • ${res.model}): ${res.avaliados} avaliados • ${res.aprovados} aprovados • ${res.rejeitados} rejeitados.`,
              "ok"
            );
          }
          await loadCuradoriaResumo();
          if (res.aprovados > 0) {
            document.getElementById("cur-status").value = "destaques";
          }
          await loadCuradoriaItens();
        } catch (err) {
          showStatus(err.message, "error");
        } finally {
          setBusy(btn, false);
        }
      });
    }

    let searchTimer = null;
    const searchEl = document.getElementById("cur-search");
    if (searchEl) {
      searchEl.addEventListener("input", () => {
        clearTimeout(searchTimer);
        searchTimer = setTimeout(loadCuradoriaItens, 220);
      });
    }

    ["cur-status", "cur-preco-min", "cur-preco-max", "cur-order"].forEach((id) => {
      const node = document.getElementById(id);
      if (node) node.addEventListener("change", loadCuradoriaItens);
    });

    const cleanRejBtn = document.getElementById("btn-cur-clean-rejected");
    if (cleanRejBtn) {
      cleanRejBtn.addEventListener("click", async () => {
        if (state.curadoriaCupom === "TODOS") return;
        const ok = await confirmAction(
          "Limpar rejeitados/descartados?",
          `Remover todos os itens rejeitados ou descartados do cupom ${state.curadoriaCupom}?`,
          "Limpar"
        );
        if (!ok) return;
        try {
          const res = await api(
            `/api/curadoria/cupons/${encodeURIComponent(state.curadoriaCupom)}?apenas_rejeitados=true`,
            { method: "DELETE" }
          );
          showStatus(`${res.removidos} item(ns) removido(s) de ${res.cupom_codigo}.`, "ok");
          await loadCuradoriaResumo();
          await loadCuradoriaItens();
        } catch (err) {
          showStatus(err.message, "error");
        }
      });
    }

    const cleanAllBtn = document.getElementById("btn-cur-clean-all");
    if (cleanAllBtn) {
      cleanAllBtn.addEventListener("click", async () => {
        if (state.curadoriaCupom === "TODOS") return;
        const ok = await confirmAction(
          "Limpar todos os itens do cupom?",
          `Isso apaga TODOS os produtos capturados em ${state.curadoriaCupom} (não afeta produtos já cadastrados no comparador).`,
          "Apagar lista"
        );
        if (!ok) return;
        try {
          const res = await api(
            `/api/curadoria/cupons/${encodeURIComponent(state.curadoriaCupom)}`,
            { method: "DELETE" }
          );
          showStatus(`${res.removidos} item(ns) removido(s) de ${res.cupom_codigo}.`, "ok");
          state.curadoriaCupom = "TODOS";
          await loadCuradoriaResumo();
          await loadCuradoriaItens();
        } catch (err) {
          showStatus(err.message, "error");
        }
      });
    }
  }

  function init() {
    initDialogBehavior();
    initTabs();
    initEvents();
    initCuradoriaEvents();
    loadStatus();
    loadProdutos();
    loadCalendario(todayLocalISO());
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
