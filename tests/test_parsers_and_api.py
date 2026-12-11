# -*- coding: utf-8 -*-
"""真实样本只读解析测试 + 全链路 FastAPI 集成测试。"""
from __future__ import annotations

import io
import os
import sys
from pathlib import Path

import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.parsers import parse_contract, parse_packing


# ---------------- 1. 桌面真实样本只读解析测试 ----------------

def test_real_contract_ete2623():
    p = Path(r"C:\Users\Administrator\Desktop\ETE2623-JX.xls")
    if not p.exists():
        pytest.skip("样本文件不存在")
    res = parse_contract(p)
    assert res["order_no"] == "ETE2623-JX"
    assert "临海市锦夕灯饰" in res["supplier_name"]
    assert res["total_amount"] == 15000.0
    assert res["delivery_deadline"] == "2027-03-01"
    assert len(res["items"]) == 1
    assert res["items"][0]["sku_code"] == "PX-S2623"
    assert res["items"][0]["qty_pcs"] == 2500.0


def test_real_pi_dp26omn024():
    p = Path(r"C:\Users\Administrator\Desktop\DP26OMN024 激光灯PI xlsx(1).xlsx")
    if not p.exists():
        pytest.skip("样本文件不存在")
    res = parse_contract(p)
    assert res["order_no"] == "DP26OMN024"
    assert res["total_amount"] == 179850.0
    assert len(res["items"]) == 7
    assert res["items"][0]["sku_code"] == "OM-K01"


def test_contract_variants_zanguang_and_stored(tmp_path: Path):
    import openpyxl

    # 1) 还原 ETE2620-ZG 结构（独立品名列 + 数量列写"盒" + 单价写"含税\n价格" + 小计区"订金"干扰）
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "采购单"
    ws.append(["", "宁波恩顿进出口有限公司"])
    ws.append(["", "浙江省宁波市鄞州区金源路 628 号慕尚大厦 501 室"])
    ws.append(["", "采购合同书"])
    ws.append(["", "TO：赞光科技", "", "", "", "", "", "", "", "", "合同号：", "ETE2620-ZG", "供应商编号：", "ESP0101"])
    ws.append(["", "联系人：陈雪娇 aimeishu-chengzi@zaneray.cn", "", "", "", "", "", "", "", "", "DATE：", "2026-12-11"])
    ws.append(["", "1、需方向供方订购以下产品"])
    ws.append(["", "基础信息", "", "", "", "", "", "订单", "", "", "金额", "", "samples", "remark"])
    ws.append(["", "图片", "产品编号", "条码", "品名", "颜色", "产品性能描述", "箱率", "盒", "箱数", "含税\n价格", "人民币总价", "样品", "备注"])
    ws.append([])
    ws.append([1, "", "YL0501", "6976635059550", "30ml/瓶18色颜料套装", "哑光", "30ml/瓶18色颜料套装", 24, 2016, 84, "¥15.39", "￥31,026.24", 3, ""])
    ws.append([2, "", "YL0507", "6976635051040", "30ml/瓶12色颜料套装+2稀释液", "哑光", "30ml/瓶12色颜料套装+2稀释液", 24, 2016, 84, "¥11.70", "￥23,587.20", 3, ""])
    ws.append([3, "", "YL-07", "工厂条码", "6ml/支12色颜料套装", "主图", "6ml/支12色颜料套装", 150, 1500, 10, "¥3.50", "￥5,250.00", 3, ""])
    ws.append([4, "", "YL-08", "工厂条码", "6ml/支24色颜料套装", "主图", "6ml/支24色颜料套装", 48, 1008, 21, "¥7.00", "￥7,056.00", 3, ""])
    ws.append(["", "", "备注：", "1.具体包装要求详见后续包装资料"])
    ws.append(["", "", "", "", "", "", "", "", 6540, "", "", "￥66,919.44"])
    ws.append(["", "", "", "", "", "", "", "", "", "", "订金", "￥6,691.94"])
    ws.append(["", "", "", "", "", "", "", "", "", "", "尾款", "￥60,227.50"])
    ws.append(["", "1、合同总金额：", "￥66,919.44", "RMB66919.44"])
    ws.append(["", "2、交货时间、地点和费用负担：2026年10月10日前完成，相关费用由供方承担。"])
    ws.append(["", "3、采购金额、结算及付款方式： 10%订金，验货合格后且尾款出货后一个月见票付款。（开具13%增值税专用发票）"])

    zg_path = tmp_path / "ETE2620-ZG.xlsx"
    wb.save(zg_path)

    res = parse_contract(zg_path)
    assert res["order_no"] == "ETE2620-ZG"
    assert res["supplier_name"] == "赞光科技"
    assert res["supplier_contact"] == "陈雪娇"
    assert res["supplier_phone"] == "aimeishu-chengzi@zaneray.cn"
    assert res["total_amount"] == 66919.44
    assert res["delivery_deadline"] == "2026-10-10"
    assert res["deposit_ratio"] == 0.1
    assert "10%订金" in res["payment_terms"]
    assert [it["qty_pcs"] for it in res["items"]] == [2016.0, 2016.0, 1500.0, 1008.0]
    assert [it["unit_price"] for it in res["items"]] == [15.39, 11.7, 3.5, 7.0]
    assert [it["product_name"] for it in res["items"]] == [
        "30ml/瓶18色颜料套装",
        "30ml/瓶12色颜料套装+2稀释液",
        "6ml/支12色颜料套装",
        "6ml/支24色颜料套装",
    ]

    # 2) 验证 dist/uploads/contracts 中已有真实合同（若存在）
    contracts_dir = ROOT / "dist" / "uploads" / "contracts"
    if contracts_dir.exists():
        for f in contracts_dir.glob("*.xls*"):
            r = parse_contract(f)
            assert len(r["items"]) >= 1
            for it in r["items"]:
                assert it["qty_pcs"] > 0
                assert it["unit_price"] > 0
                assert it["line_amount"] > 0


