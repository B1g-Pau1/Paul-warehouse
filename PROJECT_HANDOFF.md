# 恩顿采购跟单工作台 · 跨电脑交接文档（Antigravity必读）

> 本文档用于在另一台电脑打开 Antigravity 时，10 秒内恢复全部业务需求、架构设计、已踩坑点与协作发版流程。新开对话时直接输入：「先读 `PROJECT_HANDOFF.md`，然后继续迭代」。

---

## 1. 项目定位与模块范围（已定稿）

- **系统名称**：`恩顿采购跟单工作台`（默认名称，可在设置页修改；**严禁出现 `WiseGrand` 字样**）。
- **核心定位**：跨境电商公司采购跟单工作台——**记录所有上传材料，展现每张订单所处流程阶段**，服务跟单与运营。
- **已落地的 6 大模块**：
  1. **首页总览 & 待办提醒**：9 态进度分布、逾期/7日临期预警、按高/中/低紧急程度分级的待办清单。
  2. **统一导入中心**：采购合同单份精校 & 批量导入（适合存量批量入库）；多格式出货装箱单智能识别 + 可视化列映射微调 + 一键存为工厂模板 + SHA256 文件防重。
  3. **订单 9 态全流程 & 12 类留底文件**：
     - 9 个状态：`ordering(下单中)` → `deposit(定金水单，无定金单可跳过)` → `producing(生产中，上传回签件)` → `ready(已完货，按交期·可改期留痕)` → `inspecting(验货)` → `shipped(出货，传装箱单+填出货时间)` → `domestic_transit(国内在途，报关单前)` → `intl_transit(国外在途，上传报关单)` → `received(已收货，海外仓进仓单)`。
     - 12 类留底材料支持在线图片灯箱/PDF 内嵌预览与下载；支持**双编号自动匹配**（采购合同号 `order_no` ↔ 装箱行内部单号 `internal_no`，如 `ETE2623-JX` ↔ `DP26OMN014`）。
  4. **独立财务核销 & 供应商轻量台账**：只算货款应付未付余额；出货后杂费（`extra_fee`）单独记账不计入货款；按工厂与按订单对账，显示名下所有在制合同。
  5. **验货中心 & 展会名片↔目录册匹配**：验货照片自动关联合同产品明细与彩盒/外箱文件（厂版直发可无包材）生成简报供人工审核；展会批量传名片/摊位图与 PDF/Excel 目录册，识别工厂配对并支持一键转入供应商库。
  6. **全站悬浮 AI 秘书 & 三级权限**：`admin / editor / viewer`（本人编辑、同事默认只读）；设置页内置 **Google Gemini / DeepSeek / 通义千问 / 智谱 GLM / OpenAI / 本地 Ollama** 预设与连通性测试；未填 Key 前本地增强引擎全功能可用，填 Key 后解锁 AI 解析/识图/自由问答。
- **明确不做的旧模块**：产前样、拼柜计算、独立物流节点、供应商联网画像、项目开发 PPT、周期性周报、开发产品库（含 SKU 曲线）。

---

## 2. 表格解析引擎关键规则与已踩坑点（严禁破坏）

1. **采购合同解析（`app/parsers/contract.py`）**：
   - 兼容传统 `.xls`（`xlrd`）、`.xlsx`（`openpyxl`）、扁平 PI 表及 `.pdf`。
   - **单价表头变体**：必须同时识别 `含税运 单价（个）`、`含税运 价格`、`含税\n价格`、`单价`、`采购价`（排除 `总价`/`金额`/`套`）。
   - **数量表头变体**：必须同时识别 `数量`、`pcs`、以及直接写计量单位的列（`盒 / 个 / 件 / 支 / 套 / 瓶...`），并结合父分组 `订单` 兜底；支持 `数量 × 单价 = 金额` 数学交叉反算。
   - **品名与付款条款**：独立 `品名` 列优先，其次从描述提 `品名：`/`产品名称：`；付款条款必须优先匹配完整长句（`>=8` 字符），跳过小计区仅两字的 `订金`/`尾款` 标签。
2. **出货装箱单解析（`app/parsers/packing.py`）**：
   - 支持 1～3 行复合表头、同 Sheet 多段堆叠（如底层/上层）、文本箱规（`47×32×22`）、合并 3 列外箱尺寸、左侧主表右侧附表截断、过滤空模板与全 0 SUM 汇总行。
   - 严禁让 `产品包装尺寸` / `内盒尺寸` 抢占外箱尺寸 `l_cm/w_cm/h_cm`。
3. **打包与导入防踩坑（`app/parsers/grid_reader.py`）**：
   - `openpyxl`、`xlrd`、`pypdf` 必须在模块顶层显式导入，并在 `.xls` 读取后调用 `wb.release_resources()`。

---

## 3. 代码结构与数据库索引

- `app/config.py`：路径解析（支持 `WORKBENCH_DATA_DIR`、`WORKBENCH_UPLOADS_DIR`、`WORKBENCH_PORT`）。
- `app/db.py`：SQLite WAL 模式，16 张表（`settings`, `users`, `suppliers`, `orders`, `order_timeline`, `order_files`, `contract_items`, `packing_batches`, `packing_items`, `payments`, `inspections`, `exhibition_batches`, `exhibition_catalogs`, `exhibition_cards`, `todos`, `parse_templates`）。
- `app/auth.py` / `app/llm_client.py` / `app/main.py`：鉴权、多云端模型客户端、全部 REST API（含 `/api/version`）。
- `app/services/`：`status_engine.py`, `inspection_ai.py`, `exhibition_ai.py`, `secretary_ai.py`。
- `static/`：`index.html`, `style.css`, `js/{api,views_dashboard,views_import,views_orders,views_finance_suppliers,views_inspection_exhibition,views_settings_ai}.js`。
- `desktop/`：`auto_updater_tray.py`（自动拉取 Git 热更新托盘运行器）、`launcher.py`（单文件 exe 入口）、`make_icon.py`。
- `tests/test_parsers_and_api.py`：真实样本只读解析 + 全链路 API 集成测试。

---

## 4. 双电脑协作与实时自动更新规范

1. **业务数据严格隔离**：`data/`（SQLite 数据库）与 `uploads/`（留底原件）在 `.gitignore` 中被永久忽略，**绝不可提交到 Git**；公司电脑作为数据主节点（配合 Tailscale 让开发电脑和手机也能访问同一份数据）。
2. **开发电脑发版流程（你切换后的电脑）**：
   - 首次：`git clone <私有库地址>` → 创建 `.venv` 并 `pip install -r requirements-dev.txt` → 用 Antigravity 打开该目录。
   - 每次改完代码：运行 `.venv\Scripts\python.exe -m pytest tests/test_parsers_and_api.py -v` 全绿 → 运行 `一键发版.ps1`（或让 Antigravity `git commit && git push`）。
3. **公司电脑实时生效**：公司电脑运行的 `启动工作台.vbs`（`desktop/auto_updater_tray.py`）每 30 秒自动检测远端新提交，自动 `git pull --ff-only` 并热重启 `uvicorn` 服务，刷新浏览器即变最新版。
