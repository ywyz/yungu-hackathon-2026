# 《幼见明天》（有间明天完整版）第十二轮缺陷修复报告（R12-01 至 R12-09）

日期：2026-12-27 ｜ 结论：**R12-01 至 R12-09 九组缺陷全部完成修前复现、红测、最小源码修复与修后实测；未新增任何业务功能、业务模块、页面、菜单或业务接口；未执行任何 Git 暂存、提交、推送、合并、reset 或 clean 操作。**

- 报告位置：`youjian-mingtian/docs/round12-report.md`
- 证据目录：`youjian-mingtian/docs/round12-evidence/`（汇总门禁索引见 `final-gates-summary.json`）
- 本轮可重复验证脚本：`youjian-mingtian/scripts/round12/`
- 本轮精确源码变更清单与统一 diff（相对第十二轮开工前、含第十/十一轮未提交成果的基线）：
  - `docs/round12-evidence/round12-changed-files.json`
  - `docs/round12-evidence/round12-source-diff.patch`
- 图例：〔pytest〕后端 TestClient / 独立子进程 / SQLite 实测；〔真实 HTTP 并发〕启动独立临时 uvicorn，用 `urllib` 套接字请求并发打入并核对 SQLite 终态；〔Chrome〕无头 Chrome `Input.dispatchMouseEvent` 真实鼠标坐标点击按钮/行按钮，配合 CDP Fetch 挂起/放行与 `window.print` 计数拦截；〔PDF〕本机 Chrome 输出临时 PDF 并用 `scripts/round10/pdf_text.py` 解析真实文字，全程不调用实体打印机。

---

## 1. 当前 Git 版本及实际工作区状态（交付项 1）

| 项目 | 实测结果 |
| --- | --- |
| 仓库与应用目录 | 仓库根 `C:\Users\yw980\code\hackthon`；应用根 `C:\Users\yw980\code\hackthon\youjian-mingtian` |
| 分支与基线 HEAD | 分支 `main`；HEAD = `069e37412215f3b0a017179250fe9d6313c83052`（与任务指定完全一致，结束时复核未变） |
| 开工前工作区 | 第十轮、第十一轮修复成果全部在未提交工作区与未跟踪文件中（含 `db_migrate.py`、`0008` 迁移、5 个 `test_round10_*.py`、4 个 `test_round11_*.py`、`docs/round10-*`、`docs/round11-*`、`docs/reaudit-*` 等），与任务说明一致 |
| 本轮保留原则 | 完整保留第十/十一轮成果；未使用 `git reset`、`git clean`、`git restore` 或覆盖旧成果；**未执行 `git add`、`git commit`、`git push`、`git merge`**；原有 203 项测试文件**本轮零修改、零删除、零跳过、零放宽断言**（`round12-changed-files.json` 的修改清单中不含任何既有测试文件） |
| 开工前源码备份 | 开工前把 `backend/app`、`backend/tests`、`backend/migrations`、`frontend/src`、`scripts` 等完整复制到系统临时目录 `C:\Users\yw980\AppData\Local\Temp\qwenwork\yj12-src-backup-lakvu2cq` 作为回退点；据此生成精确的本轮 diff（共修改 22 个源码文件，新增 4 个测试文件与 3 个脚本，见第 2 节与各专项列表） |
| Git 与迁移状态 | `migrations/versions/0001`–`0007` 零改动，`0008` 迁移文件与开工前备份逐字节相同，未新增 `0009`；`start.bat` 未改；`alembic_version` head 仍为 `0008` |
| 默认真实库保护 | 仓库默认库 `backend/data/classroom.db` 开工前与结束时完全一致：`size=110592`、`mtime=1798283125.0815365`、`sha256=3f501784229f4d1667c115b767b04fddf51f043edf0e23e74db66f3fbdbaff05`（证据 `default-db-baseline.json`、`default-db-final.json`，且由 R10/R11 默认库守护测试自动断言） |
| 其他项目与目录 | `git diff` 核对 `.gitignore`、`app.config.json`、`frontend/package.json`、`backend/requirements.txt` 均为空；未触碰 `backups/`、`roadshow/`、`paper-trace/`、`kindergarten-manager-next`；历史证据 `round10-evidence/` 最大文件 mtime 为 `10:39:16`、`round11-evidence/` 最大 mtime 为 `13:31:50`（均早于本轮工作时段，未被复跑覆盖） |
| 运行时 | Python 3.14（`backend/.venv`）；Node/npm 使用 `npm.cmd`；未新增或升级任何依赖 |

**关于 R12-09 清单列出但未在第十二轮修改的 `backend/app/main.py` 说明**：`main.py` 的 lifespan `_ensure_schema_and_seed()`、访客库初始化（`db.py` `visitor_session_factory`）和 `start.bat` 前置模块本来就已经分别调用共享的 `upgrade_database_to_head(engine)` 与 `db_migrate.__main__`；本轮把统一识别标准收敛在共享函数 `upgrade_database_to_head`、`_struct_hash_of_conn` 和 CLI 入口 `migrations/env.py` 内，因此四个入口自动获得同一标准，无需改动 `main.py` 或 `db.py` 的调用代码。

---

## 2. 九组问题逐项处理结果（交付项 2–7，逐项列出修前复现、根因、文件与函数、方法、修后实测）

### R12-01　旧病缺操作错误写入另一名幼儿（P1）【已修复，实测通过】

- **修前真实复现步骤**：
  1. 确认 2026-09-25 考勤，为 K01 无申请补录全天病假；保存该页登记行与事件信息（修前实测 `id=3, event_id=3`）。
  2. 另一标签页执行 `POST /api/demo/reset`（演示轮次自增），重新确认 9/25 并为 K04 登记当天病假；因重置清表后 SQLite 行号回落且 `event_id` 取当前 `max+1`，K04 复用了同一 `(3, 3)`。
  3. 原 K01 页面继续按旧数字 ID 提交电访 `POST /sickness/3/contact` 和返园 `POST /sickness/event/3/return`。
- **修前实际结果**（`docs/round12-evidence/pre-fix-replays/replay-before.json`）：两请求均 HTTP **200**；K04 的 11 号表行 `status="returned"`、`current_condition="K01-feedback"`、事件被 K01 电访接通标记；SQLite 中 K04 多出 K01 的电访反馈与状态变更。
- **根本原因**：
  - `demo_service._wipe` 物理清空 `sickness_followups` 后未保留 ID 水位，新行复用旧数字 `id` 与 `event_id`；`SicknessFollowup` 本身无持久实例 UID；
  - 电访与返园接口只接收可复用数字 `followup_id` / `event_id`，不校验 `demo_epoch` 与目标 `child_id` 归属，也不在写事务内复核目标仍存在。
- **修改文件及具体函数**：
  - `backend/app/classroom/services/demo_service.py`：`reset`（重编种子病缺行 ID/event_id 高于上一轮最大值）；
  - `backend/app/classroom/schemas/requests.py`：`ContactIn` 增加可选 `child_id/date/event_id/demo_epoch` 校验字段、新增 `EventReturnIn`（全可选，旧调用兼容）；
  - `backend/app/classroom/services/sickness_service.py`：`add_contact`、`event_return`（新增可选 `payload` 参数）、`_current_epoch`；
  - `backend/app/classroom/routers/sickness.py`：`add_contact`、`event_return` 透传并支持无 body POST（兼容 `test_event_return_only_ends_tracking_rows_in_mixed_event` 等既有无 body 调用）；
  - `frontend/src/classroom/types/index.ts`（`SicknessRow` 增可选 `demo_epoch`）、`frontend/src/classroom/views/SicknessView.vue`（`openContact`、`submitContact`、`confirmReturn`、模板按钮禁用条件）。
- **修复方法**：
  1. **跨轮次不复用数字编号（兼容未带新参数的旧调用方）**：`demo_service.reset` 在清库前读取 `max(SicknessFollowup.id)` 与 `max(event_id)` 作为水位，重建种子后将种子病缺行显式重编为 `prev_max+1` 起的连续 id 与保持原分组关系的新 `event_id`；此后新增行按 `max+1` 生成，永不复用重置前页面持有的旧 `id` 或 `event_id`。因此 `replay.py` 中只传旧数字 ID 的请求自然落到「登记/事件不存在」，返回 HTTP **400** 且零写入。不同访客使用各自独立 `.db` 文件，编号与数据天然隔离。
  2. **业务目标身份 + `demo_epoch` 双重核对（前端弹窗冻结快照携带）**：前端 `openContact` 深拷贝行快照（含 `child_id/date/event_id/demo_epoch`），提交时携带；`add_contact` 在写锁内以 Core SELECT 直读当前库中的 `child_id/date/event_id/status`，若请求携带的 `child_id/date/event_id/demo_epoch` 与当前行或当前班级 `demo_epoch` 不一致即抛 `BizError`（HTTP 400），整个请求事务回滚、零写入；`event_return` 同理校验 `demo_epoch` 与 `child_id`（传入 `child_id` 时只操作属于该幼儿的事件行，若该幼儿不属于此事件直接 400）。
  3. **前端失效作废**：`submitContact` 使用弹窗打开时的冻结 `contactTarget` 而非当前列表行；提交失败（4xx 目标失效/轮次失效等）时立即 `invalidateContactDialogs()` 关闭并清空旧弹窗/旧目标、提示明确错误并 `load()` 刷新当前列表；`confirmReturn` 失败后刷新列表。非正式有效行（休园/非在籍/无实际病缺）「联系家长」按钮禁用并在 `openContact` 二次拦截。正常电访与返园不受影响。
