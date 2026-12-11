// 系统设置 + 悬浮 AI 秘书 + 鉴权登录与主路由启动
(function (WB) {
  // ---------------- 系统设置 ----------------
  WB.renderSettings = async function () {
    const main = document.getElementById("main");
    main.innerHTML = `<div class="empty-box">正在加载系统设置...</div>`;
    try {
      const [{ settings, presets }, templates, ver] = await Promise.all([
        WB.api("/api/settings"),
        WB.api("/api/templates"),
        WB.api("/api/version").catch(() => ({})),
      ]);
      let users = [];
      if (WB.isAdmin()) {
        users = await WB.api("/api/users");
      }

      const presetBtns = Object.entries(presets || {})
        .map(
          ([k, p]) => `<button class="btn ${settings.llm_provider === k ? "primary" : "ghost"} sm" onclick="WB.applyLlmPreset('${k}')">${WB.esc(p.label)}</button>`
        )
        .join("");

      const llmSection = WB.isAdmin()
        ? `<div class="card">
            <div class="card-head">
              <h3>✨ 云端大模型 API 配置（解锁 AI 解析 / 验货识图 / 名片配对 / 自由秘书）</h3>
              ${settings.llm_configured ? `<span class="pill st-green">已配置</span>` : `<span class="pill st-amber">未填 Key（本地增强模式运行中）</span>`}
            </div>
            <div class="row-flex" style="margin-bottom:12px;">
              <span class="muted" style="font-size:12px;">一键预设：</span>
              ${presetBtns}
            </div>
            <div class="grid-2">
              <div><label class="field-lbl">工作台名称</label><input id="st-title" style="width:100%;" value="${WB.esc(settings.app_title)}"></div>
              <div>
                <label class="field-lbl">接口协议</label>
                <select id="st-proto" style="width:100%;">
                  <option value="gemini" ${settings.llm_protocol === "gemini" ? "selected" : ""}>Google Gemini 原生协议</option>
                  <option value="openai_compatible" ${settings.llm_protocol === "openai_compatible" ? "selected" : ""}>OpenAI 兼容协议 (DeepSeek/通义/智谱/Ollama)</option>
                </select>
              </div>
              <div><label class="field-lbl">平台标识</label><input id="st-prov" style="width:100%;" value="${WB.esc(settings.llm_provider)}"></div>
              <div><label class="field-lbl">API Base URL</label><input id="st-url" style="width:100%;" value="${WB.esc(settings.llm_base_url)}"></div>
              <div><label class="field-lbl">文本模型（解析 / 悬浮秘书）</label><input id="st-tmod" style="width:100%;" value="${WB.esc(settings.llm_text_model)}"></div>
              <div><label class="field-lbl">视觉模型（验货照 / 名片识别）</label><input id="st-vmod" style="width:100%;" value="${WB.esc(settings.llm_vision_model)}"></div>
            </div>
            <label class="field-lbl" style="margin-top:10px;">API Key（留空表示保持原 Key 不变${settings.llm_api_key_masked ? "，当前：" + WB.esc(settings.llm_api_key_masked) : ""}）</label>
            <input id="st-key" type="password" style="width:100%;" placeholder="粘贴你的 API Key（输入 __CLEAR__ 可清空）">
            <div class="row-flex" style="justify-content:flex-end;margin-top:14px;">
              <button class="btn ghost" onclick="WB.testLlmConn()">测试连通性</button>
              <button class="btn primary" onclick="WB.saveSettings()">保存系统设置</button>
            </div>
          </div>`
        : `<div class="banner info">当前仅管理员（admin）可修改云端大模型 Key 与用户权限。</div>`;

      const usersSection = WB.isAdmin()
        ? `<div class="card">
            <div class="card-head">
              <h3>👥 用户与权限管理（本人编辑 / 同事默认只读 / 按需授权）</h3>
              <button class="btn primary sm" onclick="WB.openNewUserModal()">+ 添加同事账号</button>
            </div>
            <div class="table-wrap">
              <table>
                <thead><tr><th>用户名</th><th>显示名称</th><th>权限角色</th><th>状态</th><th>操作</th></tr></thead>
                <tbody>${users
                  .map(
                    (u) => `<tr>
                    <td><strong>${WB.esc(u.username)}</strong></td>
                    <td>${WB.esc(u.display_name)}</td>
                    <td>
                      <select onchange="WB.updateUserRole(${u.id}, this.value)" style="padding:4px 8px;">
                        <option value="admin" ${u.role === "admin" ? "selected" : ""}>管理员 (admin)</option>
                        <option value="editor" ${u.role === "editor" ? "selected" : ""}>可编辑 (editor)</option>
                        <option value="viewer" ${u.role === "viewer" ? "selected" : ""}>只读 (viewer)</option>
                      </select>
                    </td>
                    <td>${u.is_active ? `<span class="pill st-green">正常</span>` : `<span class="pill st-red">已停用</span>`}</td>
                    <td class="row-flex">
                      <button class="btn ghost xs" onclick="WB.toggleUserActive(${u.id}, ${u.is_active ? 0 : 1})">${u.is_active ? "停用" : "启用"}</button>
                      <button class="btn ghost xs" onclick="WB.resetUserPwd(${u.id}, '${WB.esc(u.username)}')">改密</button>
                    </td>
                  </tr>`
                  )
                  .join("")}</tbody>
              </table>
            </div>
          </div>`
        : "";

      const tplSection = `<div class="card">
        <div class="card-head"><h3>📋 已保存的工厂表格解析模板（${templates.length}）</h3></div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>模板名称</th><th>类型</th><th>创建时间</th><th>操作</th></tr></thead>
            <tbody>${
              templates.length
                ? templates
                    .map(
                      (t) => `<tr>
                      <td><strong>${WB.esc(t.name)}</strong></td>
                      <td>${t.doc_type === "packing" ? "装箱单模板" : "合同模板"}</td>
                      <td class="muted">${WB.esc(t.created_at)}</td>
                      <td>${WB.canEdit() ? `<button class="btn danger xs" onclick="WB.delTemplate(${t.id})">删除</button>` : "-"}</td>
                    </tr>`
                    )
                    .join("")
                : `<tr><td colspan="4" class="empty-box">暂无自定义保存的模板（在导入装箱单时调整列映射即可一键保存）</td></tr>`
            }</tbody>
          </table>
        </div>
      </div>`;

      const verSection = `<div class="card">
        <div class="card-head">
          <h3>🔄 当前代码版本与跨电脑实时同步状态</h3>
          ${ver.remote_configured ? `<span class="pill st-green">已绑定远程仓库（30秒自动同步）</span>` : `<span class="pill st-amber">未绑定远程仓库（仅本地运行）</span>`}
        </div>
        <div class="row-flex" style="font-size:13px;gap:18px;">
          <span>版本：<strong>v${WB.esc(ver.version || "2.1.0")}</strong></span>
          <span>Commit：<code>${WB.esc(ver.commit || "本地未提交")}</code></span>
          <span>分支：<code>${WB.esc(ver.branch || "-")}</code></span>
          <span>提交时间：<span class="muted">${WB.esc(ver.commit_time || "-")}</span></span>
        </div>
        ${ver.commit_message ? `<div class="muted" style="font-size:12.5px;margin-top:6px;">最近更新说明：${WB.esc(ver.commit_message)}</div>` : ""}
      </div>`;

      main.innerHTML = `
        <div class="page-head">
          <div>
            <div class="page-title">系统设置</div>
            <div class="page-sub">工作台标题 · 多云端大模型接入 · 权限控制 · 表格模板管理</div>
          </div>
        </div>
        ${verSection}
        ${llmSection}
        ${usersSection}
        ${tplSection}
      `;
      window._llmPresetsCache = presets;
    } catch (e) {
      main.innerHTML = `<div class="banner danger">加载设置失败：${WB.esc(e.message)}</div>`;
    }
  };

  WB.applyLlmPreset = function (key) {
    const p = (window._llmPresetsCache || {})[key];
    if (!p) return;
    document.getElementById("st-prov").value = key;
    document.getElementById("st-proto").value = p.protocol;
    document.getElementById("st-url").value = p.base_url;
    document.getElementById("st-tmod").value = p.text_model;
    document.getElementById("st-vmod").value = p.vision_model;
    WB.toast("已填充预设参数，请填入 API Key 后点击保存", "info");
  };

  WB.saveSettings = async function () {
    try {
      const res = await WB.api("/api/settings", {
        method: "PUT",
        json: {
          app_title: document.getElementById("st-title").value.trim(),
          llm_provider: document.getElementById("st-prov").value.trim(),
          llm_protocol: document.getElementById("st-proto").value,
          llm_base_url: document.getElementById("st-url").value.trim(),
          llm_api_key: document.getElementById("st-key").value,
          llm_text_model: document.getElementById("st-tmod").value.trim(),
          llm_vision_model: document.getElementById("st-vmod").value.trim(),
        },
      });
      WB.state.settings = res.settings;
      applyTitle(res.settings.app_title);
      WB.toast("系统设置已保存", "ok");
      WB.renderSettings();
    } catch (e) {
      WB.toast(e.message, "err");
    }
  };

  WB.testLlmConn = async function () {
    try {
      WB.toast("正在测试大模型连通性...");
      const res = await WB.api("/api/settings/test-llm", {
        method: "POST",
        json: {
          provider: document.getElementById("st-prov").value.trim(),
          protocol: document.getElementById("st-proto").value,
          base_url: document.getElementById("st-url").value.trim(),
          api_key: document.getElementById("st-key").value.trim() || null,
          text_model: document.getElementById("st-tmod").value.trim(),
        },
      });
      WB.toast(res.message, res.ok ? "ok" : "err");
    } catch (e) {
      WB.toast(e.message, "err");
    }
  };

  WB.openNewUserModal = function () {
    WB.openModal(`
      <h3>添加同事账号</h3>
      <label>登录用户名 *</label><input id="nu-u" placeholder="英文/拼音，如 lisi">
      <label>显示姓名</label><input id="nu-d" placeholder="如 李四（跟单）">
      <label>初始密码 *</label><input id="nu-p" type="password" placeholder="至少 4 位">
      <label>默认权限</label>
      <select id="nu-r">
        <option value="viewer" selected>只读 (viewer) - 仅查看与问 AI</option>
        <option value="editor">可编辑 (editor) - 录入与修改</option>
        <option value="admin">管理员 (admin)</option>
      </select>
      <div class="acts">
        <button class="btn ghost" onclick="WB.closeModal()">取消</button>
        <button class="btn primary" onclick="WB.saveNewUser()">创建账号</button>
      </div>
    `);
  };

  WB.saveNewUser = async function () {
    try {
      await WB.api("/api/users", {
        method: "POST",
        json: {
          username: document.getElementById("nu-u").value.trim(),
          display_name: document.getElementById("nu-d").value.trim(),
          password: document.getElementById("nu-p").value,
          role: document.getElementById("nu-r").value,
        },
      });
      WB.closeModal();
      WB.toast("账号已创建", "ok");
      WB.renderSettings();
    } catch (e) {
      WB.toast(e.message, "err");
    }
  };

  WB.updateUserRole = async function (uid, role) {
    try {
      await WB.api(`/api/users/${uid}`, { method: "PATCH", json: { role } });
      WB.toast("权限已更新", "ok");
    } catch (e) {
      WB.toast(e.message, "err");
      WB.renderSettings();
    }
  };

  WB.toggleUserActive = async function (uid, active) {
    try {
      await WB.api(`/api/users/${uid}`, { method: "PATCH", json: { is_active: active } });
      WB.renderSettings();
    } catch (e) {
      WB.toast(e.message, "err");
    }
  };

  WB.resetUserPwd = async function (uid, uname) {
    const pwd = prompt(`请输入用户 ${uname} 的新密码（至少 4 位）：`);
    if (!pwd) return;
    try {
      await WB.api(`/api/users/${uid}`, { method: "PATCH", json: { password: pwd } });
      WB.toast("密码已重置", "ok");
    } catch (e) {
      WB.toast(e.message, "err");
    }
  };

  WB.delTemplate = async function (tid) {
    await WB.api(`/api/templates/${tid}`, { method: "DELETE" });
    WB.toast("模板已删除", "ok");
    WB.renderSettings();
  };

  // ---------------- 全站悬浮 AI 秘书 ----------------
  WB.toggleSecretary = function (force) {
    const drawer = document.getElementById("ai-drawer");
    const open = force !== undefined ? force : drawer.style.display === "none";
    drawer.style.display = open ? "flex" : "none";
    if (open && !document.getElementById("ai-messages").children.length) {
      appendAiMsg("bot", "你好！我是统筹 AI 秘书。你可以直接问我任意订单的阶段、交期风险、工厂欠款或待办安排。");
    }
  };

  WB.clearSecretary = function () {
    WB.state.secretaryHistory = [];
    document.getElementById("ai-messages").innerHTML = "";
  };

  WB.askQuick = function (q) {
    document.getElementById("ai-input").value = q;
    WB.sendSecretary();
  };

  function appendAiMsg(role, text) {
    const box = document.getElementById("ai-messages");
    const div = document.createElement("div");
    div.className = "ai-msg " + role;
    div.innerHTML = role === "bot" ? WB.renderMd(text) : WB.esc(text);
    box.appendChild(div);
    box.scrollTop = box.scrollHeight;
  }

  WB.sendSecretary = async function () {
    const inp = document.getElementById("ai-input");
    const q = inp.value.trim();
    if (!q) return;
    inp.value = "";
    appendAiMsg("user", q);
    const btn = document.getElementById("ai-send-btn");
    btn.disabled = true;
    try {
      const res = await WB.api("/api/secretary/chat", {
        method: "POST",
        json: { question: q, history: WB.state.secretaryHistory },
      });
      appendAiMsg("bot", res.answer);
      WB.state.secretaryHistory.push({ role: "user", content: q }, { role: "assistant", content: res.answer });
      document.getElementById("ai-mode-hint").textContent = res.used_llm ? "云端大模型实时分析模式" : "本地数据即时汇总模式";
    } catch (e) {
      appendAiMsg("bot", "查询出错：" + e.message);
    } finally {
      btn.disabled = false;
    }
  };

  // ---------------- 登录与主路由 ----------------
  function applyTitle(title) {
    const t = title || "恩顿采购跟单工作台";
    document.title = t;
    const lt = document.getElementById("login-title");
    const at = document.getElementById("app-title");
    if (lt) lt.textContent = t;
    if (at) at.textContent = t;
  }

  WB.nav = function (view, opts = {}) {
    WB.state.currentView = view;
    WB.closeSidebar();
    document.querySelectorAll(".sidebar a").forEach((a) => {
      a.classList.toggle("active", a.dataset.view === view);
    });
    if (view === "dashboard") WB.renderDashboard(opts);
    else if (view === "import") WB.renderImport(opts);
    else if (view === "orders") WB.renderOrders(opts);
    else if (view === "packing") WB.renderPacking(opts);
    else if (view === "finance") WB.renderFinance(opts);
    else if (view === "suppliers") WB.renderSuppliers(opts);
    else if (view === "inspections") WB.renderInspections(opts);
    else if (view === "exhibitions") WB.renderExhibitions(opts);
    else if (view === "settings") WB.renderSettings(opts);
  };

  WB.doLogin = async function () {
    const u = document.getElementById("lg-user").value.trim();
    const p = document.getElementById("lg-pass").value;
    const err = document.getElementById("lg-err");
    err.textContent = "";
    try {
      const res = await WB.api("/api/auth/login", { method: "POST", json: { username: u, password: p } });
      WB.state.token = res.token;
      localStorage.setItem("wb_token", res.token);
      await enterApp();
    } catch (e) {
      err.textContent = e.message;
    }
  };

  WB.logout = function (silent = false) {
    WB.state.token = "";
    WB.state.user = null;
    localStorage.removeItem("wb_token");
    document.getElementById("app-view").style.display = "none";
    document.getElementById("ai-fab").style.display = "none";
    document.getElementById("ai-drawer").style.display = "none";
    document.getElementById("login-view").style.display = "flex";
    if (!silent) WB.toast("已退出登录");
  };

  async function enterApp() {
    const [meta, me] = await Promise.all([WB.api("/api/meta"), WB.api("/api/auth/me")]);
    WB.state.meta = meta;
    WB.state.user = me.user;
    WB.state.settings = me.settings;
    applyTitle(me.settings.app_title || meta.app_title);

    document.getElementById("user-name").textContent = me.user.display_name || me.user.username;
    const rb = document.getElementById("user-role-badge");
    const roleMap = { admin: "管理员", editor: "可编辑", viewer: "只读" };
    rb.textContent = roleMap[me.user.role] || me.user.role;
    rb.className = "role-badge " + me.user.role;

    document.getElementById("login-view").style.display = "none";
    document.getElementById("app-view").style.display = "block";
    document.getElementById("ai-fab").style.display = "flex";
    WB.nav("dashboard");
  }

  async function initApp() {
    try {
      const meta = await WB.api("/api/meta");
      WB.state.meta = meta;
      applyTitle(meta.app_title);
    } catch (_) {}

    if (WB.state.token) {
      try {
        await enterApp();
        return;
      } catch (_) {
        WB.logout(true);
      }
    }
  }

  initApp();
})(window.WB);
