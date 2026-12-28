# 《幼见明天》第十一轮修复报告（稳定性与数据一致性修复：R11-01 至 R11-10）

日期：2026-12-27 ｜ 结论：**R11-01 至 R11-10 全部处理并完成修前复现、红测、最小源码修复与修后实测；未新增任何业务功能，未提交、未暂存（git add）、未推送、未合并、未部署。**

- 证据目录：`youjian-mingtian/docs/round11-evidence/`
- 可重复验证脚本：`youjian-mingtian/scripts/round11/`
- 图例：〔pytest〕=后端 TestClient/SQLite 或独立子进程真实测试；〔真实并发〕=`ThreadPoolExecutor + Barrier` 向同一隔离服务同时发真实请求并核对 SQLite 终态；〔Chrome〕=无头 Chrome 真实鼠标坐标点击按钮/下拉/页签，CDP Fetch 在 Request 阶段挂起、放行或 failRequest 构造指定先后次序（不改写业务响应以冒充后端结果）；〔PDF〕=本机无头 Chrome 临时输出 PDF 并用 `scripts/round10/pdf_text.py` 抽取真实文字逐页核对，不调用实体打印机。
- 数据与环境保护：所有测试均使用虚构数据、全新系统临时目录和独立临时库（显式设置 `YJM_DB_PATH` / `YJM_VISITOR_DB_DIR` / `YJM_VISITOR_MODE`），自启自停测试服务与 Chrome。全程拦截 `ai.yungu.org` / `tracker.js` 外部统计。未读写在用真实库或仓库默认 `backend/data/classroom.db`。

---

## 1. 当前 Git 版本及工作区状态

| 项目 | 实测值 |
| --- | --- |
| 仓库与应用目录 | 仓库根 `C:\Users\yw980\code\hackthon`，应用根 `C:\Users\yw980\code\hackthon\youjian-mingtian` |
| 分支与基线 | 分支 `main`，HEAD `069e37412215f3b0a017179250fe9d6313c83052`（与任务指定基线完全一致） |
| 开工前状态 | 第十轮修复成果全部在未提交工作区（含未跟踪的 `db_migrate.py`、`0008` 迁移、5 个 `test_round10_*.py`、`docs/reaudit-round10/`、`round10-report.md` 等），与任务说明一致 |
| 本轮保留原则 | 完整保留第十轮已有修复与 `docs/reaudit-069e374/`、`docs/reaudit-round10/` 审阅资料；未执行 `git reset`、`git clean`、任何 `git add`、`commit`、`push`；`git status` 中第十轮未提交修改均仍在原位 |
| 未触碰范围核验 | `backups/`、`roadshow/`、`paper-trace/`、`kindergarten-manager-next`、`app.config.json`、`.gitignore`（`git diff` 为空）、`requirements.txt`、`frontend/package.json` 均未修改 |
| 已发布迁移与默认库 | `migrations/versions/0001`–`0007` 零改动，`0008` 迁移文件内容未改、未新增 `0009`；仓库默认 `backend/data/classroom.db` 本轮从未读写迁移，大小仍为 `110592` 字节、修改时间仍为 `2026-12-26 19:05:25`（由 `test_round10_visitor_migration` 自动守护断言及脚本核验） |
| 历史证据目录 | `youjian-mingtian/docs/round10-evidence/` 在 12:00 之后被修改的文件数为 **0**；复跑第十轮脚本时通过临时副本把证据重定向到 `docs/round11-evidence/r10-replay/` |
| Python / Node | Python 3.14（`backend/.venv`）；Node v26.x；npm 命令使用 `npm.cmd`；未新增或升级依赖 |

---

## 2. 逐项修复结果（R11-01 至 R11-10）

### R11-01　旧数据库启动时可能自动清空历史数据（P0）【已修复，实测通过】

- **修前复现步骤**：
  1. 用 Alembic 构造带版本戳 `0007` 的库，清空/保持 `classrooms` 为空，仅向 `print_batches` 插入 1 行 `created_by='HISTORY_MARK'` 的历史批次；
  2. 分别作为主库（lifespan `_ensure_schema_and_seed`）和预先放在访客目录的 `visitor-Check1.db`（访客首次访问 `/api/meta`）启动应用，随后重复访问/重启。
- **修前实际结果**（`docs/reaudit-round10/startup.py` 修前实跑）：主库与访客库均迁移到 `0008` 后返回 200，原打印批次从 **1 条变为 0 条**，`classrooms` 从 0 变成 1（自动调用 `demo_service.reset` 清库并 seed）。
- **根本原因**：`main.py` 与 `db.py:visitor_session_factory` 仅判断 `get_classroom(db) is None`（班级行不存在）就调用全量清库 `demo_service.reset`；`reset` 会删除 `print_batches`、打印历史、假段、考勤、核定等全部业务表并重建演示数据。
- **修改文件及具体函数**：
  - `backend/app/classroom/services/demo_service.py`：新增 `ensure_demo_seed`、`_business_table_counts`（显式 `reset` 函数未改逻辑）；
  - `backend/app/main.py`：`_ensure_schema_and_seed`；
  - `backend/app/classroom/db.py`：`visitor_session_factory`、`get_db`。
- **修复方法**：
  1. 迁移到 head 后，`ensure_demo_seed` 先查 `classrooms` 行数：`classrooms > 0` 直接视为已有空间（返回 `existing`，不 seed）；`classrooms = 0` 时统计 `sqlite_master` 中除 `alembic_version`/`sqlite_%` 外的**全部实际业务表**行数（含 ORM 外业务表）；
  2. **只有所有业务表行数均为 0**（首次启动空库）才调用原有 `reset(db)` 写入虚构演示数据；
  3. `classrooms` 缺失但任一业务表非空时，抛带残留表名与行数的明确 `RuntimeError`（“缺少班级信息但仍有历史业务数据……已完整保留原数据并停止自动初始化演示数据”），**绝不调用 `reset`**；
  4. 主库 lifespan 捕获异常 rollback 后向上抛出，启动失败；访客库初始化异常时 rollback、关闭并 `dispose()` engine、**不写入 `_visitor_sessions` 缓存**；对初始化前已存在的文件（含 0 字节文件，`path_preexisted = path.exists()`）失败时**绝不删除**；HTTP 层返回 **503** 且 `detail` 包含明确原因，不回落主库；
  5. 用户主动调用 `POST /api/demo/reset` 仍走原 `demo_service.reset`，行为不变（显式 `get_write_db` 受保护提交）。
- **修复后实测结果**：
  - Codex `startup.py` 修后实跑（`round11-evidence/codex-replays/startup.txt`）：`history_main` 启动报错含明确原因，`old_batch` 保持 **1**、`class_count` 保持 **0**；`history_visitor` `/api/meta` 返回 **503**，`old_batch` 保持 **1**、不回落主库。
  - 主库连续两次异常启动失败均保留原批次且不写缓存；人工向临时库恢复班级行（`恢复后的班级`）后重启成功，`old_batch` 仍为 1、幼儿列表不补入演示幼儿、迁移版本为 `0008`。
  - 访客库失败两次均 503、不在 `_visitor_sessions` 中、文件与历史批次原样保留；人工恢复班级行后再次 `visitor_session_factory` 成功并发布缓存；新访客失败清理仅针对初始化前不存在的新文件（第十轮 `test_r10_16_init_failure_not_cached_retry_recovers` 继续通过）。
  - 首次空库主库自动 seed 4 名虚构幼儿，第二次重启不重复 seed、修改过的姓名与轮次保留；用户显式 `POST /api/demo/reset` 正常恢复。
- **对应测试与证据**：`test_round11_startup.py` 的 `test_r11_01_*`（4 项，覆盖主库、访客库、首次、重复启动、异常恢复与显式重置）；证据 `pytest-final.txt`、`codex-replays/startup.txt`。

---

### R11-02　数据库迁移和运行时数据库路径不一致（P1）【已修复，实测通过】

- **修前复现步骤**：
  1. 模拟应用根目录启动，设相对路径 `YJM_DB_PATH=relative.db`，从根目录导入 `app.main:app`；
  2. 构造完整业务结构但删除 `alembic_version` 表的 0005/0006/0007/0008 库，执行 `alembic upgrade head`（原 `start.bat` 前置命令）。
- **修前实际结果**：根目录生成 0 张表的 `relative.db` 而 `backend/relative.db` 有 16 张表并到 `0008`，应用报 `no such table: classrooms`；无版本表库 `alembic upgrade head` 退出码 1，报 `table classrooms already exists`（`startup.py` 修前 `relative` 与 `cli` 段实证）。
- **根本原因**：
  1. `db.py` 用 `Path(YJM_DB_PATH)`（相对 CWD），`db_migrate._sqlite_url_from_path` 却把相对路径硬编码拼到 `BACKEND_DIR`，`env.py` 对相对 `YJM_DB_PATH` 也拼到 `BACKEND_DIR`，三方基准目录不一致；未设环境变量时 ini 的 `./data/classroom.db` 又随 CLI 的 CWD 漂移；
  2. 直接 `alembic upgrade head` 对已建业务表但未 stamp 的库从 `0001` 开始建表导致冲突；`db_migrate` 的退化推断只用“列子集包含”判断旧版本，缺表/额外表也可能误判并 stamp。
