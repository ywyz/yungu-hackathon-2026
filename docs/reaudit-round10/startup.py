"""独立的启动路径检查，仅在临时目录中运行合成库，输出观察值，不会导入工作区的 app。"""
from __future__ import annotations
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[2] / "youjian-mingtian"
PROBE = """
import json, os, sqlite3, sys
from pathlib import Path
from app.classroom.db import Base, engine, visitor_session_factory
from app.classroom.db_migrate import upgrade_database_to_head
from app.main import app
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
mode = sys.argv[1]
path = Path(os.environ["YJM_DB_PATH"])
def stats(p):
    if not p.is_file():
        return {"exists":False}
    with sqlite3.connect(p) as c:
        tables = [r[0] for r in c.execute("select name from sqlite_master where type='table'")]
        return dict(tables=len(tables), revision=c.execute('select version_num from alembic_version').fetchall() if "alembic_version" in tables else [],
                    old_batch=c.execute("select count(*) from print_batches where created_by='HISTORY_MARK'").fetchone()[0] if "print_batches" in tables else None,
                    class_count=c.execute("select count(*) from classrooms").fetchone()[0] if "classrooms" in tables else None)
data = {}
if mode.startswith("history"):
    if mode == 'history_visitor':
        path=Path(os.environ["YJM_VISITOR_DB_DIR"]) / 'visitor-Check1.db'
        path.parent.mkdir(parents=True,exist_ok=True)
    e=create_engine("sqlite:///"+path.as_posix())
    upgrade_database_to_head(e, "0007")
    e.dispose()
    with sqlite3.connect(path) as c:
        c.execute("insert into print_batches (month,created_at,created_by,pages_json,status) values ('2026-09','2026-12-26 10:00:00','HISTORY_MARK','[]','pending')")
    data['before']=stats(path)
if mode=='cli':
    upgrade_database_to_head(engine,'0007')
    with sqlite3.connect(path) as c:
        c.execute("drop table alembic_version")
    engine.dispose()
    import subprocess
    run=subprocess.run([sys.executable,'-B','-m','alembic','upgrade','head'],capture_output=True,text=True)
    data['cli_code']=run.returncode
    data['cli_error']=next((x for x in run.stderr.splitlines() if 'already exists' in x),'')
    data['after_cli']=stats(path)
try:
    with TestClient(app) as cl:
        data['meta']=cl.get('/api/meta',headers={'X-YJM-Visitor':'Check1'}).status_code
except Exception as exc:
    data['error']=str(exc).splitlines()[0][:160]
data['after']=stats(path)
if mode=='relative':
    data['other_file']=stats(Path('backend') / path)
print(json.dumps(data,ensure_ascii=False))
"""
def main():
    with tempfile.TemporaryDirectory(prefix="yj-r10-check-") as d:
        root = Path(d)
        b = root / "backend"
        for item in ("app", "migrations"):
            shutil.copytree(SOURCE / "backend" / item,b / item,ignore=shutil.ignore_patterns("__pycache__", "*.db", "*.sqlite*"))
        shutil.copyfile(SOURCE / "backend" / "alembic.ini", b / "alembic.ini")
        (root / "fixtures").mkdir()
        shutil.copyfile(SOURCE / "fixtures" / "demo.json",root / "fixtures" / "demo.json")
        result = {}
        for mode in ("history_main","history_visitor","relative","cli"):
            env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1",PYTHONPATH=str(b),PYTHONUTF8="1",
                     YJM_DB_PATH="relative.db" if mode=="relative" else str(root / (mode+".db")),
                     YJM_VISITOR_DB_DIR=str(root/"visitors"),YJM_VISITOR_MODE=str(int(mode=="history_visitor")))
            p=subprocess.run([sys.executable, "-B", "-c", PROBE, mode],cwd=b if mode=="cli" else root,
                             env=env,capture_output=True,text=True,encoding='utf-8',timeout=90)
            if p.returncode:
                raise RuntimeError(p.stderr)
            result[mode]=json.loads(p.stdout.splitlines()[-1])
        print(json.dumps(result, ensure_ascii=False, indent=2))
if __name__=="__main__":
    main()
