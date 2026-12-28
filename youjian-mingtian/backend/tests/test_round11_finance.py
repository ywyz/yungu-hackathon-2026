"""第十一轮回归：R11-03 历史未确认零次、R11-04 旧库恢复基准、R11-05 财务并发防重复流水。

真实 0007 -> 0008 升级与多线程并发均通过独立子进程内的 TestClient(app) 运行。
"""
from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]


def _run_script(script: str, db_path: Path, extra_env: dict | None = None) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env.update({
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
        "PYTHONDONTWRITEBYTECODE": "1",
        "YJM_DB_PATH": str(db_path),
        "YJM_VISITOR_DB_DIR": str(db_path.parent / "visitors"),
        "YJM_VISITOR_MODE": "0",
        "PYTHONPATH": str(BACKEND_DIR),
    })
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        [sys.executable, "-B", "-X", "utf8", "-c", script],
        cwd=str(BACKEND_DIR), env=env, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=180,
    )


# 子进程公共脚本：在全新库上迁移到 0007，按 0007 真实表结构写入最小完整业务数据
_SETUP_0007 = r"""
import json, os, sqlite3
from pathlib import Path
from alembic import command
from alembic.config import Config

BACKEND = Path.cwd()
cfg = Config(str(BACKEND / 'alembic.ini'))
cfg.set_main_option('script_location', str(BACKEND / 'migrations'))
url = 'sqlite:///' + Path(os.environ['YJM_DB_PATH']).resolve().as_posix()
cfg.set_main_option('sqlalchemy.url', url)
cfg.attributes['url'] = url
cfg.attributes['configure_logging'] = False
command.upgrade(cfg, '0007')

def insert(conn, table, values):
    info = conn.execute(f'PRAGMA table_info("{table}")').fetchall()
    row = {}
    for _cid, name, typ, notnull, dflt, pk in info:
        if name in values:
            row[name] = values[name]
        elif pk and 'INT' in typ.upper():
            continue
        elif dflt is not None:
            continue
        elif notnull or pk:
            t_up = typ.upper()
            if 'DATE' in t_up or 'TIME' in t_up:
                row[name] = '2026-09-24 10:00:00' if 'TIME' in t_up or 'DATE' in t_up and 'DATETIME' in t_up else '2026-09-24'
            elif 'INT' in t_up or 'BOOL' in t_up:
                row[name] = 0
            else:
                row[name] = ''
    cols = ', '.join(f'"{k}"' for k in row)
    marks = ', '.join('?' for _ in row)
    conn.execute(f'INSERT INTO {table} ({cols}) VALUES ({marks})', list(row.values()))

def seed_base(conn):
    insert(conn, 'classrooms', dict(id=1, name='0007合成班', teacher_name='林老师', semester='2026秋',
                                    school_year='2026-2027', demo_focus_date='2026-09-25', demo_epoch=1))
    # 2026-09 取 19 个工作日，2026-11 取 21 个工作日，与月配置一致
    import datetime
    for month, target_count, focus_day in (('2026-09', 19, 25), ('2026-11', 21, 25)):
        y, m = map(int, month.split('-'))
        d = datetime.date(y, m, 1)
        wd = []
        while d.month == m:
            if d.weekday() < 5:
                wd.append(d)
            d += datetime.timedelta(days=1)
        # 保证 2026-09 恰好 19 个工作日（fixture 9/28-30 休园等价效果，直接标记最后几天为休园）
        work_set = set(wd[:target_count])
        d = datetime.date(y, m, 1)
        while d.month == m:
            is_w = 1 if d in work_set else 0
            insert(conn, 'calendar_days', dict(date=d.isoformat(), is_workday=is_w, day_code=f'D{d.day:02d}' if is_w else '', note='' if is_w else '休园'))
            if is_w and d.day <= 24:
                insert(conn, 'day_confirmations', dict(date=d.isoformat(), confirmed_at=f'{d.isoformat()} 08:00:00', confirmed_by='林老师'))
            d += datetime.timedelta(days=1)
        insert(conn, 'month_configs', dict(month=month, meal_rate_cents=1000, workdays=target_count,
                                          care_base_cents=57200, afterschool_fee_cents=10000,
                                          care_tiers=json.dumps([{'ratio': 0.5, 'min_days': 10}]), rule_version='v1'))
    for idx, code in enumerate(('K03', 'K04'), start=3):
        insert(conn, 'children', dict(id=idx, code=code, name=f'幼儿{code}', gender='男', birth_date='2021-01-01',
                                     classroom_id=1, enroll_date='2026-09-01', status='active',
                                     payment_status='paid', afterschool_enrolled=1, afterschool_paid=1,
                                     insurance_status='registered', refund_account_verified='verified', note=''))
"""


