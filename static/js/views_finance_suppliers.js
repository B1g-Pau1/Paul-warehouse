// 装箱数据管理 + 财务往来对账 + 供应商轻量台账
(function (WB) {
  // ---------------- 装箱数据（批次 + 明细 + 未挂单批量归集） ----------------
  let pkBatchId = "";
  let pkOnlyUnlinked = false;
  let pkQuery = "";

  WB.renderPacking = async function () {
    const main = document.getElementById("main");
    main.innerHTML = `<div class="empty-box">正在加载装箱数据...</div>`;
    try {
      const [batches, items, orders] = await Promise.all([
        WB.api("/api/packing/batches"),
        WB.api(`/api/packing/items?${new URLSearchParams({
          ...(pkBatchId ? { batch_id: pkBatchId } : {}),
          ...(pkOnlyUnlinked ? { only_unlinked: "1" } : {}),
          ...(pkQuery ? { q: pkQuery } : {}),
        })}`),
        WB.api("/api/orders"),
      ]);

      const batchCards = batches.length
        ? `<div class="grid-3" style="margin-bottom:16px;">${batches
            .map(
              (b) => `
          <div class="card" style="margin:0;cursor:pointer;border-color:${String(pkBatchId) === String(b.id) ? "var(--primary)" : "var(--border)"};"
            onclick="WB.selectPackingBatch('${String(pkBatchId) === String(b.id) ? "" : b.id}')">
            <div class="row-flex" style="justify-content:space-between;">
              <strong style="font-size:14px;">${WB.esc(b.batch_name)}</strong>
              ${b.unlinked_count > 0 ? `<span class="pill st-amber">未挂单 ${b.unlinked_count}</span>` : `<span class="pill st-green">已全挂单</span>`}
            </div>
            <div class="muted" style="font-size:12px;margin-top:4px;">${b.container_no ? "柜号：" + WB.esc(b.container_no) + " · " : ""}${WB.esc(b.created_at.slice(0, 10))}</div>
            <div class="row-flex" style="margin-top:8px;font-size:12px;color:#334155;">
              <span>${b.total_rows}行</span> · <span>${WB.fmtNum(b.total_ctns)}箱</span> · <span>${WB.fmtNum(b.total_pcs)}件</span> · <span>${WB.fmtNum(b.total_cbm)}m³</span>
            </div>
          </div>`
            )
            .join("")}</div>`
        : `<div class="banner info">暂未导入任何装箱单，去「导入中心」上传一份吧。</div>`;

      const orderOpts = orders
        .map((o) => `<option value="${o.id}">${WB.esc(o.order_no)} (${WB.esc(o.supplier_name || "-")})</option>`)
        .join("");

      const rowsHtml = items.length
        ? items
            .map(
              (it) => `<tr>
              <td><input type="checkbox" class="pk-row-cb" value="${it.id}" ${WB.canEdit() ? "" : "disabled"}></td>
              <td class="muted">${WB.esc(it.batch_name || "-")}<div style="font-size:11px;">${WB.esc(it.sheet_name)}</div></td>
              <td>${it.linked_order_no ? `<a href="javascript:void(0)" onclick="WB.openOrder(${it.order_id})" style="color:var(--primary);font-weight:700;">${WB.esc(it.linked_order_no)}</a>` : `<span class="pill st-amber">未挂单</span> ${WB.esc(it.raw_order_no)}`}</td>
              <td><strong>${WB.esc(it.sku_code)}</strong></td>
              <td>${WB.esc(it.product_name || "-")}</td>
              <td class="num">${WB.fmtNum(it.outer_pack)}</td>
              <td class="num">${WB.fmtNum(it.ctns)}</td>
              <td class="num">${WB.fmtNum(it.pcs)}</td>
              <td class="num">${WB.fmtNum(it.gw_total)}</td>
              <td class="num">${WB.fmtNum(it.cbm_total)}</td>
              <td class="muted" style="max-width:160px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${WB.esc(it.extra_note || it.loading_address || "-")}</td>
            </tr>`
            )
            .join("")
        : `<tr><td colspan="11" class="empty-box">暂无装箱明细记录</td></tr>`;

      main.innerHTML = `
        <div class="page-head">
          <div>
            <div class="page-title">装箱数据中心</div>
            <div class="page-sub">查看出货批次、柜次明细，并支持将未挂单装箱行批量归集到采购订单</div>
          </div>
          ${WB.canEdit() ? `<button class="btn primary" onclick="WB.nav('import',{tab:'packing'})">📥 导入新装箱单</button>` : ""}
        </div>

        ${batchCards}

        <div class="card">
          <div class="card-head">
            <div class="row-flex" style="flex:1;">
              <input id="pk-q" placeholder="搜索货号 / 品名 / 原始单号..." value="${WB.esc(pkQuery)}" style="min-width:200px;"
                onkeydown="if(event.key==='Enter')WB.applyPackingFilter()">
              <label class="row-flex" style="font-size:13px;"><input type="checkbox" id="pk-unlinked" ${pkOnlyUnlinked ? "checked" : ""} onchange="WB.applyPackingFilter()"> 仅看未挂单</label>
              <button class="btn ghost sm" onclick="WB.applyPackingFilter()">查询</button>
            </div>
            ${
              WB.canEdit() && orders.length
                ? `<div class="row-flex">
                    <select id="pk-link-ord" style="max-width:220px;"><option value="">选择目标订单...</option>${orderOpts}</select>
                    <button class="btn success sm" onclick="WB.batchLinkPacking()">勾选行挂单到该订单</button>
                  </div>`
                : ""
            }
          </div>

          <div class="table-wrap">
            <table>
              <thead>
                <tr><th><input type="checkbox" onclick="document.querySelectorAll('.pk-row-cb').forEach(c=>c.checked=this.checked)"></th><th>批次/Sheet</th><th>关联订单</th><th>货号</th><th>品名</th><th class="num">箱率</th><th class="num">箱数</th><th class="num">总数量</th><th class="num">总毛重</th><th class="num">总体积</th><th>备注/地址</th></tr>
              </thead>
              <tbody>${rowsHtml}</tbody>
            </table>
          </div>
        </div>
      `;
    } catch (e) {
      main.innerHTML = `<div class="banner danger">加载装箱数据失败：${WB.esc(e.message)}</div>`;
    }
  };

  WB.selectPackingBatch = function (bid) {
    pkBatchId = bid;
    WB.renderPacking();
  };
  WB.applyPackingFilter = function () {
    pkQuery = document.getElementById("pk-q")?.value.trim() || "";
    pkOnlyUnlinked = Boolean(document.getElementById("pk-unlinked")?.checked);
    WB.renderPacking();
  };
  WB.batchLinkPacking = async function () {
    const ids = Array.from(document.querySelectorAll(".pk-row-cb:checked")).map((c) => Number(c.value));
    const oid = Number(document.getElementById("pk-link-ord")?.value || 0);
    if (!ids.length) return WB.toast("请先勾选要挂单的装箱明细", "err");
    if (!oid) return WB.toast("请选择目标订单", "err");
    try {
      await WB.api("/api/packing/link-order", { method: "POST", json: { packing_item_ids: ids, order_id: oid } });
      WB.toast(`已成功挂单 ${ids.length} 行`, "ok");
      WB.renderPacking();
    } catch (e) {
      WB.toast(e.message, "err");
    }
  };

  // ---------------- 财务往来（水单核销 + 杂费账单 + 工厂往来汇总） ----------------
  let finTab = "suppliers";

  WB.renderFinance = async function () {
    const main = document.getElementById("main");
    main.innerHTML = `<div class="empty-box">正在加载财务往来...</div>`;
    try {
      const data = await WB.api("/api/finance/summary");
      const t = data.totals;
      let body = "";

      if (finTab === "suppliers") {
        body = `<div class="card"><div class="table-wrap"><table>
          <thead><tr><th>供方工厂</th><th class="num">合同数</th><th class="money">合同总货款</th><th class="money">已付货款</th><th class="money">应付未付余额</th><th class="money">出货杂费</th></tr></thead>
          <tbody>${
            data.by_supplier.length
              ? data.by_supplier
                  .map(
                    (s) => `<tr>
                    <td><strong>${WB.esc(s.supplier_name)}</strong></td>
                    <td class="num">${s.order_count}</td>
                    <td class="money">${WB.fmtMoney(s.total_amount)}</td>
                    <td class="money" style="color:var(--green);">${WB.fmtMoney(s.paid_goods)}</td>
                    <td class="money" style="color:${s.unpaid_goods > 0 ? "var(--red)" : "var(--green)"};font-weight:700;">${WB.fmtMoney(s.unpaid_goods)}</td>
                    <td class="money">${WB.fmtMoney(s.extra_fees)}</td>
                  </tr>`
                  )
                  .join("")
              : `<tr><td colspan="6" class="empty-box">暂无财务往来数据</td></tr>`
          }</tbody></table></div></div>`;
      } else if (finTab === "orders") {
        body = `<div class="card"><div class="table-wrap"><table>
          <thead><tr><th>合同号</th><th>工厂</th><th>阶段</th><th class="money">合同总额</th><th class="money">已付货款</th><th class="money">未付余额</th><th class="money">出货杂费</th><th>操作</th></tr></thead>
          <tbody>${
            data.orders.length
              ? data.orders
                  .map(
                    (o) => `<tr>
                    <td><a href="javascript:void(0)" onclick="WB.openOrder(${o.id},'finance')" style="font-weight:700;color:var(--primary);">${WB.esc(o.order_no)}</a></td>
                    <td>${WB.esc(o.supplier_name)}</td>
                    <td>${WB.statusPill(o.status, o.status_label)}</td>
                    <td class="money">${WB.fmtMoney(o.total_amount, o.currency)}</td>
                    <td class="money">${WB.fmtMoney(o.paid_goods, o.currency)}</td>
                    <td class="money" style="color:${o.unpaid_goods > 0 ? "var(--amber)" : "var(--green)"};font-weight:700;">${WB.fmtMoney(o.unpaid_goods, o.currency)}</td>
                    <td class="money">${WB.fmtMoney(o.extra_fees, o.currency)}</td>
                    <td>${WB.canEdit() ? `<button class="btn ghost xs" onclick="WB.openAddPaymentModal(${o.id}, '${WB.esc(o.order_no)}')">记一笔</button>` : ""}</td>
                  </tr>`
                  )
                  .join("")
              : `<tr><td colspan="8" class="empty-box">暂无订单</td></tr>`
          }</tbody></table></div></div>`;
      } else {
        body = `<div class="card"><div class="table-wrap"><table>
          <thead><tr><th>日期</th><th>合同号</th><th>工厂</th><th>性质</th><th>名目</th><th class="money">金额</th><th>水单</th><th>备注</th></tr></thead>
          <tbody>${
            data.payments.length
              ? data.payments
                  .map((p) => {
                    const tag = p.category === "deposit" ? '<span class="pill st-amber">定金</span>' : p.category === "balance" ? '<span class="pill st-blue">货款/尾款</span>' : '<span class="pill st-purple">出货杂费</span>';
                    return `<tr>
                      <td>${WB.esc(p.pay_date)}</td>
                      <td><a href="javascript:void(0)" onclick="WB.openOrder(${p.order_id},'finance')">${WB.esc(p.order_no)}</a></td>
                      <td>${WB.esc(p.supplier_name || "-")}</td>
                      <td>${tag}</td>
                      <td>${WB.esc(p.fee_label || "-")}</td>
                      <td class="money"><strong>${WB.fmtMoney(p.amount, p.currency)}</strong></td>
                      <td>${p.slip_file_id ? `<button class="btn ghost xs" onclick="WB.previewUrl(WB.fileUrl(${p.slip_file_id}), '${WB.esc(p.slip_name)}', WB.fileUrl(${p.slip_file_id}, true))">查看水单</button>` : "-"}</td>
                      <td class="muted">${WB.esc(p.notes || "-")}</td>
                    </tr>`;
                  })
                  .join("")
              : `<tr><td colspan="8" class="empty-box">暂无流水记录</td></tr>`
          }</tbody></table></div></div>`;
      }

      main.innerHTML = `
        <div class="page-head">
          <div>
            <div class="page-title">财务往来与核销</div>
            <div class="page-sub">只计算货款余额，出货后杂费单独计入账单 · 上传水单自动留底</div>
          </div>
          ${WB.canEdit() ? `<button class="btn primary" onclick="WB.openAddPaymentModal()">+ 登记付款水单 / 杂费</button>` : ""}
        </div>

        <div class="stat-grid">
          <div class="stat"><div class="l">合同货款总额</div><div class="v">${WB.fmtMoney(t.total_amount)}</div></div>
          <div class="stat ok"><div class="l">已付货款累计</div><div class="v">${WB.fmtMoney(t.paid_goods)}</div></div>
          <div class="stat ${t.unpaid_goods > 0 ? "danger" : "ok"}"><div class="l">应付未付货款</div><div class="v">${WB.fmtMoney(t.unpaid_goods)}</div></div>
          <div class="stat"><div class="l">出货后杂费累计</div><div class="v">${WB.fmtMoney(t.extra_fees)}</div></div>
        </div>

        <div class="tabs">
          <button class="tab ${finTab === "suppliers" ? "active" : ""}" onclick="WB.switchFinTab('suppliers')">按工厂对账总表</button>
          <button class="tab ${finTab === "orders" ? "active" : ""}" onclick="WB.switchFinTab('orders')">按订单应付明细</button>
          <button class="tab ${finTab === "payments" ? "active" : ""}" onclick="WB.switchFinTab('payments')">水单与杂费流水</button>
        </div>

        ${body}
      `;
    } catch (e) {
      main.innerHTML = `<div class="banner danger">加载财务数据失败：${WB.esc(e.message)}</div>`;
    }
  };

  WB.switchFinTab = function (t) {
    finTab = t;
    WB.renderFinance();
  };

  WB.openAddPaymentModal = async function (presetOrderId, presetOrderNo) {
    let orders = [];
    if (!presetOrderId) {
      try { orders = await WB.api("/api/orders"); } catch (_) {}
    }
    const today = new Date().toISOString().slice(0, 10);
    WB.openModal(`
      <h3>登记付款水单 / 出货杂费</h3>
      ${
        presetOrderId
          ? `<input type="hidden" id="pm-ord" value="${presetOrderId}"><div class="banner info" style="margin-bottom:8px;">关联订单：<strong>${WB.esc(presetOrderNo)}</strong></div>`
          : `<label>选择订单 *</label><select id="pm-ord">${orders.map((o) => `<option value="${o.id}">${WB.esc(o.order_no)} (${WB.esc(o.supplier_name || "-")})</option>`).join("")}</select>`
      }
      <div class="grid-2">
        <div>
          <label>款项性质 *</label>
          <select id="pm-cat" onchange="document.getElementById('pm-fee-wrap').style.display=this.value==='extra_fee'?'block':'none'">
            <option value="deposit">定金（上传水单推进状态）</option>
            <option value="balance">货款 / 尾款</option>
            <option value="extra_fee">出货后杂费（单独计账）</option>
          </select>
        </div>
        <div><label>付款日期 *</label><input id="pm-date" type="date" value="${today}"></div>
      </div>
      <div id="pm-fee-wrap" style="display:none;">
        <label>杂费名目（如：改箱费/拖车费/加急费）</label>
        <input id="pm-label" placeholder="填写杂费名称">
      </div>
      <label>金额 *</label>
      <input id="pm-amt" type="number" step="0.01" placeholder="0.00">
      <label>水单附件（图片或 PDF，可选）</label>
      <input id="pm-slip" type="file" accept="image/*,.pdf">
      <label>备注</label>
      <input id="pm-notes" placeholder="可选说明">
      <div class="acts">
        <button class="btn ghost" onclick="WB.closeModal()">取消</button>
        <button class="btn primary" onclick="WB.savePayment(${presetOrderId ? presetOrderId : "null"})">确认登记</button>
      </div>
    `);
  };

  WB.savePayment = async function (fromOrderId) {
    const oid = document.getElementById("pm-ord").value;
    const amt = Number(document.getElementById("pm-amt").value || 0);
    if (!oid || amt <= 0) return WB.toast("请选择订单并输入大于 0 的金额", "err");
    const fd = new FormData();
    fd.append("order_id", oid);
    fd.append("pay_date", document.getElementById("pm-date").value);
    fd.append("amount", String(amt));
    fd.append("category", document.getElementById("pm-cat").value);
    fd.append("fee_label", document.getElementById("pm-label").value.trim());
    fd.append("notes", document.getElementById("pm-notes").value.trim());
    const f = document.getElementById("pm-slip").files?.[0];
    if (f) fd.append("slip", f);
    try {
      await WB.api("/api/finance/payments", { method: "POST", body: fd });
      WB.closeModal();
      WB.toast("付款记录已保存", "ok");
      if (fromOrderId && WB.state.currentView === "order_detail") WB.openOrder(fromOrderId, "finance");
      else WB.renderFinance();
    } catch (e) {
      WB.toast(e.message, "err");
    }
  };

  // ---------------- 供应商轻量台账 ----------------
  WB.renderSuppliers = async function () {
    const main = document.getElementById("main");
    main.innerHTML = `<div class="empty-box">正在加载供应商...</div>`;
    try {
      const sups = await WB.api("/api/suppliers");
      const cards = sups.length
        ? sups
            .map((s) => {
              const srcTag = s.source === "exhibition" ? '<span class="pill st-purple">展会导入</span>' : s.source === "order" ? '<span class="pill st-blue">合同建档</span>' : '<span class="pill st-gray">手工建档</span>';
              const ordRows = s.orders.length
                ? s.orders
                    .map(
                      (o) => `<tr style="cursor:pointer;" onclick="WB.openOrder(${o.id})">
                        <td><strong>${WB.esc(o.order_no)}</strong></td>
                        <td>${WB.esc(o.internal_no || "-")}</td>
                        <td>${WB.statusPill(o.status, o.status_label)}</td>
                        <td>${WB.esc(o.current_delivery_date || "-")}</td>
                        <td class="money">${WB.fmtMoney(o.total_amount, o.currency)}</td>
                        <td class="money" style="color:${o.unpaid_goods > 0 ? "var(--amber)" : "var(--green)"};">${WB.fmtMoney(o.unpaid_goods, o.currency)}</td>
                      </tr>`
                    )
                    .join("")
                : `<tr><td colspan="6" class="muted" style="text-align:center;padding:12px;">名下暂未关联采购合同</td></tr>`;
              return `
                <div class="card">
                  <div class="card-head">
                    <div>
                      <div class="row-flex">
                        <h3>${WB.esc(s.name)}</h3>
                        ${srcTag}
                      </div>
                      <div class="muted" style="font-size:12px;margin-top:3px;">
                        联系人：${WB.esc(s.contact_name || "-")} ${s.contact_phone ? " · " + WB.esc(s.contact_phone) : ""}
                      </div>
                    </div>
                    <div class="row-flex" style="font-size:13px;">
                      <span>合同 <strong>${s.order_count}</strong> 单</span>
                      <span>总额 <strong>${WB.fmtMoney(s.total_amount)}</strong></span>
                      <span style="color:${s.unpaid_goods > 0 ? "var(--amber)" : "var(--green)"};">未付 <strong>${WB.fmtMoney(s.unpaid_goods)}</strong></span>
                    </div>
                  </div>
                  <div class="table-wrap">
                    <table>
                      <thead><tr><th>合同号</th><th>内部单号</th><th>阶段</th><th>当前交期</th><th class="money">合同金额</th><th class="money">未付货款</th></tr></thead>
                      <tbody>${ordRows}</tbody>
                    </table>
                  </div>
                </div>`;
            })
            .join("")
        : `<div class="card empty-box">暂无供应商记录（导入采购合同或展会名片时会自动建立）</div>`;

      main.innerHTML = `
        <div class="page-head">
          <div>
            <div class="page-title">供应商工厂台账（${sups.length} 家）</div>
            <div class="page-sub">清晰呈现每个工厂名下有哪些采购合同在做及应付货款状态</div>
          </div>
          ${WB.canEdit() ? `<button class="btn primary" onclick="WB.openNewSupplierModal()">+ 新增供应商</button>` : ""}
        </div>
        ${cards}
      `;
    } catch (e) {
      main.innerHTML = `<div class="banner danger">加载供应商失败：${WB.esc(e.message)}</div>`;
    }
  };

  WB.openNewSupplierModal = function () {
    WB.openModal(`
      <h3>新增供应商</h3>
      <label>工厂全称 *</label><input id="ns-name">
      <div class="grid-2">
        <div><label>联系人</label><input id="ns-ct"></div>
        <div><label>联系电话/微信</label><input id="ns-ph"></div>
      </div>
      <label>地址</label><input id="ns-addr">
      <label>备注</label><textarea id="ns-notes" rows="2"></textarea>
      <div class="acts">
        <button class="btn ghost" onclick="WB.closeModal()">取消</button>
        <button class="btn primary" onclick="WB.saveNewSupplier()">保存</button>
      </div>
    `);
  };

  WB.saveNewSupplier = async function () {
    const name = document.getElementById("ns-name").value.trim();
    if (!name) return WB.toast("请填写工厂名称", "err");
    try {
      await WB.api("/api/suppliers", {
        method: "POST",
        json: {
          name,
          contact_name: document.getElementById("ns-ct").value.trim(),
          contact_phone: document.getElementById("ns-ph").value.trim(),
          address: document.getElementById("ns-addr").value.trim(),
          notes: document.getElementById("ns-notes").value.trim(),
        },
      });
      WB.closeModal();
      WB.toast("已保存供应商", "ok");
      WB.renderSuppliers();
    } catch (e) {
      WB.toast(e.message, "err");
    }
  };
})(window.WB);