- **修改文件及具体函数**：
  - `backend/app/classroom/db_migrate.py`：`resolve_db_path`（新增）、`_sqlite_url_from_path`、`normalize_url`、`_infer_legacy_revision`、新增静态结构哈希表 `_REVISION_SCHEMA_HASHES`、新增 `prepare_unstamped_connection`、新增 `__main__` 模块入口（`python -B -m app.classroom.db_migrate`）；
  - `backend/app/classroom/db.py`：`DB_PATH`、`_visitor_db_dir`、`_make_engine`；
  - `backend/migrations/env.py`：`_abs_sqlite_url`（新增）、`_resolve_url`、`run_migrations_online`；
  - `scripts/start.bat`：第 41 行前置迁移改为 `uv run python -B -m app.classroom.db_migrate`（**保持 GBK 无 BOM、82 行 CRLF 换行**，脚本逐字节核验通过）。
- **修复方法**：
  1. **统一解析规则**：显式 `YJM_DB_PATH` 的相对路径一律相对进程当前工作目录 `Path.cwd()` 解析并 `.resolve()` 为绝对路径；运行时 `_make_engine`、程序化迁移 `normalize_url`、CLI `env.py` 共用 `resolve_db_path`。ini 默认 `./data/classroom.db` 固定相对 `alembic.ini` 所在 `backend` 目录解析（与运行时默认值 `BACKEND_DIR/data/classroom.db` 恒等）；相对 `YJM_VISITOR_DB_DIR` 同样按 CWD 规范化。URL 优先级仍为 `attributes['url']` > 显式覆盖 ini 的 `set_main_option` > `YJM_DB_PATH` > ini 默认。
  2. **无版本表历史库安全升级**：
     - `python -m app.classroom.db_migrate` 直接调用与应用完全相同的 `upgrade_database_to_head`（`start.bat` 用它与应用迁移入口彻底统一）；
     - 直接 CLI `alembic upgrade head` 时，`env.py` 在非 app-managed tag 下先调用 `prepare_unstamped_connection`：若已有非空版本行直接跳过；无版本行且有业务表时计算当前连接的表/列签名并比对离线生成的 8 个历史版本精确 SHA-256 指纹（指纹按精确表集合与精确列集合计算，多表、少表、多列均不匹配），匹配后通过原生 SQL 写入推断出的旧版本号并**立即 `connection.commit()`**（解决 SQLite non-transactional DDL 下未提交版本行被回滚的问题），随后正常 `context.run_migrations()` 增量升级到 head；当前完整 metadata 的未 stamp `create_all` 库写入 head；
     - **不在 `env.py` 内嵌套调用 Alembic `command.*`**（实测 Alembic 模块级 context 代理不可重入，嵌套会抛 `KeyError: 'script'/'config'`），指纹预计算后纯哈希比对，零嵌套；
     - 无法精确识别的结构直接抛 `RuntimeError` 安全停止，不写 `alembic_version`，不删表、不改原数据。
  3. `db_migrate._infer_legacy_revision` 同步收紧为精确结构指纹匹配（移除宽松的子集退化匹配）；历史迁移文件零改动。
- **修复后实测结果**：
  - Codex `startup.py` 修后：`relative` 的 `/api/meta` 200，目标库 16 表且到 `0008`，`backend/relative.db` 为 `{"exists": false}`；`cli` 段 `alembic upgrade head` 返回码 **0**、版本 `0008`、`meta` 200。
  - pytest 覆盖：应用根 CWD + 相对 `YJM_DB_PATH` 时运行时 `engine.url.database` 与 `Path.cwd()/relative.db` 完全一致且 backend 下无同名库；CWD=应用根下 CLI 同样迁移同一文件；无版本表 `0005/0006/0007/0008`（参数化 4 例）经 CLI `alembic upgrade head` 全部升级到 `0008`，原班级名与标记数据保留（0005/0006 因 0007 才新增 `demo_epoch` 列按迁移规则回填默认 1，已注明）；未知结构（`weird_col` 表）应用辅助与版本表均拒绝，原 `KEEP_ME`/`DO_NOT_LOSE` 数据完整。
  - `replay_extra_r11.py` 用 venv Python 执行与 `start.bat` 第 41 行同一模块入口，覆盖无版本表 0005/0006/0007、已 stamp 0007、全新空文件、相对路径 CWD、未知结构 7 个场景全部符合预期（未知结构非零退出且 `custom_only` 数据 `KEEP` 保留）。
  - `start.bat` 字节核验：非 UTF-8 BOM、GBK 解码通过、CRLF 82 行且无裸 LF。
- **对应测试与证据**：`test_round11_startup.py` 的 `test_r11_02_*`（**7 个用例**：相对路径 1 + 参数化无版本表 4 + 编码检查 1 + 未知结构 1；另有原有 R10 迁移回归在 203 项全量中）；`extra-r11-verifications.json` 的 `bat_migration_module`；`codex-replays/startup.txt`。

---

### R11-03　旧版未确认零次的晚托记录仍可定案（P1）【已修复，实测通过】

- **修前复现步骤**：用 `069e374` 旧接口给 2026-11 的 K03、K04（均已核验账户）保存 `count=0, zero_confirmed=false`，再将库升级到第十轮 `0008`，读取退费页/04/09/首页与打印。
- **修前实际结果**：04 显示 `['已核定 0 次', '已核定 0 次']`，09 返回 `{'total_cents': 0, 'total_pending': False, 'finalizable': True}`，首页晚托未核定人数不计这 2 人（`finance.py` 修前实测）。
- **根本原因**：R10 只在写入端 `assess_afterschool` 拒绝 `count=0, zero_confirmed=False`，读取端 `refund_service.compute`、`report_service` 04 分支和 `overview_service` 仍把记录存在/有 count 值就视为已核定。
- **修改文件及具体函数**：
  - `backend/app/classroom/services/refund_service.py`：新增 `assessment_status_count`、`has_effective_assessment`，`compute` 晚托状态计算；
  - `backend/app/classroom/services/report_service.py`：`report_01_to_05` 的 `04` 分支（09 直接复用 `compute` 自动一致）；
  - `backend/app/classroom/services/overview_service.py`：`overview` 中 `assessments` 映射与 `afterschool_unassessed` 条件；
  - `frontend/src/classroom/utils/printJobs.ts`：`afterschoolPrintJob` 对 `status/count` 做一致防御判断（其余前端状态直接消费后端统一的 `paid_unassessed` + `count:null` + `amount_cents:null`，无需重复造规则）。
- **修复方法**：统一把 `a is None` 或（未勾 `zero_confirmed` 且 `count` 为空或 `<=0`）判为 `paid_unassessed, count=None, amount=None`；只有 `zero_confirmed=True` 才是明确零次（0 元），只有正整数次数才是 `assessed`。**不改迁移、不改写数据库原始行**（测试核验 SQLite 原行仍为 `(count=0, zero_confirmed=0)`），后续教师显式合法提交才正常更新并记流水。
- **修复后实测结果**：
  - 真实 `0007 -> 0008` 升级测试：升级后原始两行 `(3,0,0),(4,0,0)` 不变；04 为 `已缴费未核定` 且 `assess_count=None`；退费接口与 09 状态为 `paid_unassessed`、金额 `None`、`total_pending=True`、`finalizable=False`；首页“晚托已缴费未核定人数”为 **2**。随后明确提交 `count=0, zero_confirmed=True` 与 `count=14, zero_confirmed=False` 均 200，04 分别显示 `已确认零次` 与 `已核定 14 次`。
  - Codex `finance.py` 修后实跑：04 `['已缴费未核定', '已缴费未核定']`，09 `{'total_cents': 0, 'total_pending': True, 'finalizable': False}`，重新提交未确认零次返回 400。
  - 真实 Chrome：退费页 2026-11 晚托（09）页签显示 K03/K04 `已缴费未核定`、`—`、`未核（待核）`、合计 `合计待核（不出确定总额）`（截图 `r11-03-refund-page-unconfirmed-zero.png` 已视觉复核）；`#/print/04` 与 `#/print/09` 纸面 DOM 与 09 PDF 抽取文字均含 `已缴费未核定` 且不含 `已核定 0 次`（`r11-09-legacy-unconfirmed-zero-pending.pdf`）。