def test_r11_03_real_0007_to_0008_unconfirmed_zero_is_unassessed_everywhere(tmp_path):
    db_path = tmp_path / "legacy-zero.db"
    setup = _SETUP_0007 + r"""
conn = sqlite3.connect(os.environ['YJM_DB_PATH'])
seed_base(conn)
# 旧版 069e374 允许写入的未确认零次：count=0, zero_confirmed=0
insert(conn, 'afterschool_assessments', dict(child_id=3, month='2026-11', count=0, zero_confirmed=0, assessed_by='林老师'))
insert(conn, 'afterschool_assessments', dict(child_id=4, month='2026-11', count=0, zero_confirmed=0, assessed_by='林老师'))
conn.commit()
conn.close()
"""
    r0 = _run_script(setup, db_path)
    assert r0.returncode == 0, r0.stderr

    body = r"""
import sqlite3, os
from fastapi.testclient import TestClient
from app.main import app

with sqlite3.connect(os.environ['YJM_DB_PATH']) as c:
    assert c.execute('SELECT version_num FROM alembic_version').fetchone()[0] == '0007'

with TestClient(app) as c:
    with sqlite3.connect(os.environ['YJM_DB_PATH']) as s:
        assert s.execute('SELECT version_num FROM alembic_version').fetchone()[0] == '0008'
        raw_rows = s.execute("SELECT child_id, count, zero_confirmed FROM afterschool_assessments WHERE month='2026-11' ORDER BY child_id").fetchall()
    assert raw_rows == [(3, 0, 0), (4, 0, 0)], ('不得覆盖历史原始核定行', raw_rows)

    r04 = c.get('/api/reports/04', params={'month': '2026-11'}).json()['rows']
    for code in ('K03', 'K04'):
        row = next(x for x in r04 if x['child_code'] == code)
        assert row['assess_count'] is None and '已核定' not in row['assess_label'], row
    rf = c.get('/api/refunds', params={'month': '2026-11'}).json()
    for code in ('K03', 'K04'):
        row = next(x for x in rf['afterschool']['rows'] if x['child_code'] == code)
        assert row['status'] == 'paid_unassessed' and row['count'] is None and row['amount_cents'] is None, row
    assert rf['afterschool']['total_pending'] is True and rf['afterschool']['finalizable'] is False
    r09 = c.get('/api/reports/09', params={'month': '2026-11'}).json()
    assert r09['total_pending'] is True and r09['finalizable'] is False
    ov = c.get('/api/overview', params={'date': '2026-11-25'}).json()
    unassessed = next(x for x in ov['todos']['month_end'] if x['label'] == '晚托已缴费未核定人数')
    assert unassessed['value'] == 2, ov['todos']['month_end']

    # 明确确认零次与正常正数核定继续正常
    assert c.post('/api/afterschool/assess', json={'child_id': 3, 'month': '2026-11', 'count': 0, 'zero_confirmed': True}).status_code == 200
    assert c.post('/api/afterschool/assess', json={'child_id': 4, 'month': '2026-11', 'count': 14, 'zero_confirmed': False}).status_code == 200
    r04b = c.get('/api/reports/04', params={'month': '2026-11'}).json()['rows']
    assert next(x for x in r04b if x['child_code'] == 'K03')['assess_label'] == '已确认零次'
    assert next(x for x in r04b if x['child_code'] == 'K04')['assess_label'] == '已核定 14 次'
print('R11_03_OK')
"""
    r = _run_script(body, db_path)
    assert r.returncode == 0 and "R11_03_OK" in r.stdout, f"{r.stdout}\n{r.stderr}"


