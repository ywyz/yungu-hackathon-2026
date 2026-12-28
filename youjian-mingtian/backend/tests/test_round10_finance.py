"""第十轮修复回归：R10-02 晚托核零确认、R10-03 待核恢复比较基数、R10-04 严格整数类型。

每个用例使用独立重置的临时库（conftest 在导入 app 前已设置 YJM_DB_PATH 到临时目录）。
"""
from __future__ import annotations

import os
import tempfile

os.environ.setdefault("YJM_VISITOR_DB_DIR", tempfile.mkdtemp(prefix="yjm-r10-visitors-"))
os.environ.setdefault("YJM_VISITOR_MODE", "0")

import pytest  # noqa: E402

MONTH = "2026-09"
DAY = "2026-09-25"


def _children(client) -> dict[str, int]:
    return {c["code"]: c["id"] for c in client.get("/api/children").json()["rows"]}


def _child_row(client, code: str) -> dict:
    return next(c for c in client.get("/api/children").json()["rows"] if c["code"] == code)


def _update_child(client, code: str, **overrides):
    row = _child_row(client, code)
    payload = {k: row[k] for k in (
        "code", "name", "gender", "birth_date", "enroll_date",
        "guardian_name", "guardian_phone_alias", "payer_name", "cardholder_alias",
        "payment_status", "afterschool_enrolled", "afterschool_paid",
        "insurance_status", "refund_account_verified", "note",
    )}
    payload.update(overrides)
    return client.put(f"/api/children/{row['id']}", json=payload)


def _refunds(client, month: str = MONTH) -> dict:
    return client.get(f"/api/refunds?month={month}").json()


def _as_row(data: dict, code: str) -> dict:
    return next(r for r in data["afterschool"]["rows"] if r["child_code"] == code)


def _care_row(data: dict, code: str) -> dict:
    return next(r for r in data["care"]["rows"] if r["child_code"] == code)


def _assess_raw(client, body: dict):
    return client.post("/api/afterschool/assess", json=body)


def _assess(client, child_id: int, count=None, zero=False, month: str = MONTH):
    return _assess_raw(client, {
        "child_id": child_id, "month": month, "count": count, "zero_confirmed": zero,
    })


# ── R10-02 未核定 / 明确核零 / 正数严格区分 ──


def test_r10_02_unconfirmed_zero_and_conflicting_inputs_rejected_without_side_effects(client):
    client.post("/api/demo/reset")
    ch = _children(client)
    sep_before = _refunds(client, MONTH)
    assert _as_row(sep_before, "K04")["count"] == 14
    assert _as_row(sep_before, "K04")["amount_cents"] == 7368
    assert sep_before["adjustments"] == []

    # 9 月已核定丁改未确认零次：必须拒绝且原次数/金额/流水不变
    bad_sep = [
        {"count": 0, "zero_confirmed": False},
        {"count": 0},  # zero_confirmed 未传，默认 False
        {"count": None, "zero_confirmed": False},
        {"zero_confirmed": False},
        {"count": 5, "zero_confirmed": True},
        {"count": 1, "zero_confirmed": True},
    ]
    for extra in bad_sep:
        body = {"child_id": ch["K04"], "month": MONTH, **extra}
        r = _assess_raw(client, body)
        assert r.status_code in (400, 422), (extra, r.text)

    sep_after = _refunds(client, MONTH)
    assert _as_row(sep_after, "K04")["count"] == 14
    assert _as_row(sep_after, "K04")["amount_cents"] == 7368
    assert sep_after["adjustments"] == []

    # Codex 复现路径：11 月丙丁均报名缴费、账户已核验、次数均未核定
    _update_child(client, "K03", refund_account_verified="verified")
    _update_child(client, "K04", refund_account_verified="verified")
    nov_before = _refunds(client, "2026-11")
    for code in ("K03", "K04"):
        row = _as_row(nov_before, code)
        assert row["status"] == "paid_unassessed"
        assert row["count"] is None and row["amount_cents"] is None

    for code in ("K03", "K04"):
        for extra in ({"count": 0, "zero_confirmed": False}, {"count": 0},
                      {"count": None, "zero_confirmed": False}):
            r = _assess_raw(client, {"child_id": ch[code], "month": "2026-11", **extra})
            assert r.status_code in (400, 422), (code, extra, r.text)

    nov_after = _refunds(client, "2026-11")
    assert nov_after["afterschool"]["total_pending"] is True
    assert nov_after["afterschool"]["finalizable"] is False
    assert nov_after["adjustments"] == []
    for code in ("K03", "K04"):
        row = _as_row(nov_after, code)
        assert row["status"] == "paid_unassessed"
        assert row["count"] is None and row["amount_cents"] is None