- **修复后真实测试结果**：
  - Codex `replay.py` 修后（`codex-replays/replay-after.json`）：`stale_target` 旧 K01 为 `(5,5)`、新 K04 为 `(8,8)`（ID 不复用），旧 `contact` **400**、旧 `returned` **400**；K04 考勤仍 `['sick','sick']`（病假事实保留）但 11 号表行 `status="tracking"`、`current_condition=""`，`pending=["K02","K03","K04"]`，无任何 K01 反馈。
  - 〔pytest〕`test_r12_01_stale_tab_after_demo_reset_cannot_touch_new_child`：两标签时序下裸旧请求、携带旧身份请求、错配到 K04 真实新 id 上的旧 `child_id/demo_epoch` 请求、`event_return` 请求共 **6 组**全部 4xx；直接查 SQLite 断言 K04 行 `tracking`、无 `ContactLog` 行、11 号表与待联系名单正确，随后对 K04 正常电访（200）与正常返园（200）均成功。
  - 〔pytest 交错〕`test_r12_01_two_tab_interleaved_reset_during_old_contact_and_return`：旧请求在锁外初查停顿期间标签 B 完成重置与 K04 登记，放行后旧请求 4xx、K04 零电访日志。
  - 〔pytest 访客隔离〕`test_r12_01_visitor_isolation_with_stale_followup_id`：多人模式 `YJM_VISITOR_MODE=1` 下访客 A 跨轮次旧请求 4xx、访客 B 空间同 id 请求同样不串写，访客 A/B SQLite 与主库 `ContactLog` 互不污染。
  - 〔Chrome 真实点击〕`round12-browser-checks.json`：
    - `r12_01_stale_dialog_contact_rejected_closed_and_k04_clean`：标签 A 打开 K01 电访弹窗并填入 `STALE-K01-FEEDBACK`，标签 B 重置并登记 K04，标签 A 真实鼠标点击「保存联系记录」→ 网络实测 POST `/contact` 返回 **400**，弹窗**自动关闭作废**，K04 在 11 号表为 `tracking`、`current_condition` 为空、`/contacts` 为 `[]`（截图 `r12-01-stale-contact-after-reset-invalidated.png`）。
    - `r12_01_stale_return_held_then_reset_after_release_rejected`：CDP Fetch 挂起标签 A 的返园 POST，标签 B 执行重置并建 K04 病缺后放行 → 返园请求 **400**，K04 状态保持 `tracking` 不被改为已返园。

---

### R12-02　电访重复提交及失效记录仍可操作（P1）【已修复，实测通过】

- **修前真实复现步骤与结果**（`pre-fix-replays/replay-before.json`）：
  1. 相同 `submission_id="test-one"` 两请求在 `contact_by_submission` 后停顿并发提交同一病缺：两请求 HTTP `[200,200]`，`ContactLog` 写入 **2 条**。
  2. 电访请求读病缺后停顿，另一请求将 LS-0005 更正为事假后放行原电访：电访仍 **200** 写入（`logs=1`）；再更正回病假后，`current_condition="K03-feedback"` 重新进入 11 号表且 K03 从待联系消失。
  3. K01 9/24–9/25 连续病假，把 9/25 改休园日：9/25 行 `in_formal_report=false`，但仍能对其电访（HTTP **200**）；因 9/24 与 9/25 同属一个事件，事件接通计数增加导致有效的 **9/24 从待联系名单消失**（`pending=[]`）。
- **根本原因**：
  - 同 `submission_id` 查重与 INSERT 之间无数据库写锁，两个并发请求同时读到「无历史」后各自插入；`ContactLog` 也无数据库唯一索引（本轮不新增迁移）；
  - `add_contact` 仅拒绝 `status=="corrected"`，不检查当日是否园历工作日、是否在有效班籍内、是否仍有实际病缺事实；更正事务提交后迟到的电访用 ORM 旧缓存状态继续写；
  - `connected_count_in_event` 与 `pending_contact_children` 把休园/失效行上的电访计入事件接通，导致有效日期被连带「已联系」。
- **修改文件及具体函数**：
  - `backend/app/classroom/services/sickness_service.py`：`add_contact`、`_row_formal_facts`（统一正式有效病缺事实判定）、`_eligible_event_followup_ids`、`pending_contact_children`、`list_view`；
  - `backend/app/classroom/repositories/sickness.py`：`connected_count_in_event`（增加可选 `eligible_ids` 参数，只统计有效行上的接通日志）；
  - `frontend/src/classroom/views/SicknessView.vue`（非正式行禁用与拦截，与 R12-01 共用弹窗失效作废逻辑）。
- **修复方法**：
  1. **锁外快路径 + 锁内权威复核**：`add_contact` 先在无写锁段做基本参数与 `contact_by_submission` 初查（已有同 `submission_id` 直接返回 `deduplicated`）；随后 `db.expire_all()` 并 `begin_write_transaction(db)`（`BEGIN IMMEDIATE`，写锁由 `get_db` 持有至请求 `commit()`），在锁内用 Core 查询重新读取行最新 `child_id/date/event_id/status`、用 `_row_formal_facts`（与 `list_view` `in_formal_report`、首页待联系完全同一判定：非 `corrected`、当日为园历工作日、发生日有效班籍、当日考勤仍有 sick）校验有效性，并**第二次调用 `contact_by_submission` 查重**后才写入 `ContactLog` 与汇总字段。
  2. 路由 `add_contact` 保持 `get_db`、由 service 内开启写事务：既保证写锁覆盖「状态校验 → 身份校验 → 重复判断 → 写入 → 提交」全程，又避免外部在锁外初查函数处构造的时序停顿持有数据库写锁造成另一写请求空等。整个逻辑也在 service 内完成，直接调用 service 同样受保护。
  3. **无效行不影响有效日期待联系**：`connected_count_in_event` 只统计传入的有效行 id 集合内的 `connected` 日志；`pending_contact_children` 只把 `_row_formal_facts` 为真的 `tracking` 行纳入事件候选。原有合法 `ContactLog` 历史永不删除，`/contacts` 原样可查。
- **修复后真实测试结果**：
  - Codex `replay.py` 修后：`duplicate` 为 `http=[200,200], logs=1`（同一标识只 1 条历史）；`correction` 为 `http=[400,200], logs=0`，改回病假后 K03 11 行 `current_condition=""`，`pending=["K02","K03"]`；`closed_contact` 的 `eligible=false, http=400`，9/24 行保留且 `pending` 包含 K01（未因无效日消失）。
  - 〔pytest 真实多线程〕`test_r12_02_duplicate_submission_id_and_new_submission_ids`：4 线程 `Barrier` 并发同 `submission_id` 全部 HTTP 200 且 SQLite 恰 **1 条**日志；随后不同 `submission_id` 提交 200 且日志变为 **2 条**（真实再次联系保留）。
  - 〔pytest 子进程复刻 Codex 停顿点〕`test_r12_02_codex_interleave_duplicate_and_correction`：在完全不修改 `sickness` 模块函数与停顿点的条件下，断言 `duplicate=[200,200]` 且 1 日志、`correction` 电访为 4xx（实测 400）/更正 200 且 **0 日志**，改回病假后 11 无 `K03-feedback` 且待联系恢复 K02+K03。
  - 〔pytest〕`test_r12_02_closed_day_contact_rejected_and_valid_day_pending_kept`：休园行电访 4xx、`/contacts` 为空、9/24 保留在 11 与待联系中（`connected=False`）；9/24 有效行正常电访 200 并保留历史。
  - 〔真实 HTTP 并发〕`scripts/round12/verify_extra_r12.py`（`live-http-r12-concurrency.json`）：向真实 uvicorn 套接字同时并发 4 个同 `submission_id` 电访，连续 **20 轮**每轮 4 个请求均 200 且 SQLite 该 `submission_id` 日志恰 **1 条**、总行数恰 **1 条**；随后不同 `submission_id` 再联系落库第 2 条（`extra_submission_kept=true`）。

---

### R12-03　休园期间更正、撤销及半天病缺不同步（P1）【已修复，实测通过】

- **修前真实复现步骤与结果**（`pre-fix-replays/replay-before.json`）：
  - `reopen_personal`：确认 9/25 → 9/25 改休 → LS-0005 改事假（HTTP 200）→ 恢复 9/25 工作日：K03 日考勤回到 `['sick','sick']`，11 号表仍含 K03，`pending` 含 `['K02','K03']`。
  - `reopen_revoked`：K01 登记 9/24–25 连续病假 → 25 改休 → 撤销整段 → 恢复 25 工作日：已撤销病假重新出现在考勤（`['sick','sick']`）与 11/待联系中。
  - `half`：K02 已有下午病假 LS-0004，新增上午事假，上午改病假再改回事假：日考勤虽为 `['personal','sick']`，但 11 号表 `rows=[]`、K02 从待联系消失（只剩 `pending=['K03']`）。
- **根本原因**：
  - 更正/撤销/同步考勤与病缺行时，`seg_days` 用 `working_days_in_range(当前workdays, ...)` 计算：某日被临时改休后从 `workdays` 消失，`seg_days` 直接漏掉该日，导致改假别不更新该日考勤与病缺状态、撤销不恢复该日考勤与病缺状态、重建段漏算该日；
  - 病缺跟进表同一 `(child, date)` 只有一行，上午改假别撤下时按日无条件把 `fu.status='corrected'`，把另一半天仍存在的病缺一并撤下，且未按更正后的实际考勤半天重算跟进有效性。
- **修改文件及具体函数**：
  - `backend/app/classroom/services/leave_service.py`：新增 `_segment_business_days`、`_check_change_type_conflicts`、`_reconcile_followups_by_day_fact`；修改 `_correct_change_type`、`_correct_restore`；
  - `backend/app/classroom/services/finance_service.py`：`update_calendar_day`（写事务保护、恢复工作日时按现有考勤事实复核跟进，不新建未确认日考勤记录，不覆盖已更正/撤销行）；
  - `sickness_service.py`：`ensure_followups` 引用失效/重开时同步按当前来源更新 `reason`，末尾统一 `reconcile_child_followups`。