def test_r11_04_legacy_19_to_0_to_19_no_history_baseline_and_real_followups(tmp_path):
    db_path = tmp_path / "legacy-restore.db"
    setup = _SETUP_0007 + r"""
conn = sqlite3.connect(os.environ['YJM_DB_PATH'])
seed_base(conn)
insert(conn, 'afterschool_assessments', dict(child_id=3, month='2026-09', count=6, zero_confirmed=0, assessed_by='林老师'))
insert(conn, 'afterschool_assessments', dict(child_id=4, month='2026-09', count=14, zero_confirmed=0, assessed_by='林老师'))
conn.commit()
# 模拟旧版 19 -> 0：只改月配置，不写更正流水、无基准快照
conn.execute("UPDATE month_configs SET workdays=0 WHERE month='2026-09'")
conn.commit()
assert conn.execute("SELECT COUNT(*) FROM refund_adjustments").fetchone()[0] == 0
conn.close()
"""
    assert _run_script(setup, db_path).returncode == 0

    body = r"""
import json, sqlite3, os
from fastapi.testclient import TestClient
from app.main import app

with TestClient(app) as c:
    cfg_url = '/api/settings/month-config?month=2026-09'
    # 升级后恢复 19：不得产生 0→有效金额的虚假流水
    r = c.put(cfg_url, json={'workdays': 19})
    assert r.status_code == 200, r.text
    data = c.get('/api/refunds', params={'month': '2026-09'}).json()
    assert data['adjustments'] == [], ('旧库无基准恢复不得假造流水', data['adjustments'])
    k04 = next(x for x in data['afterschool']['rows'] if x['child_code'] == 'K04')
    assert k04['amount_cents'] == 7368, k04

    # 重复提交相同配置仍无新增流水
    assert c.put(cfg_url, json={'workdays': 19}).status_code == 200
    assert c.get('/api/refunds', params={'month': '2026-09'}).json()['adjustments'] == []

    # 恢复后的有效金额已作为基准：后续真实改核定 14->15 只产生一条 7368->7895（+527）
    r2 = c.post('/api/afterschool/assess', json={'child_id': 4, 'month': '2026-09', 'count': 15, 'zero_confirmed': False})
    assert r2.status_code == 200, r2.text
    adjs = c.get('/api/refunds', params={'month': '2026-09'}).json()['adjustments']
    assert [(a['child_code'], a['category'], a['before_cents'], a['after_cents']) for a in adjs] == [
        ('K04', 'afterschool', 7368, 7895)
    ], adjs
print('R11_04_OK')
"""
    r = _run_script(body, db_path)
    assert r.returncode == 0 and "R11_04_OK" in r.stdout, f"{r.stdout}\n{r.stderr}"