def test_r10_02_valid_zero_and_positive_boundaries(client):
    client.post("/api/demo/reset")
    ch = _children(client)
    _update_child(client, "K03", refund_account_verified="verified")
    _update_child(client, "K04", refund_account_verified="verified")

    # 明确确认零次：count=None 或 count=0 配 zero_confirmed=True 均可
    r = _assess(client, ch["K03"], None, True, "2026-11")
    assert r.status_code == 200, r.text
    row = _as_row(_refunds(client, "2026-11"), "K03")
    assert row["status"] == "zero_confirmed" and row["count"] == 0 and row["amount_cents"] == 0
    r = _assess_raw(client, {
        "child_id": ch["K03"], "month": "2026-11", "count": 0, "zero_confirmed": True,
    })
    assert r.status_code == 200, r.text
    assert _as_row(_refunds(client, "2026-11"), "K03")["amount_cents"] == 0

    # 正数直接传（zero_confirmed 默认 False / 省略）必须继续允许
    for count in (1, 6, 14, 15):
        r = _assess_raw(client, {"child_id": ch["K04"], "month": "2026-11", "count": count})
        assert r.status_code == 200, (count, r.text)
        row = _as_row(_refunds(client, "2026-11"), "K04")
        assert row["status"] == "assessed" and row["count"] == count
        assert row["amount_cents"] is not None

    # 全月次数（11 月 21 个工作日）合法；超出工作日与负数拒绝
    r = _assess(client, ch["K04"], 21, False, "2026-11")
    assert r.status_code == 200, r.text
    data = _refunds(client, "2026-11")
    assert _as_row(data, "K04")["amount_cents"] == 10000
    assert data["afterschool"]["total_pending"] is False
    assert data["afterschool"]["finalizable"] is True

    for bad in (-1, 22):
        r = _assess(client, ch["K04"], bad, False, "2026-11")
        assert r.status_code in (400, 422), (bad, r.text)
    assert _as_row(_refunds(client, "2026-11"), "K04")["count"] == 21

    # 9 月全月 19 次合法、20 次拒绝
    assert _assess(client, ch["K04"], 19, False, MONTH).status_code == 200
    assert _as_row(_refunds(client, MONTH), "K04")["amount_cents"] == 10000
    assert _assess(client, ch["K04"], 20, False, MONTH).status_code == 400


def test_r10_02_zero_workdays_cannot_compute_and_assess_rejected(client):
    client.post("/api/demo/reset")
    ch = _children(client)
    before = _refunds(client)
    assert _assess(client, ch["K04"], 5).status_code == 200
    adj_n = len(_refunds(client)["adjustments"])

    r = client.put("/api/settings/month-config?month=2026-09", json={"workdays": 0})
    assert r.status_code == 200, r.text
    data = _refunds(client)
    assert data["config"]["workdays"] == 0
    assert data["afterschool"]["cannot_compute"] is True
    assert all(row["amount_cents"] is None for row in data["afterschool"]["rows"])
    assert data["afterschool"]["total_pending"] is True
    assert data["afterschool"]["finalizable"] is False
    assert data["care"]["cannot_compute"] is True
    assert all(row["amount_cents"] is None for row in data["care"]["rows"])

    adj_n2 = len(data["adjustments"])
    r = _assess(client, ch["K04"], 0, True)
    assert r.status_code == 400
    r = _assess(client, ch["K04"], 5)
    assert r.status_code == 400
    after = _refunds(client)
    assert after["afterschool"]["finalizable"] is False
    assert len(after["adjustments"]) == adj_n2
    assert after["afterschool"]["rows"][0]["amount_cents"] is None


# ── R10-03 待核恢复使用最近有效金额作比较基数，不把 None 当 0 ──