@pytest.mark.parametrize(
    "path_str,min_rows,expected_ctns",
    [
        (r"C:\Users\Administrator\Desktop\恩顿出货装箱单\喷枪packing list.xls", 7, 31.0),
        (r"C:\Users\Administrator\Desktop\恩顿出货装箱单\户外电源 packing list.xls", 3, 200.0),
        (r"C:\Users\Administrator\Desktop\恩顿出货装箱单\挂钩packing list.xls", 2, 17.0),
        (r"C:\Users\Administrator\Desktop\恩顿出货装箱单\灯串装箱单.xlsx", 140, 12715.0),
        (r"C:\Users\Administrator\Desktop\恩顿出货装箱单\箱单202611.xlsx", 5, 584.0),
        (r"C:\Users\Administrator\Desktop\深度光科出货\10.30 最终出货清单.xlsx", 55, 3696.0),
        (r"C:\Users\Administrator\Desktop\深度光科出货\投光灯 25号出货计划.xlsx", 40, 9000.0),
        (r"C:\Users\Administrator\Desktop\深度光科出货\柜1.xlsx", 30, 2148.0),
        (r"C:\Users\Administrator\Desktop\深度光科出货\柜2.xlsx", 22, 3655.0),
        (r"C:\Users\Administrator\Desktop\深度光科出货\柜3.xlsx", 18, 4202.0),
        (r"C:\Users\Administrator\Desktop\深度光科出货\深度光科 库存清单.xlsx", 29, 6657.0),
        (r"C:\Users\Administrator\WorkBuddy\2026-12-08-09-56-56\workbench\uploads\packing\0c700634_恩顿 实际装箱单 TGHU6790609(2).xlsx", 5, 584.0),
        (r"C:\Users\Administrator\Desktop\巧阳出货模板.xlsx", 8, 27.0),
        (r"C:\Users\Administrator\Desktop\装箱单-深度光科-20261210.xlsx", 26, 6027.0),
    ],
)
def test_real_packing_formats(path_str: str, min_rows: int, expected_ctns: float):
    p = Path(path_str)
    if not p.exists():
        pytest.skip(f"样本文件不存在: {path_str}")
    res = parse_packing(p)
    assert res["summary"]["total_rows"] >= min_rows
    assert res["summary"]["total_ctns"] >= expected_ctns
    assert res["confidence"] >= 0.8