- **修复方法**：
  1. **业务占用日不受临时休园遮蔽**：`_segment_business_days` 取「当前园历工作日 ∪ `[start,end]` 内已有匹配本段假别的考勤记录日期（且在 CalendarDay 内）∪ 引用本段代码的病缺登记日期」；半天段取 `[seg.start_date]`。改假别与撤销/恢复日期均以该完整占用日集合同步考勤与逐日核对病缺行；`early_return` 的日期合法性仍按当前有效工作日校验。
  2. **逐日按真实病缺事实核对跟进**：更正/撤销写入考勤后，逐日检查最新 `AttendanceRecord`：当日仍有 sick（可能来自另一半天）则保留或 `ensure_followups` 重开并挂接当前有效病假段来源，不标 `corrected`；当日已无 sick 才将 `tracking/returned` 行标为 `corrected`（历史 `ContactLog` 与审计保留）。`reconcile_child_followups` 再做连续性与返园一致性刷新。
  3. **一致的时段冲突规则且半天独立**：`_check_change_type_conflicts` 拒绝「同一时段重叠的异类假段」（同 scope 重叠、全天与覆盖日异类半天重叠）4xx；上午与下午不同半天时段互不判冲突、不合并为全天（保留 `_upsert_half` 原有互补半天规则及 `_merge_adjacent_after_change` 全天相邻归并规则）。测试验证异类同时段重叠 4xx 在既有 R7 测试套件中保持全绿。
  4. **恢复工作日复核**：`update_calendar_day` 在写事务锁内更新园历、换版纸面后，对已存在病缺登记的行按当前 `is_workday` 与实际 sick 考勤重开/核对来源并做子级事件刷新；**不新建尚无考勤记录日的 `AttendanceRecord`**（保护未确认日考勤与保教费确认前基准，见 R12-08 问题二实测），已撤销（`corrected` 且无 sick 考勤）行绝不复活。
- **修复后真实测试结果**：
  - Codex `replay.py` 修后：
    - `reopen_personal`：`attendance=['personal','personal']`，K03 不在 11 行（`rows=[]`），`pending=['K02']`；
    - `reopen_revoked`：`attendance=['present','present']`，`rows=[]`，`pending=['K02','K03']`（已撤销病缺完全消失且考勤已恢复出勤）；
    - `half`：`http=[200,200]`，`attendance=['personal','sick']`，11 号表包含 K02（`am_sick=False, pm_sick=True`、`segment_code='LS-0004'`、`status='tracking'`），`pending=['K02','K03']`。
  - 〔pytest〕`test_round12_sickness.py` 3 项 R12-03 用例另核对：日考勤、月考勤 `month_view` 病缺计数（恢复后 9/25 `sick` 计数为 1，仅余 K02 下午病缺）、有效请假段 `leave_type='personal'`、10 号假条内容与天数（LS-0005 为 1 天）、11 号表、待联系人数、审计日志（撤销操作仍在 `audit_list` 中），以及半天更正不合并两个半天为全天段。退费影响通过统一 `log_refund_diffs` 在更正/撤销事务内记录真实差额（相关既有 R7/R8 跨月差额流水测试在 234 项全量中原样通过）。

---

### R12-04　连续病缺重新归并及旧原因残留（P1）【已修复，实测通过】

- **修前真实复现步骤与结果**（`pre-fix-replays/replay-before.json`）：
  - `bridge`：确认 9/25，K01 登记 9/23–9/25 连续三天病假，23 日电访接通，恢复 9/24 出勤，再补录 9/24 全天病假：假条重新归并为同一张 LS-0006，但 11 号表出现三个事件 `event_id=4,3,5`；23 日仍 `status="returned"`，K01 错误出现在 `pending` 中。
  - `blank`：新建原因 `TEST-OLD` 的病假条后撤销，再通过考勤直接登记无申请全天病假且 `reason=""`：假条号已为空，但 11 号表原因仍沿用 `TEST-OLD`。
- **根本原因**：
  - `ensure_followups` 对**已存在**的登记行只改 `segment_code`/部分重开状态，从不按恢复连续性重新合并各行的 `event_id`；自动返园只在 `tracking → returned` 单向推进，9/24 改回病缺后 9/23 的自动返园状态不会被撤销；拆段时的 `relink_followups_after_split` 又把相邻组事件拆开；
  - `ensure_followups` 重开时 `if src_reason: existing.reason = src_reason` 只在非空时赋值，空原因不会覆盖旧 `TEST-OLD`。
- **修改文件及具体函数**：
  - `backend/app/classroom/services/sickness_service.py`：新增 `reconcile_child_followups`、`_manual_return_ids`/`_manual_return_ids_for_child`、`_reconcile_or_relink_light`；修改 `ensure_followups`、`refresh_return_status`、`relink_followups_after_split`、`event_return`（人工返园写入 `AuditLog(entity='sickness_manual_return', entity_id=fu.id)` 作为持久边界标记，复用既有 `audit_logs` 表，**零表结构变更**）。
- **修复方法**：
  1. **统一连续性重归并**：每次 `ensure_followups`、更正假别、恢复/撤销日期、拆段重挂后调用 `reconcile_child_followups`：按 `workdays` 相邻工作日（跨周末/休园/跨月规则不变）收集非 `corrected` 且当日仍有病缺事实的活跃行；相邻行之间若满足 `next_workday(a)==b` 且 `_returns_after(a)` 为假且 `a` 非人工确认返园行则连边归入同一连通分量。每个分量分配互不冲突的稳定 `event_id`，绝不产生重复待联系行（同幼儿同日仍唯一一行）。
  2. **自动返园 vs 人工返园区分**：无 `sickness_manual_return` 审计标记的 `returned` 行每轮按当前 `_returns_after` 重新评估——依据已更正（如 9/24 重新病缺）则自动恢复 `tracking`；`event_return` 人工确认返园写入审计标记的行永久保持 `returned`，并作为向后不合并的事件边界。事件内 `connected_count_in_event` 仍汇总该统一事件内有效行的合法电访日志：23 日已接通的记录自然使合并后整个连续事件「已联系」，不再错误进入待联系名单，而 23 日 `contact_count` 与反馈原文保留。
  3. **原因直接赋当前有效来源**：`ensure_followups` 在重开或引用失效时直接执行 `existing.reason = src_reason or ""`；`_current_source` 在无有效病假段时返回 `("", reason)`，因此无申请且原因为空时数据库 `reason=''`、11 号表显示默认文案「因病缺勤」，绝不继承撤销段 `TEST-OLD`，`segment_code` 为 `""` 且不补造假条编号。
- **修复后真实测试结果**：
  - Codex `replay.py` 修后：
    - `bridge`：三行 `date=9/23, 9/24, 9/25` 全部为 `event_id=27`（同一个事件，实测同一整数），`segment_code` 均为 `LS-0006`，三行 `status` 全部 `tracking`（23 日不再残留 returned），23 日 `current_condition="K01-feedback"` 保留，`pending=["K02","K03"]`（K01 不在待联系中）；
    - `blank`：11 行 `segment_code=""`、`reason="因病缺勤"`（不再含 `TEST-OLD`）。
  - 〔pytest〕`test_r12_04_bridge_remerges_event_clears_stale_auto_return_and_keeps_contact`：除上述断言外核对 `/sickness/{id}/contacts` 历史恰 1 条且 `feedback='K01-feedback'`；另有 `test_r12_04_manual_return_boundary_preserved_across_new_sick_event` 验证人工确认返园的 9/23、9/24 在后续 9/25 新病缺时仍保持 `returned` 且新病缺另起新 `event_id`（不被合并）。既有 `test_round4` 自动返园界限测试与 `test_round10_roster_sickness.py` 混合事件人工返园测试在 234 项全量中全部通过。

---

### R12-05　班籍变化后假条内容改变但未换版（P1）【已修复，实测通过】

- **修前真实复现步骤与结果**（`pre-fix-replays/replay-before.json`）：
  - 撤销 K03 原 LS-0005 → 为 K03 建 9/24–9/25 两天事假 → 预览保存 V1（`[1,"9月24日至9月25日",2,"unprinted"]`）→ K03 设为 9/25 离园：有效天数从 2 变 **1** 但 `content_version` 仍为 **V1**，纸面仍写 `9月24日至9月25日`；旧 V1 单张确认 HTTP **200** 并把当前 1 天假条标为 `printed`（`batch` 同理 200 误标）。
  - `already_printed`：先打印 V1 再改班籍，仍为 V1 `printed`（未进补打）。
  - `restored`：先建 LS-0005 批次 → K03 当天离园 → 确认旧批次（200，向 V1 写入 success `PrintRecord`）→ 恢复班籍：LS-0005 回到待打队列，但单张确认因同版本 `v1 success` 已存在报 400（`single_http=400`），无法正常完成打印。
- **根本原因**：
  - `meta.update_child` 仅在 `child.name` 变化时调用 `bump_paper_versions`，班籍 `enroll_date/exit_date/status` 改变导致有效假条日期、天数、有效状态变化时既不升版也不刷新打印状态；
  - `_paper_payload` 把原始 `seg.start_date..end_date` 作为 `range_text` 端点、却用过滤后的有效日数 `len(seg_days)` 作为 `days_count`，导致「9月24日至9月25日 / 1天」区间与天数不一致；
  - 旧批次写入的 V1 `PrintRecord` 与未升版的当前 V1 版本号相撞，触发 `confirm_print` 同版本防重拒绝。
- **修改文件及具体函数**：
  - `backend/app/classroom/routers/meta.py`：`update_child`（变更前按 `segment_uid` 捕获活跃段 `_paper_fingerprint`，变更落库 `flush` 后比较当前 `_paper_payload` 指纹，仅对真实变化的段**统一调用一次** `leave_service.bump_paper_versions`）；
  - `backend/app/classroom/services/leave_service.py`：`_paper_payload`（全天段用有效日 `seg_days[0]..seg_days[-1]` 作为纸面区间端点，无有效日时回退原起止并给 `days_count=0`；`sign_date` 仍按整段原始首日的前一自然日）、`note_payload`（增加 `active/merged_into/problems/printable` 返回字段）；
  - `backend/app/classroom/rules/note_rules.py`：`build_note_payload`（半天无有效日时 `days_text` 为 `"0"` 而非 `"0.5"`）。
