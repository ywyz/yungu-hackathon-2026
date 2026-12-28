"""第十六轮伙食退费回归（第一项）：按天/按区间录入与改休顺序必须得到相同退费。

全部使用 conftest 临时库与虚构数据；核对 07/08/10、退费流水净额、有效假段与更正。
"""
from __future__ import annotations

import pytest

M = "2026-09"


def d(n: int) -> str:
    return f"{M}-{n:02d}"


def _day(c, n: int, work: bool) -> None:
    r = c.put("/api/settings/calendar-day", json={"date": d(n), "is_workday": work})
    assert r.status_code == 200, r.text


def _confirm(c, n: int) -> dict:
    r = c.post("/api/attendance/confirm", json={"date": d(n)})
    assert r.status_code == 200, r.text
    return r.json()


def _begin(c) -> None:
    _confirm(c, 25)


def _leave(c, a: int, b: int, kind: str = "personal") -> dict:
    r = c.post("/api/leaves", json={
        "child_id": 1, "start": d(a), "end": d(b), "scope": "full",
        "leave_type": kind, "reason": "Test", "receiver": "Demo",
    })
    assert r.status_code == 200, r.text
    return r.json()


def _exception(c, n: int, kind: str = "personal") -> dict:
    r = c.post("/api/attendance/exception", json={
        "child_id": 1, "date": d(n), "scope": "full",
        "leave_type": kind, "reason": "Test", "receiver": "Demo",
    })
    assert r.status_code == 200, r.text
    return r.json()


def _meal_state(c) -> dict:
    rf = c.get(f"/api/refunds?month={M}").json()
    r07 = [r for r in c.get(f"/api/reports/07?month={M}").json()["rows"] if r["child_code"] == "K01"]
    r08 = [r for r in c.get(f"/api/reports/08?month={M}").json()["rows"] if r["child_code"] == "K01"]
    r10 = [n for n in c.get(f"/api/reports/10?month={M}").json()["notes"] if n["child_code"] == "K01"]
    segs = sorted(
        [s for s in c.get(f"/api/leaves?month={M}").json()["rows"]
         if s["child_code"] == "K01" and s["active"]],
        key=lambda s: (s["start_date"], s["end_date"], s["id"]),
    )
    net = sum(a["diff_cents"] for a in rf["adjustments"]
              if a["child_code"] == "K01" and a["category"] == "meal")
    day4 = c.get(f"/api/attendance/day?date={d(4)}").json()
    k4 = next(x for x in day4["rows"] if x["child_id"] == 1)
    return {
        "rf": rf, "07": r07, "08": r08, "10": r10, "segs": segs, "net": net,
        "day4_confirmed": day4["confirmed"], "day4_k": k4,
    }


def _register(c, mode: str) -> None:
    for a in (2, 7):
        if mode == "daily" or mode == ("split_first" if a == 2 else "split_last"):
            for n in (a, a + 1):
                _exception(c, n)
        else:
            _leave(c, a, a + 1)


def _assert_closed_3000(st: dict) -> None:
    assert st["net"] == 3000, st
    assert len(st["08"]) == 1, st["08"]
    assert st["08"][0]["dates"] == [d(3), d(7), d(8)]
    assert st["08"][0]["amount_cents"] == 3000
    assert [r["dates"] for r in st["07"]] == [[d(3), d(7), d(8)]]
    assert len(st["10"]) == 1 and st["10"][0]["days_text"] == "4", st["10"]


def _assert_restored(st: dict) -> None:
    assert st["rf"]["hold"] is False and st["rf"]["pending_dates"] == []
    assert st["net"] == 2000, st
    assert len(st["08"]) == 1, st["08"]
    assert st["08"][0]["dates"] == [d(3), d(8)]
    assert st["08"][0]["amount_cents"] == 2000
    assert st["day4_confirmed"] is True
    assert (st["day4_k"]["am"], st["day4_k"]["pm"], st["day4_k"]["category"]) == (
        "present", "present", "full_present")
    assert sorted(r["dates"] for r in st["07"]) == [[d(3)], [d(8)]]
    assert [x["days_text"] for x in st["10"]] == ["2", "2"]
    assert [(s["start_date"], s["end_date"]) for s in st["segs"]] == [
        (d(2), d(3)), (d(7), d(8)),
    ]
    assert [n["range_text"] for n in st["10"]] == ["9月2日至9月3日", "9月7日至9月8日"]