- **对应测试与证据**：`test_round11_finance.py::test_r11_03_real_0007_to_0008_unconfirmed_zero_is_unassessed_everywhere`；`round11-browser-checks.json` 的 `r11_03_browser_refund_04_09_paper_and_pdf_consistent`；`codex-replays/finance.txt`。

---

### R11-04　旧库待核金额恢复后产生虚假退费流水（P1）【已修复，实测通过】

- **修前复现步骤**：在 `069e374` 的 0007 库把 9 月工作日从 19 改为 0（旧版不写更正流水，也无基准快照），升级到第十轮后把工作日恢复为 19。
- **修前实际结果**：产生 K03 晚托 `0→3158`、K04 保教 `0→28600`、K04 晚托 `0→7368` 三笔流水，合计虚增 **39126 分（391.26 元）**（`finance.py` 修前实测）。
- **根本原因**：`log_refund_diffs` 在 `before` 为 `None` 时依次找快照、最后历史流水 `after_cents`，两者都没有（旧库 19→0 未留快照和流水）时回退为 `b = 0`，把“旧库缺历史基准”误当成“明确 0 元”。
- **修改文件及具体函数**：
  - `backend/app/classroom/services/refund_service.py`：`log_refund_diffs`（新增可选参数 `initial_zero_keys` 与无基准恢复分支）；
  - `backend/app/classroom/services/finance_service.py`：`assess_afterschool`（在修改前用 `has_effective_assessment` 记录 `first_effective`，显式传 `initial_zero_keys={(child_id, "afterschool")}`；`update_month_config` 不传该集合）。
- **修复方法与优先级**：恢复可算金额 `a` 时比较基数严格按以下顺序取，且 0 元用键存在/`is not None` 判断：
  1. 本次操作前金额 `before` 非空（含 0）→ 直接用 `before`；
  2. 最近有效金额快照 `known_child[cat]` 存在（含显式 0）→ 用快照；
  3. 可信历史更正流水最后一条 `after_cents` 存在 → 用该历史有效金额；
  4. 仅调用方明确标识为**真实首次有效核定**（`initial_zero_keys`，如之前无有效核定行或旧行本来就是未确认零次/未核）→ 以 0 为初始基数；
  5. 以上皆无（旧库恢复但确无历史基准）→ **不记任何差额流水**，直接把恢复后的有效金额 `a` 写入 `refund_baseline` 快照作为后续比较基准。进入/维持待核（`after=None`）仍不写流水但记录已知 `before` 到快照；快照与流水同事务提交/回滚。
- **修复后实测结果**：
  - Codex `finance.py` 修后：旧库 19→0 升级恢复 19 输出 `restored to 19 after upgrade []`（**0 条虚假流水**），新库控制组同样 `[]`；原 R10-03 新库待核恢复逻辑全部测试保持通过。
  - pytest 场景核验：
    - 相同恢复与重复提交：19 恢复后 `adjustments == []`，重复 PUT `workdays:19` 仍 `[]`；
    - 恢复后建立基准，后续真实改核定 14→15 恰好新增 1 条 `7368→7895`（+527）；
    - 有历史流水基准：K04 历史最后 `after_cents=7368` 恢复 7368 不新增；K03 历史最后 `after_cents=3000` 恢复 3158 记一条有依据的 `3000→3158`（+158），不记 `0→3158`；
    - 明确零元基准：R10 原有 `0→待核→0` 与快照 `0→500/600/700` 测试原样通过（证明 0 不被当成无基准）；
    - 事务回滚：在 `log_refund_diffs` 写完后注入异常返回 500，月配置（workdays）、`refund_adjustments` 与基准快照全部保持操作前状态；R10 原回滚测试亦通过。
- **对应测试与证据**：`test_round11_finance.py` 的 `test_r11_04_legacy_19_to_0_to_19_no_history_baseline_and_real_followups`、`test_r11_04_trusted_history_different_restore_repeat_and_rollback`；`codex-replays/finance.txt`；第十轮 `test_round10_finance.py` 全部原样通过。

---

### R11-05　并发保存导致重复退费更正流水（P1）【已修复，实测通过】

- **修前复现步骤**：两线程 Barrier 同时把 K04 晚托从 14 改 15；两线程同时把 9 月伙食日单价改 1100 分。
- **修前实际结果**：`finance.py` 第 1 轮即出现两条 `(K04, afterschool, 7368, 7895)` 和四条伙食调整（K03/K04 各两条），实际增 1600 分流水却累计 3200 分（`observations` 与修前实跑一致）。
- **根本原因**：`get_db` 在每个请求路由返回后才 commit，普通 SELECT 不持有 SQLite 写锁；两个请求同时读到相同旧基准（7368、费率 1000），各自计算差额并插入 `RefundAdjustment` 和基准快照。前端 `SettingsView` 保存按钮也没有 `saving` 状态，请求挂起时可重复触发。
- **修改文件及具体函数**：
  - `backend/app/classroom/db.py`：`_make_engine`（`timeout=20`、`PRAGMA busy_timeout=20000`）、新增 `begin_write_transaction`、新增 `get_write_db`；
  - `backend/app/classroom/services/finance_service.py`：`assess_afterschool`、`update_month_config` 入口调用 `begin_write_transaction`（幂等）；
  - 路由改用 `Depends(get_write_db)`：`routers/refunds.py`（`assess`）、`routers/settings.py`（`update_month_config`、`update_calendar_day`）、`routers/attendance.py`（`exception` 无申请病缺记账路径）、`routers/meta.py`（`update_child` 班籍变更记账路径）、`routers/demo.py`（`reset`、`afterschool_ding_15`）；
  - `frontend/src/classroom/views/SettingsView.vue`：`savingConfig`、`canSaveReason`、`canSave`、`saveConfig`（模板保存按钮 `:loading` 与 `:disabled`）；
  - `RefundView.vue` 原有 `submittingAssess` 已在保存前置 true、按钮与处理函数双重门禁，本轮核验保留未改。
- **修复方法与事务边界**：
  - `get_write_db` 在业务路由执行前调用 `begin_write_transaction(db)`：对 SQLite 文件连接检查底层 DBAPI 连接 `raw.in_transaction`，未在事务中则执行 `PRAGMA busy_timeout=20000` 与 `BEGIN IMMEDIATE`（取得数据库级 RESERVED 写锁），随后路由才读取 `before`、写配置/核定、算 `after`、写流水与快照；
  - 依赖在 `yield` 后**先执行 `db.commit()`（异常时 `rollback()`）再结束依赖**（内层 `get_db` 随后的二次 commit 为空操作），因此写锁完整覆盖“读基准 → 算金额 → 改配置 → 写流水 → 更新基准 → 提交/回滚”全区间；业务校验失败抛 `BizError` 也整体回滚，零部分写入；
  - 锁是 **SQLite 文件级写锁**，按实际目标库文件生效：同一主库的不同 Session/线程/进程互斥串行，后到者在拿锁后才读 `before`（相同请求读到新值后差额为 0 不再记账）；不同访客库是不同 `.db` 文件，互不阻塞也不串写；未给打印页确认接口套进程内 Barrier 会死锁的全局锁。
  - 前端 `SettingsView` 在首个 `await` 前同步置 `savingConfig=true` 并快照表单数值，`canSave` 与 `saveConfig` 双重拒绝重复提交，`finally` 恢复。
- **修复后实测结果**：
  - Codex `finance.py` 修后连跑 **10 轮并发晚托核定 + 10 轮并发伙食单价**：每轮晚托均恰好 **1 条** `7368→7895`，每轮伙食均恰好 **2 条**（K03 `3000→3300`、K04 `13000→14300`），0 重复。
  - pytest `test_r11_05` 再跑 10+10 轮并测不同访客并发与访客库隔离（主库流水完全不被访客写改动）。
  - **真实 uvicorn HTTP 套接字并发**（非 TestClient，`replay_extra_r11.py` 用 `urllib.request` 打真实本地端口）：15 轮并发核 15 每轮 `adj_count=1, diff_sum=527`、HTTP `[200,200]`；15 轮并发伙食 1100 每轮 `adj_count=2, diff_sum=1600`、HTTP `[200,200]`；另测 8 轮**不同值并发**（同时核 15 与核 16）：每轮恰好 2 条流水、后一条 `before_cents == 前一条 after_cents`（链式连续），`sum(diff_cents)` 严格等于 `最终金额 - 初始 7368`，`integrity_check='ok'`。
  - 真实 Chrome 设置页（`round11-browser-checks.json`）：将伙食单价改为 11 元，首个 PUT 被 CDP 扣住期间再次真实鼠标点击保存按钮 + 执行 JS `.click()`，挂起 PUT 数保持 **1**，全程 PUT 网络请求仅 **1** 次，落库伙食更正流水恰 **2 条**、差额总和 **1600 分**。