- **修复方法**：
  - 班籍或姓名任何一项改变有效纸面（`child_name`、`range_text`、`days_text/days_count`、`reason` 等纸面字段）时，比较的是**全部修改完成后的最终纸面指纹**与修改前指纹：变化才升 `content_version+1`，`printed → reprint_needed`，未变化段不升版，未变化重复保存不升版，同时改姓名+班籍同一次只升一版（因为只做一次前后指纹比较、只调用一次 `bump_paper_versions`）。
  - 版本升版后：`confirm_print` 原有 `content_version != seg.content_version` 检查使旧 V1 确认返回 400；`confirm_print_batch` 原有 `version_same` 判断使旧批次只按固化 `payload` 写旧 `content_version` 的物理历史快照，不改动当前 V2 的 `print_status`。V2 版本号与历史 V1 区分后，恢复班籍再升版为 V3 时，`confirm_print` 检查的是 V3 是否已有成功历史（没有），因此可正常单张确认成功。
- **修复后真实测试结果**：
  - Codex `replay.py` 修后：
    - `single`：`before=[1,"9月24日至9月25日",2,"unprinted"]` → `after_edit=[2,"9月24日",1,"unprinted"]`（版本升至 2、区间变为 `9月24日` 与 1 天一致），旧 V1 单张确认 `http=400`，`final` 仍为 `[2,"9月24日",1,"unprinted"]`；
    - `batch`：`after_edit` 升至 V2/1 天/`unprinted`，旧批次确认 `http=200`（物理快照行为），`final` 保持 `[2,"9月24日",1,"unprinted"]` **未被错误标已印**；
    - `already_printed`：先 V1 打印成功后改班籍，`after_edit=[2,"9月24日",1,"reprint_needed"]`、`final` 保持 `reprint_needed`（注意：`replay.py` 此处输出的 `http=200` 是脚本在改班籍**之前**打印 V1 时保存的 `code` 变量，不是改后旧确认的结果；改后旧 V1 单张确认 400 由下方 pytest 单独实测断言）；
    - `restored`：旧批次确认 `old_http=200` 后恢复班籍，`queue` 包含 `LS-0005`，单张确认 `single_http=200` 正常完成。
  - 〔pytest〕`test_round12_print_roster.py` 5 项 R12-05 用例覆盖任务要求的全部场景：先预览再改班籍、先建批再改班籍、先打印再改班籍（断言 `print_status=="reprint_needed"` 且改后旧 V1 确认 **400**）、假条全部失效（0 有效工作日时 LS-0005 不在待打队列也不在 10 号 notes 中，旧批次只写 `content_version=1` 且 `content_json` 为 2 天快照的记录）、恢复班籍后单张确认 200 且状态 `printed`、跨日假条（9/24–9/25）、未变化重复保存两次不升版、姓名+班籍同时修改只升 1 版（`v0+1`）、历史打印版本记录保留。

---

### R12-06　失效假条仍可实际打印及批次重置异常（P1）【已修复，实测通过】

- **修前真实复现步骤与结果**（`pre-fix-replays/paper-before.txt`、`replay-before.json`）：
  - Codex `paper.py` 通过真实 Chrome 点击「打印预览（浏览器打印/另存 PDF）」，把 `window.print` 替换为采集 `#yjm-print-layer` 文本：
    - 9/25 改休后：LS-0005 打印层捕获到 `需请假0天（即9月25日）`；LS-0004 捕获到 `需请假0.5天（即9月25日（下午））`；
    - 幼儿当天离园后：LS-0005 仍输出 `0天` 假条；
    - 原半天被全天合并后：已合并的 LS-0004 仍触发打印输出 `0.5天`。
  - 批次确认停顿在 `claim_page_confirmation` 执行前 → 执行 `demo/reset`（不建新批次）→ 放行旧确认：`reset_without_replacement=[500,200]`，500 源于向已不存在的 `batch_id` 插入 `print_batch_page_confirmations` 触发 SQLite `FOREIGN KEY constraint failed`。
- **根本原因**：
  - 前端 `printNote` 虽重新取 `/note`，但 `requestPrint` 的 `invalidNotes` 只检查收条老师/原因/落款，**不检查天数为 0、无有效在籍工作日、段已撤销或已合并**；批次 `notePages` 分支甚至完全跳过 `invalidNotes`（注释假定建批后永远有效）；后端 `note_payload` 也未给出纸面当前是否可打印的明确标记；
  - `claim_page_confirmation` 的 `INSERT OR IGNORE` 在取得写锁后未先核对目标批次行是否仍存在；若停顿发生在首次 `begin_write_transaction` 之前（`before=True` 停顿点），恢复时直接向已被重置删除的批次写认领表，SQLite 外键约束抛错成 500。
- **修改文件及具体函数**：
  - 后端：`backend/app/classroom/repositories/leaves.py`（`claim_page_confirmation`）、`backend/app/classroom/services/leave_service.py`（`note_payload`、`confirm_print_batch` 复用原锁内 Core 批次/令牌/轮次复核）；
  - 前端：`frontend/src/classroom/utils/print.ts`（`invalidNotes`、`requestPrint`、`openStandalonePrint`）、`frontend/src/classroom/views/LeaveView.vue`（`printNote`、`printBatch`）。
- **修复方法**：
  1. **打印层统一有效性门禁**：`invalidNotes` 新增三项拦截——`days_count <= 0` 或 `days_text === "0"`（0 天假条）、`active === false`（已撤销）、`merged_into` 非空（已合并失效），与原有老师/原因/超长/落款检查一起构成单张与批量共用的判断；`note_payload` 同步返回 `active/merged_into/problems/printable` 供前端先判。
     - 单张 `printNote`：仍重新拉取最新 `note` 刷新 `noteData`，但发现 `active===false || merged_into || days_count<=0 || printable===false` 时给出明确提示并直接 `return`，不进入 `requestPrint`；抽屉预览与「打印历史」照常可用（保留历史查看能力），按钮不禁用以免隐藏真实拦截路径（真实点击仍被处理函数拦截）。
     - `requestPrint`：`notePages` 批次分支同样按 `invalidNotes` 剔除无效项并去掉空页，有效项保持原固化页位**不重排**（正常全有效批次页码布局完全不变）；全无效时调用 `cleanup()` 清空旧打印层后返回。单张 `notes` 分支在 `ok` 为空时也 `cleanup()` 后返回。**任何拦截路径都在 `window.print()` 之前返回，绝不调用 `window.print`**。
     - 批量 `printBatch`：打印前实时 `GET /leaves/{id}/note` 重新核对本批所有段是否仍存在有效假段（未撤销、未合并、有有效工作日、`printable`），发现失效项即提示返回队列重新建批并中止（保持固化分页语义不被拆乱）。独立打印 `openStandalonePrint` 同样先过滤无效 notes。
  2. **批次认领写锁内先查批次存在性**：`claim_page_confirmation` 先 `begin_write_transaction(db)` 取得 SQLite 写锁，然后 Core `SELECT id FROM print_batches WHERE id=?` 核对目标批次仍存在；不存在立即抛 `BizError`（HTTP **400**），由 `get_db` 对整个事务 `rollback()`（连同后续所有步骤一起回滚，零 `PrintRecord`、零页认领残留）。若停顿期间已建新同号批次，随后的锁内 Core `confirm_token`/`demo_epoch` 与当前班级轮次复核（R11 已有，保持不变）也会抛 400 并整体回滚。写锁覆盖到请求提交，停顿在 claim 之后时重置只能串行等待，不会把已确认数据写进新批次。
- **修复后真实测试结果**：
  - Codex `paper.py` 修后（`codex-replays/paper-after.txt`，exit 0）：输出为 `5 []`、`4 []`、`5 []`、`4 []` —— 四种失效场景下 `window.print` 一次都未被调用，打印层没有任何 0 天/失效假条文字被捕获。
  - Codex `replay.py` 修后：`reset_without_replacement = [400, 200]`（旧确认 400、重置 200，不再是 500）。
  - 〔Chrome 真实鼠标点击 + 打印层文字/`window.print` 计数〕`scripts/round12/verify_round12_browser.py`（`round12-browser-checks.json` 9 项全 PASS，外部统计拦截）：
    - `r12_06_closed_day_single_notes_zero_print_calls`：休园日真实点击 LS-0005 与 LS-0004 的「打印预览」按钮，`window.print` 增量均为 **0**；
    - `r12_06_exit_day_zero_days_note_blocked`：当天离园后 LS-0005 `window.print` 增量 **0**；
    - `r12_06_merged_half_note_blocked_in_print_layer`：合并后 LS-0004 `window.print` 增量 **0**；
    - `r12_06_valid_single_note_prints_once_with_real_text`（正向对照）：正常 LS-0005 `window.print` 恰调用 **1 次**，打印层真实文字含 `请假1天` 且 `hasZeroDays=false`；
    - `r12_06_valid_batch_prints_with_snapshot_pages`（正向批次）：真实建批后打印，`window.print` **1 次**、打印层 **2 页**、无 0 天假条；
    - `r12_06_batch_invalidated_after_create_blocked_before_window_print`：建批后把 9/25 改休，再点击批次「打印预览」按钮，`window.print` 次数保持不变（实时核对生效、未进入打印层）。
  - 〔pytest〕`test_r12_06_reset_without_replacement_batch_confirm_4xx_zero_writes`：精确按 `claim_page_confirmation` 执行前挂起 → 重置（无新批）→ 放行，断言旧确认 **4xx**，且直接查 SQLite `print_batch_page_confirmations` 为 **0 行**、`PrintRecord` 为 **0 行**；`test_r12_06_reset_with_same_id_new_batch_and_concurrent_page_confirms` 覆盖重置后同号新批旧令牌 400 且新批未印、同页并发 `[200,200]` 每段同版本 success 历史仅 1 条、合法失败后成功补打。
  - 〔真实 HTTP 并发〕`live-http-r12-concurrency.json`：批次同页并发 5 轮（每轮同版本成功记录恰等于该页张数、无重复）与不同页并发 5 轮（两页均 `success`、批次 `done`、5 张全部各有成功记录，`pages_json` 无并发覆盖丢失）；批次确认与 `demo/reset` 真实套接字并发竞争 10 轮，确认请求响应只出现 **200 或 400**（零 500），每轮结束后孤儿认领行数 **0**、`PRAGMA foreign_key_check` **0 条**、`integrity_check='ok'`。