def test_r10_03_codex_pending_recovery_no_fake_diff_and_net_only_2632(client):
    client.post("/api/demo/reset")
    client.post("/api/attendance/confirm", json={"date": DAY})
    ch = _children(client)
    assert _assess(client, ch["K04"], 19).status_code == 200
    assert _as_row(_refunds(client), "K04")["amount_cents"] == 10000

    # 9/10 改休园，月工作日改 18：丁 19 次超次进入待核
    assert client.put("/api/settings/calendar-day",
                      json={"date": "2026-09-10", "is_workday": False}).status_code == 200
    assert client.put("/api/settings/month-config?month=2026-09",
                      json={"workdays": 18}).status_code == 200
    pending = _refunds(client)
    assert _as_row(pending, "K04")["count"] == 19
    assert _as_row(pending, "K04")["amount_cents"] is None
    assert pending["afterschool"]["total_pending"] is True
    as_adj_pending = [a for a in pending["adjustments"] if a["category"] == "afterschool"]
    n_pending = len(as_adj_pending)

    # 恢复核定为 18 次：金额重回 100 元，不应产生 0→100 的虚假流水
    r = _assess(client, ch["K04"], 18)
    assert r.status_code == 200, r.text
    recovered = _refunds(client)
    assert _as_row(recovered, "K04")["amount_cents"] == 10000
    assert recovered["afterschool"]["total_pending"] is False
    as_adj = [a for a in recovered["adjustments"] if a["category"] == "afterschool"]
    assert len(as_adj) == n_pending, as_adj
    k04_adj = [a for a in as_adj if a["child_code"] == "K04"]
    assert sum(a["diff_cents"] for a in k04_adj) == 2632  # 净变化仅 +26.32 元

    # 重复提交不新增差额
    assert _assess(client, ch["K04"], 18).status_code == 200
    assert len(_refunds(client)["adjustments"]) == len(recovered["adjustments"])


def test_r10_03_recovery_different_amount_zero_and_first_assessment(client):
    client.post("/api/demo/reset")
    client.post("/api/attendance/confirm", json={"date": DAY})
    ch = _children(client)
    assert _assess(client, ch["K04"], 19).status_code == 200  # 7368 -> 10000

    # 进入待核后恢复为不同金额：应按上次有效 100 元计算真实差额
    assert client.put("/api/settings/month-config?month=2026-09",
                      json={"workdays": 18}).status_code == 200  # 园历仍 19，金额可算但园历冲突
    # 9/10 改休使园历=配置=18，再把次数核到 18，随后改月费使恢复后金额不同
    assert client.put("/api/settings/calendar-day",
                      json={"date": "2026-09-10", "is_workday": False}).status_code == 200
    # 丁 19 次在 18 工作日下超次 -> 金额未知
    assert _as_row(_refunds(client), "K04")["amount_cents"] is None
    # 修改晚托月费 10000 -> 9000（超次期间金额仍未知）
    assert client.put("/api/settings/month-config?month=2026-09",
                      json={"afterschool_fee_cents": 9000}).status_code == 200
    assert _as_row(_refunds(client), "K04")["amount_cents"] is None

    # 合法核定 18 次：9000*18/18 = 9000 分，对比上次有效 10000 分应记 -1000，而非 0->9000
    r = _assess(client, ch["K04"], 18)
    assert r.status_code == 200, r.text
    data = _refunds(client)
    assert _as_row(data, "K04")["amount_cents"] == 9000
    k04_adj = [a for a in data["adjustments"]
               if a["category"] == "afterschool" and a["child_code"] == "K04"]
    assert (k04_adj[-1]["before_cents"], k04_adj[-1]["after_cents"], k04_adj[-1]["diff_cents"]) \
        == (10000, 9000, -1000)
    # 所有真实流水差额之和 = 当前金额 - 初始金额（7368）
    assert sum(a["diff_cents"] for a in k04_adj) == 9000 - 7368

    # 明确核零是有效金额 0：0 -> 待核（工作日 0）-> 恢复 0 不应产生虚假差额
    assert _assess(client, ch["K04"], 0, True).status_code == 200
    assert _as_row(_refunds(client), "K04")["amount_cents"] == 0
    n_zero = len(_refunds(client)["adjustments"])
    assert client.put("/api/settings/month-config?month=2026-09", json={"workdays": 0}).status_code == 200
    assert _as_row(_refunds(client), "K04")["amount_cents"] is None
    assert client.put("/api/settings/month-config?month=2026-09", json={"workdays": 18}).status_code == 200
    assert _as_row(_refunds(client), "K04")["amount_cents"] == 0
    assert len(_refunds(client)["adjustments"]) == n_zero

    # 首次核定：11 月未核定的丙第一次核定，正常记录 0 -> 金额且不重复
    assert _assess(client, ch["K03"], 5, False, "2026-11").status_code == 200
    nov1 = _refunds(client, "2026-11")
    k03_nov_adj = [a for a in nov1["adjustments"] if a["child_code"] == "K03"]
    assert len(k03_nov_adj) == 1
    assert k03_nov_adj[0]["before_cents"] == 0 and k03_nov_adj[0]["after_cents"] == 2381
    assert _assess(client, ch["K03"], 5, False, "2026-11").status_code == 200
    assert len(_refunds(client, "2026-11")["adjustments"]) == len(nov1["adjustments"])


