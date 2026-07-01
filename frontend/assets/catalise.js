/**
 * catalise.js — utilitários compartilhados entre as páginas Catálise
 */

/* ── Contexto ERP ─────────────────────────────────────────────────────────── */

function aguardarContextoERP() {
  return new Promise((resolve) => {
    function tentar() {
      const app = window.delphiApp;
      if (!app) return false;
      const userId  = app?.usuario?.id ?? null;
      const empresa = String(app?.sistema?.empresaselecionada ?? "");
      resolve({ userId, empresa });
      return true;
    }
    if (tentar()) return;
    let t = 0;
    const iv = setInterval(() => {
      t++;
      if (tentar() || t >= 19) {
        clearInterval(iv);
        if (t >= 19) resolve({ userId: null, empresa: null });
      }
    }, 80);
  });
}

/* ── Auth ─────────────────────────────────────────────────────────────────── */

async function verificarAcesso() {
  const ctx = await aguardarContextoERP();
  return { userId: ctx.userId || "BROWSER", empresa: ctx.empresa || "1" };
}

function ocultarOverlay() {
  const el = document.getElementById("loading-overlay");
  if (el) el.remove();
}

function mostrarAcessoNegado(motivo) {
  const el = document.getElementById("loading-overlay");
  if (!el) return;
  el.className = "acesso-negado";
  el.innerHTML = `
    <div class="text-center px-4">
      <i class="bi bi-lock-fill fs-1 text-danger"></i>
      <h5 class="mt-3 mb-1">Acesso não autorizado</h5>
      <p class="text-muted small">${motivo}</p>
    </div>`;
}

/* ── Tema ─────────────────────────────────────────────────────────────────── */

function inicializarTema() {
  const t = localStorage.getItem("viasoft-theme") || "dark";
  document.documentElement.setAttribute("data-bs-theme", t);
  const btn = document.getElementById("btn-tema");
  if (btn) {
    btn.innerHTML = t === "dark"
      ? '<i class="bi bi-sun-fill"></i>'
      : '<i class="bi bi-moon-fill"></i>';
    btn.addEventListener("click", () => {
      const atual = document.documentElement.getAttribute("data-bs-theme");
      const novo  = atual === "dark" ? "light" : "dark";
      document.documentElement.setAttribute("data-bs-theme", novo);
      localStorage.setItem("viasoft-theme", novo);
      btn.innerHTML = novo === "dark"
        ? '<i class="bi bi-sun-fill"></i>'
        : '<i class="bi bi-moon-fill"></i>';
    });
  }
}

/* ── Formatação ───────────────────────────────────────────────────────────── */

function fmtMoeda(v) {
  return Number(v || 0).toLocaleString("pt-BR", { style: "currency", currency: "BRL" });
}

function statusBadge(status) {
  if (!status) return '<span class="badge badge-pendente">Pendente</span>';
  const cls = {
    Comprado:   "badge-comprado",
    Finalizado: "badge-finalizado",
    Removido:   "badge-removido",
  }[status] || "bg-secondary";
  return `<span class="badge ${cls}">${status}</span>`;
}

function simNao(v) {
  return v === "S"
    ? '<span class="text-success fw-semibold">Sim</span>'
    : '<span class="text-muted">Não</span>';
}

/* ── Toast ────────────────────────────────────────────────────────────────── */

function toast(mensagem, tipo = "success") {
  const id = "toast-" + Date.now();
  const bgCls = { success: "bg-success", danger: "bg-danger", warning: "bg-warning text-dark", info: "bg-info text-dark" }[tipo] || "bg-secondary";
  const html = `
    <div id="${id}" class="toast align-items-center text-white ${bgCls} border-0" role="alert" aria-live="assertive">
      <div class="d-flex">
        <div class="toast-body">${mensagem}</div>
        <button type="button" class="btn-close btn-close-white me-2 m-auto" data-bs-dismiss="toast"></button>
      </div>
    </div>`;
  let container = document.getElementById("toast-container");
  if (!container) {
    container = document.createElement("div");
    container.id = "toast-container";
    container.className = "toast-container position-fixed bottom-0 end-0 p-3";
    container.style.zIndex = "11000";
    document.body.appendChild(container);
  }
  container.insertAdjacentHTML("beforeend", html);
  const el = document.getElementById(id);
  new bootstrap.Toast(el, { delay: 4000 }).show();
  el.addEventListener("hidden.bs.toast", () => el.remove());
}