---

### R12-07　晚托核定未正确判断结算月份班籍（P1）【已修复，实测通过】

- **修前真实复现步骤与结果**（`pre-fix-replays/replay-before.json`）：
  - `early`：新增 K05（入园 2026-10-09，已报名、已缴费、账户已核验），进入 9 月核定 19 次：HTTP **200**，09 金额从 **10526 → 20526** 分，`finalizable=True` 可定案（多退 100 元）。
  - `late`：K04 2026-10-01 离园，在 11 月核定 21 次：HTTP **200**，09 金额 **0 → 10000** 分，`finalizable=True`（多退 100 元）。
  - `november_after`：K04 离园日期改为未来 12/1，原本 11 月应核名单 `['K03','K04']` 提前变成 `['K03']`。
- **根本原因**：
  - `assess_afterschool` 只查 `child.afterschool_enrolled/paid` 与全局 `status` 无关的月份配置，完全不核对结算月份的班籍生效区间；
  - `compute` 的晚托参与循环与 `overview` 的首页晚托未核人数只看当前 `afterschool_enrolled/paid`，而基础 `children` 列表又按 `c.status == "active"` 过滤——把未来 12/1 才离园但当前 `status="left"` 的 K04 提前从 11 月名单滤掉。
- **修改文件及具体函数**：
  - `backend/app/classroom/services/refund_service.py`：新增 `afterschool_month_eligible`、`afterschool_participants`，`compute` 晚托行构建改用 `afterschool_participants`；
  - `backend/app/classroom/services/finance_service.py`：`assess_afterschool`（在月度配置存在性校验后增加 `afterschool_month_eligible` 校验，不合法 400）；
  - `backend/app/classroom/services/overview_service.py`：`overview` 晚托未核定人数改用 `afterschool_participants`；
  - `backend/app/classroom/services/report_service.py`：`report_01_to_05` 的 `"04"` 分支对非当月班籍幼儿显示 `当月无有效班籍`（`assess_count=None`），与 09/退费/打印同口径。
- **修复方法**（严格按现有生效日规则，不发明月中折算）：
  - `afterschool_month_eligible`：当月整月在入园之前（`enroll_date >= 次月1日`）→ 不属于当月；当月 1 日前已离园/转班生效（`status != 'active' and exit_date <= 本月1日`）→ 不属于当月；月中入园或月中离园只要当月内仍有班籍期间即属当月（沿用原整月公式，**不制定月中折算规则**）；未来月份才生效的离园日期不影响前月。缺生效日期的 legacy 非 active 幼儿保留既有历史口径不额外剔除。
  - `afterschool_participants` 统一为首页、退费页 `compute`（09 与打印 `afterschoolPrintJob` 均直接消费它）、`assess_afterschool` 的同源资格判断；04 号表用同一 `afterschool_month_eligible` 标注非当月班籍。历史 `AfterschoolAssessment` 行从不删除，历史合法核定记录全部保留。
- **修复后真实测试结果**：
  - Codex `replay.py` 修后：`early` 的 `http=400`、`after=10526`（与 `before=10526` 相等）、`finalizable=true`；`late` 的 `http=400`、`after=0`（`before=0`）、`finalizable=true`；`november_before` 与 `november_after` 均为 `['K03','K04']`（未来 12/1 离园不再提前抹掉 11 月名单）。
  - 〔pytest〕`test_round12_finance_attendance.py` 2 项用例核对：K05 在 9 月不出现在 09 行、`/refunds` 行与 04 可核定语义外、09 合计与 `finalizable` 不变、首页「晚托已缴费未核定人数」为 0、SQLite 无 K05 的 9 月核定行；K04 10/1 离园后 11 月保存 400、11 月总额不变、K04 不在 09 行，而 12/1 离园在 11 月仍可正常核定 21 次（200），12 月服务层参与名单不含 K04；且 K04 10 月离园后 9 月历史 09 仍含 K04 且总额仍为 10526（未因当前离园状态删除历史应退金额），保教费与伙食费公式、晚托 100 元公式均未改。

---

### R12-08　退费差额遗漏及考勤确认并发异常（P1）【已修复，实测通过】

- **修前真实复现步骤与结果**（`pre-fix-replays/replay-before.json`）：
  - `fee_after`：K03/K04 账户已核验（原晚托合计 10526）→ 取消 K04 已缴费 → 晚托月费改 12000 分 → 恢复 K04 已缴费：晚托总额变为 **12631**（净增 **2105** 分），但流水只有 K03 `3158→3789`（+631），遗漏 K04 的 **+1474**（`7368→8842`）。
  - `care_after`：重置 → 9/12 改工作日、9/25 改休园（仍 19 个工作日）→ 确认 9/12 考勤：K04 整日缺勤 14→15 天，保教费 **28600→45760**（+17160 分），但**无任何保教费更正流水**。
  - 同日并发确认：`attendance/confirm` 两并发、演示 `demo/confirm-rest` 两并发均反复出现 `[200,500]` 或 `[500,200]`，异常为 `UNIQUE constraint failed: attendance_records.child_id, attendance_records.date`。
- **根本原因**：
  - `meta.update_child` 只在 `roster_changed`（入园/离园/状态）时才触发 `months` 金额快照与 `log_refund_diffs`；`afterschool_paid`/`afterschool_enrolled` 变化完全不跑差额核对，取消缴费进入「暂不计入（`amount=None`）」时也未记录可信历史金额基准到 `refund_baseline` 快照，恢复时已无可比旧值；
  - `attendance_service.confirm_rest` 从不计算前后金额快照、也不调用 `log_refund_diffs`；且普通 `/attendance/confirm` 与演示 `/demo/confirm-rest` 路由都使用无写锁的 `get_db`，两个请求同时读到未确认后并发 INSERT `AttendanceRecord`/`DayConfirmation` 撞唯一约束（500）。
- **修改文件及具体函数**：
  - `backend/app/classroom/routers/meta.py`：`update_child`（`afterschool_enrolled`/`afterschool_paid` 变化纳入 `months` 快照与 `log_refund_diffs` 循环，差额原因区分「晚托报名/缴费状态变更」）；
  - `backend/app/classroom/services/refund_service.py`：未改公式——继续沿用既有 `log_refund_diffs` 规则：当恢复后金额 `a` 可算而 `before` 为 `None` 时，优先取最近有效金额快照 `known_child[cat]`（此前进入 `None` 时快照保存了当时的 `b_now` 旧有效金额），因此自动以最后可信金额 7368 为基数记 `7368→8842`，绝不视为 0 元也不重复记已有流水；
  - `backend/app/classroom/services/attendance_service.py`：`confirm_rest`（`db.expire_all()` + 开头 `begin_write_transaction(db)`、确认分支前快照 `before = child_amounts`、`already_confirmed` 分支直接幂等返回不写差额、首次确认后 `log_refund_diffs`）；
  - `backend/app/classroom/routers/attendance.py`（`confirm` 改 `Depends(get_write_db)`）、`backend/app/classroom/routers/demo.py`（`confirm_rest` 改 `Depends(get_write_db)`）——两个入口都调用同一个 `attendance_service.confirm_rest`，保护逻辑完全一致。
- **修复方法与事务一致性**：
  - 晚托缴费切换：`get_write_db` 在 `update_child` 路由前取得 SQLite 写锁并持有到请求提交；取消 K04 已缴时 `before` 含 K04=7368、`after` 为 `None`，`log_refund_diffs` 不写流水但把 7368 保存进 `refund_baseline` 快照；改月费 12000 时 K04 仍为 `None` 且 `b_now=None`，快照 7368 原样保留；恢复已缴时 `before` 为 `None` 但 `known_child` 快照为 7368，`after` 为 8842 → 写一条 `7368→8842`（+1474）。晚托报名 `afterschool_enrolled` 变化走同一逻辑。
  - 考勤确认：`get_write_db` + service 内 `begin_write_transaction` 使「读是否已确认 → 算 before → 写考勤/确认/病缺跟进 → 算 after → 写差额与基准快照」全在单一 SQLite 写事务内。后到并发请求在 `BEGIN IMMEDIATE` 处排队（`busy_timeout=20000`），拿到锁后才读 `get_day_confirmation` → 看到先到请求已提交，走 `already_confirmed=True` 分支，不重复插考勤、不重复建跟进、不写差额。任何环节抛错由 `get_write_db`/`get_db` `rollback()` 整体回滚。