def test_r11_04_trusted_history_different_restore_repeat_and_rollback(tmp_path):
    db_path = tmp_path / "legacy-restore-hist.db"
    setup = _SETUP_0007 + r"""
conn = sqlite3.connect(os.environ['YJM_DB_PATH'])
seed_base(conn)
insert(conn, 'afterschool_assessments', dict(child_id=4, month='2026-09', count=14, zero_confirmed=0, assessed_by='林老师'))
# 可信历史更正流水最后有效金额为 7368（相同恢复不应再记）；另造一条 K03 历史有效值 3000（不同恢复按真实历史基准比较）
insert(conn, 'refund_adjustments', dict(category='afterschool', child_id=4, month='2026-09', before_cents=6000, after_cents=7368, reason='历史调整', detail='', operator='林老师'))
insert(conn, 'refund_adjustments', dict(category='afterschool', child_id=3, month='2026-09', before_cents=2000, after_cents=3000, reason='历史调整', detail='', operator='林老师'))
insert(conn, 'afterschool_assessments', dict(child_id=3, month='2026-09', count=6, zero_confirmed=0, assessed_by='林老师'))
conn.execute("UPDATE month_configs SET workdays=0 WHERE month='2026-09'")
conn.commit()
conn.close()
"""
    assert _run_script(setup, db_path).returncode == 0

    body = r"""
import os, sqlite3
from fastapi.testclient import TestClient
from app.main import app
from app.classroom import repositories as repo
from app.classroom.db import get_db
from app.classroom.services import refund_service

# 正常启动与恢复（此处先测真实历史基准比较，再单独验证回滚）
with TestClient(app) as c:
    cfg_url = '/api/settings/month-config?month=2026-09'
    assert c.put(cfg_url, json={'workdays': 19}).status_code == 200
    adjs = [a for a in c.get('/api/refunds', params={'month': '2026-09'}).json()['adjustments'] if a['reason'] != '历史调整']
    # K04 最后历史有效值 7368 == 恢复值 7368 -> 不新增；K03 最后历史有效值 3000 -> 恢复值 3158 是真实有依据差额
    assert [(a['child_code'], a['before_cents'], a['after_cents']) for a in adjs] == [('K03', 3000, 3158)], adjs

# 回滚验证：独立临时 Session + get_db override，注入 log_refund_diffs 后异常，配置/流水/基准快照全部回滚
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from fastapi.testclient import TestClient as TC
eng = create_engine('sqlite:///' + os.environ['YJM_DB_PATH'], connect_args={'check_same_thread': False})
Factory = sessionmaker(bind=eng, autoflush=False, expire_on_commit=False)
def override_db():
    s = Factory()
    try:
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()

orig_log = refund_service.log_refund_diffs
def boom(*args, **kwargs):
    orig_log(*args, **kwargs)
    raise RuntimeError('模拟事务提交前失败')
refund_service.log_refund_diffs = boom
app.dependency_overrides[get_db] = override_db
try:
    with TC(app, raise_server_exceptions=False) as c2:
        before_cfg = c2.get('/api/settings/month-config', params={'month': '2026-09'}).json()
        r = c2.put('/api/settings/month-config?month=2026-09', json={'workdays': 20})
        assert r.status_code == 500
        after_cfg = c2.get('/api/settings/month-config', params={'month': '2026-09'}).json()
        assert before_cfg == after_cfg, (before_cfg, after_cfg)
finally:
    app.dependency_overrides.clear()
    refund_service.log_refund_diffs = orig_log
print('R11_04B_OK')
"""
    r = _run_script(body, db_path)
    assert r.returncode == 0 and "R11_04B_OK" in r.stdout, f"{r.stdout}\n{r.stderr}"


