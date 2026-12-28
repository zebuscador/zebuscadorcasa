const DEFAULT_API_BASE = "http://127.0.0.1:8765";

chrome.sidePanel
  .setPanelBehavior({ openPanelOnActionClick: true })
  .catch((err) => console.error("Erro ao configurar sidePanel:", err));

function isSupportedPage(url) {
  if (!url) return false;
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

async function showPageToast(tabId, message, kind = "ok") {
  try {
    await chrome.scripting.executeScript({
      target: { tabId },
      func: (msg, statusKind) => {
        const existing = document.getElementById("ze-buscador-capture-toast");
        if (existing) existing.remove();
        const toast = document.createElement("div");
        toast.id = "ze-buscador-capture-toast";
        toast.textContent = msg;
        toast.style.cssText = [
          "position:fixed",
          "right:20px",
          "bottom:20px",
          "z-index:2147483647",
          "max-width:340px",
          "padding:12px 16px",
          "border-radius:12px",
          "font:600 13px/1.35 system-ui,-apple-system,Segoe UI,sans-serif",
          "color:#ffffff",
          "box-shadow:0 10px 28px rgba(0,0,0,0.28)",
          `background:${statusKind === "error" ? "#b91c1c" : statusKind === "warn" ? "#b45309" : "#1e7a55"}`,
        ].join(";");
        document.body.appendChild(toast);
        setTimeout(() => toast.remove(), 3600);
      },
      args: [message, kind],
    });
  } catch {
    // Silencioso caso a aba não permita script
  }
}

async function captureActiveTab() {
  const store = await chrome.storage.local.get([
    "apiBase",
    "selectedCoupon",
    "customCoupon",
    "capturedPages",
  ]);
  const apiBase = (store.apiBase || DEFAULT_API_BASE).replace(/\/+$/, "");
  const cupomCodigo = String(
    store.selectedCoupon === "__CUSTOM__" ? store.customCoupon || "" : store.selectedCoupon || ""
  )
    .trim()
    .toUpperCase();

  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!tab || !tab.id) {
    return { ok: false, error: "Nenhuma aba ativa encontrada." };
  }
  if (!isSupportedPage(tab.url)) {
    return {
      ok: false,
      error: "Abra uma página de lista/cupom do Mercado Livre para capturar.",
    };
  }
  if (!cupomCodigo) {
    await showPageToast(
      tab.id,
      "Zé Buscador: abra o painel lateral e escolha um cupom antes de capturar.",
      "warn"
    );
    return { ok: false, error: "Selecione ou digite um código de cupom primeiro." };
  }

  let extracted = null;
  try {
    const results = await chrome.scripting.executeScript({
      target: { tabId: tab.id },
      files: ["content/ml-extractor.js"],
    });
    extracted = results && results[0] ? results[0].result : null;
  } catch (err) {
    return { ok: false, error: `Falha ao ler a página: ${err.message}` };
  }

  if (!extracted || !Array.isArray(extracted.itens) || extracted.itens.length === 0) {
    await showPageToast(
      tab.id,
      "Zé Buscador: nenhum produto encontrado nesta página. Role um pouco e tente novamente.",
      "warn"
    );
    return { ok: false, error: "Nenhum produto detectado nesta página." };
  }

  let respData = null;
  try {
    const resp = await fetch(`${apiBase}/api/curadoria/capturar`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        cupom_codigo: cupomCodigo,
        marketplace: extracted.marketplace || "Mercado Livre",
        pagina_origem: extracted.pageUrl || tab.url,
        itens: extracted.itens,
      }),
    });
    respData = await resp.json().catch(() => null);
    if (!resp.ok) {
      throw new Error((respData && respData.detail) || `HTTP ${resp.status}`);
    }
  } catch (err) {
    await showPageToast(
      tab.id,
      `Zé Buscador: painel local offline ou erro (${err.message}).`,
      "error"
    );
    return {
      ok: false,
      error: `Não foi possível enviar ao painel (${apiBase}): ${err.message}`,
    };
  }

  const capturedPages = store.capturedPages && typeof store.capturedPages === "object"
    ? store.capturedPages
    : {};
  const pageKey = `${cupomCodigo}::${(extracted.pageUrl || tab.url || "").split("#")[0]}`;
  capturedPages[pageKey] = {
    url: (extracted.pageUrl || tab.url || "").split("#")[0],
    cupom: cupomCodigo,
    count: extracted.itens.length,
    at: new Date().toISOString(),
  };

  await chrome.storage.local.set({
    capturedPages,
    lastCapture: {
      cupom: cupomCodigo,
      inseridos: respData.inseridos || 0,
      atualizados: respData.atualizados || 0,
      total_cupom: respData.total_cupom || 0,
      encontrados: extracted.itens.length,
      url: extracted.pageUrl || tab.url,
      preview: extracted.itens.slice(0, 5),
      at: new Date().toISOString(),
    },
  });

  const toastMsg =
    `✅ Zé Buscador (${cupomCodigo}): ${respData.inseridos} novo(s), ` +
    `${respData.atualizados} atualizado(s) • Total no banco: ${respData.total_cupom}`;
  await showPageToast(tab.id, toastMsg, "ok");

  await chrome.action.setBadgeBackgroundColor({ color: "#1e7a55" });
  await chrome.action.setBadgeText({ text: String(respData.inseridos || extracted.itens.length) });

  try {
    await chrome.runtime.sendMessage({ type: "CAPTURE_COMPLETED", data: respData });
  } catch {
    // Side panel pode estar fechado
  }

  return { ok: true, data: respData, encontrados: extracted.itens.length };
}

chrome.commands.onCommand.addListener(async (command) => {
  if (command === "capture-current-page") {
    await captureActiveTab();
  }
});

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  if (message && message.type === "CAPTURE_ACTIVE_TAB") {
    (async () => {
      const res = await captureActiveTab();
      sendResponse(res);
    })();
    return true;
  }
  return false;
});