- **修复后真实测试结果**：
  - Codex `replay.py` 修后：
    - `fee_before`：`total=10526, care=28600, ledger=[]` → `fee_after`：`total=12631, care=28600`，晚托流水恰为 `["afterschool","K03",3158,3789]` 与 `["afterschool","K04",7368,8842]`（净差额 `631+1474=2105`，等于总额净增 2105）；
    - `care_after`：在原有园历伙食费流水之后新增恰 **1 条** `["care","K04",28600,45760]`（K04 保教费 28600→45760）；
    - `attendance/confirm` 三组并发、`demo/confirm-rest` 三组并发：**6 组全部 `[200,200]`**，零 500。
  - 〔pytest〕`test_round12_finance_attendance.py`：
    - `test_r12_08_late_fee_paid_toggle_preserves_baseline_and_logs_full_2105_diff`：核对个人最终金额 K03=3789（+631）、K04=8842（+1474）、合计 12631；两人各自 afterschool 流水净和等于个人实际差额，**没有任何 `before_cents=0` 的假流水**；全体 afterschool 流水净和 **=2105**；重复保存相同缴费状态与月费后流水数**不再增加**；伙食费与保教费总额保持原值。
    - `test_r12_08_attendance_confirm_care_diff_28600_to_45760_logged_once`：K04 缺勤 14→15、保教费 28600→45760 恰记 **1 条**；全体保教费流水净和等于全体个人保教费实际净变化之和；重复确认 9/12 后全部 `adjustments` 与之前完全一致（零新增）。
    - `test_r12_08_real_uvicorn_concurrent_confirm_same_day_all_entries`（独立子进程真实 uvicorn 套接字并发）：普通×普通、演示×演示、普通×演示交叉 **3 组 × 4 轮**，全部 HTTP **`[200,200]`**，`already_confirmed` 恰一个 `False` 一个 `True`；每轮核对 SQLite 当日 `day_confirmations` 恰 **1 行**、`attendance_records` 行数等于去重幼儿数、`sickness_followups` 行数等于去重幼儿数、`PRAGMA integrity_check='ok'`。
    - `test_r12_08_confirm_failure_rolls_back_attendance_and_adjustments`：在 `log_refund_diffs` 注入异常使响应 500，核对数据库当日 `DayConfirmation` 0 行、`AttendanceRecord` 0 行、`RefundAdjustment` 数量与操作前一致（整体回滚无部分写入）。
  - 伙食费及既有财务核对：既有 `test_round3/5/8/10_finance` 伙食单价与跨月伙食流水测试全数通过；R11 复跑 `extra-r12-verifications.json` 中真实 HTTP 晚托并发 15 轮每次恰 1 条 `+527`、伙食并发 15 轮每次恰 2 条合计 `+1600`、不同值并发 8 轮链式连续净和准确（详见 3.5 节）。

---

### R12-09　无版本表旧库结构识别标准不一致（P2）【已修复，实测通过】

- **修前真实复现步骤与结果**（`pre-fix-replays/schema-before.jsonl`）：
  - 合成健康 0008 库删除 `alembic_version` 后做两种破坏：① `print_records` 增加无默认值必填列 `external_ref TEXT NOT NULL`；② `DROP INDEX uq_leave_segments_segment_uid`。
  - ① `extra_required`：CLI 退出码 **1**（拒绝），但前置模块（prestart）退出码 **0** 并写入 `0008`，应用启动退出码 **0** 写入 `0008`，随后单张确认接口 HTTP **500**（`http=[200,500]`）。
  - ② `missing_unique`：CLI、prestart、app **三个入口全部退出码 0** 并写入 `0008`，而唯一索引 `unique=false` 缺失未恢复，应用继续运行。
- **根本原因**：
  - 无版本表识别有两套不一致的标准：CLI `prepare_unstamped_connection` 比**仅含表名和列名集合**的 `_REVISION_SCHEMA_HASHES` 哈希；应用/prestart `upgrade_database_to_head` 走 `_matches_metadata`（只检查期望列集合是否为实际列的**子集** `{c.name} <= cols`），多出 `NOT NULL` 必填扩展列的子集判断返回 True 直接 `stamp 0008`，而 CLI 的精确列集合哈希反而拒绝；
  - 两套标准都**不看主键、唯一约束/唯一索引、非 PK 索引与 `NOT NULL`/默认值约束**，所以丢掉 `uq_leave_segments_segment_uid` 后哈希完全不变；已 stamp `0008` 但结构损坏的库在 CLI 0 迁移步骤下也从不做结构复核。
- **修改文件及具体函数**：
  - `backend/app/classroom/db_migrate.py`：重写内部结构指纹与推断——新增 `_struct_hash_of_conn(conn)`、`_head_struct_hashes`、`_infer_struct_revision`、`verify_head_structure_connection`（公开供 `env.py` 复用），重写 `prepare_unstamped_connection` 与 `upgrade_database_to_head`；移除旧的宽松 `_matches_metadata`、`_infer_legacy_revision` 与纯列集合哈希路径（`normalize_url`、`resolve_db_path` 等公共函数签名不变）；
  - `backend/migrations/env.py`：新增 `_verify_head_after_migration` 并在 `supplied_conn` 与常规连接两条 `run_migrations` 路径后统一调用；`prepare_unstamped_connection` 仍在 CLI 非 app-managed tag 下调用。
- **修复方法**（统一标准 = 同一个 `_struct_hash_of_conn` 与同一组参考哈希）：
  - 结构指纹包含每个业务表（排除 `sqlite_%` 与 `alembic_version`）的：
    - 精确列清单及每列的 `(列名, 类型大写, notnull 标记, pk 序号, 是否存在 server_default)`（覆盖必填扩展列、字段类型/非空变化与主键）；
    - 所有非 PK 索引（含 `UNIQUE` 表级约束产生的索引与 `Index(..., unique=True)` 命名的唯一索引）的 `(是否唯一, 按序排列的列名元组)`（覆盖 `uq_leave_segments_segment_uid` 缺失或降级为非唯一索引）。
  - 参考哈希由 Alembic 迁移链离线真实升级到 `0001`–`0008` 各版本以及 `Base.metadata.create_all` 生成后固化为常量（计算一次毫秒级哈希比对，启动零额外迁移开销；保留合法 Alembic 0008 与合法 `create_all` 0008 两种健康形态）。
  - 四个入口统一行为：
    - **无版本表有表库**：只有精确结构哈希命中 `0001`–`0008` 之一（或 `create_all` 0008）才恢复对应版本号并增量升级；不命中则在**写 `alembic_version` 或执行任何 stamp 之前**抛 `RuntimeError` 安全停止（不建版本表、不改原表、不写业务数据）。
    - **已 stamp 库**：若当前版本已等于 head（`0008`）但结构哈希不属于健康 0008 集合，`upgrade_database_to_head` 直接抛 `RuntimeError` 拒绝启动/迁移；旧版本（0005–0007）stamp 库正常 `upgrade`。
    - **迁移后统一复核**：`upgrade_database_to_head` 返回前若版本为 head 执行 `verify_head_structure_connection`；`env.py` 在 `run_migrations` 后同样调用 `_verify_head_after_migration`（无论 tag 是 CLI 还是 app-managed），到达 `0008` 时强制核对完整结构约束，覆盖 CLI 在「已 stamp 0008 但结构损坏」上运行 0 步迁移的场景。
- **修复后真实测试结果**：
  - Codex `schema.py` 修后（`codex-replays/schema-after.jsonl`，exit 0）——全部 **9 行完全一致标准**：
    - `supported` 的 `cli/prestart/app` 三入口均 `exit=0`、`version=[["0008"]]`、`unique=true`、`app` 的 `http=[200,200]`；
    - `extra_required` 的 `cli/prestart/app` 三入口均 **`exit=1`、`version=[]`（未写入版本号）**，报错为明确中文结构未识别说明；
    - `missing_unique` 的 `cli/prestart/app` 三入口均 **`exit=1`、`version=[]`**，未再假装为健康 0008。
  - 〔pytest〕`tests/test_round12_migration.py`（**6 个测试函数，含参数化共 8 个用例**）在全新 `tmp_path` 合成库中全部实测：
    - 无版本表 + 两种异常结构：CLI、prestart、app 三入口全部非零退出，版本未写 `0008`，`uid_unique` 未擅自重建、业务标记 `KEEP_MARKER_12` 完整保留；
    - **已 stamp 0008** + 两种异常结构：三入口同样全部非零退出，业务标记 `STAMPED_KEEP_12` 完整保留；
    - **访客库**异常结构：首次 HTTP `/api/meta` 返回 **503**，直接调用 `visitor_session_factory` 抛错（子进程非零退出且未打印 `SHOULD_NOT_REACH`），原访客文件保留、`alembic_version` 未写入、数据未丢；
    - 正向场景：健康无版本表 0008 三入口通过并连续重复执行两次幂等、metadata `create_all` 未 stamp 健康 0008 识别升级、健康 `0005/0006/0007` 无版本表库经前置模块升级到 `0008` 且唯一索引恢复、原数据保留；另有 R11 既有 `test_round11_startup.py` 覆盖全新空库、相对/绝对路径、已 stamp 0005/0006/0007 升级与重复启动（在 234 项全量中全部通过）。

---

## 3. 测试与验收汇总（交付项 8–16）

### 3.1 新增回归测试数量与修前红测证据（交付项 8）

- 新增后端 pytest 文件 **4 个**、`pytest --collect-only` 实测共 **31 个测试用例**（证据 `pytest-collect-r12.txt`）：

  | 测试文件 | 用例数 | 对应缺陷覆盖 |
  | --- | --- | --- |
  | `backend/tests/test_round12_sickness.py` | 12 | R12-01（3 项，含两标签交错与访客隔离子进程）、R12-02（4 项，含并发、Codex 停顿点子进程与休园电访）、R12-03（3 项）、R12-04（3 项） |
  | `backend/tests/test_round12_print_roster.py` | 7 | R12-05（5 项）、R12-06（2 项） |
  | `backend/tests/test_round12_finance_attendance.py` | 6 | R12-07（2 项）、R12-08（4 项，含真实 uvicorn 并发与回滚注入） |
  | `backend/tests/test_round12_migration.py` | 6（2 个参数化各展开 2 项 + 2 个普通函数） | R12-09（四入口异常结构、已 stamp 异常、访客 503 与数据保护、健康/旧版本/create_all 正向） |

  合计 `12 + 7 + 6 + 6 = 31` 个用例（`pytest --collect-only` 实测 `31 tests collected`）。
- 新增专项浏览器脚本：`scripts/round12/verify_round12_browser.py`（9 个检查断言组全 true），以及真实 HTTP 套接字并发脚本 `verify_extra_r12.py`、历史套件隔离复跑器 `replay_prior_suites.py`。
- **修前红测证据**（在改动任何业务源码之前编写并实跑）：
  - `docs/round12-evidence/red-tests/pytest-r12-red.txt`：4 个新测试文件实跑结果 **`28 failed, 3 passed`**，覆盖全部九组业务缺陷（3 项通过为预期应过的正向/基线守卫，例如不变保存升版对照与基础幂等场景）；
  - 修前 Codex 三脚本原始错误观测完整落盘：`docs/round12-evidence/pre-fix-replays/replay-before.json`、`schema-before.jsonl`、`paper-before.txt`（对应 `observations.json` 中的错误现象全部在本地复现，非直接拿 `observations.json` 当通过标准）。
