"""用 069e374 旧接口产生数据，再以当前工作区副本启动同一临时库。并发时序可能随调度变化。"""
import io, os, shutil, subprocess, sys, tempfile, zipfile
from pathlib import Path

project = Path(__file__).resolve().parents[2] / "youjian-mingtian"
files = ["backend/app", "backend/migrations", "backend/alembic.ini", "fixtures/demo.json"]
shared = """
import os, sqlite3
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from fastapi.testclient import TestClient
from app.main import app
from app.classroom.db import engine
assert os.path.samefile(os.path.dirname(engine.url.database), os.path.dirname(os.environ["YJM_DB_PATH"])) and os.path.basename(engine.url.database) == "audit.db"
cfg = '/api/settings/month-config?month=2026-09'
def assess(n, count=0, month='2026-11'):
    return c.post('/api/afterschool/assess', json=dict(child_id=n, month=month, count=count, zero_confirmed=False)).status_code
def diffs():
    return [(x['child_code'], x['category'], x['before_cents'], x['after_cents']) for x in c.get('/api/refunds?month=2026-09').json()['adjustments']]
def summary():
    a = c.get('/api/reports/04?month=2026-11').json()['rows']
    b = c.get('/api/reports/09?month=2026-11').json()
    print('04', [x['assess_label'] for x in a if x['child_code'] in ('K03','K04')])
    print('09', {k:b[k] for k in ['total_cents','total_pending','finalizable']})
if not os.path.exists(os.environ["YJM_DB_PATH"]):
    from alembic import command
    from alembic.config import Config
    ac=Config('alembic.ini')
    ac.set_main_option('sqlalchemy.url','sqlite:///'+os.environ['YJM_DB_PATH'])
    command.upgrade(ac, '0007')
with TestClient(app) as c:
    with sqlite3.connect(os.environ['YJM_DB_PATH']) as sql:
        print('schema', sql.execute('select version_num from alembic_version').fetchone()[0])
    rows = c.get('/api/children').json()['rows']
    ids = {x['code']:x['id'] for x in rows}
"""
old = """
    for x in rows:
        if x['code'] in ('K03','K04'):
            assert c.put(f"/api/children/{x['id']}", json=x|{'refund_account_verified':'verified'}).status_code == 200
            assert assess(x['id']) == 200
    summary()
    print('old workdays',c.get(cfg).json()['workdays'], 'entries', diffs())
    assert c.put(cfg, json={'workdays':0}).status_code == 200
    print('old workdays',c.get(cfg).json()['workdays'], 'entries', diffs())
"""
new = """
    summary()
    print('re-submit count=0 without confirmation', assess(ids['K04']))
    assert c.put(cfg, json={'workdays':19}).status_code == 200
    print('restored to 19 after upgrade', diffs())
    assert c.post('/api/demo/reset').status_code == 200
    for w in (0,19):
        assert c.put(cfg,json={'workdays':w}).status_code == 200
    print('control: fresh DB 19 to 0 to 19', diffs())
    for kind in ['assess','config']:
        def submit(_):
            ready.wait(timeout=5)
            if kind == 'assess':
                return assess(ids['K04'],15,'2026-09')
            return c.put(cfg,json={'meal_rate_cents':1100}).status_code
        for i in range(10):
            ready = Barrier(2)
            assert c.post('/api/demo/reset').status_code == 200
            with ThreadPoolExecutor(2) as pool:
                codes = list(pool.map(submit,range(2)))
            rows = diffs()
            print('parallel', kind, i+1, codes, rows)
            if len(rows) > len(set(rows)):
                break
"""
with tempfile.TemporaryDirectory(prefix='yjm_finance_repro_') as folder:
    tmp = Path(folder)
    env = {**os.environ,'YJM_DB_PATH':str(tmp/'audit.db'),'YJM_VISITOR_DB_DIR':str(tmp/'visitors'),'YJM_VISITOR_MODE':'0','PYTHONPATH':''}
    data = subprocess.check_output(['git','archive','--format=zip','069e37412215f3b0a017179250fe9d6313c83052','--',*['youjian-mingtian/'+x for x in files]],cwd=project.parent)
    zipfile.ZipFile(io.BytesIO(data)).extractall(tmp/'old')
    for name in files:
        src, dest = project/name, tmp/'new'/'youjian-mingtian'/name
        dest.parent.mkdir(parents=True, exist_ok=True)
        if src.is_dir():
            shutil.copytree(src,dest,ignore=shutil.ignore_patterns('__pycache__'))
        else:
            shutil.copyfile(src,dest)
    for ver, code in [('old',old),('new',new)]:
        subprocess.run([sys.executable,'-B','-X','utf8','-c',shared+code], cwd=tmp/ver/'youjian-mingtian'/'backend',env=env,check=True)
