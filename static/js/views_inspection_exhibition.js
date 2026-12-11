// 验货中心（验货照 + 彩盒/外箱核对 + AI简报 + 终审） & 展会模块（名片↔目录册匹配）
(function (WB) {
  // ---------------- 验货中心 ----------------
  WB.renderInspections = async function (opts = {}) {
    const main = document.getElementById("main");
    main.innerHTML = `<div class="empty-box">正在加载验货中心...</div>`;
    try {
      const [insps, orders] = await Promise.all([WB.api("/api/inspections"), WB.api("/api/orders")]);
      const today = new Date().toISOString().slice(0, 10);
      const ordOpts = orders
        .map(
          (o) => `<option value="${o.id}" ${String(opts.preselectOrderId || "") === String(o.id) ? "selected" : ""}>${WB.esc(o.order_no)} · ${WB.esc(o.supplier_name || "-")}</option>`
        )
        .join("");

      const createCard = WB.canEdit()
        ? `<div class="card">
            <div class="card-head">
              <h3>发起验货核对（照片 ↔ 采购合同 + 彩盒/外箱文件）</h3>
              <span class="muted" style="font-size:12px;">厂版直发无彩盒/外箱文件可留空</span>
            </div>
            <div class="grid-3">
              <div><label class="field-lbl">选择订单 *</label><select id="in-ord" style="width:100%;">${ordOpts || '<option value="">请先导入订单</option>'}</select></div>
              <div><label class="field-lbl">验货人</label><input id="in-user" style="width:100%;" value="${WB.esc(WB.state.user?.display_name || "")}"></div>
              <div><label class="field-lbl">验货日期</label><input id="in-date" type="date" style="width:100%;" value="${today}"></div>
            </div>
            <div class="grid-2" style="margin-top:10px;">
              <div>
                <label class="field-lbl">上传验货照片（支持多选）</label>
                <input id="in-photos" type="file" multiple accept="image/*" style="width:100%;">
              </div>
              <div>
                <label class="field-lbl">上传彩盒 / 外箱文件（可选，如之前已留底将自动关联）</label>
                <input id="in-pkg" type="file" multiple accept="image/*,.pdf,.ai,.cdr,.xlsx" style="width:100%;">
              </div>
            </div>
            <div class="row-flex" style="justify-content:flex-end;margin-top:14px;">
              <button class="btn primary" onclick="WB.submitInspection()" ${orders.length ? "" : "disabled"}>🔍 生成验货核对简报</button>
            </div>
          </div>`
        : "";

      const listHtml = insps.length
        ? insps
            .map((ins) => {
              const badge =
                ins.review_status === "approved"
                  ? '<span class="pill st-green">审核通过</span>'
                  : ins.review_status === "rejected"
                  ? '<span class="pill st-red">退回整改</span>'
                  : '<span class="pill st-amber">待人工终审</span>';
              const thumbs = (ins.photos || [])
                .map(
                  (p) => `<img src="${WB.fileUrl(p.id)}" title="${WB.esc(p.orig_name)}" onclick="WB.previewUrl(WB.fileUrl(${p.id}), '${WB.esc(p.orig_name)}', WB.fileUrl(${p.id}, true))">`
                )
                .join("");
              const pkgBtns = (ins.packaging_files || [])
                .map(
                  (p) => `<button class="btn ghost xs" onclick="WB.previewUrl(WB.fileUrl(${p.id}), '${WB.esc(p.orig_name)}', WB.fileUrl(${p.id}, true))">📦 ${WB.esc(p.orig_name)}</button>`
                )
                .join("");
              const checksHtml = (ins.checklist || [])
                .map(
                  (c, idx) => `<label class="row-flex" style="padding:5px 0;border-bottom:1px solid #f1f5f9;">
                    <input type="checkbox" class="chk-${ins.id}" data-idx="${idx}" ${c.checked ? "checked" : ""} ${WB.canEdit() ? "" : "disabled"}>
                    <span><strong>${WB.esc(c.item)}</strong> <span class="muted" style="font-size:12px;">(${WB.esc(c.expected)})</span></span>
                  </label>`
                )
                .join("");

              return `
                <div class="card">
                  <div class="card-head">
                    <div>
                      <div class="row-flex">
                        <strong>验货单 #${ins.id}</strong>
                        <a href="javascript:void(0)" onclick="WB.openOrder(${ins.order_id})" style="color:var(--primary);font-weight:700;">${WB.esc(ins.order_no)}</a>
                        <span class="muted">${WB.esc(ins.supplier_name || "")}</span>
                        ${badge}
                      </div>
                      <div class="muted" style="font-size:12px;margin-top:2px;">验货日期：${WB.esc(ins.inspect_date)} · 验货人：${WB.esc(ins.inspector || "-")}</div>
                    </div>
                    ${
                      WB.canEdit()
                        ? `<div class="row-flex">
                            <button class="btn success sm" onclick="WB.reviewInspection(${ins.id}, 'approved')">✓ 审核通过</button>
                            <button class="btn danger sm" onclick="WB.reviewInspection(${ins.id}, 'rejected')">✗ 退回整改</button>
                          </div>`
                        : ""
                    }
                  </div>
                  ${thumbs ? `<div class="mini-thumbs" style="margin-bottom:10px;">${thumbs}</div>` : ""}
                  ${pkgBtns ? `<div class="row-flex" style="margin-bottom:10px;"><span class="muted" style="font-size:12px;">核对包材：</span>${pkgBtns}</div>` : ""}
                  <div class="grid-2">
                    <div style="background:#f8fafc;border:1px solid var(--border);border-radius:10px;padding:12px 14px;">
                      <div style="font-weight:700;font-size:13px;margin-bottom:6px;">验货简报</div>
                      ${WB.renderMd(ins.ai_report_md)}
                    </div>
                    <div style="background:#fff;border:1px solid var(--border);border-radius:10px;padding:12px 14px;">
                      <div style="font-weight:700;font-size:13px;margin-bottom:6px;">人工核对项</div>
                      ${checksHtml}
                      <label class="field-lbl" style="margin-top:10px;">审核批注</label>
                      <input id="rev-note-${ins.id}" style="width:100%;" value="${WB.esc(ins.review_note || "")}" placeholder="填写验货结论或整改意见..." ${WB.canEdit() ? "" : "disabled"}>
                    </div>
                  </div>
                </div>`;
            })
            .join("")
        : `<div class="card empty-box">暂无验货记录</div>`;

      main.innerHTML = `
        <div class="page-head">
          <div>
            <div class="page-title">验货中心</div>
            <div class="page-sub">对照采购合同与彩盒/外箱文件核对验货照片，输出简报供你最终审核</div>
          </div>
        </div>
        ${createCard}
        ${listHtml}
      `;
    } catch (e) {
      main.innerHTML = `<div class="banner danger">加载验货中心失败：${WB.esc(e.message)}</div>`;
    }
  };

  WB.submitInspection = async function () {
    const oid = document.getElementById("in-ord")?.value;
    if (!oid) return WB.toast("请先选择订单", "err");
    const fd = new FormData();
    fd.append("order_id", oid);
    fd.append("inspector", document.getElementById("in-user").value.trim());
    fd.append("inspect_date", document.getElementById("in-date").value);
    for (const f of document.getElementById("in-photos").files) fd.append("photos", f);
    for (const f of document.getElementById("in-pkg").files) fd.append("packaging_files", f);
    try {
      WB.toast("正在生成验货核对简报...");
      await WB.api("/api/inspections/create", { method: "POST", body: fd });
      WB.toast("验货简报已生成", "ok");
      WB.renderInspections();
    } catch (e) {
      WB.toast(e.message, "err");
    }
  };

  WB.reviewInspection = async function (inspId, st) {
    const note = document.getElementById(`rev-note-${inspId}`)?.value.trim() || "";
    const checks = [];
    document.querySelectorAll(`.chk-${inspId}`).forEach((cb) => {
      const txt = cb.parentElement.querySelector("strong")?.textContent || "";
      const exp = cb.parentElement.querySelector(".muted")?.textContent.replace(/^\(|\)$/g, "") || "";
      checks.push({ item: txt, expected: exp, checked: cb.checked, status: cb.checked ? "已核" : "待核对" });
    });
    try {
      await WB.api(`/api/inspections/${inspId}/review`, {
        method: "PATCH",
        json: { review_status: st, review_note: note, checklist: checks },
      });
      WB.toast(st === "approved" ? "已审核通过" : "已退回整改", "ok");
      WB.renderInspections();
    } catch (e) {
      WB.toast(e.message, "err");
    }
  };

  // ---------------- 展会模块（名片+摊位图 ↔ 目录册匹配） ----------------
  let activeBatchId = null;

  WB.renderExhibitions = async function () {
    const main = document.getElementById("main");
    main.innerHTML = `<div class="empty-box">正在加载展会模块...</div>`;
    try {
      const batches = await WB.api("/api/exhibitions");
      if (!activeBatchId && batches.length) activeBatchId = batches[0].id;
      let detail = null;
      if (activeBatchId) {
        try { detail = await WB.api(`/api/exhibitions/batches/${activeBatchId}`); } catch (_) { activeBatchId = null; }
      }

      const batchBtns = batches
        .map(
          (b) => `<button class="btn ${String(activeBatchId) === String(b.id) ? "primary" : "ghost"} sm" onclick="WB.selectExhibitionBatch(${b.id})">${WB.esc(b.name)} (${b.card_count}图/${b.catalog_count}册)</button>`
        )
        .join("");

      let bodyHtml = "";
      if (detail) {
        const catalogs = detail.catalogs || [];
        const catMap = Object.fromEntries(catalogs.map((c) => [c.id, c]));
        const cardsHtml = detail.cards.length
          ? `<div class="card-grid">${detail.cards
              .map((c) => {
                const catOpts = `<option value="">-- 未关联目录册 --</option>` + catalogs.map((cat) => `<option value="${cat.id}" ${c.matched_catalog_id === cat.id ? "selected" : ""}>${WB.esc(cat.orig_name)}</option>`).join("");
                const matchedCat = c.matched_catalog_id ? catMap[c.matched_catalog_id] : null;
                return `
                  <div class="card" style="margin:0;padding:14px;">
                    <img class="thumb-img" src="${WB.rawFileUrl(c.rel_path)}" onclick="WB.previewUrl(WB.rawFileUrl('${WB.esc(c.rel_path)}'), '${WB.esc(c.orig_name)}', WB.rawFileUrl('${WB.esc(c.rel_path)}', true))">
                    <div class="row-flex" style="justify-content:space-between;margin:8px 0 6px;">
                      <span class="muted" style="font-size:11.5px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;max-width:170px;">${WB.esc(c.orig_name)}</span>
                      ${c.supplier_id ? `<span class="pill st-green">已入供应商库</span>` : c.match_confidence > 0 ? `<span class="pill st-blue">匹配度 ${Math.round(c.match_confidence * 100)}%</span>` : `<span class="pill st-gray">待匹配</span>`}
                    </div>
                    <input id="ec-fac-${c.id}" style="width:100%;margin-bottom:6px;" placeholder="识别/填写工厂名称" value="${WB.esc(c.factory_name || "")}" ${WB.canEdit() ? "" : "disabled"}>
                    <div class="grid-2" style="gap:6px;margin-bottom:6px;">
                      <input id="ec-ct-${c.id}" placeholder="联系人" value="${WB.esc(c.contact_name || "")}" ${WB.canEdit() ? "" : "disabled"}>
                      <input id="ec-ph-${c.id}" placeholder="电话/微信" value="${WB.esc(c.contact_phone || "")}" ${WB.canEdit() ? "" : "disabled"}>
                    </div>
                    <input id="ec-prod-${c.id}" style="width:100%;margin-bottom:6px;" placeholder="主营产品 / 摊位号" value="${WB.esc(c.products || "")}" ${WB.canEdit() ? "" : "disabled"}>
                    <label style="font-size:11.5px;color:var(--muted);">对应目录册${c.match_reason ? " · " + WB.esc(c.match_reason) : ""}</label>
                    <div class="row-flex" style="gap:6px;margin-top:3px;">
                      <select id="ec-cat-${c.id}" style="flex:1;min-width:0;" ${WB.canEdit() ? "" : "disabled"}>${catOpts}</select>
                      ${matchedCat ? `<button class="btn ghost xs" onclick="WB.previewUrl(WB.rawFileUrl('${WB.esc(matchedCat.rel_path)}'), '${WB.esc(matchedCat.orig_name)}', WB.rawFileUrl('${WB.esc(matchedCat.rel_path)}', true))">看画册</button>` : ""}
                    </div>
                    ${
                      WB.canEdit()
                        ? `<div class="row-flex" style="justify-content:space-between;margin-top:10px;">
                            <button class="btn ghost sm" onclick="WB.saveExCard(${c.id})">保存修正</button>
                            <button class="btn primary sm" onclick="WB.cardToSupplier(${c.id})">${c.supplier_id ? "更新供应商" : "录入供应商库"}</button>
                          </div>`
                        : ""
                    }
                  </div>`;
              })
              .join("")}</div>`
          : `<div class="empty-box">当前批次暂未上传名片/摊位照片</div>`;

        bodyHtml = `
          ${
            WB.canEdit()
              ? `<div class="card">
                  <div class="card-head">
                    <h3>批量上传展会资料 · ${WB.esc(detail.batch.name)}</h3>
                    <button class="btn ghost sm" onclick="WB.reanalyzeExhibition(${detail.batch.id})">✨ 重新智能识别匹配</button>
                  </div>
                  <div class="grid-2">
                    <div>
                      <label class="field-lbl">1. 批量上传名片与摊位照片（图片文件夹多选）</label>
                      <input id="ex-cards" type="file" multiple accept="image/*" style="width:100%;">
                    </div>
                    <div>
                      <label class="field-lbl">2. 批量上传工厂目录册（PDF / Excel 多选）</label>
                      <input id="ex-cats" type="file" multiple accept=".pdf,.xls,.xlsx,.xlsm" style="width:100%;">
                    </div>
                  </div>
                  <div class="row-flex" style="justify-content:flex-end;margin-top:12px;">
                    <button class="btn primary" onclick="WB.uploadExhibition(${detail.batch.id})">上传并自动匹配名片 ↔ 目录册</button>
                  </div>
                </div>`
              : ""
          }
          <div class="card">
            <div class="card-head">
              <h3>名片 / 摊位 ↔ 目录册配对结果（${detail.cards.length} 张照片 · ${catalogs.length} 份目录册）</h3>
            </div>
            ${cardsHtml}
          </div>
        `;
      } else {
        bodyHtml = `<div class="card empty-box">还没有展会批次，点击右上角「+ 新建展会批次」开始整理逛展名片与画册吧！</div>`;
      }

      main.innerHTML = `
        <div class="page-head">
          <div>
            <div class="page-title">展会名片与目录册匹配</div>
            <div class="page-sub">批量导入名片/摊位合影与 PDF/Excel 目录册，智能识别工厂并建立一一对应</div>
          </div>
          ${WB.canEdit() ? `<button class="btn primary" onclick="WB.openNewExhibitionModal()">+ 新建展会批次</button>` : ""}
        </div>
        ${batches.length ? `<div class="row-flex" style="margin-bottom:14px;">${batchBtns}</div>` : ""}
        ${bodyHtml}
      `;
    } catch (e) {
      main.innerHTML = `<div class="banner danger">加载展会模块失败：${WB.esc(e.message)}</div>`;
    }
  };

  WB.selectExhibitionBatch = function (bid) {
    activeBatchId = bid;
    WB.renderExhibitions();
  };

  WB.openNewExhibitionModal = function () {
    const today = new Date().toISOString().slice(0, 10);
    WB.openModal(`
      <h3>新建展会批次</h3>
      <label>展会名称 *</label><input id="eb-name" placeholder="例如：2026 广交会灯具采购">
      <div class="grid-2">
        <div><label>日期</label><input id="eb-date" type="date" value="${today}"></div>
        <div><label>地点</label><input id="eb-loc" placeholder="广州 / 义乌 / 上海"></div>
      </div>
      <div class="acts">
        <button class="btn ghost" onclick="WB.closeModal()">取消</button>
        <button class="btn primary" onclick="WB.saveNewExhibitionBatch()">创建</button>
      </div>
    `);
  };

  WB.saveNewExhibitionBatch = async function () {
    const name = document.getElementById("eb-name").value.trim();
    if (!name) return WB.toast("请填写展会名称", "err");
    const fd = new FormData();
    fd.append("name", name);
    fd.append("event_date", document.getElementById("eb-date").value);
    fd.append("location", document.getElementById("eb-loc").value.trim());
    try {
      const res = await WB.api("/api/exhibitions/batches", { method: "POST", body: fd });
      activeBatchId = res.id;
      WB.closeModal();
      WB.toast("已创建展会批次", "ok");
      WB.renderExhibitions();
    } catch (e) {
      WB.toast(e.message, "err");
    }
  };

  WB.uploadExhibition = async function (bid) {
    const cards = document.getElementById("ex-cards").files;
    const cats = document.getElementById("ex-cats").files;
    if (!cards.length && !cats.length) return WB.toast("请至少选择名片图片或目录册文件", "err");
    const fd = new FormData();
    for (const f of cards) fd.append("card_images", f);
    for (const f of cats) fd.append("catalogs", f);
    fd.append("auto_analyze", "1");
    try {
      WB.toast("正在上传并识别匹配...");
      const res = await WB.api(`/api/exhibitions/batches/${bid}/upload`, { method: "POST", body: fd });
      WB.toast(`上传完成（新增图片 ${res.added_cards}，目录册 ${res.added_catalogs}）`, "ok");
      WB.renderExhibitions();
    } catch (e) {
      WB.toast(e.message, "err");
    }
  };

  WB.reanalyzeExhibition = async function (bid) {
    try {
      WB.toast("正在重新识别匹配...");
      const res = await WB.api(`/api/exhibitions/batches/${bid}/analyze`, { method: "POST" });
      WB.toast(`匹配完成：${res.matched_count}/${res.total_cards} 张已配对`, "ok");
      WB.renderExhibitions();
    } catch (e) {
      WB.toast(e.message, "err");
    }
  };

  WB.saveExCard = async function (cid) {
    const catVal = document.getElementById(`ec-cat-${cid}`).value;
    try {
      await WB.api(`/api/exhibitions/cards/${cid}`, {
        method: "PATCH",
        json: {
          factory_name: document.getElementById(`ec-fac-${cid}`).value.trim(),
          contact_name: document.getElementById(`ec-ct-${cid}`).value.trim(),
          contact_phone: document.getElementById(`ec-ph-${cid}`).value.trim(),
          products: document.getElementById(`ec-prod-${cid}`).value.trim(),
          matched_catalog_id: catVal ? Number(catVal) : null,
          confirmed: 1,
        },
      });
      WB.toast("已保存修正", "ok");
    } catch (e) {
      WB.toast(e.message, "err");
    }
  };

  WB.cardToSupplier = async function (cid) {
    await WB.saveExCard(cid);
    try {
      await WB.api(`/api/exhibitions/cards/${cid}/to-supplier`, { method: "POST" });
      WB.toast("已录入供应商台账", "ok");
      WB.renderExhibitions();
    } catch (e) {
      WB.toast(e.message, "err");
    }
  };
})(window.WB);
