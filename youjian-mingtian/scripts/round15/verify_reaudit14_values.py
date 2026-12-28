# -*- coding: utf-8 -*-
"""运行未修改的 docs/reaudit-round14/check.py 并按实际金额/日期/分段/事件/待办逐项断言。"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

APP = Path(__file__).resolve().parents[2]
REPO = APP.parent
EV = APP / "docs" / "round15-evidence"


def assert_values(d: dict) -> list[str]:
    fails: list[str] = []
    expected = {
        "original": (["2026-09-03", "2026-09-08"], 2000),
        "calendar_first": (["2026-09-03", "2026-09-08"], 2000),
        "extend": (["2026-09-03", "2026-09-08", "2026-09-09"], 3000),
        "restore_day": (["2026-09-03"], 1000),
        "change_type": (["2026-09-03", "2026-09-08"], 2000),
    }
    for k, (dates, cents) in expected.items():
        r = d[k]["restored"]
        if not (d[k].get("ok") and len(r["08"]) == 1 and r["08"][0]["dates"] == dates
                and r["08"][0]["amount_cents"] == cents and r["ledger"] == cents
                and r["hold"] is False and r["pending"] == []
                and r["2026-09-04"] == [True, "present", "present", "full_present"]):
            fails.append(f"{k}: {json.dumps(r, ensure_ascii=False)}")
    for k in ("contacted", "uncontacted"):
        s = d[k]
        ok_state = (
            s["ok"] and s["contacts"] == (1 if k == "contacted" else 0)
            and all(len(s[st]["rows"]) == 3 and len({x[1] for x in s[st]["rows"]}) == 1
                    and all(x[2] == "returned" for x in s[st]["rows"])
                    and s[st]["home_pending"] == ["K02", "K03"]
                    and s[st]["report_pending"] == ["K02", "K03"]
                    for st in ("restored", "reconfirmed"))
        )
        if not ok_state:
            fails.append(f"{k}: {json.dumps(s, ensure_ascii=False)}")
    return fails


def main() -> int:
    p = subprocess.run([sys.executable, "-B", "-X", "utf8", str(REPO / "docs/reaudit-round14/check.py")],
                       capture_output=True, timeout=300)
    EV.mkdir(parents=True, exist_ok=True)
    (EV / "reaudit14-check-after.json").write_bytes(p.stdout)
    after = json.loads(p.stdout.decode("utf-8"))
    before_p = EV / "pre-fix" / "reaudit14-check-before.json"
    before_fails = assert_values(json.loads(before_p.read_text(encoding="utf-8"))) if before_p.exists() else []
    after_fails = assert_values(after)
    summary = {
        "script_exit_code": p.returncode,
        "script_cases_ok": {k: v["ok"] for k, v in after.items()},
        "pre_fix_value_assertion_failures_count": len(before_fails),
        "post_fix_value_assertion_failures_count": len(after_fails),
        "post_fix_value_assertion_failures": after_fails,
        "post_fix_business_ok": p.returncode == 0 and not after_fails and all(v["ok"] for v in after.values()),
    }
    (EV / "reaudit14-value-check-summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if summary["post_fix_business_ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
