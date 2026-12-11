// 全局公共工具与 API 请求层
window.WB = window.WB || {};

(function (WB) {
  WB.state = {
    token: localStorage.getItem("wb_token") || "",
    user: null,
    settings: {},
    meta: { app_title: "恩顿采购跟单工作台", states: [], file_types: {}, llm_presets: {} },
    currentView: "dashboard",
    currentOrderId: null,
    secretaryHistory: [],
  };

  WB.esc = function (v) {
    return String(v ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  };

  WB.toast = function (msg, type = "info") {
    const root = document.getElementById("toast-root");
    if (!root) return;
    const el = document.createElement("div");
    el.className = "toast " + (type === "ok" ? "ok" : type === "err" ? "err" : "");
    el.textContent = msg;
    root.appendChild(el);
    setTimeout(() => el.remove(), 3400);
  };

  WB.canEdit = function () {
    const r = WB.state.user?.role;
    return r === "admin" || r === "editor";
  };

  WB.isAdmin = function () {
    return WB.state.user?.role === "admin";
  };

  WB.fmtMoney = function (n, cur = "CNY") {
    const val = Number(n || 0);
    const sym = cur === "USD" ? "$" : cur === "RUB" ? "₽" : "¥";
    return sym + val.toLocaleString("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  };

  WB.fmtNum = function (n) {
    const v = Number(n || 0);
    return Number.isInteger(v) ? v.toLocaleString("zh-CN") : v.toLocaleString("zh-CN", { maximumFractionDigits: 4 });
  };

  WB.fmtSize = function (bytes) {
    const b = Number(bytes || 0);
    if (b < 1024) return b + " B";
    if (b < 1024 * 1024) return (b / 1024).toFixed(1) + " KB";
    return (b / 1024 / 1024).toFixed(2) + " MB";
  };

  WB.statusColorMap = {
    ordering: "st-blue",
    deposit: "st-amber",
    producing: "st-indigo",
    ready: "st-teal",
    inspecting: "st-purple",
    shipped: "st-cyan",
    domestic_transit: "st-sky",
    intl_transit: "st-orange",
    received: "st-green",
  };

  WB.statusPill = function (status, label) {
    const cls = WB.statusColorMap[status] || "st-gray";
    return `<span class="pill ${cls}">${WB.esc(label || status)}</span>`;
  };

  WB.urgencyPill = function (u) {
    if (u === "high") return '<span class="pill st-red">高紧急</span>';
    if (u === "low") return '<span class="pill st-green">低</span>';
    return '<span class="pill st-amber">中</span>';
  };

  WB.api = async function (path, opts = {}) {
    const headers = new Headers(opts.headers || {});
    if (WB.state.token) {
      headers.set("Authorization", "Bearer " + WB.state.token);
    }
    if (opts.json !== undefined) {
      headers.set("Content-Type", "application/json");
      opts.body = JSON.stringify(opts.json);
    }
    const resp = await fetch(path, { ...opts, headers });
    let data = null;
    const ct = resp.headers.get("content-type") || "";
    if (ct.includes("application/json")) {
      data = await resp.json();
    } else {
      data = await resp.text();
    }
    if (!resp.ok) {
      if (resp.status === 401 && WB.state.token) {
        WB.logout(true);
      }
      const msg = (data && data.detail) || (typeof data === "string" ? data : "请求失败");
      throw new Error(msg);
    }
    return data;
  };

  WB.fileUrl = function (fid, download = false) {
    return `/api/files/${fid}/view?token=${encodeURIComponent(WB.state.token)}${download ? "&download=1" : ""}`;
  };

  WB.rawFileUrl = function (rel, download = false) {
    return `/api/raw-file?rel=${encodeURIComponent(rel)}&token=${encodeURIComponent(WB.state.token)}${download ? "&download=1" : ""}`;
  };

  WB.openModal = function (html, wide = false) {
    const root = document.getElementById("modal-root");
    root.innerHTML = `<div class="mask" onclick="if(event.target===this)WB.closeModal()"><div class="modal ${wide ? "wide" : ""}">${html}</div></div>`;
  };

  WB.closeModal = function () {
    document.getElementById("modal-root").innerHTML = "";
  };

  WB.previewUrl = function (url, name, downloadUrl) {
    const ext = (name || "").split(".").pop().toLowerCase();
    const isImg = ["jpg", "jpeg", "png", "webp", "gif", "bmp"].includes(ext);
    const isPdf = ext === "pdf";
    let body = "";
    if (isImg) {
      body = `<img src="${url}" alt="${WB.esc(name)}">`;
    } else if (isPdf) {
      body = `<iframe src="${url}"></iframe>`;
    } else {
      body = `<div style="color:#fff;text-align:center;padding:30px;">
        <div style="font-size:16px;margin-bottom:14px;">该文件格式（.${WB.esc(ext)}）暂不支持浏览器内嵌预览</div>
        <a class="btn primary" href="${downloadUrl || url}" target="_blank">下载到本地查看</a>
      </div>`;
    }
    document.getElementById("lightbox-root").innerHTML = `
      <div class="mask" onclick="if(event.target===this)WB.closeLightbox()">
        <div class="lightbox-box">
          <div class="lightbox-head">
            <strong style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${WB.esc(name)}</strong>
            <div class="row-flex">
              <a class="btn ghost sm" href="${downloadUrl || url}" target="_blank">下载原件</a>
              <button class="btn ghost sm" onclick="WB.closeLightbox()">关闭</button>
            </div>
          </div>
          <div class="lightbox-body">${body}</div>
        </div>
      </div>`;
  };

  WB.closeLightbox = function () {
    document.getElementById("lightbox-root").innerHTML = "";
  };

  WB.renderMd = function (md) {
    const lines = String(md || "").split(/\r?\n/);
    let html = "";
    let inList = false;
    const fmtInline = (s) =>
      WB.esc(s)
        .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
        .replace(/`([^`]+)`/g, "<code>$1</code>");

    for (const raw of lines) {
      const line = raw.trimEnd();
      if (!line.trim()) {
        if (inList) { html += "</ul>"; inList = false; }
        continue;
      }
      if (line.startsWith("### ") || line.startsWith("#### ")) {
        if (inList) { html += "</ul>"; inList = false; }
        html += `<h4>${fmtInline(line.replace(/^#+\s*/, ""))}</h4>`;
      } else if (line.startsWith("> ")) {
        if (inList) { html += "</ul>"; inList = false; }
        html += `<blockquote>${fmtInline(line.slice(2))}</blockquote>`;
      } else if (/^[-*]\s+/.test(line) || /^\d+\.\s+/.test(line)) {
        if (!inList) { html += "<ul>"; inList = true; }
        html += `<li>${fmtInline(line.replace(/^([-*]|\d+\.)\s+/, ""))}</li>`;
      } else {
        if (inList) { html += "</ul>"; inList = false; }
        html += `<p style="margin:4px 0;">${fmtInline(line)}</p>`;
      }
    }
    if (inList) html += "</ul>";
    return `<div class="md-box">${html}</div>`;
  };

  WB.toggleSidebar = function () {
    document.getElementById("sidebar").classList.toggle("open");
    document.getElementById("sidebar-backdrop").classList.toggle("open");
  };
  WB.closeSidebar = function () {
    document.getElementById("sidebar").classList.remove("open");
    document.getElementById("sidebar-backdrop").classList.remove("open");
  };
})(window.WB);