def test_real_empty_packing_template():
    p = Path(r"C:\Users\Administrator\Desktop\装箱单模版.xlsx")
    if not p.exists():
        pytest.skip("样本文件不存在")
    res = parse_packing(p)
    assert res["summary"]["total_rows"] == 0


# ---------------- 2. 全链路 API 集成测试（隔离临时目录） ----------------

@pytest.fixture()
def api_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    data_dir = tmp_path / "data"
    uploads_dir = tmp_path / "uploads"
    monkeypatch.setenv("WORKBENCH_DATA_DIR", str(data_dir))
    monkeypatch.setenv("WORKBENCH_UPLOADS_DIR", str(uploads_dir))

    import importlib
    import app.config as cfg
    import app.db as db_mod
    import app.main as main_mod

    importlib.reload(cfg)
    importlib.reload(db_mod)
    importlib.reload(main_mod)

    from fastapi.testclient import TestClient

    with TestClient(main_mod.app) as client:
        yield client


def _make_png_bytes() -> bytes:
    im = Image.new("RGB", (120, 80), (40, 120, 220))
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


def test_end_to_end_workbench_flow(api_client):
    # 1. 健康检查与登录
    h = api_client.get("/api/health")
    assert h.status_code == 200 and h.json()["app_title"] == "恩顿采购跟单工作台"

    lg = api_client.post("/api/auth/login", json={"username": "admin", "password": "admin123"})
    assert lg.status_code == 200
    token = lg.json()["token"]
    hdr = {"Authorization": f"Bearer {token}"}

    # 2. 创建只读同事账号并校验只读拦截
    cu = api_client.post(
        "/api/users",
        headers=hdr,
        json={"username": "colleague1", "display_name": "跟单只读", "password": "pass1234", "role": "viewer"},
    )
    assert cu.status_code == 200
    lg_v = api_client.post("/api/auth/login", json={"username": "colleague1", "password": "pass1234"})
    v_hdr = {"Authorization": f"Bearer {lg_v.json()['token']}"}
    assert api_client.post("/api/todos", headers=v_hdr, json={"title": "越权新建"}).status_code == 403

    # 3. 导入真实合同 ETE2623-JX.xls 并设置内部单号 DP26OMN014 测试双编号自动匹配
    contract_path = Path(r"C:\Users\Administrator\Desktop\ETE2623-JX.xls")
    assert contract_path.exists()
    with open(contract_path, "rb") as f:
        pv = api_client.post(
            "/api/import/contract/preview",
            headers=hdr,
            files={"file": ("ETE2623-JX.xls", f, "application/vnd.ms-excel")},
        )
    assert pv.status_code == 200
    pv_data = pv.json()
    parsed_c = pv_data["parsed"]
    cf = api_client.post(
        "/api/import/contract/confirm",
        headers=hdr,
        json={
            "staging_rel": pv_data["staging_rel"],
            "orig_name": pv_data["orig_name"],
            "file_size": pv_data["file_size"],
            "sha256": pv_data["sha256"],
            "order_no": parsed_c["order_no"],
            "internal_no": "DP26OMN014",
            "supplier_name": parsed_c["supplier_name"],
            "total_amount": parsed_c["total_amount"],
            "has_deposit": True,
            "delivery_deadline": parsed_c["delivery_deadline"],
            "items": parsed_c["items"],
        },
    )
    assert cf.status_code == 200
    order_id = cf.json()["order_id"]

    # 4. 登记定金水单 -> 自动推进至 deposit，再登记杂费
    pm1 = api_client.post(
        "/api/finance/payments",
        headers=hdr,
        data={"order_id": str(order_id), "pay_date": "2026-12-10", "amount": "4500", "category": "deposit"},
        files={"slip": ("deposit.png", _make_png_bytes(), "image/png")},
    )
    assert pm1.status_code == 200
    assert pm1.json()["finance"]["unpaid_goods"] == 10500.0

    pm2 = api_client.post(
        "/api/finance/payments",
        headers=hdr,
        data={"order_id": str(order_id), "pay_date": "2026-12-10", "amount": "320", "category": "extra_fee", "fee_label": "打托费"},
    )
    assert pm2.status_code == 200
    assert pm2.json()["finance"]["extra_fees"] == 320.0
    assert pm2.json()["finance"]["unpaid_goods"] == 10500.0  # 杂费不计入货款欠款

    # 5. 调整交期并校验时间线留痕
    up = api_client.patch(
        f"/api/orders/{order_id}",
        headers=hdr,
        json={"current_delivery_date": "2027-03-08", "delivery_change_reason": "模具微调顺延"},
    )
    assert up.status_code == 200

    # 6. 导入装箱单（灯串装箱单.xlsx），测试双编号自动归集 + 重复拦截 + 模板保存
    pk_path = Path(r"C:\Users\Administrator\Desktop\恩顿出货装箱单\灯串装箱单.xlsx")
    with open(pk_path, "rb") as f:
        pk_pv = api_client.post(
            "/api/import/packing/preview",
            headers=hdr,
            files={"file": ("灯串装箱单.xlsx", f, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        )
    assert pk_pv.status_code == 200
    pk_pv_j = pk_pv.json()
    remap_res = api_client.post(
        "/api/import/packing/remap",
        headers=hdr,
        json={
            "staging_rel": pk_pv_j["staging_rel"],
            "col_map": pk_pv_j["parsed"]["col_map"],
            "header_end_row": pk_pv_j["parsed"]["header_end_row"],
            "save_template_name": "灯串标准15列",
        },
    )
    assert remap_res.status_code == 200 and remap_res.json()["template_saved"] is True

    pk_cf = api_client.post(
        "/api/import/packing/confirm",
        headers=hdr,
        json={
            "staging_rel": pk_pv_j["staging_rel"],
            "orig_name": pk_pv_j["orig_name"],
            "file_size": pk_pv_j["file_size"],
            "sha256": pk_pv_j["sha256"],
            "batch_name": "测试灯串批次",
            "actual_ship_date": "2026-12-10",
            "items": pk_pv_j["parsed"]["items"],
        },
    )
    assert pk_cf.status_code == 200
    assert pk_cf.json()["matched_order_count"] == 1
    assert pk_cf.json()["linked_rows"] >= 1

    # 重复上传同一文件触发 409 防重拦截
    with open(pk_path, "rb") as f:
        pk_dup_pv = api_client.post(
            "/api/import/packing/preview",
            headers=hdr,
            files={"file": ("灯串装箱单.xlsx", f, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        ).json()
    assert pk_dup_pv["duplicate_batch"] is not None
    pk_dup_cf = api_client.post(
        "/api/import/packing/confirm",
        headers=hdr,
        json={
            "staging_rel": pk_dup_pv["staging_rel"],
            "orig_name": pk_dup_pv["orig_name"],
            "sha256": pk_dup_pv["sha256"],
            "items": pk_dup_pv["parsed"]["items"],
        },
    )
    assert pk_dup_cf.status_code == 409

    # 7. 验货生成简报与审核
    insp = api_client.post(
        "/api/inspections/create",
        headers=hdr,
        data={"order_id": str(order_id), "inspector": "Paul", "inspect_date": "2026-12-10"},
        files=[("photos", ("check1.png", _make_png_bytes(), "image/png"))],
    )
    assert insp.status_code == 200
    insp_id = insp.json()["id"]
    rev = api_client.patch(
        f"/api/inspections/{insp_id}/review",
        headers=hdr,
        json={"review_status": "approved", "review_note": "外观与数量核对无误"},
    )
    assert rev.status_code == 200

    # 8. 展会批次上传 + 匹配 + 转供应商
    eb = api_client.post("/api/exhibitions/batches", headers=hdr, data={"name": "2026广交会"})
    assert eb.status_code == 200
    bid = eb.json()["id"]
    up_ex = api_client.post(
        f"/api/exhibitions/batches/{bid}/upload",
        headers=hdr,
        files=[("card_images", ("锦夕灯饰名片.png", _make_png_bytes(), "image/png"))],
    )
    assert up_ex.status_code == 200 and up_ex.json()["added_cards"] == 1
    b_detail = api_client.get(f"/api/exhibitions/batches/{bid}", headers=hdr).json()
    cid = b_detail["cards"][0]["id"]
    api_client.patch(f"/api/exhibitions/cards/{cid}", headers=hdr, json={"factory_name": "测试新灯具厂"})
    to_sup = api_client.post(f"/api/exhibitions/cards/{cid}/to-supplier", headers=hdr)
    assert to_sup.status_code == 200

    # 9. 待办 + AI 秘书本地兜底问答 + 首页总览 + 静态首页
    td = api_client.post("/api/todos", headers=hdr, json={"title": "催工厂发彩盒刀模", "urgency": "high"})
    assert td.status_code == 200
    sec = api_client.post("/api/secretary/chat", headers=hdr, json={"question": "当前未付尾款多少？"})
    assert sec.status_code == 200 and "10,500.00" in sec.json()["answer"]

    dash = api_client.get("/api/dashboard", headers=hdr).json()
    assert dash["kpis"]["total_orders"] == 1
    ver = api_client.get("/api/version")
    assert ver.status_code == 200 and ver.json()["version"] == "2.1.0"
    assert api_client.get("/").status_code == 200
    assert api_client.get("/static/js/views_settings_ai.js").status_code == 200


def test_auto_updater_bare_repo_loop(tmp_path: Path):
    import subprocess
    from desktop.auto_updater_tray import check_and_pull_update, find_git_exe

    git_exe = find_git_exe()
    if not git_exe:
        pytest.skip("Git 尚未安装")

    bare = tmp_path / "remote.git"
    dev_repo = tmp_path / "dev_pc"
    prod_repo = tmp_path / "company_pc"

    subprocess.run([git_exe, "init", "--bare", str(bare)], check=True, capture_output=True)
    subprocess.run([git_exe, "clone", str(bare), str(dev_repo)], check=True, capture_output=True)

    for repo in (dev_repo,):
        subprocess.run([git_exe, "-C", str(repo), "config", "user.name", "Paul"], check=True)
        subprocess.run([git_exe, "-C", str(repo), "config", "user.email", "paul@example.com"], check=True)

    (dev_repo / "app.txt").write_text("v1", encoding="utf-8")
    subprocess.run([git_exe, "-C", str(dev_repo), "add", "-A"], check=True)
    subprocess.run([git_exe, "-C", str(dev_repo), "commit", "-m", "init v1"], check=True, capture_output=True)
    subprocess.run([git_exe, "-C", str(dev_repo), "branch", "-M", "main"], check=True)
    subprocess.run([git_exe, "-C", str(dev_repo), "push", "-u", "origin", "main"], check=True, capture_output=True)

    subprocess.run([git_exe, "clone", "-b", "main", str(bare), str(prod_repo)], check=True, capture_output=True)
    # 模拟公司端保留独立业务数据（不入 Git）
    (prod_repo / "data").mkdir()
    (prod_repo / "data" / "workbench.db").write_text("PROD_DB_KEEP", encoding="utf-8")

    # 1. 无更新时
    updated, _ = check_and_pull_update(git_exe, repo_dir=prod_repo)
    assert updated is False

    # 2. 开发机推送 v2
    (dev_repo / "app.txt").write_text("v2", encoding="utf-8")
    subprocess.run([git_exe, "-C", str(dev_repo), "add", "-A"], check=True)
    subprocess.run([git_exe, "-C", str(dev_repo), "commit", "-m", "feat: v2"], check=True, capture_output=True)
    subprocess.run([git_exe, "-C", str(dev_repo), "push"], check=True, capture_output=True)

    # 3. 公司端自动拉取更新且保留 data/
    updated2, msg2 = check_and_pull_update(git_exe, repo_dir=prod_repo)
    assert updated2 is True and "feat: v2" in msg2
    assert (prod_repo / "app.txt").read_text(encoding="utf-8") == "v2"
    assert (prod_repo / "data" / "workbench.db").read_text(encoding="utf-8") == "PROD_DB_KEEP"
