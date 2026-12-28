"""隔离复查无版本表时，应用入口与迁移工具对混合结构的处理。只使用测试样例。"""
from pathlib import Path
import json, os, shutil, sqlite3, subprocess, sys, tempfile
SRC = Path(__file__).resolve().parents[2] / 'youjian-mingtian'
PROBE = """
from fastapi.testclient import TestClient
from app.main import app
import json
with TestClient(app,raise_server_exceptions=False) as c:
    note=c.get("/api/leaves/3/note").json()
    fields={k:note[k] for k in ("segment_uid","content_version","demo_epoch")}
    response=c.post("/api/leaves/3/print",json=dict(**fields,pages=1,result="success"))
    print(json.dumps([c.get("/api/meta").status_code,response.status_code]))
"""
def run():
    with tempfile.TemporaryDirectory(prefix="yj11-intake-",ignore_cleanup_errors=True) as folder:
        tmp=Path(folder)
        for name in ('backend/app','backend/migrations'):
            shutil.copytree(SRC/name,tmp/name,ignore=shutil.ignore_patterns("__pycache__","*.db","*.sqlite*"))
        for name in ('fixtures/demo.json','backend/alembic.ini'):
            (tmp/name).parent.mkdir(exist_ok=True,parents=True)
            shutil.copyfile(SRC/name,tmp/name)
        db=tmp/'snapshot.db'
        def invoke(path,*args):
            env=dict(os.environ, YJM_DB_PATH=str(path),YJM_VISITOR_MODE='0',YJM_VISITOR_DB_DIR=str(tmp/'visitor'),PYTHONUTF8='1',PYTHONPATH='')
            return subprocess.run([sys.executable,'-B',*args],env=env,cwd=tmp/'backend',capture_output=True,encoding='utf8',timeout=45)
        setup=invoke(db,'-c','from app.main import _ensure_schema_and_seed; _ensure_schema_and_seed()')
        if setup.returncode: raise RuntimeError(setup.stderr)
        modes={'supported':None,'extra_required':'ALTER TABLE print_records ADD COLUMN external_ref TEXT NOT NULL',
               'missing_unique':'DROP INDEX uq_leave_segments_segment_uid'}
        for case,sql in modes.items():
            source=tmp/(case+'.db')
            shutil.copyfile(db,source)
            with sqlite3.connect(source) as con:
                con.execute("DROP TABLE alembic_version")
                if sql: con.execute(sql)
            for name,cmd in [('cli',['-m','alembic','upgrade','head']),('prestart',['-m','app.classroom.db_migrate']),('app',['-c',PROBE])]:
                dest=tmp/(case+name+'.db')
                shutil.copyfile(source,dest)
                r=invoke(dest,*cmd)
                with sqlite3.connect(dest) as con:
                    tables={x[0] for x in con.execute("select name from sqlite_master where type='table'")}
                    v=con.execute("select version_num from alembic_version").fetchall() if "alembic_version" in tables else []
                    uid_unique=any(x[2] and [a[2] for a in con.execute("pragma index_info('"+x[1]+"')")]==['segment_uid'] for x in con.execute("pragma index_list(leave_segments)"))
                print(json.dumps(dict(case=case,entry=name,exit=r.returncode,version=v,unique=uid_unique,
                    http=json.loads(r.stdout.splitlines()[-1]) if name=='app' and r.returncode==0 else None,
                    error=r.stderr.splitlines()[-1] if r.returncode else None),ensure_ascii=False),flush=True)
if __name__=='__main__':
    run()