def _assert_idempotent_restore(c) -> None:
    st1 = _meal_state(c)
    n_adj = len(st1["rf"]["adjustments"])
    vers = sorted((s["id"], s["content_version"], s["start_date"], s["end_date"]) for s in st1["segs"])
    _day(c, 4, True)
    _confirm(c, 4)
    st2 = _meal_state(c)
    assert len(st2["rf"]["adjustments"]) == n_adj
    assert sorted((s["id"], s["content_version"], s["start_date"], s["end_date"]) for s in st2["segs"]) == vers
    assert st2["net"] == st1["net"]


@pytest.mark.parametrize("mode", ["pairs", "split_first", "split_last", "daily"])
@pytest.mark.parametrize("early", [False, True])
def test_r16_meal_same_refund_for_all_entry_orders(fresh_client, mode: str, early: bool):
    c = fresh_client
    _begin(c)
    if early:
        _day(c, 4, False)
    _register(c, mode)
    if not early:
        _day(c, 4, False)
    closed = _meal_state(c)
    assert closed["net"] == 3000, (mode, early, closed)
    _assert_closed_3000(closed)

    _day(c, 4, True)
    _confirm(c, 4)
    st = _meal_state(c)
    _assert_restored(st)
    _assert_idempotent_restore(c)


@pytest.mark.parametrize("early", [False, True])
def test_r16_meal_daily_reverse_block_order(fresh_client, early: bool):
    c = fresh_client
    _begin(c)
    if early:
        _day(c, 4, False)
    # 先补录 7、8，再补录 2、3
    for n in (7, 8, 2, 3):
        _exception(c, n)
    if not early:
        _day(c, 4, False)
    _assert_closed_3000(_meal_state(c))
    _day(c, 4, True)
    _confirm(c, 4)
    _assert_restored(_meal_state(c))
    _assert_idempotent_restore(c)


def test_r16_meal_duplicate_registration_no_duplicate_ledger(fresh_client):
    c = fresh_client
    _begin(c)
    _day(c, 4, False)
    for n in (2, 3, 7, 8):
        _exception(c, n)
    closed = _meal_state(c)
    _assert_closed_3000(closed)
    n_adj = len(closed["rf"]["adjustments"])
    vers = sorted((s["id"], s["content_version"], s["start_date"], s["end_date"]) for s in closed["segs"])

    # 重复逐日登记与重复整段登记均不重复记账、不改分界/版本
    for n in (2, 3, 7, 8):
        _exception(c, n)
    _leave(c, 2, 3)
    _leave(c, 7, 8)
    dup = _meal_state(c)
    assert dup["net"] == 3000
    assert len(dup["rf"]["adjustments"]) == n_adj
    assert sorted((s["id"], s["content_version"], s["start_date"], s["end_date"]) for s in dup["segs"]) == vers

    _day(c, 4, True)
    _confirm(c, 4)
    _assert_restored(_meal_state(c))
    after = _meal_state(c)
    n_adj2 = len(after["rf"]["adjustments"])
    _leave(c, 2, 3)
    _leave(c, 7, 8)
    again = _meal_state(c)
    assert again["net"] == 2000
    assert len(again["rf"]["adjustments"]) == n_adj2


def test_r16_meal_genuine_extension_after_daily_merge(fresh_client):
    c = fresh_client
    _begin(c)
    _day(c, 4, False)
    for n in (2, 3, 7, 8):
        _exception(c, n)
    closed = _meal_state(c)
    _assert_closed_3000(closed)
    target = closed["segs"][0]
    ext = c.post(f"/api/leaves/{target['id']}/extend", json={"end_date": d(9)})
    assert ext.status_code == 200, ext.text

    _day(c, 4, True)
    _confirm(c, 4)
    st = _meal_state(c)
    assert st["net"] == 3000, st
    assert len(st["08"]) == 1 and st["08"][0]["dates"] == [d(3), d(8), d(9)]
    assert st["08"][0]["amount_cents"] == 3000
    assert sorted(r["dates"] for r in st["07"]) == [[d(3)], [d(8), d(9)]]
    assert [x["days_text"] for x in st["10"]] == ["2", "3"]
    assert [(s["start_date"], s["end_date"]) for s in st["segs"]] == [
        (d(2), d(3)), (d(7), d(9)),
    ]
    _assert_idempotent_restore(c)