def test_r11_05_real_concurrent_assess_and_meal_config_ledger_and_visitor_isolation(tmp_path):
    db_path = tmp_path / "concurrent-finance.db"
    script = r"""
import os, sqlite3
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from fastapi.testclient import TestClient
from app.main import app

def adjs(c, month='2026-09'):
    return c.get('/api/refunds', params={'month': month}).json()['adjustments']

with TestClient(app) as c:
    kids = {x['code']: x['id'] for x in c.get('/api/children').json()['rows']}
    for trial in range(10):
        assert c.post('/api/demo/reset').status_code == 200
        b = Barrier(2)
        def assess(_):
            b.wait(timeout=5)
            return c.post('/api/afterschool/assess', json={'child_id': kids['K04'], 'month': '2026-09', 'count': 15, 'zero_confirmed': False}).status_code
        with ThreadPoolExecutor(2) as pool:
            codes = list(pool.map(assess, range(2)))
        rows = [a for a in adjs(c) if a['category'] == 'afterschool' and a['child_code'] == 'K04']
        assert codes == [200, 200], (trial, codes)
        assert len(rows) == 1 and sum(a['diff_cents'] for a in rows) == 527, (trial, rows)
        assert sum(a['after_cents'] - a['before_cents'] for a in rows) == 527

    for trial in range(10):
        assert c.post('/api/demo/reset').status_code == 200
        b = Barrier(2)
        def cfg(_):
            b.wait(timeout=5)
            return c.put('/api/settings/month-config?month=2026-09', json={'meal_rate_cents': 1100}).status_code
        with ThreadPoolExecutor(2) as pool:
            codes = list(pool.map(cfg, range(2)))
        rows = [a for a in adjs(c) if a['category'] == 'meal']
        assert codes == [200, 200]
        assert len(rows) == 2 and sum(a['diff_cents'] for a in rows) == 1600, (trial, rows)
        assert sorted(a['child_code'] for a in rows) == ['K03', 'K04']

    # 不同真实修改按实际顺序保留：连续 14->15->16 链式差额
    c.post('/api/demo/reset')
    assert c.post('/api/afterschool/assess', json={'child_id': kids['K04'], 'month': '2026-09', 'count': 15, 'zero_confirmed': False}).status_code == 200
    assert c.post('/api/afterschool/assess', json={'child_id': kids['K04'], 'month': '2026-09', 'count': 16, 'zero_confirmed': False}).status_code == 200
    rows = [a for a in adjs(c) if a['category'] == 'afterschool' and a['child_code'] == 'K04']
    assert len(rows) == 2 and [(r['before_cents'], r['after_cents']) for r in rows] == [(7368, 7895), (7895, 8421)], rows

# 不同访客库并发写同一费率：各自库独立记账，主库 0 流水
os.environ['YJM_VISITOR_MODE'] = '1'
main_file = os.environ['YJM_DB_PATH']
with sqlite3.connect(main_file) as s:
    main_adj_before = s.execute("SELECT COUNT(*), COALESCE(SUM(after_cents-before_cents),0) FROM refund_adjustments").fetchone()
with TestClient(app) as c:
    ha = {'X-YJM-Visitor': 'FinVisA'}
    hb = {'X-YJM-Visitor': 'FinVisB'}
    assert c.get('/api/meta', headers=ha).status_code == 200
    assert c.get('/api/meta', headers=hb).status_code == 200
    b = Barrier(2)
    def meal(vh):
        b.wait(timeout=5)
        return c.put('/api/settings/month-config?month=2026-09', json={'meal_rate_cents': 1100}, headers=vh).status_code
    with ThreadPoolExecutor(2) as pool:
        codes = list(pool.map(meal, [ha, hb]))
    assert codes == [200, 200]
    vdir = os.environ['YJM_VISITOR_DB_DIR']
    for vid in ('FinVisA', 'FinVisB'):
        p = os.path.join(vdir, f'visitor-{vid}.db')
        with sqlite3.connect(p) as s:
            n = s.execute("SELECT COUNT(*), COALESCE(SUM(after_cents-before_cents),0) FROM refund_adjustments WHERE category='meal'").fetchone()
            assert n[1] == (1600 if n[0] else 0) and n[0] <= 2, (vid, n)
    with sqlite3.connect(main_file) as s:
        assert s.execute("SELECT COUNT(*), COALESCE(SUM(after_cents-before_cents),0) FROM refund_adjustments").fetchone() == main_adj_before
print('R11_05_OK')
"""
    r = _run_script(script, db_path)
    assert r.returncode == 0 and "R11_05_OK" in r.stdout, f"{r.stdout}\n{r.stderr}"