def test_r10_03_initial_seed_amount_pending_recovery_and_care_zero_workdays(client):
    """无历史 adjustment 的初始有效金额进入待核再恢复，也不能把 None 当 0 记假流水。"""
    client.post("/api/demo/reset")
    # 初始丁 14 次 7368 分、保教费 28600 分，均无任何历史流水
    init = _refunds(client)
    assert _as_row(init, "K04")["amount_cents"] == 7368
    assert _care_row(init, "K04")["amount_cents"] == 28600
    assert init["adjustments"] == []

    # 工作日改 0：晚托与保教费金额均变未知；恢复 19：两者均回到原值且不应产生恢复流水
    assert client.put("/api/settings/month-config?month=2026-09", json={"workdays": 0}).status_code == 200
    assert _care_row(_refunds(client), "K04")["amount_cents"] is None
    assert client.put("/api/settings/month-config?month=2026-09", json={"workdays": 19}).status_code == 200
    restored = _refunds(client)
    assert _as_row(restored, "K04")["amount_cents"] == 7368
    assert _care_row(restored, "K04")["amount_cents"] == 28600
    assert restored["adjustments"] == []

    # 恢复为不同工作日 18（园历冲突待核保留，但恢复金额对比上次有效 7368 记真实差额）
    assert client.put("/api/settings/month-config?month=2026-09", json={"workdays": 0}).status_code == 200
    assert client.put("/api/settings/month-config?month=2026-09", json={"workdays": 18}).status_code == 200
    data = _refunds(client)
    expected_as = round(10000 * 14 / 18)  # 四舍五入 7778
    assert _as_row(data, "K04")["amount_cents"] == expected_as
    assert data["afterschool"]["total_pending"] is True  # 园历 19 与配置 18 冲突仍待核
    as_adj = [a for a in data["adjustments"]
              if a["category"] == "afterschool" and a["child_code"] == "K04"]
    assert len(as_adj) == 1
    assert (as_adj[0]["before_cents"], as_adj[0]["after_cents"]) == (7368, expected_as)
    # 保教费恢复回 28600，仍不得产生 0->28600 的虚假流水
    care_adj = [a for a in data["adjustments"] if a["category"] == "care"]
    assert care_adj == []