- **对应测试与证据**：`test_round11_finance.py::test_r11_05_real_concurrent_assess_and_meal_config_ledger_and_visitor_isolation`；`extra-r11-verifications.json` 的 `live_http_finance_concurrency`；`round11-browser-checks.json` 的 `r11_05_settings_double_click_only_one_put_and_two_meal_diffs`（截图 `r11-05-settings-save-single-put.png`）；`codex-replays/finance.txt`。

---

### R11-06　单张与批次打印确认仍存在并发错误（P1）【已修复，实测通过】

- **修前复现步骤**：按 Codex `operations.py` 控制点交错：
  1. `confirm_print` 在 `print_records_for` 读完历史后暂停，另一请求续假 LS-0003 到 9/25（升级 V2）后放行旧 V1 确认；
  2. 同一 V1 单张同时两个确认；同一批次确认停在 `claim_page_confirmation` 调用前 → `demo/reset` → 用 LS-0004 建同 id（#1）新批次（token 不同）→ 放行旧确认；
  3. 批次确认提交 `page=1.9` 或 `page=true`。
- **修前实际结果**：V2 被标 `printed` 但历史只有 v1 且 V2 出队；两次单张确认写入 2 条相同 v1 success 历史；旧批次确认 200 并给新批 LS-0004 写入 success 历史而 LS-0004 状态仍 `unprinted`；`1.9`/`true` 均 200 并写入第 1 页成功记录。
- **根本原因**：
  - 单张确认“读历史判断 + 写 PrintRecord + 改 ORM `seg.print_status`”之间无写锁且读操作未开始 SQLite 事务，旧 ORM 对象在恢复后把 `print_status` 脏写到已升版的行上；
  - 批次确认只在循环前校验一次 token/epoch，停顿恢复后 `claim_page_confirmation`、`fresh_batch_state`、`save_batch_pages` 都只按可复用的数字 `batch_id` 操作，直接落到重置后的新批次行；
  - `int(r.get("page"))` 把 `True` 和 `1.9` 截断成 1。
- **修改文件及具体函数**：
  - `backend/app/classroom/services/leave_service.py`：`confirm_print`、`extend_segment`、`correct_segment`、`upsert_leave`、`confirm_print_batch`；
  - `backend/app/classroom/repositories/leaves.py`：`claim_page_confirmation`（首次 claim INSERT 前调 `begin_write_transaction`）、`ensure_busy_timeout` 默认配合 20000ms；
  - `backend/app/classroom/schemas/requests.py`：`BatchConfirmIn` 注明严格页码由服务层统一校验（保持 `list[dict]` 外形以兼容路由现有调用，类型严格校验在 `confirm_print_batch` 第一行循环完成）。
- **修复方法与并发时序证明**：
  - **单张**：`confirm_print` 先 `db.expire_all()` 清掉会话身份映射中的旧 ORM 缓存，再 `begin_write_transaction(db)`（`BEGIN IMMEDIATE`），然后才读段、校验 `content_version`/`segment_uid`/`demo_epoch`/`active`/有效工作日/资料问题、查成功历史并写历史与状态；写锁持续到请求 commit。续假/更正/新建（`upsert_leave`/`extend_segment`/`correct_segment`）入口同样 `expire_all` + 写事务锁，保证读-改-写在同一串行序列中。两种先后次序结果都正确：若确认先提交 v1，续假随后读到最新 `printed` 并把 v2 置 `reprint_needed` 入队；若续假先提交 v2，旧 v1 确认读到版本 2 直接 400。两个同版确认串行后第二个在锁内读到已有 success 并抛 400。
  - **批次**：不在 `get_batch` 前抢写锁（保留第十轮三个 `get_batch` 栅栏并发测试不死锁）；页码与 result 先**整单严格校验**（`type(r.get("page")) is int` 排除 bool/int 之外一切类型，`page_no >= 1` 且属于批次页集合，混合非法项在第一个 claim 前抛 `BizError` → HTTP 400，零 claim、零历史、零页状态变化）。第一个 `claim_page_confirmation` 内部 INSERT 前获取 SQLite 写锁，随后在 `confirm_print_batch` 立即用 **Core 查询**（绕过 ORM 身份映射）复核当前库中该 `batch_id` 的 `confirm_token` 和 `demo_epoch` 等于请求预期与当前班级轮次；不符立即抛 400，由外层请求事务**连同刚插入的临时 claim 行一起回滚**。整个批次后续循环都在同一写事务内完成，不同页并发按串行事务读到最新 `pages_json` 后合并保存，不会互相覆盖。
  - 旧批次在新轮次/失效日上只保留固化快照语义且不标记当前无效版本：`confirm_print_batch` 更新 `seg.print_status` 额外要求 `seg_has_effective_days` 为真。
- **修复后实测结果**：
  - Codex `operations.py` 修后实跑（`codex-replays/operations.txt`）：
    - `extend`：两段均为 v2 正确状态——`LS-0003` `content_version=2, print_status="reprint_needed"`，历史仅 1 条 v1 success；队列不含已印项、v2 保持需打（详见下方未验/说明第 3 条关于 12 秒时序停顿的解释）；
    - `duplicate`：`first_http=200, second=400`，历史恰 **1 条**；
    - `reset`：旧确认 `first_http=400`，新批页 `result` 全 `None`、`status=pending`，`history=[]`，LS-0004 仍 `unprinted` 在队列；
    - `page_1.9` 与 `page_True`：HTTP **400**，历史 0。
  - pytest 受控并发：交错续假后不存在“v2 printed 但无 v2 历史”，历史 1 条；两并发同版单张恰 `[200, 400]` 且 DB success 记录 1 条；批次 claim 前停顿→重置→同 id 新批场景旧请求 400、新批 `pages/status` 不变、`PrintRecord` 0、认领表残留 **0** 行；页码参数化 `1.9, 1.0, True, False, "1", 0, -1, 999, None` 与 3 组合法+非法混合正反序提交全部 4xx 且批次页、历史、认领表零变化；合法先失败后成功补打、旧版纸面快照和第十轮全部批次并发测试原样通过。
- **对应测试与证据**：`test_round11_print_roster.py` 的 `test_r11_06_*`；`codex-replays/operations.txt`；`pytest-final.txt`；`r10-replay/visitors-concurrency-migration.json` 中 `print_live_concurrency`（真实 uvicorn 并发同页 5 轮、不同页并发等，`all_ok=true`）。

---

### R11-07　打印前端旧响应覆盖新操作对象（P1）【已修复，真实 Chrome 实测通过】

- **修前复现步骤**：
  1. 扣住 `GET /api/leaves/3/note`，立即点 LS-0004 的“请假条”让其先返回，再放行 `/3/note`，点“确认打印成功→确认”；
  2. 建批次 A（#1），扣住第 1 页确认请求，点“返回队列”，重选假条建批次 B（#2），再放行 A 的确认响应。
- **修前实际结果**：标题显示 `请假条 · LS-0004`，实际 POST 发到 `/api/leaves/3/print`；批次 B 的编号仍 `#2` 但页清单被替换成 A 的 `[LS-0004, LS-0001, LS-0002] / [LS-0005, LS-0003]`（Codex `browser.py` 修前复现）。
- **根本原因**：`openNote` 无请求序号，响应无条件写 `noteData` 并重开抽屉；`noteTarget` 与 `noteData` 分属不同段而 `openPrintConfirm` 取 `n.segment_id` 生成快照。`confirmBatch` 响应回来后展开当前 `batchData.value`（已是 B）再覆盖 A 的 `status/pages`，且未校验批次身份，旧响应返回 `done` 时还会关闭 B 弹窗；`createBatch`、`printNote` 重取、手动关窗均无迟到响应保护。
- **修改文件及具体函数**（`frontend/src/classroom/views/LeaveView.vue`）：
  - 状态与计算：`noteLoading`、`creatingBatch`、`confirmingBatch`、`noteConsistent` computed，分域序号 `loadSeq / noteSeq / confirmSeq / batchSeq / queueSeq`（互不串扰）；
  - 单张相关：`openNote`、`refreshNoteIfCurrent`、`printNote`、`openPrintConfirm`、`submitPrint`、`invalidateConfirm`、`closeConfirmDialog`、`onConfirmBeforeClose`、`onNoteDrawerClose`；
  - 批量相关：`openBatch`、`loadQueue`、`createBatch`、`confirmBatch`、`resetBatchState`、`closeBatchDialog`、`onBatchBeforeClose`、`backToQueue`；模板绑定（抽屉 `@close`、确认弹窗 `:before-close` 与取消按钮、批次弹窗 `:before-close`、返回队列按钮调 `backToQueue` 且不禁用、建批/确认按钮 loading+disabled 绑定）及 `onBeforeUnmount` 统一失效序号。