- **既有 203 项测试完整保留**：未删除、未跳过、未改任何既有测试断言或测试脚本；全量测试数从 **203** 增加到 **234**。

### 3.2 完整后端测试数量与结果（交付项 9）

- 命令（cwd 为 `backend/`）：`.venv/Scripts/python.exe -B -X utf8 -m pytest -p no:cacheprovider --tb=short -q`
- 最终结果（`docs/round12-evidence/pytest-final.txt`，`final-gates-summary.json`）：
  - **exit = 0，234 passed, 0 failed, 0 skipped**（用时 136.47s）；82 条 warnings 全部为既有 Starlette TestClient / Alembic `path_separator` 弃用提示，非失败。
  - 默认 `backend/data/classroom.db` 守护断言通过（大小、mtime、SHA-256 均未变）。

### 3.3 前端类型检查与生产构建（交付项 10）

- `npm.cmd run typecheck`：退出码 **0**（日志 `npm-typecheck.log`）。
- `npm.cmd run build`：退出码 **0**（`vue-tsc --noEmit && vite build`，日志 `npm-build.log`）。
- 构建产物 **16 个物理文件**（1 个 `index.html`、1 个 CSS、14 个 JS）；最终一次正式构建后重新核对全部 16 个文件 SHA-256，与独立临时目录二次构建产物清单 **16/16 完全一致**。

### 3.4 Chrome 实际操作证据汇总（交付项 11）

全部浏览器验证自启自停隔离 uvicorn（独立临时库）与无头 Chrome，并拦截外部统计请求，结果如下：

1. **第十轮原有四组 Chrome 验收**（证据重定向在 `docs/round12-evidence/r10-replay/`，runner 日志 `r10-chrome-runner.log`）：
   - `refund-settings-browser.json`：`all_ok=true`（用时 67.1s）
   - `leave-sickness-print-browser.json`：`all_ok=true`（85.0s）
   - `a0-crossmonth-pdf-restart.json`：`all_ok=true`（44.7s，含 A0 闭环、跨月核对、重启持久化及报表 PDF）
   - `visitors-concurrency-migration.json`：`all_ok=true`（50.4s，含真实 HTTP 打印并发、访客隔离与迁移保留）
2. **第十一轮 12 项浏览器专项检查**（重定向在 `docs/round12-evidence/r11-browser/round11-browser-checks.json`）：5 个场景下 **12 个检查断言全部 true**（`all_ok=true`），覆盖 R11-07 乱序单张/迟到成败/关窗迟到/批次 A 覆盖与 `done` 迟到/建批迟到、R11-09 更正行禁电访与清空区间使联系记录失效、R11-05 设置连点单 PUT、R11-03 退费页与 04/09 纸面及 PDF 一致。
3. **第十二轮专项 9 项 Chrome 检查**（`round12-browser-checks.json`，`all_ok=true`）：覆盖 R12-06 四种失效假条真实点击不触发 `window.print`、有效单张打印层真实 `请假1天` 文字且仅打印 1 次、正常批次 2 页固化打印、建批后改休实时拦截；R12-01 跨轮次旧电访弹窗真实点击提交被 400 拒绝并自动关闭作废、CDP 挂起旧返园途中重置放行后 400 且 K04 不变；以及正常电访不受影响。
4. **历史 A0 与第七/八/九轮脚本复跑**（`r10-replay/prior-replays/`，汇总在 `r10-browser-replays-summary.json` 合并后 5 项 `exit` 全 `[0,0,0,0,0]`）：第八轮 `a0_replay.py` 输出 **`A0: ALL OK`**（证据 `r10-replay/prior-replays/r8-a0-replay.log` 及 `r8-files/`），U1、S4 电访 J 列/历史、D1 访客隔离、U3/U4 打印队列与补打、Codex 第九轮 `replay.py`/`responses.cjs` 全部通过。
5. **Codex 第十、十一轮观察脚本修后实跑**：`docs/reaudit-round11/replay.py`、`paper.py`、`schema.py` 修后均 exit 0（`codex-replays/`）；第十轮 `startup.py`、`finance.py`、`operations.py`、`browser.py` 修后均 **exit 0**（`codex-replays/r10-*-after.txt`），输出值分别为历史库保留旧批次、无虚假恢复差额且并发无重复、续假/单张/批次确认正确、前端标题与提交目标一致。
6. **临时 PDF 回归**：第十轮四组脚本与历史脚本在 `r10-replay/` 下重新生成并经 `pdf_text.py` 抽取核对了 **11 份**临时 PDF（07 草稿/确认/分页、10 号批次与补打、11 单日/跨月、06/08/09 待核冲突等），另有 R11 浏览器专项 PDF 核对通过（`r11-browser/`），合计生成 **12 份**临时 PDF，未调用任何实体打印机。

### 3.5 病缺电访并发、跨轮次目标身份、晚托/保教费/伙食费及流水核对（交付项 12、13）

- **病缺并发与身份**：见第 2 节 R12-01/R12-02 汇总——同一 `submission_id` 在 4 线程 TestClient 与真实 uvicorn 4 线程 × **20 轮**下每轮恰 1 条 `ContactLog`；更正先提交时迟到电访 400 且 0 日志；同 `submission_id` 不同再次联系（新 `submission_id`）正常保留；跨轮次与错 `child_id`/`demo_epoch` 在 HTTP 下均为明确 **400** 业务错误（`live-http-r12-concurrency.json` 记录 4 个错误 `detail` 原文）且零写入，正常目标 200。首页待联系、病缺追踪 `in_formal_report` 与 11 号表使用同一 `_row_formal_facts` 判定，保持一致。
- **晚托、保教费、伙食费核对**：
  - **晚托**：9 月原合计 10526 分（K03 3158 + K04 7368）；K05 9 月未入园核定被拒（400）后 9 月仍为 10526；K04 10/1 离园后 11 月核定被拒（400）不增 100 元；12/1 未来离园不影响 11 月名单。缴费状态切换+月费 12000 后总额 12631（+2105），流水 K03 `3158→3789`（+631）+ K04 `7368→8842`（+1474）净和 **2105** 分，无 0 元假基准、无重复流水。原有晚托计算公式 `round_half_up(月费×次数÷工作日)` 未改。
  - **保教费**：9/12 改工作日与 9/25 改休后未确认前 K04 为 14 天/28600 分，确认 9/12 后为 15 天/45760 分，恰记 1 条 `28600→45760`（+17160）流水；重复确认零新增；全体保教费流水净和等于个人保教费净变化总和。失败注入后考勤与流水同事务整体回滚。
  - **伙食费**：按段扣首日公式未改（标准确认 D19 后 08 合计 16000 分由 A0 验证）；真实 HTTP 伙食单价并发 15 轮（`extra-r12-verifications.json`）每轮恰 2 条流水（K03 `3000→3300`、K04 `13000→14300`），差额总和恒为 **1600** 分，0 重复；晚托并发核定 15 轮每轮恰 1 条 `7368→7895`（`+527`），不同值并发 8 轮 `before/after` 链式衔接且净差额等于最终金额减初始金额，`integrity_check='ok'`。

### 3.6 打印版本、实际纸面及待打队列核对（交付项 14）

- **版本与纸面一致性**：班籍调整后指纹变化才升版（V1→V2），`range_text` 与有效天数一致（只剩 9/24 时纸面 `range_text="9月24日"`、`days_count=1`、`days_text="1"`），不再出现「9月24日至9月25日 / 1天」或 0 天假条；同次姓名+班籍只升一版，未变化重复保存不升版；已印段变更转 `reprint_needed`；整段 0 有效日时不入 10 号 `month_notes` 与待打队列，恢复班籍后重回队列并可正常单张确认。
- **历史与批次隔离**：旧 V1 单张确认在新 V2 上返回 400 且不产生 V2 成功历史；旧批次只按固化快照写旧 `content_version` 的 `PrintRecord`（`content_json` 为旧 2 天纸面）且不改变新 V2 的 `print_status`；恢复班籍后单张确认成功不再受旧 V1 成功历史阻挡；批次并发页结果在 `pages_json` 中正确合并且历史数量精确。

### 3.7 数据库升级、异常结构兼容性与数据保护（交付项 15）

- **统一兼容标准与数据保护**：空库、健康 `create_all` 未 stamp 库、无版本表 0005/0006/0007、健康无版本表/已 stamp 0008 均正常到 `0008` 且保留业务标记数据；无版本表 `extra_required`/`missing_unique` 以及已 stamp 0008 的两种结构损坏均在 CLI、prestart、app、访客库入口明确停止，不写版本号、不自动删库、不自动重建、不覆盖业务数据，访客返回 **503** 且不回落主库。
- **保护核对**：默认 `backend/data/classroom.db` 的 SHA-256、大小、mtime 全程未变（`default-db-final.json`）；`0001`–`0008` 迁移文件零改动；`migrations/env.py` 只增加迁移后统一 head 结构复核；所有测试与浏览器脚本都使用全新系统临时目录和独立 `YJM_DB_PATH`/`YJM_VISITOR_DB_DIR`/`YJM_VISITOR_MODE`，测试结束后关闭本轮自起的全部 uvicorn 与 Chrome 进程（进程复查见 5 节）。

### 3.8 前端构建产物交付完整性（交付项 16）

