// 订单管理：9 态看板 / 表格视图 + 订单全生命周期详情页
(function (WB) {
  let viewMode = "kanban";
  let filterStatus = "";
  let filterQuery = "";
  let detailTab = "items";

  WB.renderOrders = async function (opts = {}) {
    if (opts.status !== undefined) filterStatus = opts.status;
    if (filterStatus) viewMode = "table";

    const main = document.getElementById("main");
    main.innerHTML = `<div class="empty-box">正在加载订单列表...</div>`;

    try {
      const qs = new URLSearchParams();
      if (filterQuery) qs.set("q", filterQuery);
      if (filterStatus) qs.set("status_filter", filterStatus);
      const orders = await WB.api("/api/orders?" + qs.toString());
      const states = WB.state.meta.states || [];

      const filterOpts = states
        .map((s) => `<option value="${s.key}" ${filterStatus === s.key ? "selected" : ""}>${WB.esc(s.label)}</option>`)
        .join("");

      let bodyHtml = "";
      if (viewMode === "kanban") {
        bodyHtml = `<div class="kanban">${states
          .map((s) => {
            const colOrders = orders.filter((o) => o.status === s.key);
            return `
              <div class="kcol">
                <div class="khead"><span>${WB.esc(s.label)}</span><span class="kcnt">${colOrders.length}</span></div>
                ${
                  colOrders.length
                    ? colOrders
                        .map(
                          (o) => `
                    <div class="kcard" onclick="WB.openOrder(${o.id})">
                      <div class="no">${WB.esc(o.order_no)}</div>
                      <div class="sup">${WB.esc(o.supplier_name || "未填工厂")}</div>
                      ${o.internal_no ? `<div class="muted" style="font-size:11px;">内部: ${WB.esc(o.internal_no)}</div>` : ""}
                      <div class="meta">
                        <span style="color:var(--primary-dark);font-weight:600;">${WB.fmtMoney(o.total_amount, o.currency)}</span>
                        <span class="muted">${WB.esc(o.current_delivery_date || o.contract_delivery_date || "-")}</span>
                      </div>
                      ${o.finance.unpaid_goods > 0 ? `<div style="font-size:11px;color:var(--amber);margin-top:3px;">未付 ${WB.fmtMoney(o.finance.unpaid_goods, o.currency)}</div>` : ""}
                    </div>`
                        )
                        .join("")
                    : `<div class="muted" style="font-size:12px;text-align:center;padding:16px 4px;">暂无</div>`
                }
              </div>`;
          })
          .join("")}</div>`;
      } else {
        bodyHtml = `<div class="card"><div class="table-wrap"><table>
          <thead><tr><th>合同号</th><th>内部单号</th><th>工厂</th><th>当前阶段</th><th>当前交期</th><th>实际出货</th><th class="money">合同金额</th><th class="money">未付货款</th><th>留底/装箱</th></tr></thead>
          <tbody>${
            orders.length
              ? orders
                  .map(
                    (o) => `<tr style="cursor:pointer;" onclick="WB.openOrder(${o.id})">
                    <td><strong>${WB.esc(o.order_no)}</strong></td>
                    <td class="muted">${WB.esc(o.internal_no || "-")}</td>
                    <td>${WB.esc(o.supplier_name || "-")}</td>
                    <td>${WB.statusPill(o.status, o.status_label)}</td>
                    <td>${WB.esc(o.current_delivery_date || o.contract_delivery_date || "-")}</td>
                    <td>${WB.esc(o.actual_ship_date || "-")}</td>
                    <td class="money">${WB.fmtMoney(o.total_amount, o.currency)}</td>
                    <td class="money" style="color:${o.finance.unpaid_goods > 0 ? "var(--amber)" : "var(--green)"};font-weight:600;">${WB.fmtMoney(o.finance.unpaid_goods, o.currency)}</td>
                    <td class="muted">${o.file_count}份 / ${o.packing_rows}行</td>
                  </tr>`
                  )
                  .join("")
              : `<tr><td colspan="9" class="empty-box">暂无符合条件的订单</td></tr>`
          }</tbody></table></div></div>`;
      }

      main.innerHTML = `
        <div class="page-head">
          <div>
            <div class="page-title">订单管理（共 ${orders.length} 单）</div>
            <div class="page-sub">9 阶段全链路状态流 · 支持合同号与内部单号双编号关联</div>
          </div>
          <div class="row-flex">
            ${WB.canEdit() ? `<button class="btn ghost" onclick="WB.openNewOrderModal()">+ 手工建单</button>` : ""}
            ${WB.canEdit() ? `<button class="btn primary" onclick="WB.nav('import',{tab:'contract'})">📥 导入采购合同</button>` : ""}
          </div>
        </div>

        <div class="card" style="padding:12px 14px;">
          <div class="row-flex">
            <input id="ord-q" placeholder="搜索合同号 / 内部单号 / 工厂 / 客户..." value="${WB.esc(filterQuery)}" style="flex:1;min-width:200px;"
              onkeydown="if(event.key==='Enter')WB.applyOrderFilter()">
            <select id="ord-st" onchange="WB.applyOrderFilter()">
              <option value="">全部阶段</option>
              ${filterOpts}
            </select>
            <button class="btn ghost sm" onclick="WB.applyOrderFilter()">筛选</button>
            <span class="spacer"></span>
            <div class="row-flex" style="gap:4px;">
              <button class="btn ${viewMode === "kanban" ? "primary" : "ghost"} sm" onclick="WB.setOrderView('kanban')">看板视图</button>
              <button class="btn ${viewMode === "table" ? "primary" : "ghost"} sm" onclick="WB.setOrderView('table')">表格视图</button>
            </div>
          </div>
        </div>

        ${bodyHtml}
      `;
    } catch (e) {
      main.innerHTML = `<div class="banner danger">加载订单失败：${WB.esc(e.message)}</div>`;
    }
  };

  WB.applyOrderFilter = function () {
    filterQuery = document.getElementById("ord-q")?.value.trim() || "";
    filterStatus = document.getElementById("ord-st")?.value || "";
    WB.renderOrders();
  };

  WB.setOrderView = function (m) {
    viewMode = m;
    WB.renderOrders();
  };

  WB.openNewOrderModal = function () {
    WB.openModal(`
      <h3>手工新建订单</h3>
      <div class="grid-2">
        <div><label>采购合同号 *</label><input id="no-ord" placeholder="如 ETE2625-JX"></div>
        <div><label>内部单号（可选）</label><input id="no-int" placeholder="如 DP26OMN025"></div>
      </div>
      <label>供方工厂名称</label>
      <input id="no-sup" placeholder="工厂全称（若不存在将自动建档）">
      <div class="grid-2">
        <div><label>合同总额</label><input id="no-amt" type="number" step="0.01" value="0"></div>
        <div><label>合同交期</label><input id="no-dl" type="date"></div>
      </div>
      <label class="row-flex" style="margin-top:12px;"><input type="checkbox" id="no-dep" checked> 需要定金水单节点</label>
      <label>备注</label>
      <textarea id="no-notes" rows="2"></textarea>
      <div class="acts">
        <button class="btn ghost" onclick="WB.closeModal()">取消</button>
        <button class="btn primary" onclick="WB.saveNewOrder()">创建订单</button>
      </div>
    `);
  };

  WB.saveNewOrder = async function () {
    const order_no = document.getElementById("no-ord").value.trim();
    if (!order_no) return WB.toast("请填写合同号", "err");
    try {
      const res = await WB.api("/api/orders", {
        method: "POST",
        json: {
          order_no,
          internal_no: document.getElementById("no-int").value.trim(),
          supplier_name: document.getElementById("no-sup").value.trim(),
          total_amount: Number(document.getElementById("no-amt").value || 0),
          contract_delivery_date: document.getElementById("no-dl").value,
          has_deposit: document.getElementById("no-dep").checked,
          notes: document.getElementById("no-notes").value.trim(),
        },
      });
      WB.closeModal();
      WB.toast("订单已创建", "ok");
      WB.openOrder(res.id);
    } catch (e) {
      WB.toast(e.message, "err");
    }
  };

  // ---------------- 订单详情页 ----------------
  WB.openOrder = async function (oid, tab) {
    WB.state.currentOrderId = oid;
    if (tab) detailTab = tab;
    const main = document.getElementById("main");
    main.innerHTML = `<div class="empty-box">正在加载订单详情...</div>`;

    try {
      const d = await WB.api(`/api/orders/${oid}`);
      const o = d.order;
      const fin = o.finance;
      const states = WB.state.meta.states || [];
      const curIdx = states.findIndex((s) => s.key === o.status);

      const flowHtml = `<div class="flow">${states
        .map((s, idx) => {
          const isSkipped = s.key === "deposit" && !o.has_deposit;
          const cls = isSkipped ? "skipped" : idx === curIdx ? "cur" : idx < curIdx ? "done" : "";
          const clickAttr = WB.canEdit() ? `onclick="WB.setOrderStatus(${o.id}, '${s.key}')"` : "";
          return `<div class="fstep">
            <div class="fnode ${cls}" ${clickAttr} title="${WB.esc(s.hint)}">${idx + 1}. ${WB.esc(s.label)}</div>
            ${idx < states.length - 1 ? `<span class="farr">→</span>` : ""}
          </div>`;
        })
        .join("")}</div>`;

      let tabBody = "";
      if (detailTab === "items") {
        tabBody = `
          <div class="grid-2">
            <div class="card">
              <div class="card-head"><h3>📄 合同产品明细（${d.contract_items.length}）</h3></div>
              <div class="table-wrap"><table>
                <thead><tr><th>货号</th><th>品名/描述</th><th class="num">PCS</th><th class="num">单价</th><th class="money">金额</th></tr></thead>
                <tbody>${
                  d.contract_items.length
                    ? d.contract_items
                        .map(
                          (it) => `<tr>
                          <td><strong>${WB.esc(it.sku_code)}</strong>${it.barcode ? `<div class="muted" style="font-size:11px;">${WB.esc(it.barcode)}</div>` : ""}</td>
                          <td>${WB.esc(it.product_name || it.description)}<div class="muted" style="font-size:11px;">${WB.esc(it.packaging_spec)}</div></td>
                          <td class="num">${WB.fmtNum(it.qty_pcs)}</td>
                          <td class="num">${WB.fmtNum(it.unit_price)}</td>
                          <td class="money">${WB.fmtMoney(it.line_amount, o.currency)}</td>
                        </tr>`
                        )
                        .join("")
                    : `<tr><td colspan="5" class="empty-box">暂无合同明细</td></tr>`
                }</tbody>
              </table></div>
            </div>

            <div class="card">
              <div class="card-head"><h3>🚢 已关联出货装箱明细（${d.packing_items.length}）</h3></div>
              <div class="table-wrap"><table>
                <thead><tr><th>货号</th><th>批次/柜号</th><th class="num">箱数</th><th class="num">总数量</th><th class="num">体积(m³)</th></tr></thead>
                <tbody>${
                  d.packing_items.length
                    ? d.packing_items
                        .map(
                          (it) => `<tr>
                          <td><strong>${WB.esc(it.sku_code)}</strong></td>
                          <td>${WB.esc(it.batch_name || "-")}${it.container_no ? ` (${WB.esc(it.container_no)})` : ""}</td>
                          <td class="num">${WB.fmtNum(it.ctns)}</td>
                          <td class="num">${WB.fmtNum(it.pcs)}</td>
                          <td class="num">${WB.fmtNum(it.cbm_total)}</td>
                        </tr>`
                        )
                        .join("")
                    : `<tr><td colspan="5" class="empty-box">暂无关联装箱行（导入含同单号的装箱单将自动归集）</td></tr>`
                }</tbody>
              </table></div>
            </div>
          </div>`;
      } else if (detailTab === "files") {
        const ftypes = WB.state.meta.file_types || {};
        const ftOpts = Object.entries(ftypes)
          .map(([k, v]) => `<option value="${k}">${WB.esc(v)}</option>`)
          .join("");

        tabBody = `
          ${
            WB.canEdit()
              ? `<div class="card">
                  <div class="card-head"><h3>上传留底材料（上传指定材料会自动推进订单阶段）</h3></div>
                  <div class="row-flex">
                    <select id="of-type">${ftOpts}</select>
                    <input id="of-note" placeholder="备注说明（可选）" style="flex:1;min-width:160px;">
                    <input id="of-files" type="file" multiple>
                    <button class="btn primary" onclick="WB.uploadOrderFiles(${o.id})">上传并留底</button>
                  </div>
                </div>`
              : ""
          }
          <div class="card">
            <div class="card-head"><h3>全部留底文件（${d.files.length} 份）</h3></div>
            <div class="table-wrap"><table>
              <thead><tr><th>材料类型</th><th>文件名</th><th>大小</th><th>上传人</th><th>时间</th><th>操作</th></tr></thead>
              <tbody>${
                d.files.length
                  ? d.files
                      .map(
                        (f) => `<tr>
                        <td><span class="pill st-blue">${WB.esc(f.file_type_label)}</span></td>
                        <td><strong>${WB.esc(f.orig_name)}</strong>${f.note ? `<div class="muted" style="font-size:11.5px;">${WB.esc(f.note)}</div>` : ""}</td>
                        <td class="muted">${WB.fmtSize(f.file_size)}</td>
                        <td>${WB.esc(f.uploaded_by)}</td>
                        <td class="muted">${WB.esc(f.created_at)}</td>
                        <td class="row-flex">
                          <button class="btn ghost xs" onclick="WB.previewUrl(WB.fileUrl(${f.id}), '${WB.esc(f.orig_name)}', WB.fileUrl(${f.id}, true))">预览</button>
                          <a class="btn ghost xs" href="${WB.fileUrl(f.id, true)}" target="_blank">下载</a>
                        </td>
                      </tr>`
                      )
                      .join("")
                  : `<tr><td colspan="6" class="empty-box">暂无留底文件</td></tr>`
              }</tbody>
            </table></div>
          </div>`;
      } else if (detailTab === "finance") {
        tabBody = `
          <div class="card">
            <div class="card-head">
              <h3>货款水单核销与出货杂费</h3>
              ${WB.canEdit() ? `<button class="btn primary sm" onclick="WB.openAddPaymentModal(${o.id}, '${WB.esc(o.order_no)}')">+ 登记付款/杂费</button>` : ""}
            </div>
            <div class="table-wrap"><table>
              <thead><tr><th>日期</th><th>性质</th><th>费用名目</th><th class="money">金额</th><th>水单附件</th><th>备注</th><th>操作</th></tr></thead>
              <tbody>${
                d.payments.length
                  ? d.payments
                      .map((p) => {
                        const lbl = p.category === "deposit" ? '<span class="pill st-amber">定金</span>' : p.category === "balance" ? '<span class="pill st-blue">货款/尾款</span>' : '<span class="pill st-purple">出货杂费</span>';
                        return `<tr>
                          <td>${WB.esc(p.pay_date)}</td>
                          <td>${lbl}</td>
                          <td>${WB.esc(p.fee_label || "-")}</td>
                          <td class="money"><strong>${WB.fmtMoney(p.amount, p.currency)}</strong></td>
                          <td>${p.slip_file_id ? `<button class="btn ghost xs" onclick="WB.previewUrl(WB.fileUrl(${p.slip_file_id}), '${WB.esc(p.slip_name)}', WB.fileUrl(${p.slip_file_id}, true))">${WB.esc(p.slip_name)}</button>` : "-"}</td>
                          <td class="muted">${WB.esc(p.notes || "-")}</td>
                          <td>${WB.canEdit() ? `<button class="btn danger xs" onclick="WB.delOrderPayment(${o.id}, ${p.id})">删除</button>` : ""}</td>
                        </tr>`;
                      })
                      .join("")
                  : `<tr><td colspan="7" class="empty-box">暂未登记任何付款或杂费记录</td></tr>`
              }</tbody>
            </table></div>
          </div>`;
      } else {
        tabBody = `
          <div class="card">
            <div class="card-head"><h3>全流程操作时间线</h3></div>
            <div class="tl">
              ${
                d.timeline.length
                  ? d.timeline
                      .map(
                        (t) => `<div class="tl-item">
                          <div class="tl-time">${WB.esc(t.created_at)} · ${WB.esc(t.operator || "系统")}</div>
                          <div class="tl-title">${WB.esc(t.title)}</div>
                          ${t.detail ? `<div class="tl-detail">${WB.esc(t.detail)}</div>` : ""}
                        </div>`
                      )
                      .join("")
                  : `<div class="empty-box">暂无时间线记录</div>`
              }
            </div>
          </div>`;
      }

      main.innerHTML = `
        <div class="page-head">
          <div class="row-flex">
            <button class="btn ghost sm" onclick="WB.nav('orders')">← 返回列表</button>
            <div>
              <div class="page-title">${WB.esc(o.order_no)} ${WB.statusPill(o.status, o.status_label)}</div>
              <div class="page-sub">工厂：${WB.esc(o.supplier_name || "未指定")} ${o.internal_no ? " · 内部单号：" + WB.esc(o.internal_no) : ""}</div>
            </div>
          </div>
          <div class="row-flex">
            ${WB.canEdit() ? `<button class="btn ghost sm" onclick="WB.openEditOrderMetaModal(${o.id})">✏️ 改交期/出货时间/单号</button>` : ""}
            ${WB.canEdit() ? `<button class="btn primary sm" onclick="WB.openQuickInspect(${o.id})">🔍 发起验货</button>` : ""}
          </div>
        </div>

        <div class="card">
          <div class="card-head">
            <h3>订单流程进度${o.status_pinned ? ' <span class="pill st-amber">已手动锁定阶段</span>' : ""}</h3>
            ${
              WB.canEdit() && o.status_pinned
                ? `<button class="btn ghost xs" onclick="WB.unpinOrder(${o.id})">解除锁定（恢复材料自动推进）</button>`
                : `<span class="muted" style="font-size:12px;">点击任意节点可手动切换阶段</span>`
            }
          </div>
          ${flowHtml}
        </div>

        <div class="stat-grid">
          <div class="stat"><div class="l">合同总金额</div><div class="v">${WB.fmtMoney(fin.total_amount, o.currency)}</div><div class="hint">${WB.esc(o.payment_terms || "未填付款条款")}</div></div>
          <div class="stat ok"><div class="l">已付货款（定金+尾款）</div><div class="v">${WB.fmtMoney(fin.paid_goods, o.currency)}</div><div class="hint">定金 ${WB.fmtMoney(fin.deposit_paid, o.currency)}</div></div>
          <div class="stat ${fin.unpaid_goods > 0 ? "warn" : "ok"}"><div class="l">应付未付余额</div><div class="v">${WB.fmtMoney(fin.unpaid_goods, o.currency)}</div><div class="hint">出货杂费另计 ${WB.fmtMoney(fin.extra_fees, o.currency)}</div></div>
          <div class="stat"><div class="l">交期 / 实际出货</div><div class="v" style="font-size:16px;">${WB.esc(o.current_delivery_date || o.contract_delivery_date || "未定")}</div><div class="hint">出货：${WB.esc(o.actual_ship_date || "未出货")}</div></div>
        </div>

        <div class="tabs">
          <button class="tab ${detailTab === "items" ? "active" : ""}" onclick="WB.openOrder(${o.id},'items')">合同 × 装箱明细</button>
          <button class="tab ${detailTab === "files" ? "active" : ""}" onclick="WB.openOrder(${o.id},'files')">留底材料 (${d.files.length})</button>
          <button class="tab ${detailTab === "finance" ? "active" : ""}" onclick="WB.openOrder(${o.id},'finance')">财务核销 (${d.payments.length})</button>
          <button class="tab ${detailTab === "timeline" ? "active" : ""}" onclick="WB.openOrder(${o.id},'timeline')">操作时间线</button>
        </div>

        ${tabBody}
      `;
      window._currentOrderCache = o;
    } catch (e) {
      main.innerHTML = `<div class="banner danger">加载订单详情失败：${WB.esc(e.message)}</div>`;
    }
  };

  WB.setOrderStatus = async function (oid, st) {
    try {
      await WB.api(`/api/orders/${oid}`, { method: "PATCH", json: { status: st, status_pinned: 1 } });
      WB.toast("阶段已更新", "ok");
      WB.openOrder(oid);
    } catch (e) {
      WB.toast(e.message, "err");
    }
  };

  WB.unpinOrder = async function (oid) {
    try {
      await WB.api(`/api/orders/${oid}`, { method: "PATCH", json: { status_pinned: 0 } });
      WB.toast("已恢复自动推进", "ok");
      WB.openOrder(oid);
    } catch (e) {
      WB.toast(e.message, "err");
    }
  };

  WB.openEditOrderMetaModal = function (oid) {
    const o = window._currentOrderCache || {};
    WB.openModal(`
      <h3>编辑订单关键信息 · ${WB.esc(o.order_no)}</h3>
      <label>内部单号（装箱单自动匹配用，多个逗号隔开）</label>
      <input id="eo-int" value="${WB.esc(o.internal_no || "")}">
      <div class="grid-2">
        <div><label>当前预计交期</label><input id="eo-dl" type="date" value="${WB.esc(o.current_delivery_date || o.contract_delivery_date || "")}"></div>
        <div><label>实际出货时间</label><input id="eo-ship" type="date" value="${WB.esc(o.actual_ship_date || "")}"></div>
      </div>
      <label>交期变更原因（若修改了交期将记入时间线）</label>
      <input id="eo-reason" placeholder="例如：工厂配件延误一周">
      <div class="grid-2">
        <div><label>合同总金额</label><input id="eo-amt" type="number" step="0.01" value="${Number(o.total_amount || 0)}"></div>
        <div style="display:flex;align-items:flex-end;padding-bottom:6px;">
          <label class="row-flex"><input type="checkbox" id="eo-dep" ${o.has_deposit ? "checked" : ""}> 需要定金节点</label>
        </div>
      </div>
      <label>备注</label>
      <textarea id="eo-notes" rows="2">${WB.esc(o.notes || "")}</textarea>
      <div class="acts">
        <button class="btn ghost" onclick="WB.closeModal()">取消</button>
        <button class="btn primary" onclick="WB.saveEditOrderMeta(${oid})">保存修改</button>
      </div>
    `);
  };

  WB.saveEditOrderMeta = async function (oid) {
    try {
      await WB.api(`/api/orders/${oid}`, {
        method: "PATCH",
        json: {
          internal_no: document.getElementById("eo-int").value.trim(),
          current_delivery_date: document.getElementById("eo-dl").value,
          delivery_change_reason: document.getElementById("eo-reason").value.trim(),
          actual_ship_date: document.getElementById("eo-ship").value,
          total_amount: Number(document.getElementById("eo-amt").value || 0),
          has_deposit: document.getElementById("eo-dep").checked,
          notes: document.getElementById("eo-notes").value.trim(),
        },
      });
      WB.closeModal();
      WB.toast("订单信息已更新", "ok");
      WB.openOrder(oid);
    } catch (e) {
      WB.toast(e.message, "err");
    }
  };

  WB.uploadOrderFiles = async function (oid) {
    const input = document.getElementById("of-files");
    if (!input.files?.length) return WB.toast("请选择至少一个文件", "err");
    const fd = new FormData();
    fd.append("file_type", document.getElementById("of-type").value);
    fd.append("note", document.getElementById("of-note").value.trim());
    for (const f of input.files) fd.append("files", f);
    try {
      await WB.api(`/api/orders/${oid}/files`, { method: "POST", body: fd });
      WB.toast("上传留底成功", "ok");
      WB.openOrder(oid, "files");
    } catch (e) {
      WB.toast(e.message, "err");
    }
  };

  WB.delOrderPayment = async function (oid, pid) {
    if (!confirm("确认删除这条付款记录吗？")) return;
    try {
      await WB.api(`/api/finance/payments/${pid}`, { method: "DELETE" });
      WB.toast("已删除", "ok");
      WB.openOrder(oid, "finance");
    } catch (e) {
      WB.toast(e.message, "err");
    }
  };

  WB.openQuickInspect = function (oid) {
    WB.nav("inspections", { preselectOrderId: oid });
  };
})(window.WB);