def test_r10_03_log_refund_diffs_direct_all_three_categories():
    """直接验证 log_refund_diffs：伙食/保教/晚托三类均不把 None 当 0，且区分首次/明确零。"""
    from app.classroom.db import SessionLocal
    from app.classroom.models import RefundAdjustment
    from app.classroom.services import demo_service, refund_service

    with SessionLocal() as db:
        demo_service.reset(db)
        db.flush()
        cid = 99901  # 独立虚拟 child_id（不依赖外键子项展示）
        db.query(RefundAdjustment).filter(RefundAdjustment.child_id == cid).delete()

        before = {cid: {"meal": 3000, "care": 28600, "afterschool": 10000}}
        after_none = {cid: {"meal": None, "care": None, "afterschool": None}}
        n0 = db.query(RefundAdjustment).filter(RefundAdjustment.child_id == cid).count()
        refund_service.log_refund_diffs(db, "2026-09", before, after_none, "测试进入待核")
        db.flush()
        assert db.query(RefundAdjustment).filter(RefundAdjustment.child_id == cid).count() == n0

        # 待核 -> 恢复原金额：无新流水
        refund_service.log_refund_diffs(db, "2026-09", after_none, before, "测试恢复同值")
        db.flush()
        assert db.query(RefundAdjustment).filter(RefundAdjustment.child_id == cid).count() == n0

        # 再待核 -> 恢复不同值：只记各类真实差额
        after_diff = {cid: {"meal": 2000, "care": 25000, "afterschool": 9000}}
        refund_service.log_refund_diffs(db, "2026-09", after_none, after_diff, "测试恢复异值")
        db.flush()
        rows = [r for r in db.query(RefundAdjustment)
                .filter(RefundAdjustment.child_id == cid).order_by(RefundAdjustment.id).all()]
        got = {(r.category, r.before_cents, r.after_cents) for r in rows}
        assert got == {("meal", 3000, 2000), ("care", 28600, 25000), ("afterschool", 10000, 9000)}
        assert all(r.before_cents != 0 or r.after_cents == 0 for r in rows)

        # 明确零元与金额未知区分：100 -> 明确 0 -> 待核 -> 明确 0 无差额；再改 500 从 0 起算
        zero = {cid: {"meal": 0, "care": 0, "afterschool": 0}}
        refund_service.log_refund_diffs(db, "2026-09", after_diff, zero, "明确核零")
        refund_service.log_refund_diffs(db, "2026-09", zero, after_none, "进入待核")
        n_before = db.query(RefundAdjustment).filter(RefundAdjustment.child_id == cid).count()
        refund_service.log_refund_diffs(db, "2026-09", after_none, zero, "恢复明确零")
        db.flush()
        assert db.query(RefundAdjustment).filter(RefundAdjustment.child_id == cid).count() == n_before

        pos = {cid: {"meal": 500, "care": 600, "afterschool": 700}}
        refund_service.log_refund_diffs(db, "2026-09", after_none, pos, "从零更正")
        db.flush()
        last3 = db.query(RefundAdjustment).filter(RefundAdjustment.child_id == cid).order_by(
            RefundAdjustment.id.desc()).limit(3).all()
        assert {(r.category, r.before_cents, r.after_cents) for r in last3} == {
            ("meal", 0, 500), ("care", 0, 600), ("afterschool", 0, 700),
        }
        db.rollback()


def test_r10_03_rollback_keeps_business_and_adjustments_together(client, monkeypatch):
    """业务更新与流水同事务：流水阶段异常时，次数与流水一起回滚。"""
    from app.classroom.db import SessionLocal
    from app.classroom.models import AfterschoolAssessment, RefundAdjustment
    from app.classroom.services import finance_service, refund_service

    client.post("/api/demo/reset")
    ch = _children(client)
    with SessionLocal() as db:
        count_before = db.query(RefundAdjustment).count()
        orig_log = refund_service.log_refund_diffs

        def _boom(*args, **kwargs):
            orig_log(*args, **kwargs)
            raise RuntimeError("simulated failure after writing adjustment")

        monkeypatch.setattr(refund_service, "log_refund_diffs", _boom)
        with pytest.raises(RuntimeError):
            finance_service.assess_afterschool(db, ch["K04"], MONTH, 15, False, "测试")
        db.rollback()
        monkeypatch.undo()

        a = db.query(AfterschoolAssessment).filter(
            AfterschoolAssessment.child_id == ch["K04"],
            AfterschoolAssessment.month == MONTH,
        ).one()
        assert a.count == 14 and a.zero_confirmed is False
        assert db.query(RefundAdjustment).count() == count_before


# ── R10-04 严格整数类型与分档校验 ──


def test_r10_04_month_config_rejects_bool_string_float_negative_and_keeps_state(client):
    client.post("/api/demo/reset")
    cfg_before = client.get("/api/settings/month-config?month=2026-09").json()
    refunds_before = _refunds(client)
    ch = _children(client)

    fields = ("meal_rate_cents", "workdays", "care_base_cents", "afterschool_fee_cents")
    bad_values = (True, False, "1000", "abc", "0", 10.0, 10.5, 0.0, -1, -100)
    for field in fields:
        for val in bad_values:
            r = client.put("/api/settings/month-config?month=2026-09", json={field: val})
            assert r.status_code in (400, 422), (field, val, r.status_code, r.text)
            assert r.json().get("detail"), (field, val)

    cfg_after = client.get("/api/settings/month-config?month=2026-09").json()
    assert cfg_after == cfg_before
    refunds_after = _refunds(client)
    assert refunds_after["adjustments"] == []
    assert refunds_after["meal"]["total_cents"] == refunds_before["meal"]["total_cents"] == 16000
    assert _as_row(refunds_after, "K04")["amount_cents"] == 7368
    # 核定记录不变（改费率未被错误写入）
    r = _assess(client, ch["K04"], 14)
    assert r.status_code == 200


