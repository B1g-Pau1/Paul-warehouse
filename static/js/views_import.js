// 统一导入中心：采购合同（单份&批量） + 多格式出货装箱单（可视化列映射 + 模板记忆）
(function (WB) {
  let activeTab = "packing";
  let contractPreview = null;
  let batchContracts = [];
  let packingPreview = null;
  let savedTemplates = [];

  WB.renderImport = async function (opts = {}) {
    if (opts.tab) activeTab = opts.tab;
    const main = document.getElementById("main");
    if (!WB.canEdit()) {
      main.innerHTML = `<div class="banner warn">当前账号为只读权限（viewer），无法导入数据。</div>`;
      return;
    }
    try {
      savedTemplates = await WB.api("/api/templates");
    } catch (_) {
      savedTemplates = [];
    }

    main.innerHTML = `
      <div class="page-head">
        <div>
          <div class="page-title">统一导入中心</div>
          <div class="page-sub">采购合同单/批量入库 · 全格式出货装箱单智能识别 · 可视化列映射与工厂模板记忆</div>
        </div>
      </div>

      <div class="tabs">
        <button class="tab ${activeTab === "packing" ? "active" : ""}" onclick="WB.switchImportTab('packing')">🚢 导入出货装箱单（多格式智能识别）</button>
        <button class="tab ${activeTab === "contract" ? "active" : ""}" onclick="WB.switchImportTab('contract')">📄 导入采购合同 / PI（单份精准校对）</button>
        <button class="tab ${activeTab === "batch" ? "active" : ""}" onclick="WB.switchImportTab('batch')">📚 批量导入合同（适合存量二十几单）</button>
      </div>

      <div id="import-body"></div>
    `;

    if (activeTab === "packing") renderPackingTab();
    else if (activeTab === "contract") renderSingleContractTab();
    else renderBatchContractTab();
  };

  WB.switchImportTab = function (t) {
    activeTab = t;
    WB.renderImport();
  };

  // ---------------- 1. 多格式装箱单导入 ----------------
  function renderPackingTab() {
    const box = document.getElementById("import-body");
    const tplOptions = savedTemplates
      .filter((t) => t.doc_type === "packing")
      .map((t) => `<option value="${t.id}">${WB.esc(t.name)}${t.supplier_name ? " (" + WB.esc(t.supplier_name) + ")" : ""}</option>`)
      .join("");

    let html = `
      <div class="card">
        <div class="card-head">
          <h3>上传出货装箱单（.xls / .xlsx）</h3>
          <div class="row-flex">
            <label style="font-size:12.5px;color:var(--muted);">可选套用模板：</label>
            <select id="pk-tpl-select" style="min-width:190px;">
              <option value="">自动智能识别（推荐）</option>
              ${tplOptions}
            </select>
          </div>
        </div>
        <div class="dropzone" id="pk-dz" onclick="document.getElementById('pk-file').click()">
          <div class="dz-title">点击选择或拖拽装箱单文件到此处</div>
          <div class="dz-sub">支持多 Sheet 柜次表、实际装箱单、巧阳模板、装车计划表、出货计划表、传统 .xls 装箱单</div>
          <input id="pk-file" type="file" accept=".xls,.xlsx,.xlsm" style="display:none;" onchange="WB.handlePackingUpload(this.files[0])">
        </div>
      </div>
    `;

    if (packingPreview) {
      const p = packingPreview.parsed;
      const s = p.summary;
      const dupWarn = packingPreview.duplicate_batch
        ? `<div class="banner warn">
            <div>⚠️ 检测到相同文件内容已于 ${WB.esc(packingPreview.duplicate_batch.created_at)} 导入过（批次：<strong>${WB.esc(packingPreview.duplicate_batch.batch_name)}</strong>）。</div>
            <label class="row-flex" style="font-weight:600;"><input type="checkbox" id="pk-force-dup"> 仍要强制重复导入</label>
          </div>`
        : "";

      const confBadge = p.confidence >= 0.8
        ? `<span class="pill st-green">高置信度 ${Math.round(p.confidence * 100)}% · ${WB.esc(p.template_name)}</span>`
        : `<span class="pill st-amber">置信度 ${Math.round(p.confidence * 100)}% · 请核对下方列映射</span>`;

      // 列下拉选项
      const colOpts = (selectedCol) => {
        let out = `<option value="">-- 不映射 --</option>`;
        const maxC = Math.max(p.headers.length, ...(p.preview_grid || []).map((r) => r.length), 16);
        for (let i = 0; i < maxC; i++) {
          const lbl = p.headers[i] ? `第${i + 1}列: ${p.headers[i]}` : `第${i + 1}列`;
          out += `<option value="${i}" ${selectedCol === i ? "selected" : ""}>${WB.esc(lbl)}</option>`;
        }
        return out;
      };

      const mapFields = [
        "raw_order_no", "sku_code", "product_name", "outer_pack", "ctns", "pcs",
        "l_cm", "w_cm", "h_cm", "dims_text", "nw_unit", "gw_unit", "cbm_unit",
        "nw_total", "gw_total", "cbm_total", "loading_address",
      ];

      const previewRowsHtml = (p.preview_grid || [])
        .slice(0, 6)
        .map(
          (r, ri) => `<tr><td class="muted">行${ri + 1}</td>${r
            .slice(0, 16)
            .map((c) => `<td style="max-width:130px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${WB.esc(c)}</td>`)
            .join("")}</tr>`
        )
        .join("");

      const itemsHtml = p.items.slice(0, 120).map((it, idx) => `
        <tr>
          <td class="muted">${idx + 1}</td>
          <td>${WB.esc(it.sheet_name)}</td>
          <td>${it.matched_order_id ? `<span class="pill st-green">已匹配</span> ${WB.esc(it.raw_order_no)}` : (it.raw_order_no ? `<span class="pill st-amber">未建单</span> ${WB.esc(it.raw_order_no)}` : `<span class="pill st-gray">未挂单</span>`)}</td>
          <td><strong>${WB.esc(it.sku_code)}</strong></td>
          <td>${WB.esc(it.product_name)}</td>
          <td class="num">${WB.fmtNum(it.outer_pack)}</td>
          <td class="num">${WB.fmtNum(it.ctns)}</td>
          <td class="num">${WB.fmtNum(it.pcs)}</td>
          <td class="num">${it.l_cm ? `${it.l_cm}×${it.w_cm}×${it.h_cm}` : "-"}</td>
          <td class="num">${WB.fmtNum(it.gw_total)}</td>
          <td class="num">${WB.fmtNum(it.cbm_total)}</td>
          <td class="muted" style="max-width:180px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${WB.esc(it.extra_note || it.loading_address)}</td>
        </tr>`).join("");

      html += `
        ${dupWarn}
        <div class="card">
          <div class="card-head">
            <div>
              <h3>解析结果预览：${WB.esc(packingPreview.orig_name)}</h3>
              <div class="muted" style="font-size:12px;">共 ${s.total_rows} 行有效明细 · ${WB.fmtNum(s.total_ctns)} 箱 · ${WB.fmtNum(s.total_pcs)} 件 · ${WB.fmtNum(s.total_gw)} kg · ${WB.fmtNum(s.total_cbm)} m³</div>
            </div>
            ${confBadge}
          </div>

          <div class="grid-4" style="margin-bottom:14px;">
            <div><label class="field-lbl">批次名称</label><input id="pk-batch-name" style="width:100%;" value="${WB.esc(packingPreview.orig_name.replace(/\.[^.]+$/, ""))}"></div>
            <div><label class="field-lbl">柜号（可选）</label><input id="pk-con-no" style="width:100%;" value="${WB.esc(p.container_no || "")}" placeholder="如 TGHU6790609"></div>
            <div><label class="field-lbl">实际出货时间（同步更新匹配订单）</label><input id="pk-ship-date" type="date" style="width:100%;"></div>
            <div><label class="field-lbl">装柜地址（可选）</label><input id="pk-addr" style="width:100%;" value="${WB.esc(p.loading_address || "")}"></div>
          </div>

          <details style="margin-bottom:14px;border:1px solid var(--border);border-radius:10px;padding:10px 14px;background:#f8fafc;">
            <summary style="cursor:pointer;font-weight:700;font-size:13px;">🔧 核对原始前 6 行 / 调整列映射 / 存为工厂模板</summary>
            <div class="table-wrap" style="margin:10px 0;">
              <table><tbody>${previewRowsHtml}</tbody></table>
            </div>
            <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(175px,1fr));gap:8px;margin-top:8px;">
              ${mapFields
                .map(
                  (f) => `<div>
                    <div style="font-size:11.5px;color:var(--muted);margin-bottom:2px;">${WB.esc(p.field_labels[f] || f)}</div>
                    <select class="pk-col-sel" data-field="${f}" style="width:100%;padding:5px 8px;font-size:12.5px;">${colOpts(p.col_map[f])}</select>
                  </div>`
                )
                .join("")}
            </div>
            <div class="row-flex" style="margin-top:12px;">
              <input id="pk-hdr-row" type="number" min="0" max="15" value="${p.header_end_row || 0}" style="width:80px;" title="表头结束行(0起)">
              <span class="muted" style="font-size:12px;">表头结束行号(0起)</span>
              <input id="pk-save-tpl" placeholder="若要存为模板，填模板名（如：某厂装箱单）" style="min-width:250px;">
              <button class="btn ghost sm" onclick="WB.remapPacking()">应用映射重算${" / 保存模板"}</button>
            </div>
          </details>

          <div class="table-wrap" style="max-height:380px;overflow:auto;">
            <table>
              <thead>
                <tr><th>#</th><th>Sheet</th><th>订单匹配</th><th>货号/型号</th><th>品名</th><th class="num">箱率</th><th class="num">箱数</th><th class="num">总数量</th><th class="num">外箱尺寸</th><th class="num">总毛重</th><th class="num">总体积</th><th>备注/地址</th></tr>
              </thead>
              <tbody>${itemsHtml || `<tr><td colspan="12" class="empty-box">未解析到有效装箱行，请展开上方调整列映射</td></tr>`}</tbody>
            </table>
          </div>
          ${p.items.length > 120 ? `<div class="muted" style="font-size:12px;margin-top:6px;">预览仅显示前 120 行，确认后将全部 ${p.items.length} 行入库。</div>` : ""}

          <div class="row-flex" style="justify-content:flex-end;margin-top:14px;">
            <button class="btn ghost" onclick="WB.clearPackingPreview()">重置</button>
            <button class="btn success lg" onclick="WB.confirmPackingImport()" ${p.items.length ? "" : "disabled"}>确认导入 ${p.items.length} 行装箱数据</button>
          </div>
        </div>
      `;
    }

    box.innerHTML = html;
    bindDropzone("pk-dz", (files) => WB.handlePackingUpload(files[0]));
  }

  WB.handlePackingUpload = async function (file) {
    if (!file) return;
    const fd = new FormData();
    fd.append("file", file);
    const tplId = document.getElementById("pk-tpl-select")?.value;
    if (tplId) fd.append("template_id", tplId);
    try {
      WB.toast("正在解析装箱单...");
      packingPreview = await WB.api("/api/import/packing/preview", { method: "POST", body: fd });
      WB.toast("解析成功：" + packingPreview.parsed.summary.total_rows + " 行", "ok");
      renderPackingTab();
    } catch (e) {
      WB.toast(e.message, "err");
    }
  };

  WB.remapPacking = async function () {
    if (!packingPreview) return;
    const colMap = {};
    document.querySelectorAll(".pk-col-sel").forEach((sel) => {
      if (sel.value !== "") colMap[sel.dataset.field] = Number(sel.value);
    });
    try {
      const res = await WB.api("/api/import/packing/remap", {
        method: "POST",
        json: {
          staging_rel: packingPreview.staging_rel,
          col_map: colMap,
          header_end_row: Number(document.getElementById("pk-hdr-row").value || 0),
          save_template_name: document.getElementById("pk-save-tpl").value.trim(),
        },
      });
      packingPreview.parsed = res.parsed;
      WB.toast(res.template_saved ? "已重算并保存为工厂模板" : "已按新列映射重算", "ok");
      renderPackingTab();
    } catch (e) {
      WB.toast(e.message, "err");
    }
  };

  WB.clearPackingPreview = function () {
    packingPreview = null;
    renderPackingTab();
  };

  WB.confirmPackingImport = async function () {
    if (!packingPreview) return;
    const p = packingPreview.parsed;
    const forceDup = Boolean(document.getElementById("pk-force-dup")?.checked);
    try {
      const res = await WB.api("/api/import/packing/confirm", {
        method: "POST",
        json: {
          staging_rel: packingPreview.staging_rel,
          orig_name: packingPreview.orig_name,
          file_size: packingPreview.file_size,
          sha256: packingPreview.sha256,
          batch_name: document.getElementById("pk-batch-name").value.trim(),
          container_no: document.getElementById("pk-con-no").value.trim(),
          loading_date: p.loading_date || "",
          loading_address: document.getElementById("pk-addr").value.trim(),
          template_name: p.template_name,
          actual_ship_date: document.getElementById("pk-ship-date").value,
          force_duplicate: forceDup,
          items: p.items,
        },
      });
      WB.toast(`入库成功！共 ${res.total_rows} 行，自动匹配订单 ${res.matched_order_count} 个（已关联 ${res.linked_rows} 行）`, "ok");
      packingPreview = null;
      WB.nav("packing");
    } catch (e) {
      WB.toast(e.message, "err");
    }
  };

  // ---------------- 2. 单份采购合同导入 ----------------
  function renderSingleContractTab() {
    const box = document.getElementById("import-body");
    let html = `
      <div class="card">
        <div class="card-head"><h3>上传单份采购合同 / PI（.xls / .xlsx / .pdf）</h3></div>
        <div class="dropzone" id="ct-dz" onclick="document.getElementById('ct-file').click()">
          <div class="dz-title">点击选择或拖拽采购合同文件到此处</div>
          <div class="dz-sub">自动识别供方工厂、合同号、产品明细、总金额、定金条款与合同交期</div>
          <input id="ct-file" type="file" accept=".xls,.xlsx,.xlsm,.pdf" style="display:none;" onchange="WB.handleContractUpload(this.files[0])">
        </div>
      </div>
    `;

    if (contractPreview) {
      const p = contractPreview.parsed;
      const warnExist = contractPreview.existing_order
        ? `<div class="banner warn">
            <div>⚠️ 订单号 <strong>${WB.esc(contractPreview.existing_order.order_no)}</strong> 已存在。</div>
            <label class="row-flex" style="font-weight:600;"><input type="checkbox" id="ct-overwrite"> 覆盖更新原订单合同字段与明细</label>
          </div>`
        : "";

      const stateOpts = (WB.state.meta.states || [])
        .map((s) => `<option value="${s.key}">${WB.esc(s.label)}</option>`)
        .join("");

      const itemsRows = (p.items || [])
        .map(
          (it, idx) => `<tr>
            <td>${idx + 1}</td>
            <td><strong>${WB.esc(it.sku_code)}</strong></td>
            <td>${WB.esc(it.product_name || it.description)}</td>
            <td>${WB.esc(it.color)}</td>
            <td class="num">${WB.fmtNum(it.qty_pcs)}</td>
            <td class="num">${WB.fmtNum(it.unit_price)}</td>
            <td class="money">${WB.fmtMoney(it.line_amount)}</td>
          </tr>`
        )
        .join("");

      html += `
        ${warnExist}
        <div class="card">
          <div class="card-head">
            <h3>核对合同信息：${WB.esc(contractPreview.orig_name)}</h3>
            ${p.used_llm ? `<span class="pill st-indigo">已启用云端 AI 辅助解析</span>` : `<span class="pill st-blue">确定性解析完成</span>`}
          </div>
          <div class="grid-3">
            <div><label class="field-lbl">采购合同号 *</label><input id="ct-no" style="width:100%;" value="${WB.esc(p.order_no)}"></div>
            <div><label class="field-lbl">内部单号（如 DP26OMN014，方便装箱自动关联）</label><input id="ct-internal" style="width:100%;" value="${WB.esc(p.internal_no || "")}" placeholder="多个可用逗号隔开"></div>
            <div><label class="field-lbl">供方工厂名称</label><input id="ct-sup" style="width:100%;" value="${WB.esc(p.supplier_name || "")}"></div>
            <div><label class="field-lbl">合同总金额</label><input id="ct-amt" type="number" step="0.01" style="width:100%;" value="${Number(p.total_amount || 0)}"></div>
            <div><label class="field-lbl">合同交期</label><input id="ct-dl" type="date" style="width:100%;" value="${WB.esc(p.delivery_deadline || "")}"></div>
            <div><label class="field-lbl">签定日期</label><input id="ct-sign" type="date" style="width:100%;" value="${WB.esc(p.sign_date || "")}"></div>
            <div><label class="field-lbl">客户 / 店铺（可选）</label><input id="ct-cust" style="width:100%;" value=""></div>
            <div><label class="field-lbl">初始订单阶段</label><select id="ct-init-st" style="width:100%;">${stateOpts}</select></div>
            <div style="display:flex;align-items:flex-end;padding-bottom:6px;">
              <label class="row-flex" style="font-weight:600;"><input type="checkbox" id="ct-has-dep" ${p.has_deposit ? "checked" : ""}> 该单需要支付定金（显示定金节点）</label>
            </div>
          </div>
          <div style="margin-top:10px;"><label class="field-lbl">付款条款</label><input id="ct-terms" style="width:100%;" value="${WB.esc(p.payment_terms || "")}"></div>

          <h4 style="margin:16px 0 8px;">合同产品明细（${(p.items || []).length} 项）</h4>
          <div class="table-wrap">
            <table>
              <thead><tr><th>#</th><th>货号</th><th>品名/描述</th><th>颜色</th><th class="num">数量(PCS)</th><th class="num">单价</th><th class="money">小计</th></tr></thead>
              <tbody>${itemsRows || `<tr><td colspan="7" class="empty-box">未解析到产品明细行</td></tr>`}</tbody>
            </table>
          </div>
          <div class="row-flex" style="justify-content:flex-end;margin-top:16px;">
            <button class="btn ghost" onclick="WB.clearContractPreview()">清空</button>
            <button class="btn success lg" onclick="WB.confirmSingleContract()">确认建单并留底原件</button>
          </div>
        </div>
      `;
    }

    box.innerHTML = html;
    bindDropzone("ct-dz", (files) => WB.handleContractUpload(files[0]));
  }

  WB.handleContractUpload = async function (file) {
    if (!file) return;
    const fd = new FormData();
    fd.append("file", file);
    try {
      WB.toast("正在解析合同...");
      contractPreview = await WB.api("/api/import/contract/preview", { method: "POST", body: fd });
      WB.toast("合同解析完成", "ok");
      renderSingleContractTab();
    } catch (e) {
      WB.toast(e.message, "err");
    }
  };

  WB.clearContractPreview = function () {
    contractPreview = null;
    renderSingleContractTab();
  };

  WB.confirmSingleContract = async function () {
    if (!contractPreview) return;
    const p = contractPreview.parsed;
    try {
      const res = await WB.api("/api/import/contract/confirm", {
        method: "POST",
        json: {
          staging_rel: contractPreview.staging_rel,
          orig_name: contractPreview.orig_name,
          file_size: contractPreview.file_size,
          sha256: contractPreview.sha256,
          order_no: document.getElementById("ct-no").value.trim(),
          internal_no: document.getElementById("ct-internal").value.trim(),
          supplier_name: document.getElementById("ct-sup").value.trim(),
          supplier_contact: p.supplier_contact || "",
          supplier_phone: p.supplier_phone || "",
          buyer_company: p.buyer_company || "",
          customer_name: document.getElementById("ct-cust").value.trim(),
          currency: p.currency || "CNY",
          total_amount: Number(document.getElementById("ct-amt").value || 0),
          deposit_ratio: p.deposit_ratio || 0,
          payment_terms: document.getElementById("ct-terms").value.trim(),
          has_deposit: document.getElementById("ct-has-dep").checked,
          sign_date: document.getElementById("ct-sign").value,
          delivery_deadline: document.getElementById("ct-dl").value,
          initial_status: document.getElementById("ct-init-st").value,
          overwrite_existing: Boolean(document.getElementById("ct-overwrite")?.checked),
          items: p.items || [],
        },
      });
      WB.toast(`订单 ${res.order_no} 入库成功！`, "ok");
      contractPreview = null;
      WB.openOrder(res.order_id);
    } catch (e) {
      WB.toast(e.message, "err");
    }
  };

  // ---------------- 3. 批量合同导入（二十几单一次性导入） ----------------
  function renderBatchContractTab() {
    const box = document.getElementById("import-body");
    let html = `
      <div class="card">
        <div class="card-head"><h3>批量上传采购合同 / PI（支持多选 20+ 份一次性解析）</h3></div>
        <div class="dropzone" id="bct-dz" onclick="document.getElementById('bct-files').click()">
          <div class="dz-title">点击多选或拖拽多份采购合同到此处</div>
          <div class="dz-sub">批量识别单号、工厂、总金额、交期与产品明细，支持逐行核对与一键全部入库</div>
          <input id="bct-files" type="file" multiple accept=".xls,.xlsx,.xlsm,.pdf" style="display:none;" onchange="WB.handleBatchContracts(this.files)">
        </div>
      </div>
    `;

    if (batchContracts.length) {
      const stateOpts = (WB.state.meta.states || [])
        .map((s) => `<option value="${s.key}">${WB.esc(s.label)}</option>`)
        .join("");

      html += `
        <div class="card">
          <div class="card-head">
            <h3>待入库合同队列（共 ${batchContracts.length} 份）</h3>
            <div class="row-flex">
              <button class="btn ghost sm" onclick="WB.clearBatchContracts()">清空列表</button>
              <button class="btn success" onclick="WB.confirmBatchContracts()">一键全部入库</button>
            </div>
          </div>
          <div class="table-wrap">
            <table>
              <thead><tr><th>入库</th><th>文件名</th><th>合同号</th><th>内部单号</th><th>工厂</th><th>金额</th><th>交期</th><th>初始阶段</th><th>明细</th><th>状态</th></tr></thead>
              <tbody>
                ${batchContracts
                  .map((it, idx) => {
                    if (!it.ok) {
                      return `<tr><td>-</td><td>${WB.esc(it.orig_name)}</td><td colspan="8" style="color:var(--red);">解析失败：${WB.esc(it.error)}</td></tr>`;
                    }
                    const p = it.parsed;
                    return `<tr data-bidx="${idx}">
                      <td><input type="checkbox" class="bc-sel" data-idx="${idx}" checked></td>
                      <td style="max-width:150px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${WB.esc(it.orig_name)}</td>
                      <td><input class="bc-no" data-idx="${idx}" value="${WB.esc(p.order_no)}" style="width:120px;padding:4px 7px;"></td>
                      <td><input class="bc-int" data-idx="${idx}" value="${WB.esc(p.internal_no || "")}" placeholder="可选" style="width:110px;padding:4px 7px;"></td>
                      <td><input class="bc-sup" data-idx="${idx}" value="${WB.esc(p.supplier_name || "")}" style="width:150px;padding:4px 7px;"></td>
                      <td><input class="bc-amt" data-idx="${idx}" type="number" step="0.01" value="${Number(p.total_amount || 0)}" style="width:100px;padding:4px 7px;"></td>
                      <td><input class="bc-dl" data-idx="${idx}" type="date" value="${WB.esc(p.delivery_deadline || "")}" style="padding:4px 6px;"></td>
                      <td><select class="bc-st" data-idx="${idx}" style="padding:4px 6px;">${stateOpts}</select></td>
                      <td class="num">${(p.items || []).length}行</td>
                      <td>${it.existing_order ? `<label style="font-size:11.5px;color:var(--amber);"><input type="checkbox" class="bc-ov" data-idx="${idx}"> 覆盖已存在</label>` : `<span class="pill st-green">新订单</span>`}</td>
                    </tr>`;
                  })
                  .join("")}
              </tbody>
            </table>
          </div>
        </div>
      `;
    }
    box.innerHTML = html;
    bindDropzone("bct-dz", (files) => WB.handleBatchContracts(files));
  }

  WB.handleBatchContracts = async function (fileList) {
    if (!fileList || !fileList.length) return;
    const fd = new FormData();
    for (const f of fileList) fd.append("files", f);
    try {
      WB.toast(`正在批量解析 ${fileList.length} 份文件...`);
      const res = await WB.api("/api/import/contract/batch-preview", { method: "POST", body: fd });
      batchContracts = res.items || [];
      WB.toast("批量解析完成", "ok");
      renderBatchContractTab();
    } catch (e) {
      WB.toast(e.message, "err");
    }
  };

  WB.clearBatchContracts = function () {
    batchContracts = [];
    renderBatchContractTab();
  };

  WB.confirmBatchContracts = async function () {
    const payload = [];
    document.querySelectorAll(".bc-sel:checked").forEach((cb) => {
      const idx = Number(cb.dataset.idx);
      const it = batchContracts[idx];
      if (!it || !it.ok) return;
      const p = it.parsed;
      payload.push({
        staging_rel: it.staging_rel,
        orig_name: it.orig_name,
        file_size: it.file_size,
        sha256: it.sha256,
        order_no: document.querySelector(`.bc-no[data-idx="${idx}"]`).value.trim(),
        internal_no: document.querySelector(`.bc-int[data-idx="${idx}"]`).value.trim(),
        supplier_name: document.querySelector(`.bc-sup[data-idx="${idx}"]`).value.trim(),
        supplier_contact: p.supplier_contact || "",
        supplier_phone: p.supplier_phone || "",
        buyer_company: p.buyer_company || "",
        currency: p.currency || "CNY",
        total_amount: Number(document.querySelector(`.bc-amt[data-idx="${idx}"]`).value || 0),
        deposit_ratio: p.deposit_ratio || 0,
        payment_terms: p.payment_terms || "",
        has_deposit: Boolean(p.has_deposit),
        sign_date: p.sign_date || "",
        delivery_deadline: document.querySelector(`.bc-dl[data-idx="${idx}"]`).value,
        initial_status: document.querySelector(`.bc-st[data-idx="${idx}"]`).value,
        overwrite_existing: Boolean(document.querySelector(`.bc-ov[data-idx="${idx}"]`)?.checked),
        items: p.items || [],
      });
    });
    if (!payload.length) return WB.toast("请至少勾选 1 份合同", "err");
    try {
      const res = await WB.api("/api/import/contract/batch-confirm", { method: "POST", json: payload });
      WB.toast(`成功入库 ${res.saved.length} 单` + (res.errors.length ? `，失败 ${res.errors.length} 单` : ""), res.errors.length ? "err" : "ok");
      if (!res.errors.length) {
        batchContracts = [];
        WB.nav("orders");
      }
    } catch (e) {
      WB.toast(e.message, "err");
    }
  };

  function bindDropzone(id, onDropFiles) {
    const el = document.getElementById(id);
    if (!el) return;
    el.addEventListener("dragover", (e) => { e.preventDefault(); el.classList.add("drag"); });
    el.addEventListener("dragleave", () => el.classList.remove("drag"));
    el.addEventListener("drop", (e) => {
      e.preventDefault();
      el.classList.remove("drag");
      if (e.dataTransfer.files?.length) onDropFiles(e.dataTransfer.files);
    });
  }
})(window.WB);