- **修复方法**：
  - 单张：`openNote` 递增 `noteSeq` 并作废旧确认快照，立即清空 `noteData`、记录 `noteTarget`，等响应返回且 `seq === noteSeq`、`noteTarget.id === row.id` 且返回数据 `segment_id/segment_code` 与目标完全一致时才写入 `noteData` 并打开抽屉（避免抽屉提前弹出遮罩挡住用户点击列表另一行）。模板纸面与按钮区仅在 `noteConsistent` 成立时渲染，`openPrintConfirm` 再校验 `segment_id` 与 `segment_code` 一致后冻结快照。`submitPrint` 只读冻结快照，回调必须满足 `seq === confirmSeq` 且当前抽屉与快照同目标且 `confirmActive` 才关闭确认弹窗、刷新纸面；否则只后台刷新列表 `load()`（由 `loadSeq` 防乱序），不动新窗口/新弹窗。`printNote` 重取同样绑定 `noteSeq` 与 `segId`，关抽屉递增 `noteSeq` 作废在途请求。
  - 批量：`backToQueue`、关弹窗、`openBatch`、每次新 `createBatch` 都递增 `batchSeq` 使旧请求失效。`confirmBatch` 捕获不可变 `targetId` 与 `targetToken`，只有 `isSameBatch()`（序号一致、弹窗可见、当前批次 id 与 token 均相等）时才更新 `batchData/pages/status`、弹提示、关闭 `done` 批次或弹队列剩余数提示；`createBatch` 同样只在 `seq === batchSeq` 且弹窗可见时写入结果。保留确认挂起时可点击“返回队列”。
- **修复后实测结果（真实 Chrome，`round11-browser-checks.json` 全 PASS）**：
  1. Codex 两组原反例与修后扩展共 **12 项浏览器检查组全部通过**（另 Codex `browser.py` 修后 `returncode=0`）：
     - 单张迟到：`single_title = "请假条 · LS-0004"`，抽屉 `data-segment-code` 为 `['LS-0004']`，真实点击确认后唯一打印 POST 为 `/api/leaves/4/print`（200），DB 中 LS-0004 1 条成功历史、LS-0003 0 条历史；Codex `browser.py` 输出同样为 `leaves/4/print`。
     - 迟到成功：A 的 `/3/print` 挂起后关 A 弹窗与抽屉、打开 B（LS-0004）确认弹窗，放行 A 成功响应后 **B 确认弹窗仍打开**、标题仍为 LS-0004，再在 B 点确认发出的请求为 `/leaves/4/print`；DB 中 LS-0003 与 LS-0004 各有 1 条属于自己的历史。
     - 迟到失败：对 A 的挂起请求执行 `Fetch.failRequest` 失败迟到，**B 弹窗不关闭、可见错误提示数为 0**，随后真实点击 B 的“取消”正常关闭 B，两段 DB 打印历史均为 0（失败请求未落库）。
     - 打印预览重取挂起时关闭抽屉：迟到 `/4/note` 返回后抽屉保持关闭，未重开。
     - 批次 A 迟到（2 页 A 第 1 页与单页 `done` 批次 A 两种）：放行后 B 的编号与页清单逐页不变，B 弹窗保持打开（含 `done` 旧响应也不关 B）。
     - 建批请求挂起时点击“取消”：迟到建批响应不把批次页重新撑开，弹窗保持关闭。
  - 核验方式包含网络提交路径（`window.__fetchLog` 中 POST 路径与状态码）、抽屉纸面 `data-segment-code` 与实际 `/prints` 接口落库记录双重核对。
- **证据**：`round11-browser-checks.json`、`codex-replays/browser-after.txt`、截图 `r11-07-single-ls0004-after-late-ls0003.png` 等；`scripts/round11/verify_round11_browser.py`。

---

### R11-08　班籍、园历、假条与病缺统计不一致（P2）【已修复，实测通过】

- **修前复现步骤**：
  1. 9/25 考勤未确认，将 K03 设为当天离园（`status=left, exit_date=2026-09-25`，允许保存）；
  2. 先确认 9/25 考勤，再将 9/25 园历改为休园。
- **修前实际结果**：① 考勤和 11 排除 K03，但 10 仍有 LS-0005、队列有效含 LS-0005、建批与单张确认均 200；② 考勤应到与病缺变 0，但 11 仍 2 人、3 半日、待联系 2 人，单张确认仍 200（Codex `operations.py` 修前实测）。
- **根本原因**：打印链（`_paper_payload`、`month_notes`、`print_queue`、`confirm_print`）只按原始 `CalendarDay` 工作日算天数，没有过滤 `child_valid_on`，`_note_problems` 也不检查天数是否为 0；`sickness_service` 的 `formal`（`in_formal_report`）和 `pending_contact_children` 只查有效班籍和考勤记录中的 sick，漏查当日是否为园历实际工作日；首页 `notes_to_print` 也未排除无有效工作日的段。
- **修改文件及具体函数**：
  - `backend/app/classroom/services/leave_service.py`：新增 `effective_leave_days`，修改 `_paper_payload`、`segment_view`（`working_days`/`working_days_count`）、`_segments_intersecting_month`、`month_notes`、`print_queue`、`_note_problems`、`create_print_batch`（不在有效队列时的说明文案含“已打印”以保留原断言）、`confirm_print`（经 `_note_problems` 拒绝 0 有效日）、`confirm_print_batch`（状态更新前检查当前有效日非空）；
  - `backend/app/classroom/services/sickness_service.py`：`list_view`（`is_workday` 纳入 `formal`，输出 `segment_code` 经有效性校验，`seg_scope_full` 同样校验）与 `pending_contact_children`；
  - `backend/app/classroom/services/overview_service.py`：`overview` 中 `notes_to_print` 过滤无有效日段；
  - `backend/app/classroom/services/report_service.py`：`report_11` 注释同步（实际过滤仍统一走 `in_formal_report`）。
- **修复方法**：
  - 统一有效日定义：`effective_leave_days = [d for d in 园历工作日区间 if child_valid_on(child, d)]`（半天段同日规则，返回 0 天即整段当月无有效在籍工作日）。**不修改 `child_valid_on` 的第七轮定义**（入园当天有效；离园/转班生效日当天起原班无效 `d < exit_date`；缺 exit_date 旧记录按既有考勤保留）。
  - 10 号纸面天数 `days_text/days_count` 与 `segment_view.working_days_count` 用有效日数量；`_segments_intersecting_month` 要求该月至少有 1 个有效在籍工作日，使无有效日的段不出现在 10、不出现在待打队列；`_note_problems` 增加 `days_count <= 0` → “无有效在籍工作日”，因此单张成功/失败确认与建批统一 400（混合选择建批仍按既有规则保留合法条目、skip 无效条目）。
  - 11 号正式统计、11 表行与待联系名单统一加 `date in all_workdays`；休园只影响当期投影，不删除 `AttendanceRecord`、`DayConfirmation`、`ContactLog` 或假段（测试断言 `active` 仍为 True）。
- **修复后实测结果**：
  - Codex `operations.py` 修后：离园 9/25 场景 `batch_http=400, single_http=400`，`queue_valid` 不再含 LS-0005，10 不含 LS-0005；改休园场景 `counts.expected=0, sick=0`，`11` 当日行 `[]`，`11_stats` 为 `children:0, half_sessions:0, pending_contact_count:0`，`batch_http=400, single_http=400`。
  - pytest 覆盖：未确认离园日当天 10/队列/建批/单张/首页 `notes_to_print` 一致（历史假段 `active=True` 保留）；跨日假条（撤销原段后新建 9/24–9/25 段并设 9/25 离园）`working_days` 只保留 `['2026-09-24']`、10 纸面 `days_count/days_text=1`、存储起止未改；已确认后休园→11/待联系/单张/建批一致归零，恢复工作日 9/25 后考勤/11 恢复且纸面因园历真实换版升版、新预览确认可成功；第七轮离园生效日 9/26 时 9/25 的 LS-0005 仍保留在 10 与队列（`test_left_child_with_exit_date_history_kept` 及转班用例在 203 项全量中原样通过）。旧批次在园历闭园升版后仍只留旧版快照、不标当前无效段已印（`test_r10_08` 原测试通过）。
- **对应测试与证据**：`test_round11_print_roster.py` 的 `test_r11_08_*`（**4 项**）+ 第七/十轮既有班籍测试；`codex-replays/operations.txt`。

---

### R11-09　病缺更正、重新登记及联系记录异常（P2）【已修复，实测通过】

- **修前复现步骤**：
  1. 确认 9/25 后将 K03 的 LS-0005 病假改事假（行变 `corrected`），对该行提交 `outcome=connected`、反馈 `OLDERR` 的电访，再把假别改回病假；
  2. 撤销 LS-0005 后给 K03 直接登记无申请全天病缺（reason `NEWWITHOUT`）；
  3. 浏览器打开“联系记录”时扣住请求，随后清空日期区间，再放行旧请求。
