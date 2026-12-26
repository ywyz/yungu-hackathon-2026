"""Regenerate the four-child roadshow snapshots with the project's backend Python."""
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parent
BASE = "33eb600a059d97b80d939e3b8b4ebabb78cb9c2f"
ACTIONS = ("confirm-rest", "extend-ding", "afterschool-ding-15")


def scenario(client, key):
    client.post("/api/demo/reset").raise_for_status()
    for flag, action in zip(key, ACTIONS):
        if flag == "1":
            client.post("/api/demo/" + action).raise_for_status()

    def get(path):
        return client.get("/api/" + path).raise_for_status().json()

    def report(code):
        return get(f"reports/{code}?month=2026-09")

    data = {
        "overview": get("overview"),
        "day": get("attendance/day?date=2026-09-25"),
        "refund": get("refunds?month=2026-09"),
        "notes": report("10")["notes"],
        "leaveRows": report("07")["rows"],
        "mealRows": report("08")["rows"],
        "sickRows": report("11")["rows"],
    }
    # The API records the machine clock. Use fictional times on the demo day
    # so that rebuilding the self-contained page yields identical content.
    if data["day"]["confirmed_at"]:
        data["day"]["confirmed_at"] = "2026-09-25 08:30:00"
    for change in data["refund"]["adjustments"]:
        change["created_at"] = "2026-09-25 " + (
            "16:00:00" if change["category"] == "afterschool" else "09:15:00"
        )
    assert len(data["notes"]) == 5
    assert len(data["sickRows"]) == 2
    assert data["day"]["confirmed"] == (key[0] == "1")
    assert data["day"]["counts"] == data["overview"]["attendance"]
    assert sum(r["count"] for r in data["leaveRows"]) == sum(r["days"] for r in data["mealRows"])
    assert data["refund"]["meal"]["total_cents"] == (17000 if key[1] == "1" else 16000)
    assert data["refund"]["care"]["total_cents"] == (45760 if key[1] == "1" else 28600)
    assert data["refund"]["afterschool"]["total_cents"] == (11053 if key[2] == "1" else 10526)
    return data


def capture(tmp):
    # Use only the pinned demo source and its committed fictional sample.
    archive = subprocess.check_output(
        ["git", "archive", "--format=zip", BASE, "youjian-mingtian/backend/app", "youjian-mingtian/fixtures/demo.json"],
        cwd=ROOT.parent,
    )
    with zipfile.ZipFile(io.BytesIO(archive)) as files:
        files.extractall(tmp)
    os.environ["YJM_DB_PATH"] = str(tmp / "roadshow.sqlite3")
    sys.path.insert(0, str(tmp / "youjian-mingtian/backend"))
    from fastapi.testclient import TestClient
    from app.main import app
    from app.classroom.db import engine

    try:
        with TestClient(app) as client:
            return {k: scenario(client, k) for k in (f"{i:03b}" for i in range(8))}
    finally:
        engine.dispose()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="yjm-roadshow-") as tmp:
        snapshots = capture(Path(tmp))
    text = json.dumps(snapshots, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    (ROOT / "snapshots.js").write_text("window.SNAPSHOTS = " + text + ";\n", encoding="utf-8")
