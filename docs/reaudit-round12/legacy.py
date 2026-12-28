"""用 Git 中的旧版应用初始化合成数据，分副本验证本地升级入口。绝不读取在用库。"""
import io
from contextlib import closing
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import zipfile

BASE = "069e37412215f3b0a017179250fe9d6313c83052"
ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "youjian-mingtian"
PARTS = ["backend/app", "backend/migrations", "backend/alembic.ini", "fixtures/demo.json"]

def invoke(backend, db, args, visitor=None):
    env = dict(os.environ, YJM_DB_PATH=str(db), YJM_VISITOR_DB_DIR=str(visitor or db.parent/"unused"),
               YJM_VISITOR_MODE=str(int(bool(visitor))), PYTHONPATH="", PYTHONUTF8="1")
    return subprocess.run([sys.executable,"-B","-X","utf8",*args],cwd=backend,env=env,
                          capture_output=True,encoding="utf8",timeout=70)

APP = """
import json
from app.main import app
from fastapi.testclient import TestClient
with TestClient(app,raise_server_exceptions=False) as c:
    r = c.get('/api/meta',headers={'X-YJM-Visitor':'Check12'})
    print(json.dumps([r.status_code,r.json().get('detail','')],ensure_ascii=False))
"""

def state(path):
    with closing(sqlite3.connect(path)) as db:
        tables = [r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        return dict(version=db.execute("SELECT version_num FROM alembic_version").fetchall() if "alembic_version" in tables else [],
                    name=db.execute("SELECT name FROM classrooms").fetchall(),
                    records=db.execute("SELECT COUNT(*) FROM attendance_records").fetchone()[0],
                    uid=any(r[1]=='segment_uid' for r in db.execute("PRAGMA table_info(leave_segments)")),
                    claims='print_batch_page_confirmations' in tables)

def main():
    with tempfile.TemporaryDirectory(prefix="yj12-versions-",ignore_cleanup_errors=True) as d:
        tmp=Path(d)
        raw=subprocess.check_output(["git","archive","--format=zip",BASE,"--",
                                     *["youjian-mingtian/"+p for p in PARTS]],cwd=ROOT)
        zipfile.ZipFile(io.BytesIO(raw)).extractall(tmp/"old")
        old=tmp/"old/youjian-mingtian/backend"
        current=tmp/"new/backend"
        for p in PARTS:
            path=tmp/"new"/p
            path.parent.mkdir(exist_ok=True,parents=True)
            if (SOURCE/p).is_dir():
                shutil.copytree(SOURCE/p,path,ignore=shutil.ignore_patterns("__pycache__","*.db","*.sqlite*"))
            else:
                shutil.copyfile(SOURCE/p,path)
        methods={"app":["-c",APP],"module":["-m","app.classroom.db_migrate"],
                 "cli":["-m","alembic","upgrade","head"],"visitor":["-c",APP]}
        kinds=["original_startup","normal_0007","incompatible_0007"]
        if len(sys.argv)==2:
            # 可选参数仅限保留的第十一轮源码目录。另拷贝源码及虚构样例，不复制库。
            previous=Path(sys.argv[1]).resolve()
            for p in PARTS:
                dest=tmp/"previous"/p
                dest.parent.mkdir(exist_ok=True,parents=True)
                if (previous/p).is_dir():
                    shutil.copytree(previous/p,dest,ignore=shutil.ignore_patterns("__pycache__","*.db","*.sqlite*"))
                else:
                    shutil.copyfile(previous/p,dest)
            kinds.append("via_round11")
        for kind in kinds:
            master=tmp/(kind+".db")
            initial=tmp/"original_visitors"
            if kind in ("normal_0007","incompatible_0007"):
                seed = """from alembic import command
from alembic.config import Config
from pathlib import Path
import os
cfg=Config("alembic.ini")
cfg.set_main_option("sqlalchemy.url", "sqlite:///"+Path(os.environ["YJM_DB_PATH"]).as_posix())
command.upgrade(cfg,"0007")
"""
                built=invoke(old,master,["-c",seed])
                if built.returncode:
                    raise RuntimeError(built.stderr)
            invoke(old,master,["-c",APP]).check_returncode()
            if kind=="via_round11":
                r11=invoke(tmp/"previous/backend",master,["-c",APP])
                r11.check_returncode()
                assert json.loads(r11.stdout.splitlines()[-1])[0]==200
                assert state(master)["version"]==[("0008",)]
            if kind=="original_startup":
                p=invoke(old,master,["-c",APP],initial)
                p.check_returncode()
                assert json.loads(p.stdout.splitlines()[-1])[0] == 200
            with closing(sqlite3.connect(master)) as db, db:
                db.execute("UPDATE classrooms SET name='CHECK_12'")
                if kind=="incompatible_0007":
                    db.execute("ALTER TABLE print_records ADD COLUMN external_ref TEXT NOT NULL")
            for method,args in methods.items():
                visitor=None
                target=tmp/(kind+"_"+method+".db")
                if method=="visitor":
                    visitor=tmp/(kind+"_visitor")
                    visitor.mkdir()
                    probe=visitor/"visitor-Check12.db"
                    shutil.copyfile(initial/"visitor-Check12.db" if kind=="original_startup" else master,probe)
                    with closing(sqlite3.connect(probe)) as db, db:
                        db.execute("UPDATE classrooms SET name='CHECK_12_VISITOR'")
                else:
                    probe=target
                    shutil.copyfile(master,probe)
                before=state(probe)
                run=invoke(current,target,args,visitor)
                detail=run.stderr.splitlines()[-1] if run.returncode else ""
                http=None
                if not run.returncode and method in ("app","visitor"):
                    http,detail=json.loads(run.stdout.splitlines()[-1])
                print(json.dumps(dict(kind=kind,method=method,before=before,after=state(probe),code=run.returncode,
                                      http=http,info=detail.replace(str(tmp),"TEMP").replace(tmp.as_posix(),"TEMP")),
                                 ensure_ascii=False),flush=True)
if __name__=="__main__":
    main()