- **修前实际结果**：① 更正期间电访返回 200，改回病假后 11 显示 `OLDERR` 且待联系人数从 2 变 1；② 无申请接口返回 `segment_code=""`，但 11 行仍是 `["K03","LS-0005","身体不适",""]`；③ 两日期框为空时“联系记录（保留全部经过）”弹窗重新打开（Codex `operations.py` 与 `browser.py` 修前实测）。
- **根本原因**：
  - `add_contact` 不检查 `row.status == "corrected"`，且写入时直接改行上的 `current_condition` 等汇总列；`connected_count_in_event` 子查询包含 `corrected` 行；
  - `ensure_followups` 重开只在传入 `segment_code` 非空时覆盖段号，从不清空失效段号，也从不更新 `reason`；`_reason_display` 用 `get_segment_by_code` 不检查段是否仍 active/病假，导致已撤销 LS-0005 继续被引用。此外 `leave_service._correct_change_type` 还有一段遍历全部 `seg_days`（未限定有效 `sick_days`）把 `corrected` 直接改 `tracking` 的私写循环；
  - 前端 `viewHistory` 无序号保护且 `clearSicknessView` 未关闭历史弹窗；已更正行的“联系家长”按钮未禁用。
- **修改文件及具体函数**：
  - `backend/app/classroom/services/sickness_service.py`：新增 `_segment_covers_sick_day`、`_current_source`，修改 `ensure_followups`、`add_contact`、`_reason_display`、`list_view`（`display_code`）、`seg_scope_full`、`pending_contact_children`；
  - `backend/app/classroom/repositories/sickness.py`：`connected_count_in_event` 排除 `status == "corrected"` 的跟进行；
  - `backend/app/classroom/services/leave_service.py`：`_reopen_corrected_followups`（收敛为调用统一 `ensure_followups` 仅处理已存在行并 `refresh_return_status`，新增 `reason` 参数并同步两处调用）、`_correct_change_type`（删除手工遍历全部 `seg_days` 改状态的循环，统一由 `sick_days` 上的 `ensure_followups` 重开）；
  - `frontend/src/classroom/views/SicknessView.vue`：`contactSeq` 序号、`invalidateContactDialogs`、`closeContactDialog`、`onContactBeforeClose`、`onHistoryBeforeClose`、`openContact`、`submitContact`、`viewHistory`、`confirmReturn`、模板已更正按钮禁用与两个弹窗的 `:before-close`（`before-close` 仅在用户主动关闭时触发，避免程序化 `v-model` 关闭过渡阶段误触发递增序号）、日期 `watch` 与 `onBeforeUnmount`。
- **修复方法**：
  - 后端在 `add_contact` 取到行后第一时间拒绝 `status == "corrected"`（无论 `connected` 还是 `not_connected`，返回 HTTP 400，不写 `ContactLog` 也不改汇总列）；所有既有正常 `ContactLog` 历史原样保留，`/contacts` 与 `contact_count` 不变。
  - `_current_source` 解析当前有效病假段（必须 `active=True`、未合并、`leave_type=='sick'` 且覆盖当日）：优先传入段号、其次覆盖当日的活跃病假段；都没有则返回 `("", reason)`（**无申请不关联撤销段、不伪造假条号、原因用本次新原因**）。`ensure_followups` 在重开或引用失效时直接赋值 `segment_code` 与 `reason`；`list_view` 对非更正行的展示 `segment_code` 与 `_reason_display` 做同样的有效性防御。
  - 前端：已更正行“联系家长”按钮 `:disabled` 且 `openContact` 二次拦截，`viewHistory` 使用 `contactSeq` 与区间/当前列表双重校验，迟到成功或迟到失败在序号失效时一律静默丢弃；日期清空/切换、`load` 清理、换操作对象、用户 `before-close` 或取消按钮关闭弹窗、路由离开均使旧请求失效。
- **修复后实测结果**：
  - Codex `operations.py` 修后：更正期间电访 HTTP **400**，改回病假后 K03 不在 `OLDERR` 污染中且待联系恢复为 **2**（K02+K03）；无申请重登后 11 行为 `['K03', '', 'NEWWITHOUT', '']`（段号空、新原因正确），`pending_contact_count=2`。
  - Codex `browser.py` 修后：`{"dates": ["", ""], "modal": []}`（清空日期后迟到响应不再重开联系记录弹窗）。
  - pytest：更正行 `connected` 与 `not_connected` 均 4xx、ContactLog 不变、改回病假后 11 无 `OLDERR` 且待联系为 2；更正前正常接通历史完整保留且更正期不同 submission_id 新增仍被拒；无申请重登后接口与 11 的 `segment_code` 均 `""`、原因含 `NEWWITHOUT` 不含旧原因且未补造假条；撤销后重新登记有病假申请则正确关联新段号与新原因。
  - 真实 Chrome：已更正行按钮 `disabled=True`，真实鼠标点击与 JS `.click()` 均产生 **0** 个 POST `/contact`、不开登记弹窗；“联系记录”仍可打开并看到更正前的正常反馈文本；日期区间清空后迟到 `/contacts` 响应返回时日期框为空、可见弹窗标题列表中不含“联系记录”；非更正行正常电访流程未被破坏（第十轮 S4 电访测试 `test_round9` / `u2_s4_sickness_browser.py` 均通过）。
- **对应测试与证据**：`test_round11_sickness.py`（4 项）；`round11-browser-checks.json` 中 `r11_09_*` 两组检查；`codex-replays/operations.txt`、`codex-replays/browser-after.txt`；`r10-replay/prior-replays` 中 `u2_s4` 通过记录。

---

### R11-10　前端构建产物交付完整性检查【已检查并实测通过；按规则未 git add、未改 .gitignore】

- **检查结果（现状如实记录）**：
  - `frontend/dist` 物理共 **16 个文件**（1 个 `index.html` + 1 个 CSS + **14 个 JS**，其中 1 个入口 JS、13 个懒加载/共享 chunk JS）。
  - 按 Codex 口径（Git 已跟踪 + 未忽略新增、排除磁盘已删除文件）盘点，`dist` 可见文件只有 **3 个**（`index.html`、CSS、`types-CuMcIUqE.js`）；**13 个新生成的哈希 JS（含当前入口脚本 `index-CJhg05aq.js`）被 `.gitignore` 的 `**/frontend/dist/` 规则忽略**，同时 13 个旧哈希 JS 在工作区显示 `D`（已删除）。`start.bat` 又只在 `dist` 目录不存在时构建（若目录存在但入口 JS 缺失则不会自动补建）。
  - 按任务要求，本轮**没有执行 `git add`/`commit`/`push`，没有放开 `.gitignore` 规则**（`.gitignore` 的 `git diff` 为空，`gitignore_still_ignores_dist=true`），因此这个 Git 清单风险客观存在，必须以物理包清单交付。
- **必须随包物理提供的完整清单**（从最终 `frontend/dist` 实测读取的 16 个文件；对应 SHA-256 与字节数见 `delivery-integrity.json` 的 `required_physical_package_files`）：
  - `index.html`
  - `assets/index-DQNfc5Y2.css`
  - 入口脚本：`assets/index-CJhg05aq.js`
  - 其余 13 个懒加载/共享 JS（均位于 `assets/` 下）：
    - `AttendanceView-bq9Tweu4.js`、`HomeView-BR6u8F0j.js`、`LeaveNotePreview-CZ2cIM6m.js`
    - `LeaveView-BRkYBwF1.js`、`PrintStandaloneView-BSHQvYw0.js`、`RefundView-LqsuVYB9.js`
    - `RosterView-DuP728KH.js`、`SettingsView-DtdEjWsB.js`、`SicknessView-qa-D0S77.js`
    - `StatCard-DclfhzMC.js`、`TablesView-CGZAXuGR.js`、`printJobs-MNUrx587.js`、`types-CuMcIUqE.js`