def test_r16_meal_correction_split_after_merge_clears_stale_boundaries(fresh_client):
    c = fresh_client
    _begin(c)
    _day(c, 4, False)
    _leave(c, 2, 3)
    _leave(c, 7, 8)
    closed = _meal_state(c)
    _assert_closed_3000(closed)
    seg_id = closed["segs"][0]["id"]
    rc = c.post(f"/api/leaves/{seg_id}/correct", json={
        "action": "restore_days", "dates": [d(3)], "reason": "3日实际在园",
    })
    assert rc.status_code == 200, rc.text

    _day(c, 4, True)
    _confirm(c, 4)
    st = _meal_state(c)
    assert st["net"] == 1000, st
    assert [(s["start_date"], s["end_date"]) for s in st["segs"]] == [
        (d(2), d(2)), (d(7), d(8)),
    ]
    assert len(st["08"]) == 1 and st["08"][0]["dates"] == [d(8)]
    assert st["08"][0]["amount_cents"] == 1000
    assert sorted(r["dates"] for r in st["07"]) == [[d(8)]]
    assert [x["days_text"] for x in st["10"]] == ["1", "2"]
    _assert_idempotent_restore(c)


def test_r16_meal_change_type_merge_across_bridge_keeps_boundary(fresh_client):
    c = fresh_client
    _begin(c)
    _day(c, 4, False)
    _leave(c, 2, 3, "sick")
    personal = _leave(c, 7, 8, "personal")
    rc = c.post(f"/api/leaves/{personal['id']}/correct", json={
        "action": "change_type", "leave_type": "sick", "reason": "改按病假",
    })
    assert rc.status_code == 200, rc.text

    _day(c, 4, True)
    _confirm(c, 4)
    st = _meal_state(c)
    assert st["net"] == 2000, st
    assert [(s["start_date"], s["end_date"], s["leave_type"]) for s in st["segs"]] == [
        (d(2), d(3), "sick"), (d(7), d(8), "sick"),
    ]
    assert len(st["08"]) == 1 and st["08"][0]["dates"] == [d(3), d(8)]
    assert st["08"][0]["amount_cents"] == 2000
    assert sorted(r["dates"] for r in st["07"]) == [[d(3)], [d(8)]]
    assert [x["days_text"] for x in st["10"]] == ["2", "2"]
    assert st["day4_confirmed"] is True
    assert (st["day4_k"]["am"], st["day4_k"]["pm"], st["day4_k"]["category"]) == (
        "present", "present", "full_present")
    _assert_idempotent_restore(c)


@pytest.mark.parametrize("days,correct,expected", [
    ((2, 3, 7, 8, 9, 10), 9, [(2, 3), (7, 8), (10, 10)]),
    ((1, 2, 3, 7, 8), 2, [(1, 1), (3, 3), (7, 8)]),
])
def test_correct_then_reopen_in_remaining_span(fresh_client, days, correct, expected):
    c = fresh_client
    _begin(c)
    _day(c, 4, False)
    for n in days:
        _exception(c, n)
    seg_id = _meal_state(c)["segs"][0]["id"]
    rc = c.post(f"/api/leaves/{seg_id}/correct", json={
        "action": "restore_days", "dates": [d(correct)], "reason": "在园",
    })
    assert rc.status_code == 200, rc.text
    _day(c, 4, True)
    _confirm(c, 4)
    st = _meal_state(c)
    actual = sorted((s["start_date"], s["end_date"]) for s in st["segs"])
    assert actual == [(d(a), d(b)) for a, b in expected]
    refund = [d(b) for a, b in expected if a != b]
    assert st["08"][0]["dates"] == refund
    assert st["net"] == 1000 * len(refund)
    assert sorted(r["dates"] for r in st["07"]) == [[day] for day in refund]
    assert sorted(int(x["days_text"]) for x in st["10"]) == sorted(b - a + 1 for a, b in expected)
    _assert_idempotent_restore(c)