- `docs/round12-evidence/delivery-integrity.json`（由 `replay_prior_suites.py delivery` 生成，`all_ok=true`）：
  - `frontend/dist` 物理共 **16 个文件**；与全新临时目录 `npm run build -- --outDir ...` 二次独立构建结果 **16/16 文件名与 SHA-256 完全一致**；
  - 干净临时物理交付包（只放 `backend/app`、`backend/migrations`、`alembic.ini`、`fixtures/demo.json` 与这 16 个 dist 文件，不带默认库）启动真实 uvicorn：16 个文件逐一 HTTP 请求全部 **200** 且 SHA-256 与清单 16/16 一致，首页 `/` 200 且入口脚本正确；
  - 真实 Chrome 访问 `#/home` 并依次切换全部普通与独立打印路由（`/home`、`/roster`、`/attendance`、`/leave`、`/sickness`、`/refund`、`/tables`、`/settings`、`/print/notes?month=2026-09`、`/print/11?...`）：所有懒加载 chunk 网络响应 200（无 4xx/5xx 资产），普通页正常渲染，两个独立打印页 `.a4-page` 页数与文字正常，浏览器 JS 运行时错误列表为空，`default_db_untouched=true`。
  - 最终正式 `npm run build` 重跑后再次核对 16 个文件哈希与 `delivery-integrity.json` 清单 **100% 一致**。
- **必须随包物理提供的 16 个文件**（与 `delivery-integrity.json` 的 `required_physical_package_files` 完全一致）：
  - `index.html`
  - `assets/index-DQNfc5Y2.css`
  - 入口脚本：`assets/index-Fes-csQ7.js`
  - 其余 13 个懒加载/共享 JS（均在 `assets/`）：`AttendanceView-CtUFxLwY.js`、`HomeView-XTdtrjoC.js`、`LeaveNotePreview-Dj0V7O7-.js`、`LeaveView-BGyCzSls.js`、`PrintStandaloneView-BXZaBdQs.js`、`RefundView-GMtyYr8T.js`、`RosterView-RCM9PXDm.js`、`SettingsView-B1kAI5zg.js`、`SicknessView-BEjjDXYx.js`、`StatCard-ByDdySgX.js`、`TablesView-ChciSjyE.js`、`printJobs-CivR8vFn.js`、`types-CuMcIUqE.js`。
  - 由于 `.gitignore` 未改且禁止 `git add`，Git 文件视图（已跟踪+未忽略新增）仍只显示 **3 个** dist 文件，13 个新哈希 JS 被忽略、旧哈希 JS 显示删除。因此交付时必须按上述 16 个**物理文件整体交付**，不能只按 `git ls-files` 打包。

---

## 4. 尚未解决的问题、未验证事项及测试适配说明（交付项 17，如实单列）

1. **未执行整份 `start.bat` 窗口启动**：为避免 `uv sync` 修改环境、8300 固定端口驻留窗口与自动弹桌面浏览器，未双击/整份执行 `start.bat`。已验证：`start.bat` 本轮零改动（GBK 无 BOM、CRLF 由 `test_r11_02_start_bat_encoding_crlf_and_uses_safe_migration` 持续断言），其第 41 行前置迁移模块 `python -B -m app.classroom.db_migrate` 被单独实跑了无版本表 0005/0006/0007、已 stamp 0007、全新 0 字节库、相对 CWD、未知结构等全部场景（`extra-r12-verifications.json` 的 `bat_migration_module.all_ok=true`），并且本轮额外覆盖了异常结构库经该模块入口拒绝退出。
2. **未调用实体打印机与打印后台联调**：所有打印验证均为打印层 DOM、拦截 `window.print` 计数/文字和临时 PDF 文字抽取；未连接真实打印机或 Windows Print Spooler。
3. **未触碰真实业务库、线上环境与跨机器并发**：未在仓库默认 `backend/data/classroom.db`、线上 AI Center/云谷环境或主系统 `kindergarten-manager-next` 上运行；未做跨多台物理机的网络并发（本机跨线程、跨连接与多进程文件锁互斥已由 SQLite `BEGIN IMMEDIATE` 与真实 uvicorn 并发实测覆盖）。
4. **浏览器时序模拟方式边界**：时序注入使用 CDP Fetch 在 Request 阶段挂起/放行（`round12-browser-checks.json` 返园挂起测试）以及后端测试中的函数停顿钩子（`replay.py` 同款方式），均不伪造业务响应体；按钮/页签/弹窗按钮全部为真实鼠标坐标点击，表单文本填入使用原生 `value` setter 加 `input` 事件。
5. **Codex `replay.py` 中 `already_printed.http=200` 的解释**（非缺陷）：该脚本的 `code` 变量在 `already_printed` 分支于改班籍**之前**即赋值（先打印 V1 的 200），改班籍后脚本没有再次给该分支赋单张确认状态码，因此 JSON 里显示的 `http:200` 是先前的 V1 成功结果；关键修后状态看 `after_edit`/`final` 均为 V2 `reprint_needed`。改班籍后旧 V1 确认返回 400 已由 `test_r12_05_already_printed_enters_reprint_and_old_single_confirm_rejected` 独立实测断言通过。`paper.py`、`schema.py`、`replay.py` 修前修后原文件均未修改。
6. **Git 交付状态风险按指令保留**：由于禁止 `git add` 与修改 `.gitignore`，13 个新哈希 JS 在 Git 清单视图中被忽略（第 3.8 节已给出完整 16 文件物理清单与干净包实测证据）；本轮未擅自改变该策略。

### 清单外发现的问题（仅记录，未擅自扩大开发范围）

- **Git 忽略 13 个 dist 哈希 JS 的交付风险**：与第 4.6 条同源，仅记录，按规则未改 `.gitignore`。
- **跨轮次病缺 ID 采用单调水位**：为在不加列、不加迁移的前提下使旧数字 ID 在重置后失效，`sickness_followups.id` 与 `event_id` 在多次重置后单调增大（内部标识，不出现在 11 号纸面 B-K 列，不影响任何接口字段类型与含义）。
- **电访写锁位置对外部依赖注入的敏感性说明**：电访写锁在 `sickness_service.add_contact` 内部于锁外初查之后开启（随 `get_db` 提交），而非放在路由 `get_write_db` 依赖最前端——这是为了让 Codex 在原 `contact_by_submission` 处注入停顿时不持锁、另一写请求可及时完成。若后续有人在路由层额外叠加 `get_write_db` 并制造停顿，会提前持锁使另一写请求等待锁释放后串行执行（最终数据仍一致，只是时序交错测试会按串行顺序结算）。当前生产路由未叠加该依赖。

---

## 5. 是否增加未经批准的功能、是否触碰真实库/线上/其他项目（交付项 18、19）

- **是否增加任何未经允许的功能：没有。** 本轮只修改既有函数、既有路由的依赖或可选字段校验与必要前端调用参数，未新增任何业务接口、页面、菜单、业务模块或业务规则，未改界面设计，未做架构改造，未引入新技术框架或依赖，未修改 ORM 模型列，未新增迁移版本，未接入或修改 `kindergarten-manager-next`，未开发数据同步/导入/主系统适配器。
- **是否触碰真实数据库、线上环境或其他项目：没有。**
  - 仓库默认库 `backend/data/classroom.db` 大小、mtime、SHA-256 三项指纹全程与开工前完全一致（`3f501784229f4d1667c115b767b04fddf51f043edf0e23e74db66f3fbdbaff05`）；所有验证均在全新系统临时目录中设置独立 `YJM_DB_PATH`/`YJM_VISITOR_DB_DIR`/`YJM_VISITOR_MODE` 运行，Alembic 操作全部显式绑定目标临时库 URL。
  - 未触碰 `backups`、`roadshow`、`paper-trace`、`kindergarten-manager-next`、线上配置或部署环境；未修改 `.gitignore` 与依赖清单。
  - **Git 操作边界**：未执行 `git add`、`commit`、`push`、`merge`、`reset`、`clean`；HEAD 仍为 `069e37412215f3b0a017179250fe9d6313c83052`。
  - **临时进程清理**：所有验证脚本均在 `finally` 中停止自启的 uvicorn 与 Chrome；结束时通过系统进程命令行查询确认无遗留的本轮测试 `uvicorn`、`--headless` Chrome 或临时目录进程在运行。测试过程中使用的源码回退备份保存在仓库外的系统临时目录 `C:\Users\yw980\AppData\Local\Temp\qwenwork\yj12-src-backup-lakvu2cq`（不影响仓库文件）。

完成第十二轮修复后按要求立即停止开发，交由 Codex 独立代码复审。

---

## 6. 复验命令（供 Codex 直接重跑）

在仓库根目录 PowerShell 执行（均自启自停临时服务与浏览器，不触碰默认库）：

```powershell
$py = "youjian-mingtian\backend\.venv\Scripts\python.exe"

# 1. 全量后端 pytest（234 项 = 原 203 + 新 31）
Push-Location youjian-mingtian\backend
& ".\.venv\Scripts\python.exe" -B -X utf8 -m pytest -p no:cacheprovider --tb=short -q
Pop-Location

# 2. 前端类型检查与生产构建
Push-Location youjian-mingtian\frontend
npm.cmd run typecheck
npm.cmd run build
Pop-Location

# 3. Codex 第十二轮三份独立观察脚本（修后观察值）
& $py -B -X utf8 docs\reaudit-round11\replay.py
& $py -B -X utf8 docs\reaudit-round11\schema.py
& $py -B -X utf8 docs\reaudit-round11\paper.py

# 4. 本轮 Chrome 专项（9 组）与真实 HTTP 套接字并发
& $py -B -X utf8 youjian-mingtian\scripts\round12\verify_round12_browser.py
& $py -B -X utf8 youjian-mingtian\scripts\round12\verify_extra_r12.py

# 5. 第十轮四组 Chrome + 历史回归 / 第十一轮 12 项浏览器专项 / R11 补充实测 / 交付完整性 / Codex 第十轮脚本
& $py -B -X utf8 youjian-mingtian\scripts\round12\replay_prior_suites.py r10-chrome
& $py -B -X utf8 youjian-mingtian\scripts\round12\replay_prior_suites.py r10-prior
& $py -B -X utf8 youjian-mingtian\scripts\round12\replay_prior_suites.py r11-browser
& $py -B -X utf8 youjian-mingtian\scripts\round12\replay_prior_suites.py r11-extra
& $py -B -X utf8 youjian-mingtian\scripts\round12\replay_prior_suites.py delivery
& $py -B -X utf8 youjian-mingtian\scripts\round12\replay_prior_suites.py codex-r10
```