- **交付方式不变**：按现有物理包交付方式（`app.config.json` 的 python 构建器 + 后端同源静态托管 `frontend/dist`），把 `frontend/dist` 下这 16 个文件完整随包提供；`app.config.json` 与 `start.bat` 的部署架构均未改变。
- **干净临时目录实测验证**（`check_delivery_integrity.py`，`all_ok=true`）：
  1. **构建可重复性**：另起全新临时目录执行 `npm.cmd run build -- --outDir <临时目录>`，退出码 0，16 个文件名与 SHA-256 和仓内 `frontend/dist` **16/16 完全一致**；
  2. **干净物理交付包**：在全新临时目录只放 `backend/app`、`backend/migrations`、`alembic.ini`、`fixtures/demo.json` 与上述 16 个 `frontend/dist` 物理文件（不带默认库、不带任何删改旧文件残留），启动真实 `uvicorn`；
  3. **HTTP 资产完整性**：从干净服务逐一请求全部 16 个文件，HTTP 状态全部 **200** 且返回体 SHA-256 与清单 **16/16 一致**，首页 `/` 返回 200 且引用正确入口脚本；
  4. **真实 Chrome 懒加载全路由**：Chrome 从 `#/home` 进入后用 SPA hash 依次切换 `/home`、`/roster`、`/attendance`、`/leave`、`/sickness`、`/refund`、`/tables`、`/settings`、`/print/notes?month=2026-09`、`/print/11?date_from=2026-09-25&date_to=2026-09-25`，所有懒加载 chunk 网络响应均为 **200**（浏览器实测加载 assets 200 共 15 个：14 JS + 1 CSS），所有普通页面 `#app` 正常渲染文本、两个独立打印页 `.a4-page` 页数分别为 2 与 1 且打印层文本非空，`window.__r11Errors` 为 `[]`（0 个运行时异常）、`/assets/` 下 0 个 4xx/5xx；
  5. 检查全程仓库默认 `classroom.db` 未变，无 git 写操作。
- **证据**：`docs/round11-evidence/delivery-integrity.json`、`r11-10-clean-package-home.png`；脚本 `scripts/round11/check_delivery_integrity.py`。

---

## 3. 测试与验收汇总

### 3.1 新增回归测试数量与修前红测

- **本轮新增后端 pytest 测试文件 4 个、共 40 个测试用例**（以 `--collect-only` 实测计数）：
  | 测试文件 | 用例数 | 覆盖缺陷 |
  | --- | --- | --- |
  | `backend/tests/test_round11_startup.py` | 11 | R11-01（4 项）、R11-02（7 项，含参数化展开） |
  | `backend/tests/test_round11_finance.py` | 4 | R11-03（1）、R11-04（2）、R11-05（1，每个用例内含多场景真实升级与多轮并发子进程实测） |
  | `backend/tests/test_round11_print_roster.py` | 21 | R11-06（17 项，含页码参数化展开）、R11-08（4 项） |
  | `backend/tests/test_round11_sickness.py` | 4 | R11-09 后端 4 个场景 |
- **前端专项浏览器验收脚本**：`scripts/round11/verify_round11_browser.py`（5 大场景、**12 个检查断言组全部 true**），另新增补充实测 `replay_extra_r11.py`、交付完整性检查 `check_delivery_integrity.py`、第十轮脚本隔离复跑器 `run_r10_browser_replays.py`。
- **修前红测证据**（在修改任何 R11 源码前先写测试并实跑）：
  - `docs/round11-evidence/red-tests/pytest-r11-red.txt`：**`26 failed, 14 passed in 19.69s`**（首轮辅助函数自增主键 0 冲突已修正测试辅助代码后重跑仍为纯业务红测；14 个通过项为页码 `0/-1` 已拒、未知结构已拒、显式 demo reset、部分既有守卫等预期本应通过的基线守卫）。注：红测日志保留的是首次完整红测输出原文，其中包含 1 条因测试 `insert` 辅助函数自增主键填 0 导致建库失败的用例；该辅助修正后修前 Codex 四个独立脚本亦全部复现了同一业务缺陷，业务红测结论不受辅助冲突影响（如实说明，不隐瞒红测文件中的辅助错误痕迹）。
  - `docs/round11-evidence/red-tests/pre-fix-replay-summary.json`：修前实跑 Codex `startup.py`、`finance.py`、`operations.py`、`browser.py` 的全部关键错误观测值汇总（与 `docs/reaudit-round10/observations.json` 一致）。
  - **零删除、零跳过、零降低既有断言**：第十轮 163 项测试全部保留（其中既有断言未因本轮放宽而修改；仅新测试中的断言按精确规则编写），全量从 163 增至 **203**。

### 3.2 完整后端 pytest 结果

- 命令（在 `backend/` 下）：`.venv/Scripts/python.exe -X utf8 -m pytest -p no:cacheprovider --tb=short`
- 最终结果（日志 `docs/round11-evidence/pytest-final.txt`，`final-gates-summary.json`）：
  **`exit=0`，`203 passed, 80 warnings in 72.01s`**
- 通过数 **203**（原 163 + 新增 40），失败 **0**，跳过 **0**；80 条警告为既有 Starlette TestClient / Alembic 弃用提示类警告，非失败。默认 `backend/data/classroom.db` 守护断言通过（大小与 mtime 不变）。

### 3.3 前端类型检查与生产构建

- `npm.cmd run typecheck`：退出码 **0**（`vue-tsc --noEmit`，日志 `npm-typecheck.log`）。
- `npm.cmd run build`：退出码 **0**（`vue-tsc --noEmit && vite build`，日志 `npm-build.log`）。
- 最终构建产物共 **16 个文件**，与全新临时目录二次独立构建 SHA-256 **16/16 完全一致**（`delivery-integrity.json` 在最后一次正式构建后重新实跑，`all_ok=true`）。

### 3.4 浏览器操作与报表/打印回归证据

1. **第十轮原有四组 Chrome 验收**（在当前最新代码与最新 `dist` 上自启自停隔离服务与 Chrome 实跑，证据重定向在 `docs/round11-evidence/r10-replay/`）：
   - `refund-settings-browser.json`：`all_ok=true`
   - `leave-sickness-print-browser.json`：`all_ok=true`
   - `a0-crossmonth-pdf-restart.json`：`all_ok=true`（含 **A0 标准业务闭环** 7 项检查、跨月 10/11 月退费核对、重启持久化、07/06/08/09/10/11 报表 PDF）
   - `visitors-concurrency-migration.json`：`all_ok=true`（含真实 uvicorn 打印并发、访客首访并发、主库隔离、0005/0006/0007 迁移保留）
   - 四组脚本共在 `r10-replay/` 下重新生成 **11 份临时 PDF**（07 草稿/确认/9 行 8+1、10 号单批/补打、11 单日/跨月、06/08/09 待核冲突等）及 DOM 分页 JSON 与截图；全部浏览器脚本断外网统计，未调用实体打印机。
2. **A0 接口复跑与历史轮次回归**（`r10-replay/prior-regressions-summary.json` 与 `r10-browser-replays-summary.json`，最终 `all_ok=true`，5/5 子脚本退出码 `[0,0,0,0,0]`）：
   - 第八轮 `a0_replay.py`：A0 ALL OK（确认、续假、核 15 后各项金额与 +527 分流水全对）；
   - 第八轮 `u1_browser_test.py`：U1 ALL OK（含 R10 适配的点击滚动/时序包装，逻辑同第十轮复放器原适配）；
   - 第九轮 `u2_s4_sickness_browser.py`、`d1_visitor_browser.py`：退出码 0（S4 电访 J 列/历史与 D1 访客隔离通过）；
   - 第九轮 `u3_u4_p_browser.py`：退出码 0（适配说明见下方未验与说明第 2 条，最终 `p2_reprint_default_selected=2`、补打 1 页 2 张、补打后队列 0 全部为真实可见弹窗操作结果）；
   - Codex 第九轮 `docs/reaudit-069e374/replay.py` 与 `responses.cjs` 均退出码 **0**：修后 `U2` 清空后保持 `[]`、`U1` 保持最新费率 11 且园历失败不可保存、`D1` 重置带访客头；`replay.py` 的 P4 重置重放 400 不误标、P1 撤销确认 400、P2 并发认领只 1 次、D1 存储受限保护均正确。
3. **本轮新增 Chrome 专项**（`round11-browser-checks.json`，`all_ok=true`，12/12 检查组通过）：覆盖 R11-07 乱序成功/失败/取消/关窗后返回/迟到 done/迟到建批、R11-09 已更正禁电访与历史查看/清空区间使旧联系记录失效、R11-05 保存连点单 PUT、R11-03 退费页与 04/09 纸面 DOM 和 PDF 文字一致性；Codex `docs/reaudit-round10/browser.py` 修后原脚本退出码 0 且三组输出全部正确（`codex-replays/browser-after.txt`）。

### 3.5 财务并发、打印并发与数据库升级核对摘要