def test_r10_04_care_tiers_strict_validation_and_conflict_hold_kept(client):
    client.post("/api/demo/reset")
    cfg_before = client.get("/api/settings/month-config?month=2026-09").json()

    bad_tiers = [
        [{"ratio": 0.5, "min_days": True}],
        [{"ratio": 0.5, "min_days": False}],
        [{"ratio": 0.5, "min_days": "10"}],
        [{"ratio": 0.5, "min_days": 10.0}],
        [{"ratio": 0.5, "min_days": 10.5}],
        [{"ratio": 0.5, "min_days": 0}],
        [{"ratio": 0.5, "min_days": -1}],
        [{"ratio": 0.5, "min_days": 32}],
        [{"ratio": True, "min_days": 10}],
        [{"ratio": "0.5", "min_days": 10}],
        [{"ratio": 0, "min_days": 10}],
        [{"ratio": -0.5, "min_days": 10}],
        [{"ratio": 1.5, "min_days": 10}],
        [{"ratio": 0.5, "min_days": 10}, {"ratio": 0.5, "min_days": 15}],
        [{"ratio": 0.5, "min_days": None}, {"ratio": 1, "min_days": None}],
        [{"ratio": 0.5}],
        [{"min_days": 10}],
        ["not-a-dict"],
        [],
        "bad",
    ]
    for tiers in bad_tiers:
        r = client.put("/api/settings/month-config?month=2026-09", json={"care_tiers": tiers})
        assert r.status_code in (400, 422), (tiers, r.status_code, r.text)
        assert r.json().get("detail")

    assert client.get("/api/settings/month-config?month=2026-09").json() == cfg_before
    assert _refunds(client)["adjustments"] == []

    # 合法整数比例 1 与小数比例可通过结构校验；与通用试算门槛不同仍返回待核冲突提示
    r = client.put("/api/settings/month-config?month=2026-09", json={
        "workdays": 23,
        "care_tiers": [{"ratio": 0.8, "min_days": 19}, {"ratio": 1, "min_days": None}],
    })
    assert r.status_code == 200, r.text
    data = _refunds(client)
    assert data["tier_conflict"] is True and data["hold"] is True


def test_r10_04_assess_and_calendar_strict_types(client):
    client.post("/api/demo/reset")
    ch = _children(client)
    cid = ch["K04"]

    for bad_cid in (True, False, str(cid), float(cid), -1):
        r = _assess_raw(client, {"child_id": bad_cid, "month": MONTH, "count": 5})
        assert r.status_code in (400, 422), (bad_cid, r.status_code)
        assert r.json().get("detail")

    for bad_count in (True, False, "5", "abc", 5.0, 5.5, 1.0, -1):
        r = _assess_raw(client, {"child_id": cid, "month": MONTH, "count": bad_count})
        assert r.status_code in (400, 422), (bad_count, r.status_code)
        assert r.json().get("detail")

    # zero_confirmed 字符串 "false" 不得被强转成 True
    r = _assess_raw(client, {
        "child_id": cid, "month": MONTH, "count": 0, "zero_confirmed": "false",
    })
    assert r.status_code in (400, 422)

    after = _refunds(client)
    assert after["adjustments"] == []
    assert _as_row(after, "K04")["count"] == 14
    assert _as_row(after, "K04")["amount_cents"] == 7368

    # CalendarDayIn.is_workday：正常 JSON 布尔可用，字符串/整数拒绝
    for bad_b in ("false", "true", 1, 0, None):
        r = client.put("/api/settings/calendar-day", json={"date": "2026-09-10", "is_workday": bad_b})
        assert r.status_code in (400, 422), (bad_b, r.status_code)
    assert client.put("/api/settings/calendar-day",
                      json={"date": "2026-09-10", "is_workday": False}).status_code == 200
    assert client.put("/api/settings/calendar-day",
                      json={"date": "2026-09-10", "is_workday": True}).status_code == 200


def test_r10_04_openapi_schema_remains_valid(client):
    r = client.get("/openapi.json")
    assert r.status_code == 200
    schemas = r.json()["components"]["schemas"]
    assert "MonthConfigIn" in schemas and "AssessIn" in schemas and "CalendarDayIn" in schemas
    props = schemas["MonthConfigIn"]["properties"]
    assert "integer" in str(props["meal_rate_cents"])
    assert schemas["CalendarDayIn"]["properties"]["is_workday"]["type"] == "boolean"
