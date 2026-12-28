(() => {
  "use strict";

  const DEFAULT_API_BASE = "http://127.0.0.1:8765";

  const els = {
    connBadge: document.getElementById("conn-badge"),
    btnRefresh: document.getElementById("btn-refresh"),
    couponSelect: document.getElementById("coupon-select"),
    customWrap: document.getElementById("custom-coupon-wrap"),
    customInput: document.getElementById("custom-coupon-input"),
    couponMeta: document.getElementById("coupon-meta"),
    tabBadge: document.getElementById("tab-badge"),
    savedBadge: document.getElementById("page-saved-badge"),
    tabUrl: document.getElementById("tab-url"),
    btnCapture: document.getElementById("btn-capture"),
    feedback: document.getElementById("feedback"),
    statTotal: document.getElementById("stat-total"),
    statPages: document.getElementById("stat-pages"),
    lastPreview: document.getElementById("last-preview"),
    previewList: document.getElementById("preview-list"),
    linkPanel: document.getElementById("link-open-panel"),
  };

  let resumosMap = {};
  let activeTabUrl = "";

  function showFeedback(msg, kind = "ok") {
    els.feedback.hidden = false;
    els.feedback.className = `feedback ${kind}`;
    els.feedback.textContent = msg;
  }

  function isMlUrl(url) {
    try {
      const u = new URL(url);
      return (
        u.protocol === "https:" &&
        (u.hostname.endsWith("mercadolivre.com.br") || u.hostname.endsWith("mercadolibre.com"))
      );
    } catch {
      return false;
    }
  }

  function detectMlPageNumber(url) {
    if (!url) return null;
    const match = String(url).match(/_Desde_(\d+)/i);
    if (match) {
      const desde = Number(match[1]);
      if (Number.isFinite(desde) && desde >= 1) {
        return Math.floor((desde - 1) / 48) + 1;
      }
    }
    try {
      const u = new URL(url);
      if (u.hostname.startsWith("lista.mercadolivre.com.br")) {
        return 1;
      }
    } catch {
      return null;
    }
    return null;
  }

  function getSelectedCouponCode() {
    if (els.couponSelect.value === "__CUSTOM__") {
      return (els.customInput.value || "").trim().toUpperCase();
    }
    return (els.couponSelect.value || "").trim().toUpperCase();
  }

  async function refreshActiveTabInfo() {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    activeTabUrl = (tab && tab.url ? tab.url : "").split("#")[0];
    els.tabUrl.textContent = activeTabUrl || "—";

    const okMl = isMlUrl(activeTabUrl);
    els.btnCapture.disabled = !okMl;

    await refreshStatsUI();
  }

  async function refreshStatsUI() {
    const codigo = getSelectedCouponCode();
    const { capturedPages = {}, lastCapture = null } = await chrome.storage.local.get([
      "capturedPages",
      "lastCapture",
    ]);

    const pagesForCoupon = Object.values(capturedPages).filter((p) => p && p.cupom === codigo);
    els.statPages.textContent = String(pagesForCoupon.length);

    const res = resumosMap[codigo];
    els.statTotal.textContent = res ? String(res.total || 0) : "0";

    const okMl = isMlUrl(activeTabUrl);
    const pageNum = okMl ? detectMlPageNumber(activeTabUrl) : null;
    const pageKey = `${codigo}::${activeTabUrl}`;
    const alreadySaved = Boolean(okMl && codigo && activeTabUrl && capturedPages[pageKey]);

    if (!okMl) {
      els.tabBadge.textContent = "Aba fora do Mercado Livre";
      els.tabBadge.className = "tab-badge";
      els.savedBadge.hidden = true;
      els.btnCapture.textContent = "📥 Capturar produtos desta página";
      els.btnCapture.classList.remove("is-captured");
    } else if (alreadySaved) {
      els.tabBadge.textContent = pageNum ? `ML • Pág. ${pageNum}` : "ML • Página capturada";
      els.tabBadge.className = "tab-badge ok";
      els.savedBadge.textContent = "✓ Já capturada";
      els.savedBadge.hidden = false;
      els.btnCapture.textContent = "🔄 Recapturar esta página";
      els.btnCapture.classList.add("is-captured");
    } else {
      els.tabBadge.textContent = pageNum ? `ML • Pág. ${pageNum} (nova)` : "ML • Pronta para capturar";
      els.tabBadge.className = "tab-badge new";
      els.savedBadge.hidden = true;
      els.btnCapture.textContent = "📥 Capturar produtos desta página";
      els.btnCapture.classList.remove("is-captured");
    }

    if (lastCapture && lastCapture.cupom === codigo && Array.isArray(lastCapture.preview) && lastCapture.preview.length > 0) {
      els.lastPreview.hidden = false;
      els.previewList.replaceChildren();
      lastCapture.preview.forEach((it) => {
        const li = document.createElement("li");
        const preco = it.preco ? ` — R$ ${Number(it.preco).toFixed(2).replace(".", ",")}` : "";
        li.textContent = `${String(it.titulo || "").slice(0, 52)}${preco}`;
        els.previewList.appendChild(li);
      });
    } else {
      els.lastPreview.hidden = true;
    }
  }

  async function loadCoupons() {
    const store = await chrome.storage.local.get(["apiBase", "selectedCoupon", "customCoupon"]);
    const apiBase = (store.apiBase || DEFAULT_API_BASE).replace(/\/+$/, "");
    els.linkPanel.href = `${apiBase}/#curadoria`;

    try {
      const resp = await fetch(`${apiBase}/api/curadoria/cupons`);
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();

      els.connBadge.textContent = "Painel local online";
      els.connBadge.className = "conn-badge online";

      resumosMap = {};
      (data.resumos || []).forEach((r) => {
        resumosMap[String(r.cupom_codigo || "").toUpperCase()] = r;
      });

      const cupons = Array.isArray(data.cupons_ativos) ? data.cupons_ativos : [];
      els.couponSelect.replaceChildren();

      const mlCupons = cupons.filter((c) => (c.marketplace || "").includes("Mercado"));
      const ordered = mlCupons.concat(cupons.filter((c) => !(c.marketplace || "").includes("Mercado")));

      if (ordered.length === 0) {
        const opt = document.createElement("option");
        opt.value = "__CUSTOM__";
        opt.textContent = "Outro código / lista livre";
        els.couponSelect.appendChild(opt);
      } else {
        ordered.forEach((c) => {
          const code = String(c.codigo || "").toUpperCase();
          const desc = c.desconto_texto ? ` (${c.desconto_texto})` : "";
          const total = resumosMap[code] ? ` • ${resumosMap[code].total} itens` : "";
          const opt = document.createElement("option");
          opt.value = code;
          opt.textContent = `${code}${desc} — ${c.marketplace || "Loja"}${total}`;
          els.couponSelect.appendChild(opt);
        });
        const customOpt = document.createElement("option");
        customOpt.value = "__CUSTOM__";
        customOpt.textContent = "➕ Outro código / lista livre";
        els.couponSelect.appendChild(customOpt);
      }

      if (store.selectedCoupon) {
        const hasOpt = Array.from(els.couponSelect.options).some((o) => o.value === store.selectedCoupon);
        if (hasOpt) els.couponSelect.value = store.selectedCoupon;
      }
      els.customInput.value = store.customCoupon || "";
      els.customWrap.hidden = els.couponSelect.value !== "__CUSTOM__";
      await chrome.storage.local.set({ selectedCoupon: els.couponSelect.value });

      const sel = getSelectedCouponCode();
      els.couponMeta.textContent = sel
        ? `Produtos capturados serão vinculados a ${sel}.`
        : "Digite ou selecione um código de cupom acima.";

      await refreshStatsUI();
    } catch {
      els.connBadge.textContent = "Painel local offline (rode iniciar_painel.bat)";
      els.connBadge.className = "conn-badge offline";
      els.couponSelect.replaceChildren();
      const opt = document.createElement("option");
      opt.value = "__CUSTOM__";
      opt.textContent = "Painel offline — clique em 🔄";
      els.couponSelect.appendChild(opt);
    }
  }

  async function onCaptureClick() {
    const code = getSelectedCouponCode();
    if (!code) {
      showFeedback("Selecione ou digite um código de cupom primeiro.", "error");
      return;
    }
    await chrome.storage.local.set({
      selectedCoupon: els.couponSelect.value,
      customCoupon: (els.customInput.value || "").trim().toUpperCase(),
    });

    els.btnCapture.disabled = true;
    els.btnCapture.textContent = "Capturando...";
    try {
      const res = await chrome.runtime.sendMessage({ type: "CAPTURE_ACTIVE_TAB" });
      if (!res || !res.ok) {
        showFeedback((res && res.error) || "Falha ao capturar página.", "error");
      } else {
        const d = res.data;
        showFeedback(
          `✅ ${d.inseridos} novo(s), ${d.atualizados} atualizado(s) em ${d.cupom_codigo} (total: ${d.total_cupom})`,
          "ok"
        );
        await loadCoupons();
      }
    } catch (err) {
      showFeedback(`Erro: ${err.message}`, "error");
    } finally {
      await refreshActiveTabInfo();
    }
  }

  els.couponSelect.addEventListener("change", async () => {
    els.customWrap.hidden = els.couponSelect.value !== "__CUSTOM__";
    await chrome.storage.local.set({ selectedCoupon: els.couponSelect.value });
    const sel = getSelectedCouponCode();
    els.couponMeta.textContent = sel
      ? `Produtos capturados serão vinculados a ${sel}.`
      : "Digite o código do cupom acima.";
    await refreshStatsUI();
  });

  els.customInput.addEventListener("input", async () => {
    const val = (els.customInput.value || "").trim().toUpperCase();
    await chrome.storage.local.set({ customCoupon: val });
    els.couponMeta.textContent = val
      ? `Produtos capturados serão vinculados a ${val}.`
      : "Digite o código do cupom acima.";
    await refreshStatsUI();
  });

  els.btnRefresh.addEventListener("click", async () => {
    await loadCoupons();
    await refreshActiveTabInfo();
  });

  els.btnCapture.addEventListener("click", onCaptureClick);

  chrome.tabs.onActivated.addListener(async () => {
    await refreshActiveTabInfo();
  });

  chrome.tabs.onUpdated.addListener(async (_tabId, changeInfo, tab) => {
    if (tab && tab.active && (changeInfo.url || changeInfo.status === "complete")) {
      await refreshActiveTabInfo();
    }
  });

  chrome.runtime.onMessage.addListener((message) => {
    if (message && message.type === "CAPTURE_COMPLETED") {
      loadCoupons();
      refreshActiveTabInfo();
    }
  });

  (async () => {
    await loadCoupons();
    await refreshActiveTabInfo();
  })();
})();
