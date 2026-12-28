# -*- coding: utf-8 -*-
"""复跑未修改的 docs/reaudit-round13/check.py 并按实际金额/日期/状态逐项断言（不只看 exit code）。"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

APP = Path(__file__).resolve().parents[2]
ROOT = APP.parent
EV = APP / "docs" / "round14-evidence"


def assert_after(d: dict) -> list[str]:
    failures: list[str] = []

    def ok(name: str, cond: bool, got) -> None:
        if not cond:
            failures.append(f"{name}: {json.dumps(got, ensure_ascii=False)}")

    for key in ("two_leaves", "explicit_return"):
        r = d[key]["restored"]
        ok(f"{key}.day4", r["2026-09-04"] == [True, "present", "present", "full_present"], r["2026-09-04"])
        ok(f"{key}.07", sorted(x["dates"] for x in r["07"]) == [["2026-09-03"], ["2026-09-08"]], r["07"])
        ok(f"{key}.08", len(r["08"]) == 1 and r["08"][0]["days"] == 2
           and r["08"][0]["amount_cents"] == 2000 and r["08"][0]["dates"] == ["2026-09-03", "2026-09-08"], r["08"])
        ok(f"{key}.10", sorted((n["days_text"], n["range_text"]) for n in r["10"]) == [
            ("2", "9月2日至9月3日"), ("2", "9月7日至9月8日")], r["10"])
        ok(f"{key}.ledger", r["ledger"] == 2000 and r["hold"] is False and r["pending"] == [], (r["ledger"], r["hold"]))

    dt = d["different_types"]["restored"]
    all07 = [x for row in dt["07"] for x in row["dates"]]
    ok("different_types.07", sorted(all07) == ["2026-09-03", "2026-09-07", "2026-09-09"] and len(all07) == len(set(all07)), dt["07"])
    ok("different_types.08", dt["08"][0]["amount_cents"] == 3000 and dt["08"][0]["days"] == 3
       and sorted(dt["08"][0]["dates"]) == ["2026-09-03", "2026-09-07", "2026-09-09"], dt["08"])
    ok("different_types.10", len(dt["10"]) == 3 and all(n["days_text"] == "2" for n in dt["10"]), dt["10"])
    ok("different_types.ledger", dt["ledger"] == 3000 and dt["hold"] is False, dt["ledger"])

    for key in ("afterschool_paid", "afterschool_enrolled"):
        off, on = d[key]["False"], d[key]["True"]
        ok(f"{key}.off", off["http"] == 200 and off["total"] == 10000 and off["total_pending"] is True
           and off["finalizable"] is False and off["attendance_pending"] is False, off)
        ok(f"{key}.ledger_off", off["ledger"] == [["K03", 10000], ["K04", 10000]], off["ledger"])
        ok(f"{key}.on", on["http"] == 200 and on["total"] == 20000 and on["total_pending"] is False
           and on["finalizable"] is True and on["ledger"] == [["K03", 10000], ["K04", 10000]], on)

    for key in ("uncontacted", "contacted"):
        u = d[key]
        ok(f"{key}.status", u["status"] == 200, u["status"])
        ok(f"{key}.after", [row[2] for row in u["after"]["rows"]] == ["returned", "returned"]
           and u["after"]["pending"] == ["K02", "K03"], u["after"])

    ct = d["corrected_target"]
    ok("corrected_target.http", ct["status"] == 400, ct["status"])
    ok("corrected_target.after", ct["after"]["rows"] == [["2026-09-25", ct["before"]["rows"][0][1], "tracking", False]]
       and "K01" in ct["after"]["pending"], ct["after"])

    for key in ("reason_FIRST", "reason_empty"):
        rr = d[key]
        ok(f"{key}.saves", rr["saves"][-1][0] == "REVISED" and rr["saves"][-1][1] == 200
           and rr["saves"][-1][2] == ["REVISED"], rr["saves"])
        ok(f"{key}.reconfirmed", rr["reconfirmed"] == ["REVISED"], rr["reconfirmed"])
    return failures


def main() -> int:
    p = subprocess.run([sys.executable, "-B", "-X", "utf8", str(ROOT / "docs/reaudit-round13/check.py")],
                       capture_output=True, check=True)
    after = json.loads(p.stdout.decode("utf-8"))
    EV.mkdir(parents=True, exist_ok=True)
    (EV / "reaudit13-check-after.json").write_text(json.dumps(after, ensure_ascii=False, indent=2), encoding="utf-8")

    before_path = EV / "pre-fix" / "reaudit13-check-before.json"
    before_failures = assert_after(json.loads(before_path.read_text(encoding="utf-8"))) if before_path.exists() else []
    after_failures = assert_after(after)
    summary = {
        "script_exit_code": p.returncode,
        "pre_fix_value_assertion_failures_count": len(before_failures),
        "pre_fix_value_assertion_failures": before_failures,
        "post_fix_value_assertion_failures_count": len(after_failures),
        "post_fix_value_assertion_failures": after_failures,
        "post_fix_business_ok": not after_failures,
    }
    (EV / "reaudit13-value-check-summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if not after_failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