- **财务**：晚托并发 15 轮真实 HTTP（加 TestClient 10 轮与 Codex 10 轮）每次只产生 1 条差额 `+527`，个人最终 15 次金额 7895 分；伙食并发 15 轮每次只产生 2 条差额、总和 `+1600`；不同值并发 8 轮流水链前后衔接、差额净和等于个人最终金额减初始金额；失败注入后配置/流水/基准快照整体回滚；不同访客库独立记账、主库不被改动。
- **打印**：单张旧 V1 与续假 V2 交错后 V2 绝不无历史标 printed（v2 保持待打/reprint_needed），重复确认只 1 条成功历史；重置后同 id 新批不被旧确认写入、认领表回滚零残留；页码 bool/float/字符串/越界与混合非法整单 4xx 零写入；批次同页并发、不同页并发、跨批迟到失败不倒退（`verify_visitors_concurrency_migration` 真实 HTTP 验证）全部通过。打印验证核对纸面 `segment_code`/`days_text`/页清单、批次 id/token、实际打印历史与队列。
- **数据库升级与保留**：空库、首次、重复启动、0005/0006/0007/0008 已 stamp 与无版本表旧库均保留原业务数据并到 `0008`（测试断言原列值/行数保留、`integrity_check='ok'`、`PRAGMA foreign_key_check` 在既有 R10 迁移测试中断言为空）；缺班级但有残留业务历史的主库和访客库均安全停止且保留记录，恢复班级行后正常启动；相对/绝对 `YJM_DB_PATH` 下 SQLAlchemy、Alembic CLI、模块前置迁移与应用启动指向同一物理文件。

---

## 4. 仍然存在的限制、未验证事项与测试适配说明（如实单列）

1. **无历史基准时的恢复规则本身限制**：旧库从待核恢复时若既无基准快照、又无任何历史更正流水，系统无法知道待核前的真实有效金额；按本轮规则不臆造 `0→a` 差额，而把恢复后的有效值写入基准供以后比较。因此若“恢复值与待核前原值不同”且完全无历史基准，首笔差额不会补记（无法确定真实旧值），从下一次真实变动起差额准确连续。有可信历史流水 `after_cents` 时会优先使用历史值并补记真实差额（已用 `3000→3158` 用例验证）。
2. **`u3_u4_p_browser.py` 历史脚本的测试适配说明**：第九轮原脚本在补打段用“`.el-dialog button` 中存在建批按钮”判断弹窗已重开，实际批次在上一批 `done` 后已关闭，导致它对**隐藏弹窗 DOM 内的按钮执行 JS `.click()`**（第十轮留存的 `p2_reprint_default_selected` 也是 `0`）。本轮前端给建批/确认加了“弹窗可见才可触发”的防护后，点击隐藏按钮不再触发业务。在复跑临时副本适配层中（原 `scripts/round9/u3_u4_p_browser.py` 文件未改）把该段改为真实触发顶部可见按钮、等待可见弹窗建批按钮可用并额外断言默认勾选恰为 2 张，再执行原脚本其余全部断言（最终 `selected2=2`、1 页 2 张、队列清零全过）。业务代码未为兼容隐藏 DOM 点击而放松守卫。
3. **Codex 原 `operations.py` 单张交错的 12 秒停顿**：原脚本在 `print_records_for` 停顿后主线程**同步**调用续假并等待其返回后才 `resume.set()`。修复后确认持有 SQLite 写锁，同步续假需等写锁释放，因此会先阻塞到停顿点的 `resume.wait(timeout=12)` 自然超时（约 12 秒）再串行完成，最终状态完全正确（`LS-0003` v2 为 `reprint_needed`、历史仅 v1 一条）。这是写锁保护生效的外在时序表现，不是失败；`operations.py` 退出码 0 且断言状态正确。我们自己的 pytest 并发测试用独立线程发另一请求并用短 Event 放行，无此 12 秒空等。
4. **`start.bat` 整份窗口启动未实测**：未整份执行 `start.bat`（避免 `uv sync` 改动环境、8300 固定端口驻留窗口及自动打开桌面浏览器）。已验证：文件保持原 GBK 无 BOM 与 CRLF，第 41 行改为 `uv run python -B -m app.classroom.db_migrate` 后，直接用同一 venv Python 模块入口在 7 类隔离临时库场景实跑全部通过；`alembic upgrade head` CLI 在根目录带 `-c` ini 与在 backend cwd 下也均测过。
5. **未验证环境**：未测试实体打印机或 Windows 打印后台联调（打印验证为打印层 DOM 与无头 Chrome 临时 PDF 抽取真实文字）；未在真实园所生产库、线上 AI Center 环境或主系统 `kindergarten-manager-next` 上测试；未做多台机器跨网络并发（跨连接/跨线程同机写互斥由 SQLite `BEGIN IMMEDIATE` 保证，跨进程文件锁亦由 SQLite 原生提供）。
6. **时序与输入方式边界**：浏览器时序验证用 CDP Fetch Request 阶段挂起/放行与 `failRequest`（未伪造后端返回体）；按钮、页签、复选框、radio 等为真实鼠标坐标点击，少数设置输入值与原生 checkbox 勾选使用原生 setter/事件或 DOM click 辅助；`SicknessView` 弹窗迟到重开验证覆盖“打开后挂起→清空区间→放行”，与 Codex 实测路径一致。
7. **Git 交付状态风险仍客观存在（按指令保留）**：因禁止 `git add` 与修改 `.gitignore`，当前 `frontend/dist` 在 Git 文件视图里仍缺 13 个新哈希 JS；未来交付人员必须按 R11-10 列出的 **16 个物理 dist 文件**整体随包交付（不能只用 `git ls-files` 或 `git archive HEAD` 当前工作区打包前端），否则需先由有权限的人在交付环节正式纳入版本控制。

### 清单外发现的问题（仅记录，未扩大开发范围）

- **旧批次对“当前已非有效纸面但仅班籍日期变更”的物理历史记录**：按 R10 固化批次快照语义，批次确认仍会为已固化旧纸面页写入一条对应版本的打印历史（只记录那次物理打印行为），但本轮已保证不会把当前失效/无有效在籍工作日的段标为 `printed` 或移出有效队列。若主系统迁移时希望把“因离园/闭园失效后的批次确认历史”单独标记业务作废状态，属于新业务规则，本轮未擅自增加。
- **Element Plus 关闭后保留隐藏 DOM 对自动化脚本的影响**：非 `destroy-on-close` 的弹窗关闭后按钮仍留在 DOM 中，外部脚本若按全局文本查按钮并用 JS `.click()` 容易误触隐藏按钮；本轮前端在事件处理函数中加入了可见性/当前目标守卫，未改动全局组件 DOM 策略或重构弹窗封装。

---

## 5. 功能冻结与交付边界确认

- **是否新增了任何未经允许的功能：没有。** 本轮只做错误修复、数据一致性修复、并发保护、兼容性与回归测试，没有新增业务规则、业务模块、页面、菜单、路由页面或业务接口，没有做界面重设计、架构改造、框架或依赖引入，没有接入或修改 `kindergarten-manager-next`，没有开发主系统数据同步/导入/适配器。
- **数据库结构**：未新增迁移版本，`0001`–`0008` 文件零改动；未改 ORM 模型字段；内部基准快照继续使用既有 `audit_logs`（`entity='refund_baseline'`）。
- **Git 与线上**：未执行 `git add`、`commit`、`push`、`merge`、`reset`、`clean`、部署或线上环境修改；未修改 `backups`、`roadshow`、`paper-trace`、`.gitignore`、`app.config.json` 与依赖清单。所有本轮自起 uvicorn 与 Chrome 进程均已关闭（复查无匹配临时目录特征的残留进程）。
- **后续交接**：按任务要求，第十一轮完成后停止开发，交由 Codex 独立代码复审。

---

## 6. 复验命令（供 Codex 直接重跑）

在仓库根目录 PowerShell 中执行（所有脚本自启自停隔离服务与浏览器，不触碰默认库）：

```powershell
$py = "youjian-mingtian\backend\.venv\Scripts\python.exe"

# 1. 后端全量 pytest（203 项）
Push-Location youjian-mingtian\backend
& ".\.venv\Scripts\python.exe" -X utf8 -m pytest -p no:cacheprovider --tb=short
Pop-Location

# 2. 前端类型检查与生产构建
Push-Location youjian-mingtian\frontend
npm.cmd run typecheck
npm.cmd run build
Pop-Location

# 3. 本轮浏览器专项（12 组检查）、补充并发/start.bat 前置命令实测、交付完整性检查
& $py -B -X utf8 youjian-mingtian\scripts\round11\verify_round11_browser.py
& $py -B -X utf8 youjian-mingtian\scripts\round11\replay_extra_r11.py
& $py -B -X utf8 youjian-mingtian\scripts\round11\check_delivery_integrity.py

# 4. 第十轮四组 Chrome + A0/历史脚本复跑（证据重定向到 round11-evidence/r10-replay）
& $py -B -X utf8 youjian-mingtian\scripts\round11\run_r10_browser_replays.py

# 5. Codex 第十轮四份复审观察脚本（观察值类型脚本，修后应为正确新观测而非旧错误值）
& $py -B -X utf8 docs\reaudit-round10\startup.py
& $py -B -X utf8 docs\reaudit-round10\finance.py
& $py -B -X utf8 docs\reaudit-round10\operations.py
& $py -B -X utf8 docs\reaudit-round10\browser.py
```
