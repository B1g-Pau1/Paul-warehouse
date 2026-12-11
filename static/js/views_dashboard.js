// 首页总览与按紧急程度分级的待办提醒
(function (WB) {
  WB.renderDashboard = async function () {
    const main = document.getElementById("main");
    main.innerHTML = `<div class="empty-box">正在加载工作台总览...</div>`;
    try {
      const data = await WB.api("/api/dashboard");
      const k = data.kpis;
      const states = WB.state.meta.states || [];
      const totalOrd = Math.max(1, k.total_orders);

      const flowBars = states
        .map((s) => {
          const cnt = data.state_counts[s.key] || 0;
          const pct = Math.round((cnt / totalOrd) * 100);
          return `
            <div class="card" style="padding:12px 14px;margin:0;cursor:pointer;" onclick="WB.nav('orders',{status:'${s.key}'})">
              <div class="row-flex" style="justify-content:space-between;">
                ${WB.statusPill(s.key, s.label)}
                <strong style="font-size:18px;font-variant-numeric:tabular-nums;">${cnt}</strong>
              </div>
              <div style="height:5px;background:#eef2f7;border-radius:99px;margin-top:8px;overflow:hidden;">
                <div style="height:100%;width:${pct}%;background:var(--primary);"></div>
              </div>
            </div>`;
        })
        .join("");

      const warnRows = [
        ...data.overdue_orders.map((o) => ({ ...o, tag: '<span class="pill st-red">已逾期</span>' })),
        ...data.due_soon_orders.map((o) => ({ ...o, tag: '<span class="pill st-amber">7日临期</span>' })),
      ];

      const warnHtml = warnRows.length
        ? `<div class="table-wrap"><table>
            <thead><tr><th>状态</th><th>合同号</th><th>工厂</th><th>阶段</th><th>交期</th><th class="money">未付货款</th></tr></thead>
            <tbody>${warnRows
              .map(
                (o) => `<tr style="cursor:pointer;" onclick="WB.openOrder(${o.id})">
                  <td>${o.tag}</td>
                  <td><strong>${WB.esc(o.order_no)}</strong></td>
                  <td>${WB.esc(o.supplier_name || "-")}</td>
                  <td>${WB.statusPill(o.status, o.status_label)}</td>
                  <td>${WB.esc(o.delivery_date)}</td>
                  <td class="money">${WB.fmtMoney(o.unpaid_goods)}</td>
                </tr>`
              )
              .join("")}</tbody></table></div>`
        : `<div class="empty-box" style="padding:20px;">暂无已逾期或 7 天内临期订单，进度健康 👍</div>`;

      const todosHtml = data.todos.length
        ? data.todos
            .map(
              (t) => `
          <div class="todo-item ${t.is_done ? "done" : ""}">
            <input type="checkbox" ${t.is_done ? "checked" : ""} ${WB.canEdit() ? "" : "disabled"}
              onchange="WB.toggleTodo(${t.id}, this.checked)">
            ${WB.urgencyPill(t.urgency)}
            <div class="todo-title">
              <div>${WB.esc(t.title)}</div>
              <div class="muted" style="font-size:11.5px;">
                ${t.due_date ? "截止：" + WB.esc(t.due_date) : ""}
                ${t.order_no ? " · 关联单：" + WB.esc(t.order_no) : ""}
              </div>
            </div>
            ${WB.canEdit() ? `<button class="btn ghost xs" onclick="WB.delTodo(${t.id})">删除</button>` : ""}
          </div>`
            )
            .join("")
        : `<div class="empty-box" style="padding:20px;">暂无待办事项，点击右上角添加一条吧</div>`;

      main.innerHTML = `
        <div class="page-head">
          <div>
            <div class="page-title">工作台总览</div>
            <div class="page-sub">一站掌握订单流转、交期预警、应付尾款与日常待办</div>
          </div>
          <div class="row-flex">
            ${WB.canEdit() ? `<button class="btn primary" onclick="WB.nav('import')">📥 导入合同 / 装箱单</button>` : ""}
            <button class="btn ghost" onclick="WB.nav('orders')">📦 查看全部订单</button>
          </div>
        </div>

        <div class="stat-grid">
          <div class="stat accent"><div class="l">全部订单</div><div class="v">${k.total_orders}</div><div class="hint">进行中 ${k.active_orders} · 已收货 ${k.received_orders}</div></div>
          <div class="stat ${k.overdue_count > 0 ? "danger" : ""}"><div class="l">逾期 / 7日临期</div><div class="v">${k.overdue_count} / ${k.due_soon_count}</div><div class="hint">按当前确认交期统计</div></div>
          <div class="stat warn"><div class="l">待付货款余额</div><div class="v">${WB.fmtMoney(k.unpaid_goods)}</div><div class="hint">已付 ${WB.fmtMoney(k.paid_goods)}</div></div>
          <div class="stat"><div class="l">出货后杂费</div><div class="v">${WB.fmtMoney(k.extra_fees)}</div><div class="hint">独立杂费账单累计</div></div>
          <div class="stat ${k.unlinked_packing > 0 ? "warn" : "ok"}"><div class="l">未挂单装箱行</div><div class="v">${k.unlinked_packing}</div><div class="hint">${k.unlinked_packing > 0 ? "前往装箱数据页归集" : "全部已匹配订单"}</div></div>
          <div class="stat"><div class="l">供应商 / 待审验货</div><div class="v">${k.supplier_count} / ${k.pending_inspections}</div><div class="hint">合作工厂数 / 待审验货单</div></div>
        </div>

        <div class="card">
          <div class="card-head">
            <h3>订单 9 节点阶段分布（点击直达）</h3>
            <span class="muted" style="font-size:12px;">材料上传后自动向前流转</span>
          </div>
          <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(135px,1fr));gap:10px;">
            ${flowBars}
          </div>
        </div>

        <div class="grid-2">
          <div class="card">
            <div class="card-head">
              <h3>🚨 交期预警（逾期 & 7天内到期）</h3>
            </div>
            ${warnHtml}
          </div>

          <div class="card">
            <div class="card-head">
              <h3>📌 我的待办提醒</h3>
              ${WB.canEdit() ? `<button class="btn primary sm" onclick="WB.openAddTodoModal()">+ 新建待办</button>` : ""}
            </div>
            ${todosHtml}
          </div>
        </div>
      `;
    } catch (err) {
      main.innerHTML = `<div class="banner danger">加载总览失败：${WB.esc(err.message)}</div>`;
    }
  };

  WB.openAddTodoModal = async function () {
    let orders = [];
    try { orders = await WB.api("/api/orders"); } catch (_) {}
    WB.openModal(`
      <h3>新建待办提醒</h3>
      <label>待办内容 *</label>
      <input id="td-title" placeholder="例如：催临海锦夕发回签件 / 核对29号柜装箱单">
      <div class="grid-2">
        <div>
          <label>紧急程度</label>
          <select id="td-urg">
            <option value="high">高紧急</option>
            <option value="medium" selected>中</option>
            <option value="low">低</option>
          </select>
        </div>
        <div>
          <label>截止日期</label>
          <input id="td-due" type="date">
        </div>
      </div>
      <label>关联订单（可选）</label>
      <select id="td-order">
        <option value="">不关联特定订单</option>
        ${orders.map((o) => `<option value="${o.id}">${WB.esc(o.order_no)} (${WB.esc(o.supplier_name || "-")})</option>`).join("")}
      </select>
      <div class="acts">
        <button class="btn ghost" onclick="WB.closeModal()">取消</button>
        <button class="btn primary" onclick="WB.saveTodo()">保存待办</button>
      </div>
    `);
  };

  WB.saveTodo = async function () {
    const title = document.getElementById("td-title").value.trim();
    if (!title) return WB.toast("请填写待办内容", "err");
    try {
      await WB.api("/api/todos", {
        method: "POST",
        json: {
          title,
          urgency: document.getElementById("td-urg").value,
          due_date: document.getElementById("td-due").value,
          order_id: document.getElementById("td-order").value ? Number(document.getElementById("td-order").value) : null,
        },
      });
      WB.closeModal();
      WB.toast("已添加待办", "ok");
      WB.renderDashboard();
    } catch (e) {
      WB.toast(e.message, "err");
    }
  };

  WB.toggleTodo = async function (id, checked) {
    try {
      await WB.api(`/api/todos/${id}`, { method: "PATCH", json: { is_done: checked ? 1 : 0 } });
      WB.renderDashboard();
    } catch (e) {
      WB.toast(e.message, "err");
    }
  };

  WB.delTodo = async function (id) {
    try {
      await WB.api(`/api/todos/${id}`, { method: "DELETE" });
      WB.renderDashboard();
    } catch (e) {
      WB.toast(e.message, "err");
    }
  };
})(window.WB);
