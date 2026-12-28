# 《幼见明天》第十轮修复报告（功能冻结轮：R10-01 至 R10-17）

日期：2026-12-27 ｜ 结论：**17 项缺陷全部修复并完成自动化与隔离实测，未新增任何业务功能，未提交、未推送、未合并、未部署。**

- 图例：〔pytest〕=后端 TestClient/SQLite/真实并发测试；〔点击〕=无头 Chrome（CDP 真实鼠标坐标点击按钮/下拉/日期格子/radio/开关）；〔乱序〕=CDP Fetch 拦截挂起/放行/失败/合成响应（用于构造指定时序，业务写入核对均走真实后端与真实数据库）；〔PDF〕=无头 Chrome 输出临时 PDF 并用 `scripts/round10/pdf_text.py`（ToUnicode CMap 解码）逐页核对真实文字而非只数页数；〔并发〕=真实 HTTP `ThreadPoolExecutor + Barrier` 并发请求或真实测试栅栏并发。
- 证据根目录：`youjian-mingtian/docs/round10-evidence/`
- 可重复验证脚本：`youjian-mingtian/scripts/round10/`（一键入口 `run_all.py`）
- 全程只使用虚构演示数据与全新系统临时库；未联系家长、未付款、未调用付费 AI、未实体打印；所有浏览器脚本通过 `Network.setBlockedURLs` 或 Chrome `--host-resolver-rules` + `--no-proxy-server` 拦截外部统计 `tracker.js`/`ai.yungu.org`。

---

## 第一部分：版本与项目状态

| 项目 | 实测值 |
| --- | --- |
| 实际工作目录 | `C:\Users\yw980\code\hackthon`（仓库根），应用根目录 `C:\Users\yw980\code\hackthon\youjian-mingtian` |
| Git 分支与提交基线 | 分支 `main`，HEAD `069e37412215f3b0a017179250fe9d6313c83052`（与任务指定复审基线完全一致，上一轮基线 `0f63359`） |
| 本轮开始前已有未提交修改 | `git status` 实测仅存在 Codex 未跟踪复审目录 `docs/reaudit-069e374/`；`youjian-mingtian/` 业务源码在开工前无未提交修改。该复审目录全程原样保留、未修改、未纳入提交 |
| Python / Node.js | Python `3.14.11`（项目 `backend/.venv`）；Node.js `v26.12.1`；npm 构建使用 `npm.cmd`（绕过 PowerShell 执行策略限制） |
| 主要依赖版本 | Vue `3.5.48`、Vite `8.4.6`、FastAPI `0.168.5`、SQLAlchemy `2.1.10`、Alembic `1.20.1`、Pydantic `2.14.4`、pytest `9.2.0`。`requirements.txt` 与 `frontend/package.json` 的 `git diff` 为空（未升级依赖、未引入新依赖） |
| 数据库迁移起始与最终版本 | 迁移链起始 `0007`（已发布 `0001`–`0007` 文件零改动），最终追加 `0008`（`0008_leave_segment_uid_and_page_claims.py`），脚本 head 实测 `['0008']` |
| 仓库现有默认库保护 | `youjian-mingtian/backend/data/classroom.db` 本轮从未读写迁移：大小仍为 `110592` 字节，修改时间仍为 `2026-12-26 19:05:25`，只读查询 `alembic_version` 仍为 `0006`（沿用第八轮遗留状态，未在本轮擅自升级） |
| 未触碰范围 | 未修改 `backups`、`paper-trace`、`roadshow`、`kindergarten-manager-next`，未修改 `scripts/start.bat`（保持 GBK/CRLF），未修改 `app.config.json` 与线上配置 |

---

## 第二部分：逐项修复结果（R10-01 至 R10-17）

### R10-01　修复退费页面切换月份造成的数据错写　【最终状态：通过】

- **修前复现步骤**：进入退费页晚托页签（初始 2026-09），切到 11 月，在 11 月响应返回前切回 9 月，让 11 月响应最后返回；点击丁的“核定”再直接“保存核定”。
- **修前实际结果**（Codex `docs/reaudit-069e374/README.md` 及 `observations.json` 在同一基线真实 Chrome 记录）：下拉框显示 9 月，列表却是 11 月 21 个工作日与未核记录；请求体发出 `{"child_id":4,"month":"2026-09","count":0,"zero_confirmed":false,"note":""}`，丁 9 月 14 次/73.68 元被覆盖为 0 次/0 元。
- **根本原因**：`RefundView.vue` 的 `load()` 无请求序号与源月份校验，`data` 在切月后仍展示旧月份；`openAssess` 把空次数 `row.count ?? 0` 自动填 0；`submitAssess` 取提交时刻的 `month.value` 而非弹窗打开时的源月份。
- **修改文件及关键函数**：`frontend/src/classroom/views/RefundView.vue`（模板月份下拉/核定按钮禁用与弹窗绑定、`load`、`openAssess`、`submitAssess`、`invalidateAssess`、`watch(month)`）。
- **修复方法**：
  - `load()` 递增 `loadSeq` 并捕获 `wanted`，立即清空旧 `data` 与 `loadedMonth`、关闭并作废已打开的核定弹窗；仅当 `seq === loadSeq && wanted === month.value && res.month === wanted` 时接收结果，失败只由最新有效请求写入 `loadError`，旧 `finally` 不改新加载状态。
  - `canOperateMonth` 要求非加载、无失败、`data.month === loadedMonth === month`；按钮与 `submitAssess` 处理函数双重校验。
  - 核定弹窗绑定快照 `assessMonth` 与 `assessTarget` 副本；未核定次数保持 `null`，不自动填 0；`count=0` 且未勾选 `zero_confirmed` 在前端与后端均拒绝；确认零次与正数冲突拒绝；保存请求体只用弹窗快照月份；月份一旦变化立即作废弹窗与快照。
- **修复后实际结果**（真实 Chrome 操作，详见 `refund-settings-browser.json`）：
  - `9→11（挂起）→9`，11 最后返回：月份下拉仍为 `2026-09`，丁显示已核定 14 次、`73.68` 元（无 11 月未核覆盖）；加载挂起期间列表行数为 0。真实点击“核定”和“保存核定”发出唯一 1 个 POST，请求体 `{"child_id":4,"month":"2026-09","count":14,"zero_confirmed":false,"note":""}`，HTTP 200；重读 9 月与 11 月接口及 SQLite 只读核对：9 月丁仍为 14 次/7368 分，11 月丁仍未核定（`count=None`）。
  - `9→10→11` 乱序放行（10 最后到）最终仍显示 11 月；首次 9 请求晚于第二次 9 返回（旧响应用合成载荷 `count=3, workdays=9` 模拟）被丢弃，页面保持 14 次；弹窗打开后切月弹窗自动关闭，对旧隐藏保存按钮再次点击产生 **0** 个新 POST；11 月加载失败显示可读错误且无旧行，切回 9 月恢复。
- **对应自动化测试名称**：前端由上述真实浏览器脚本覆盖（脚本 `verify_refund_settings.py`）；后端非法零值防护由 `tests/test_round10_finance.py::test_r10_02_unconfirmed_zero_and_conflicting_inputs_rejected_without_side_effects` 等覆盖。
- **证据**：`refund-settings-browser.json`（`refund.checks` 5 项全 true）、`r10-01-after-late-nov-on-september.png`（视觉复核确认下拉为 2026-09、丁 14 次/¥73.68）、`codex-replay-after-fix.json`。

### R10-02　修复未核定晚托被错误确认为零次　【最终状态：通过】

- **修前复现步骤**：2026-11 月，丙丁均已报名缴费且账户已核验、次数未核定，分别 POST `/api/afterschool/assess` `{"count":0,"zero_confirmed":false}`（或省略 `zero_confirmed`）。
- **修前实际结果**：接口 HTTP 200，`09` 返回 `total_cents=0, total_pending=false, finalizable=true`（丁与丙在未明确核零情况下按 0 元定案）。
- **根本原因**：`finance_service.assess_afterschool` 只拦空值，未拦截 `count=0` 且 `zero_confirmed=False`，落库 `count or 0`。
- **修改文件及关键函数**：`backend/app/classroom/services/finance_service.py`（`assess_afterschool`）；`backend/app/classroom/schemas/requests.py`（`AssessIn` 的 `StrictInt`/`StrictBool`）；前端 `RefundView.vue`（`assessInputValid` 与 `canSubmitAssess`）。
- **修复方法**：`zero_confirmed=True` 仅允许 `count=None` 或 `0`；`zero_confirmed=False` 要求 `count` 为 `1..workdays` 整数，拒绝 `None/0/负数/超工作日/非整数/布尔`；所有校验在读取 before 快照与任何 ORM 写入之前完成，非法提交不改变原次数、金额、状态或流水。
- **修复后实际结果**：`replay.py` 实测丙丁提交 `count=0, zero_confirmed=false` 状态码变为 `[400, 400]`，09 为 `finalizable=false, pending=true`；明确勾选核零（`count=0, zero_confirmed=True`）正常生成已确认零次；`1/6/14/15/全月次数` 合法，超工作日与工作日 0 拒绝核定；复测 `0/1/6/14/15` 等均有测试断言。
- **对应自动化测试名称**：`test_round10_finance.py::test_r10_02_unconfirmed_zero_and_conflicting_inputs_rejected_without_side_effects`、`test_r10_02_valid_zero_and_positive_boundaries`、`test_r10_02_zero_workdays_cannot_compute_and_assess_rejected`。
- **证据**：`red-tests/r10_finance_red.txt`（修前红测 7 failed/5 passed）、`pytest-final.txt`、`codex-replay-after-fix.json` 的 `F2` 段。

### R10-03　修复退费金额从待核恢复时产生虚假差额流水　【最终状态：通过】

- **修前复现步骤**：确认 9/25 → 丁晚托 14 次（73.68 元）改核 19 次（100 元，产生 `+2632` 差额）→ 9/10 改休园、月工作日配置改 18 → 丁 19 次超工作日进入金额未知待核 → 再合法核定 18 次（仍为 100 元）。
- **修前实际结果**：额外生成一笔 `0 → 100 元`（`+100 元`）虚假差额流水，净变化不再是 `+26.32` 元。
- **根本原因**：`refund_service.log_refund_diffs` 把未知金额 `None` 用 `or 0` 当成 0 元比较，且未区分明确零元与暂不可算。
- **修改文件及关键函数**：`backend/app/classroom/services/refund_service.py`（`log_refund_diffs`、新增 `_load_baseline_snapshot`）。
- **修复方法**：本次调整前金额非 `None`（含明确 0）时直接作比较基数；进入/维持待核（`after is None`）不写差额；从待核恢复可算金额时，比较基数依次取：① `audit_logs` 中该月最近一次 `entity="refund_baseline"` 有效金额基准快照（含从未产生流水的初始种子有效金额，避免初始金额进待核后恢复丢基数）；② 旧库兼容回退到该幼儿该类别最后一笔 `refund_adjustments.after_cents`；③ 真正首次核定才以 0 为基数。恢复后金额与最近有效金额不同才记录真实差额；基准快照与调整流水同一 Session 事务提交/回滚；同金额重复提交不新增流水，原有真实流水不覆盖不删除。伙食费、保教费、晚托三类统一处理。未新增数据库列。
- **修复后实际结果**：上述完整路径只产生 `14→19` 的真实 `7368→10000` 差额（`diff_cents=2632`），待核恢复 100 元不再出现 `0→10000`；恢复为不同金额、明确核零、首次核定、工作日 0、园历冲突与正常恢复、异常回滚均有断言。
- **对应自动化测试名称**：`test_round10_finance.py::test_r10_03_codex_pending_recovery_no_fake_diff_and_net_only_2632`、`test_r10_03_recovery_different_amount_zero_and_first_assessment`、`test_r10_03_initial_seed_amount_pending_recovery_and_care_zero_workdays`、`test_r10_03_log_refund_diffs_direct_all_three_categories`、`test_r10_03_rollback_keeps_business_and_adjustments_together`。
- **证据**：`pytest-final.txt`；`codex-replay-after-fix.json` 的 `F1` 为 `over_limit_amount: null`、`K04_after_school_ledger_cents: [[7368, 10000]]`（只剩真实那笔 +26.32 元，无 +100 元虚假流水）。

### R10-04　修复财务配置非法数据类型被自动转换　【最终状态：通过】

- **修前复现步骤**：`PUT /api/settings/month-config?month=2026-09` 提交 `{"meal_rate_cents": true}`。
- **修前实际结果**：HTTP 200，伙食费日单价由 1000 分变为 1 分，08 全班由 160 元变成 0.16 元。
- **根本原因**：Pydantic 非严格 `int` 把 `True` 强转为 `1`、`"1000"` 强转为 `1000`、`10.0` 强转为 `10`；`AssessIn`/`CalendarDayIn` 同样存在布尔/字符串/浮点强转；前端 `validateConfigForm` 未检查整数分精度。
- **修改文件及关键函数**：`backend/app/classroom/schemas/requests.py`（`MonthConfigIn`、`AssessIn`、`CalendarDayIn`、`_validate_care_tiers` 校验器）；`backend/app/classroom/services/finance_service.py`（`update_month_config` 服务层兜底校验）；`frontend/src/classroom/views/SettingsView.vue`（`validateConfigForm` 校验分为整分数、`workdays/tier50/tier80` 整数、范围约束；`canSaveReason` 模板显示条件修正）。
- **修复方法**：金额整数分与工作日改用 `StrictInt | None`（`ge=0`），`AssessIn.child_id/count`、`zero_confirmed` 与 `is_workday` 使用 `StrictInt/StrictBool`（负数 `count` 由服务层返回原业务 400 文案）；`care_tiers` 的 `min_days` 拒绝布尔/字符串/浮点并限 `1..31` 或唯一 `None` 全月档，`ratio` 限非布尔 `(0,1]` 且不重复；非法提交返回 422（或业务 400）且原配置、金额、工作日、核定记录与流水不变。合法 `workdays=0` 仍可保存，进入 `cannot_compute` 待核状态且不做除法；23 工作日下 80% 门槛 19 天 vs 试算 18 天等“合理差异”仍保存并保留 `tier_conflict`/`hold` 待核。
- **修复后实际结果**：`meal_rate_cents=true` 返回 422，9 月配置不变，08 仍为 16000 分；布尔/数字字符串/整值浮点/负值/超范围分档均 4xx 拒绝；`workdays=0` 200 保存并标不可计算。
- **对应自动化测试名称**：`test_round10_finance.py::test_r10_04_month_config_rejects_bool_string_float_negative_and_keeps_state`、`test_r10_04_care_tiers_strict_validation_and_conflict_hold_kept`、`test_r10_04_assess_and_calendar_strict_types`、`test_r10_04_openapi_schema_remains_valid`。
- **证据**：`pytest-final.txt`、`codex-replay-after-fix.json` 的 `F8`（`http: 422, meal_total_cents: 16000`）、`a0-crossmonth-pdf-restart.json` 的 `crossmonth.tier_23_conflict`（`tier_conflict=true, hold=true`）。

### R10-05　修复追溯修改入园、离园、转班日期后的历史不一致　【最终状态：通过】

- **修前复现步骤**：① 确认 9/25（丁原 14 天缺勤、伙食费 130 元、保教费 286 元）后，将丁入园日期追溯改为 9/24；② 独立重置，将丙离园日设为 9/25。
- **修前实际结果**：① 保存 HTTP 200，丁只剩 1 个有效整天缺勤，07/08 却仍把 9/24 计入退费（伙食 10 元、保教 0 元）且流水为 0；② 当天考勤已无丙，11 号表仍有丙。
- **根本原因**：`meta.py` 只查离园日之后的冲突、未查生效日当天与入园日期变更冲突；旧库冲突下游各表未统一按 `child_valid_on` 过滤；`refund_service.compute` 与 `report_07` 先扣首日后筛有效班籍，把入园后的第一天错误计退。
- **修改文件及关键函数**：`backend/app/classroom/routers/meta.py`（`_check_roster_date_conflicts`、`_parse_child_dates`、`update_child` 对合法生效变更前后逐月 `log_refund_diffs`）；`services/attendance_service.py`、`services/sickness_service.py`（`list_view` 计算 `in_formal_report` 要求 `child_valid_on` 且当日仍有实际病缺）、`services/report_service.py`（`report_07` 先有效班籍再扣首日，`report_11` 只输出 `in_formal_report`）；主线程统一补齐 `services/refund_service.py`（`compute` 中 `valid_seg_days` 先过滤再 `refundable_days`）与 `services/leave_service.py`（`segment_view` 的 `refundable_days` 同样先过滤有效班籍）。
- **修复方法**：
  - 统一有效班籍发生日（`repositories/basic.py: child_valid_on`）：入园当天起有效；`status` 为 `left/transferred` 且有 `exit_date` 时，`d < exit_date` 有效，生效日当天及之后不属于原班；缺 `exit_date` 旧记录保留既有发生日历史并给待核提示。
  - 入园日期修改与既有考勤/请假/病缺冲突，以及离园/转班生效日当天或之后存在已确认考勤/延伸至生效日之后的假段冲突：沿用既有方式返回 400，明确列出冲突日期/假段编号，不静默删历史。未确认草稿日的单条计划/例外按既有 `test_round7` 规则允许保存，但下游日考勤、月考勤、个人出勤、06、07、11 一律按 `child_valid_on` 排除保持一致（此兼容边界已列为 Codex 重点审查项）。
  - 合法班籍变更生效且金额变化时逐月记录真实调整差额，不清空旧流水。
- **修复后实际结果**：`replay.py` 实测丁入园改 9/24 返回 400，丁缺勤保持 14 天、伙食 13000 分不变、流水 0 新增；丙离园设 9/25（未确认草稿路径）后当天考勤无丙且 11 号也无丙；已确认 9/25 设离园 9/25 返回 400 并列出 `2026-09-25`；旧库直接落库冲突下日/月/个人/06/07/11 与待联系一致，08 与 07 同日期集合。
- **对应自动化测试名称**：`test_round10_roster_sickness.py::test_enroll_change_conflicts_with_existing_history`、`test_legal_enroll_change_allowed_and_effective_on_day`、`test_exit_conflict_includes_effective_day`、`test_legacy_exit_conflict_filters_day_month_child_and_11`；`test_round10_integration.py::test_r10_05_meal_refund_filters_valid_roster_before_deducting_first_day`；原有 `test_round7`、`test_round8` 班籍用例全部通过。
- **证据**：`pytest-final.txt`、`codex-replay-after-fix.json`（`F4`、`F4_exit`、`F4_exit_sick`）。

### R10-06　修复单张打印确认失败后再次点击导致错版　【最终状态：通过】

- **修前复现步骤**：打开丁 LS-0003 v1（14 天）的确认弹窗，另一路续假至 9/25 变为 v2（15 天）；原弹窗第一次点确认（400），不关闭弹窗、不重新预览，第二次点确认。
- **修前实际结果**：第一次 400，第二次前端却从已刷新的 `noteData` 取到 v2 发出请求并返回 200，把未预览的 v2 标记为已印。
- **根本原因**：`LeaveView.vue` 的 `submitPrint` 在提交时刻读取可能已被刷新替换的 `noteData.value.content_version`，且失败后保留原确认弹窗仍可继续点击。
- **修改文件及关键函数**：`frontend/src/classroom/views/LeaveView.vue`（`printForm`/`confirmSnapshot`/`confirmActive`/`submittingPrint`、`openPrintConfirm`、`submitPrint`、模板确认按钮 `:disabled`）。
- **修复方法**：打开确认弹窗时冻结 `confirmSnapshot = {segment_id, content_version, segment_uid, demo_epoch}` 及 `printForm`，弹窗显示版本与提交版本始终来自该快照，不再读取刷新的 `noteData`；提交中加 `submittingPrint` 防连点；一旦失败/过期立即置 `confirmActive=false`、清空快照并关闭原确认弹窗，随后拉取最新纸面刷新抽屉预览供教师查看后重新确认；`submitPrint` 入口同时检查 `confirmActive`，即使对隐藏/已卸载的旧确认按钮再调用 `.click()` 也不会发请求。
- **修复后实际结果**（真实 Chrome 点击）：打开 v1 确认框后另一路径续假至 v2；第一次真实点击发出 1 次 POST，body 含 `content_version=1` 与 `segment_uid/demo_epoch`，后端返回 400（“预览版本已过期…”）；随后在原按钮坐标真实鼠标点击并对旧按钮 JS `.click()`，**未产生第二次网络请求**（`single_print_post_count_after_double_click = 1`，即两次操作总共只发出 1 个请求）。段 v2 仍为未打印/需重打，打印历史 0 条，仍在待打队列。随后在已刷新 v2 预览上重新点击“确认打印成功→确认”，发出 v2 绑定请求并 200，历史仅 1 条且为 `content_version=2`。
- **对应自动化测试名称**：后端 `test_round9.py::test_p1_stale_single_confirm_rejected_and_latest_stays_queued`（更新携带身份绑定）、`test_round10_print.py::test_r10_07_single_confirm_preserves_failure_reprint_and_snapshot`；前端时序由上述浏览器脚本实测。
- **证据**：`leave-sickness-print-browser.json` 的 `single_print`（记录两次操作的网络日志、请求体与响应、v2 状态）、`r10-06-stale-single-confirm-rejected-v2-queued.png`（顶部可见过期提示与“重新预览后再确认”字样，确认框已关闭）。

### R10-07　修复单张打印在重置、撤销、合并后错误生效　【最终状态：通过】

- **修前复现步骤**：① 甲 9/23 建“旧单”（LS-0006, id=6, v1）→ 恢复演示数据 → 同日期建“新单”（复用 id 6/LS-0006/v1）→ 提交重置前确认；② 打开 LS-0003 预览后撤销该段 → 提交撤销前确认。
- **修前实际结果**：① 返回 200，新单被错误标记已印；② 返回 200，`active=false` 的撤销段变为 printed。
- **根本原因**：`confirm_print` 只核对可复用的数字 `segment_id` 和 `content_version`，未核对段实例唯一身份、演示轮次 `demo_epoch` 与段是否仍有效，且按当前最新内容生成打印历史快照。
- **修改文件及关键函数**：`backend/app/classroom/models/leave.py`（`LeaveSegment.segment_uid`）；`backend/migrations/versions/0008_leave_segment_uid_and_page_claims.py`（新增列与唯一索引、逐行回填 UUID）；`services/leave_service.py`（`confirm_print`、`note_payload`、`_paper_payload`、`_ensure_segment_uid`）；`routers/leaves.py`、`schemas/requests.py`（`PrintConfirmIn` 增加 `segment_uid`、`demo_epoch`）；`services/demo_service.py`（重置清页认领并递增轮次）；前端 `LeaveView.vue`、`types/index.ts` 同步传参。
- **修复方法**：每个段实例拥有不可复用 UUID `segment_uid`（新建段生成、0008 升级旧段逐行生成并建唯一索引），预览接口返回 `segment_uid` 与当前班级 `demo_epoch`；单张确认必须同时匹配 `content_version`、当前 `demo_epoch`、段实例 `segment_uid`，且段 `active`、非 `merged_into`、通过 `_note_problems` 可打印校验（成功与失败结果均要求可打印）；任一缺失或不符返回 400，不改状态、不新增历史。`PrintRecord.content_json` 存被确认版本的纸面快照而非最新内容。旧请求（无新参数）一律 400。保留正常成功/失败/补打与历史。
- **修复后实际结果**：重置前后 id/编号/v1 复用时旧确认 400，新单保持未打印；撤销段与已合并段确认均 400；缺参数/错 UID/错轮次均 400；正常先失败后成功、纸面变更重预览后补打成功，历史版本正确。
- **对应自动化测试名称**：`test_round10_print.py::test_r10_07_single_confirm_rejects_reset_replay_and_missing_binding`、`test_r10_07_single_confirm_rejects_revoked_merged_and_unprintable`、`test_r10_07_single_confirm_preserves_failure_reprint_and_snapshot`；迁移测试 `test_migration_0008_empty_and_0007_upgrade_preserves_data`；更新后的 `test_acceptance.py::test_step6b_print_flow`、`test_round5.py`、`test_round9.py` 相关用例。
- **证据**：`pytest-final.txt`、`codex-replay-after-fix.json`（`P4_single: {same_id:true, http:400, new_status:"unprinted"}`，`P1_revoked: {http:400, active:false, status:"unprinted"}`）。注意 `test_round10_print.py` 中的请求经补齐 schema 后全部走真实 HTTP 路由。

### R10-08　修复园历变更和半天请假信息变更未触发纸面换版　【最终状态：通过】

- **修前复现步骤**：① 丁 LS-0003（v1, 14 天）建批次后把 9/10 改为休园，纸面变 13 天但版本仍 v1，确认原批次成功；② 乙 LS-0004（9/25 下午病假）保持日期/时段/假别/原因不变，只改收条老师。
- **修前实际结果**：① `content_version` 保持 1，13 天新纸面被旧批次标为已印；② HTTP 200 但 `teacher` 未变，版本不变。
- **根本原因**：园历变更只重算退费未对纸面内容做前后对比升版；`_upsert_half` 同半天段分支未更新 `receiver`/`reason`。
- **修改文件及关键函数**：`backend/app/classroom/services/leave_service.py`（`capture_paper_fingerprints`、`_paper_fingerprint`、`_paper_payload`、`bump_changed_calendar_notes`、`bump_paper_versions`、`_update_half_paper_fields`、`_upsert_half`）；`services/finance_service.py`（`update_calendar_day` 主线程接入改园历前指纹快照、flush 后调升版钩子）。
- **修复方法**：改园历前捕获活跃段纯纸面字段指纹（不含 `content_version` 与易变状态），修改并 flush 后对比，仅纸面指纹真实变化的段升版一次（`content_version+1`，已印转 `reprint_needed`）；无关园历日期或重复设置相同状态不升版。半天段与全天段统一保存 `reason`/`receiver`，仅非空且真变化时升版一次，重复保存相同内容不升版。晚托、账户、费率、电访修改不触碰纸面升版。批次确认每段写入的是批次固化 `payload` 快照，仅当段当前版本仍等于批次版本时才改段 `print_status`，因此旧批次确认只留 v1 物理历史、不标新 v2 已印。
- **修复后实际结果**：9/10 改休园后 LS-0003 `14` 天变 `13` 天，`content_version` `1→2`；重复设休园仍为 v2；确认旧批次后当前 13 天版本仍待打（在有效待打队列中），库中仅 1 条 `content_version=1`、`days_text="14"` 的打印记录。半天只改收条老师后 `teacher` 变化且版本 `1→2`，已印转 `reprint_needed`，重复保存不升版；`replay.py` 的 `P3_calendar` 输出 `versions:[1,2]`、`status:"unprinted"`，`P3_half` 输出 `teacher_changed:true, versions:[1,2]`。
- **对应自动化测试名称**：`test_round10_print.py::test_r10_08_calendar_hook_bumps_only_changed_paper_and_old_batch_snapshot`、`test_r10_08_half_day_receiver_reason_and_repeat_rules`；`test_round10_integration.py::test_r10_08_calendar_api_hook_bumps_version_and_old_batch_keeps_snapshot`（HTTP 园历 API 全链路）。
- **证据**：`pytest-final.txt`、`codex-replay-after-fix.json` 的 `P3_calendar`/`P3_half`；第八、九轮既有 P3 名册/班级名换版测试全部通过。

### R10-09　修复批量打印实际分页与确认分页错位　【最终状态：通过】

- **修前复现步骤**：初始 5 张有效假条，新增甲 9/23 全天请假、原因 60 个汉字（LS-0006），打开批量队列按默认选择建批，确认第 1 页成功。
- **修前实际结果**：后端第 1 页为 `[LS-0006, LS-0004, LS-0001]`、第 2 页 `[LS-0002, LS-0005, LS-0003]`；前端 `requestPrint` 过滤超长 LS-0006 后重新按 3 张排页，实际打印层第 1 页变成 `[LS-0004, LS-0001, LS-0002]`、第 2 页 `[LS-0005, LS-0003]`。确认第 1 页后未打印的 LS-0006 出队，已打印的 LS-0002 留队。
- **根本原因**：建批时 `_note_problems` 未包含超长原因（50 字）校验；前端打印时过滤并重排页码；`PrintLayer` 只接收扁平 `notes` 再按 3 张切分。
- **修改文件及关键函数**：`backend/app/classroom/rules/note_rules.py`（`REASON_MAX=50`）；`backend/app/classroom/services/leave_service.py`（`_note_problems`、`print_queue`、`create_print_batch`、`confirm_print_batch` 中的批次固化 `payload`）；前端 `utils/print.ts`（`PrintJob.notePages`、`requestPrint` 对 `notePages` 直接透传不重排）、`components/PrintLayer.vue`（优先使用 `job.notePages`）、`components/LeaveNoteDoc.vue`（页格 `data-segment-code` 便于核对，不影响版面）、`views/LeaveView.vue`（`printBatch` 传 `notePages` 与 `skipped` 提示）、`types/index.ts`。
- **修复方法**：建批前按 `_note_problems`（含 >50 字原因、缺老师、缺原因、缺落款、已印/撤销等）统一剔除无效条目并在 `skipped`/`excluded` 中返回原因；有效条目按固定队列顺序每 3 张写入批次 `pages`，`notes` 内保存纸面快照 `payload` 与 `content_version`；全部无效或 0 张抛 400 不建批。批次预览、打印层、PDF、页确认、打印历史全部使用 `batch.pages` 固化分页，`requestPrint` 收到 `notePages` 时不再过滤重排，末页由 `LeaveNoteDoc` 保留空位。
- **修复后实际结果**（真实 Chrome 点击 + DOM + PDF 文字三重核对）：
  - 60 字原因 LS-0006 在待打队列中行提示超长、复选框不可选（`disabled=true`），默认勾选其余 5 张；批次表第 1 页 `LS-0004, LS-0001, LS-0002`，第 2 页 `LS-0005, LS-0003`，并显示已拦下 LS-0006 的提示。
  - 实际打印层 DOM 两页与批次页清单一一相同（`r10-09-overlong-dom-pages.json`）；生成 PDF 为 2 页，逐页抽取文本核对各页包含对应假条的幼儿姓名/天数文本、不含超长原因（`overlong_pdf_checks` 全 true）。
  - 真实点击第 1 页“成功”单选与“确认打印结果”后：第 1 页 3 张 `print_status=printed` 且不在有效待打队列，第 2 页 `LS-0005/LS-0003` 仍未印且留在队列，LS-0006 未被错误标记成功。
  - 全部无效或空选择建批接口 400 且批次表行数不增。正常 5 张（第 1 页 3 张、第 2 页 2 张留白）PDF 逐页文字匹配 → 第 1 页成功、第 2 页部分失败后队列恰为 `LS-0005, LS-0003` → 补打批次 1 页 2 张且 PDF 内容匹配 → 确认后队列 0；打印前后活跃假段数、伙食费 16000 分、退费流水条数不变。
- **对应自动化测试名称**：`test_round10_print.py::test_r10_09_overlong_filtered_and_fixed_pages_shared`、`test_r10_09_all_invalid_or_zero_creates_no_batch`；`test_round5.py::test_batch_skips_invalid_and_printed`。
- **证据**：`leave-sickness-print-browser.json` 的 `batch_print`；`r10-09-overlong-batch-excluded.png`、`r10-09-after-page1-confirm.png`（经视觉复核页清单正确）；`r10-09-overlong-excluded-batch.pdf`、`r10-10-normal-5notes-two-pages.pdf`、`r10-10-reprint-2notes-one-page.pdf` 及对应 DOM JSON；`prior-regressions-summary.json` 中第九轮 `u3_u4_p_browser.py` 复跑 0 退出。

### R10-10　修复并发确认同一打印页产生重复历史　【最终状态：通过】

- **修前复现步骤**：同一打印批次，两个请求同时读到同一未确认页后同时提交成功（测试栅栏固定读取顺序）。
- **修前实际结果**：两个请求均 HTTP 200 且 `applied` 各含 1 页，最终产生 2 条重复打印历史。
- **根本原因**：仅在应用内存判断页面已确认，SQLite 读-改-写与整行 JSON 回写导致并发重复应用，且不同页并发互相覆盖整行 `pages_json`。
- **修改文件及关键函数**：`backend/app/classroom/models/leave.py`（新增 `PrintBatchPageConfirmation` 表，`UniqueConstraint("batch_id","page","result")`）；`backend/app/classroom/repositories/leaves.py`（`claim_page_confirmation` 原子 `INSERT OR IGNORE`、`release_page_confirmation`、`fresh_batch_state`、`save_batch_pages`、`ensure_busy_timeout`）；`services/leave_service.py`（`confirm_print_batch` 事务认领与最新状态重读、页级更新）；`services/demo_service.py`（重置同步清认领表）；迁移 `0008`。
- **修复方法**：以数据库唯一约束和原子 `INSERT OR IGNORE` 抢占 `(batch_id, page, result)` 认领（`rowcount==1` 才取得本次应用资格，非内存判断）；拿到认领后重新读取数据库最新 `pages_json` 并做 Core 级更新，避免旧 ORM 快照覆盖并发写入的其他页；页面已成功（含由失败转成功后）后续重试/迟到失败跳过并撤回多余认领行，返回 200 `applied=[]`、`already_confirmed`；同页允许先失败再确认成功，成功只应用一次；不同批次迟到失败不倒退已成功版本。旧库升级后 `confirm_token` 为空的旧批次拒绝确认，避免误作用新记录。
- **修复后实际结果**：pytest 测试栅栏并发同页 2 请求只 1 个 `applied`、每段 1 条历史；8 轮 5 线程压力测试无锁错误无重复。真实 uvicorn HTTP 并发下 5 轮同页两请求：HTTP 均 `[200,200]`，`applied` 合计均为 1，打印历史各 1 条；不同页并发（页 1 success、页 2 failed）HTTP `[200,200]`、`applied=[1,1]`，最终落库 `pages_json` 同时保留两页结果，队列只剩页 2 的 2 张有效假条；不同批次 B 成功后 A 迟到失败不倒退且历史保留。
- **对应自动化测试名称**：`test_round10_print.py::test_r10_10_concurrent_same_page_only_one_applied`、`test_r10_10_concurrent_different_pages_both_preserved`、`test_r10_10_cross_batch_late_failed_no_regression_and_page_failed_then_success`、`test_legacy_batch_without_token_cannot_confirm`。
- **证据**：`visitors-concurrency-migration.json` 的 `print_live_concurrency`（真实 uvicorn HTTP 并发记录与 SQLite `pages_json` 核对）、`codex-replay-after-fix.json` 的 `P2_parallel`（`[[200,0],[200,1]], print_records:1`）。

### R10-11　修复病缺漏报和已更正病缺重新进入 11 号表　【最终状态：通过】

- **修前复现步骤**：① 先确认 2026-10-09 考勤，再从考勤例外给甲补登当天无申请依据全天病缺；② 确认 9/25 后将丙 LS-0005 病改事，在病缺页对丙“已更正”行点“返园”。
- **修前实际结果**：① 当天考勤已确认且甲上下午病缺，但 10 月 11 号表 0 行、待联系名单缺甲；② 丙重新进入 11 号表（尽管当天已非病缺）。
- **根本原因**：① `attendance_service` 用 `demo_focus_date` 限制已确认日期建病缺跟进，且重复确认直接返回不补齐；② `event_return` 对整个事件所有行批量改 `returned`，前端只禁 `returned` 行按钮；同时 `ensure_followups` 未允许更正后重新出现病缺的日期合理重开。
- **修改文件及关键函数**：`services/attendance_service.py`（`register_exception`、`confirm_rest`、`_ensure_confirmed_day_followups`）；`services/sickness_service.py`（`ensure_followups`、`event_return`、`list_view` 的 `in_formal_report` 与统一统计、`pending_contact_children`）；`services/report_service.py`（`report_11` 使用 `in_formal_report`）；主线程补充 `services/leave_service.py` 中三处病假跟进条件（`_upsert_full`、`_upsert_half`、`_correct_change_type`：除 `d <= focus` 外，当日已有 `DayConfirmation` 也建跟进）；前端 `SicknessView.vue`（按钮 `:disabled="row.status !== 'tracking' || loadingSick"`、`confirmReturn` 前置校验与 try/catch）。
- **修复方法**：已确认实际考勤日期（含晚于 `demo_focus_date`）按实际病缺幂等建立/补齐跟进，无申请依据病缺也进入追踪，不补造请假条、不改晚托次数；未确认未来日不提前派待办。`event_return` 只改状态非 `corrected`/`returned` 的跟进中行；纯已更正事件返回 400；混合事件只结束跟进中行；全已返园幂等 200。11 号表、人数、人日、半天时段统一使用 `in_formal_report`（非更正、有效班籍内且当日实际病缺；按文档《illness-follow-up.md》第 58 行，**已返园的历史病缺记录仍保留在 11 号表历史行中**，但不再计入待联系/跟进待办）。电访历史保留。
- **修复后实际结果**：先确认 10/9 再补甲全天无申请病缺后，11 号表 `rows=1`、进入待联系，不补假条不动晚托；半天与先补登后确认均正确。丙病改事后 11 号只剩乙；前端丙“已更正”行“返园”按钮禁用，UI 点击与直接 API POST 返园均拒绝（API 400），丙状态与 11 号统计不变；对有效跟进中的乙真实点击“返园→确认返园”返回 200，乙行转为 `returned`、待联系为 0，11 号历史记录与统计口径一致（另在仅丙已更正场景下 11 号只含乙历史，人数/人日与乙一致）。病改事、撤销重登、已返园后撤销、拆段与跨月病缺由测试覆盖。
- **对应自动化测试名称**：`test_round10_roster_sickness.py::test_confirmed_future_day_exception_full_sick_creates_followup`、`test_confirmed_future_day_exception_half_sick_and_pre_register`、`test_corrected_return_rejected_keeps_stats_and_contacts`、`test_event_return_only_ends_tracking_rows_in_mixed_event`、`test_cross_month_sick_tracking_and_corrections_consistent`；既有 `test_round4`、`test_round7` S 系用例通过。
- **证据**：`leave-sickness-print-browser.json` 的 `sickness`（`corrected_row.disabled=true`、`ui_corrected_return_posts=[]`、`direct_return_http=400`、`other_tracking_return`）；`r10-11-corrected-excluded-tracking-returned.png`；`codex-replay-after-fix.json`（`S3` 为 `rows11:1`、`day_confirmed:true`，`S2` 为 `http:400, rows_after_return` 仅 K02）；`prior-regressions-summary.json` 中 `u2_s4_sickness_browser.py`（含 S4 电访）复跑退出码 0。

### R10-12　修复病缺日期筛选清空后旧名单重新出现　【最终状态：通过】

- **修前复现步骤**：页面显示 9/23 名单 → 切换查询 9/25（请求未返回时页面仍留 9/23 旧名单）→ 清空区间 → 放行此前 9/25 请求。另查 `GET /api/sickness?date_from=2026-09-25` 与 `GET /api/reports/11?date_from=2026-09-25`。
- **修前实际结果**：清空后旧 9/25 响应重新填入名单；`/api/sickness` 单边日期返回 200，而 `/api/reports/11` 返回 400，两接口不一致。
- **根本原因**：`SicknessView.vue` 在清空区间分支返回前未递增 `loadSeq` 作废在途请求，也未清理 `stats`、打印弹窗与操作目标；`/api/sickness` 路由缺少与 reports 相同的区间成对校验。
- **修改文件及关键函数**：`frontend/src/classroom/views/SicknessView.vue`（`load` 先 `++loadSeq` 再判断区间、`clearSicknessView`、`validRange`、`rowInCurrentRange`、`openContact`、`confirmReturn`、`printCurrent` 与按钮禁用绑定）；`backend/app/classroom/routers/sickness.py`（`list_sickness` 成对/格式/倒置 400 校验，`routers/reports.py` 已有同样规则）。
- **修复方法**：清空或半区间一律先递增 `loadSeq` 作废全部在途请求，并清空 `rows`、`stats`、关闭联系/打印弹窗与 `contactTarget`，同步将 `loadingSick` 复位；发起有效查询时也先清空旧行与旧统计；成功响应需同时满足 `seq===loadSeq` 与当前区间未变；`finally` 只在 `seq===loadSeq` 时改 `loadingSick=false`。联系、返园、打印均额外校验行属于当前有效区间且区间完整；`/api/sickness` 对缺一端、空串、非法日期、倒置区间返回与 `/reports/11` 一致的 400，保留 `month` 查询。
- **修复后实际结果**：浏览器实测先选 9/23（有数据），改选 9/25 且响应被 CDP 扣住：等待期间旧行与统计卡片立即清空（均为 0/不存在）；未放行前点击清空图标，再放行 9/25 迟到响应，最终列表仍 0 行、`stats` 为空、区间输入框为空、打印按钮禁用、无清空引发的新查询，旧行不能联系或返园。Codex `responses.cjs` 原脚本修后输出 `U2: {while_pending: [], after_clear_and_reply: []}`。接口实测单边/空串/非法/倒置在 `/sickness` 与 `/reports/11` 均 400，`month` 查询 200。
- **对应自动化测试名称**：`test_round10_roster_sickness.py::test_sickness_and_report11_validate_ranges_consistently`、`test_round9.py::test_u2_report11_invalid_ranges_rejected`；前端清空竞态由浏览器脚本与 `responses.cjs` 双重实测。
- **证据**：`leave-sickness-print-browser.json` 的 `sickness.after_clear_and_late_reply`、`pair_validation`；`r10-12-sickness-clear-then-late-response-stays-empty.png`；`codex-responses-after-fix.json`。

### R10-13　修复班级设置同月份迟到响应及园历失败仍可保存　【最终状态：通过】

- **修前复现步骤**：① 第一次请求 9 月配置暂不返回 → 切 10 月 → 再切回 9 月产生第二次请求 → 第二次先返回 11 元 → 第一次旧请求最后返回 10 元；② 园历接口加载失败时检查 `canSave`。
- **修前实际结果**：① 表单从 11 元回退到 10 元；② 园历失败时 `canSave` 仍为 `true`。
- **根本原因**：只比较 `wanted === month.value` 字符串，未比较同月多次请求的序号；园历请求在配置成功之后才单独 `await loadCalendar`，其异常只弹 toast、不清表单与 `canSave`。
- **修改文件及关键函数**：`frontend/src/classroom/views/SettingsView.vue`（`loadSeq`、`canSave`、`loadConfig` 改为 `Promise.all` 同批拉取月配置与园历、`saveConfig` 自身校验并绑定 `formMonth` URL、`toggleDay` 后走 `loadConfig`）。
- **修复方法**：每次 `loadConfig` 递增 `loadSeq` 并捕获 `wanted`，开始即清空旧 `configForm/formMonth/calendarDays`（旧表单不可保存）；配置与园历通过 `Promise.all` 一起成功后统一写入 `configForm`、`formMonth`、冲突提示与 `calendarDays`；任一失败仅由当前最新序号请求设置 `loadError` 并清空表单，使 `canSave=false` 且按钮不存在/禁用；旧请求成功或失败迟到都因 `seq !== loadSeq` 忽略；旧 `finally` 不覆盖新加载状态。`saveConfig` 内部再次检查 `canSave` 与 `formMonth === month`，PUT URL 使用 `saveMonth=formMonth.value` 而非可变 `month.value`。
- **修复后实际结果**（真实浏览器点击 + CDP Fetch 时序）：
  - 9(首)→10→9(次)：第二次 9 先返回 11 元（拦截合成载荷 `meal_rate_cents=1100`），表单显示 `11.00` 且可保存；随后放行第一次 9 的 10 元旧响应，表单仍为 `11.00`。
  - 旧失败迟到：第二次 9 先成功返回 10 元，随后第一次 9 以网络失败放行，表单保持 `10.00`、无错误提示、仍可保存。
  - 园历加载失败：`canSave` 为 false，保存按钮不渲染/不可点，点击与 JS `.click()` 产生 **0** 个 PUT `month-config` 请求。恢复后重新切月可保存；真实将日单价改为 10.5 元并真实点击保存，发出 1 个 PUT 到 `month=2026-09`，请求体 `meal_rate_cents` 为整数 `1050`，数据库重读为 `1050`（测后恢复 1000）。
- **对应自动化测试名称**：前端由上述浏览器脚本覆盖；后端配置类型校验由 `test_round10_finance.py` 覆盖；Codex `responses.cjs` 复测 `U1` 为 `latest_fee:11, after_late_first_september:11, save_allowed_on_calendar_error:false`。此外原第八轮 `scripts/round8/u1_browser_test.py` 真实浏览器复跑退出码 0。
- **证据**：`refund-settings-browser.json` 的 `settings`（全部字段与 PUT 请求体/DB 值）、`r10-13-calendar-fail-save-disabled.png`、`codex-responses-after-fix.json`、`prior-regressions-summary.json`。

### R10-14　修复独立打印页面切换至空月份后仍显示旧内容　【最终状态：通过】

- **修前复现步骤**：同一浏览器页面打开 `#/print/notes?month=2026-09`（5 张），切到 `#/print/notes?month=2026-10`（0 张）。
- **修前实际结果**：内部出现“2026-10 暂无请假条，无需打印”，但旧打印层仍保留 9 月 5 张假条，且 standalone 样式 `body.yjm-print-standalone #app{display:none}` 把无数据提示隐藏。
- **根本原因**：目标变化与失败/空结果时没有结束旧打印任务（`printStore.job`、`yjm-print-standalone` 类、`#yjm-page-style`）；standalone 模式下 `#app` 被隐藏；同路由快速切换无请求序号保护。
- **修改文件及关键函数**：`frontend/src/classroom/utils/print.ts`（`resetPrintState`、修正 `cleanup` 同步复位 `printStore.standalone=false` 与移除 body 类）、`views/PrintStandaloneView.vue`（`loadSeq`、`clearStandalone`、`loadPrintTarget`、模板 `.standalone-status` 提示与离开钩子）、`components/PrintLayer.vue`。
- **修复方法**：每次目标变化先递增 `loadSeq` 并立即调用 `resetPrintState()`（清空 `job`、移除 `@page` 样式、移除 standalone 类与标记），在加载/空数据/失败状态下保持 `#app` 可见且不启用 standalone；仅对非空有效任务调用 `openStandalonePrint`；迟到响应因序号不符丢弃且即使刚写完状态也在发现过期时立即清理；离开路由时再次清理。无数据、无请假条与请求失败均显示明确可读提示，0 张不调用实际打印。对表格类独立路径（如 11 号无行）同样显示无数据提示。
- **修复后实际结果**（真实 Chrome）：9 月独立页显示 2 个 `.a4-page`、5 张假条且 body 带 standalone；同页 hash 切到 10 月后，页面可见红褐色提示“2026-10 暂无请假条，无需打印”（视觉抽查确认屏幕只显示该提示），打印层 `.a4-page` 为 0，body 无 standalone 类，`#yjm-page-style` 已移除。在途 9 月请求挂起时切回 10 月再迟到放行 9 月，打印层仍为 0 且提示不变。07 未确认时为草稿标题、确认后标题不含草稿，07 请求失败时清空旧表格层并显示“打印内容加载失败”。复测 `#/print/10?month=2026-09`（5 张）与 `#/print/11?date_from=2026-09-25&date_to=2026-09-25`（正常表格行）正常；切回 `#/leave` 后工作台布局恢复可见。
- **对应自动化测试名称**：浏览器与独立 DOM 核验由 `verify_leave_sickness_print.py` 覆盖；U3/U4 既有打印行为由 `prior-regressions-summary.json` 中第九轮 `u3_u4_p_browser.py` 复跑 0 退出覆盖。
- **证据**：`leave-sickness-print-browser.json` 的 `standalone_print`（全部检查 true）、`r10-14-standalone-empty-october-no-stale-layer.png`。

### R10-15　修复多人演示模式存储不可用时误操作主库　【最终状态：通过】

- **修前复现步骤**：单人临时主库确认考勤 → 开启 `YJM_VISITOR_MODE=1` → 模拟浏览器 `localStorage` 不可用 → 前端 `getVisitorId` 返回 `""` 导致请求不带 `X-YJM-Visitor` → 执行“恢复演示数据”。
- **修前实际结果**：无标识请求被后端分配到主库，`POST /api/demo/reset` 返回 200；切回单人后主库已确认 07 变回草稿。
- **根本原因**：前端 `localStorage` 异常时 `getVisitorId` 返回空串且不带头；后端 `get_db` 把多人模式下的无标识请求回落到 `SessionLocal`（主库）。同时 `api()` 的 `{headers, ...init}` 写法在传入 `init.headers` 时会覆盖访客头。
- **修改文件及关键函数**：`backend/app/classroom/db.py`（`get_db`、`visitor_id_of`、`visitor_session_factory`）；`frontend/src/classroom/api/client.ts`（`getVisitorId` 内存兜底、`api` 无标识阻断与 headers 合并）；既有测试 `tests/test_round9.py` 中错误预期同步修正。
- **修复方法**：单人模式（`YJM_VISITOR_MODE` 非真）完全保持原行为（忽略访客头、使用主库持久化）。多人模式开启时，`get_db` 对缺少/空串/非法格式（非 `^[A-Za-z0-9_-]{1,64}$`）`X-YJM-Visitor` 的一切业务请求（含 `/api/meta`、`/api/demo/reset`、GET/POST/PUT/DELETE）直接返回 HTTP 400 `{"detail":"演示空间初始化失败或缺少有效访客标识"}`，访客库初始化失败返回 503，绝不回落主库；无头健康检查 `/api/health` 正常。前端在 `localStorage` 读写抛错时生成并缓存当前标签页内存访客 ID（格式合规），仍正常携带 `X-YJM-Visitor`；若极端情况下连内存标识都无法生成则在发送前抛错阻断；headers 合并改为不丢访客头。
- **修复后实际结果**：真实 Chrome C 注入 `Storage.prototype.getItem/setItem` 抛错后打开设置页：所有本机 XHR/Fetch `/api/` 请求均携带同一个非空 `X-YJM-Visitor`（`header_count == api_request_count`）；真实点击“恢复初始演示数据→恢复”返回 200，仅重置 C 自己的访客库，主库文件 SHA-256、9/25 确认行数完全不变。页面内绕过 client 的裸 `fetch('/api/demo/reset',{method:'POST'})`（无头）返回 400。`replay.py` 中多人模式无头 reset 返回 400，主库 `main_draft` 前后均 `false`（保持已确认）。切回单人模式后核对主库 07 仍为已确认（`attendance_pending=false`），主库独立保留。A/B 访客互不影响，A 重置只清 A（A 延假后伙食 170 元→重置回 160 元，B 不受影响），A 刷新进度保留。
- **对应自动化测试名称**：`test_round10_visitor_migration.py` 中多人无标识拒绝/主库哈希不变/单人兼容测试（见 `round10-new-tests-collected.txt`）；`test_round9.py::test_d1_visitor_isolation`（通过），`test_d1_visitor_roster_sickness_print_isolation` 中的错误“无头走主库”断言按任务要求改为断言 400 并补带合法头 200 断言。
- **证据**：`visitors-concurrency-migration.json` 的 `browser.storage_blocked_*`、`browser.a_reset_isolation`、`visitor_restart_persistence` 与 `main_after_switch_back`；`r10-d1-storage-blocked-visitor-reset-safe.png`；第九轮 `scripts/round9/d1_visitor_browser.py`（仅把该无头断言改为期望 400 并只读查主库名册）复跑退出码 0（`prior-replays/r9-d1-browser.log`）。**未把第九轮无头走主库的旧预期保留为正确行为。**

### R10-16　修复多人演示首次并发初始化失败　【最终状态：通过】

- **修前复现步骤**：同一从未访问的新访客，同时并发发起 `GET /api/meta` 和 `GET /api/overview`（多轮新访客）。
- **修前实际结果**：多轮中两个请求常有一个 HTTP 500 或 400（`sqlite3.OperationalError: no such table: classrooms`），前端首页并行请求也可能触发。
- **根本原因**：`visitor_session_factory` 在锁内只把 `sessionmaker` 放入 `_visitor_sessions` 缓存，把 `Base.metadata.create_all` 与初始样例写入/提交放在锁外，导致后续并发请求拿到未建表/未提交的工厂。
- **修改文件及关键函数**：`backend/app/classroom/db.py`（`visitor_session_factory`、`_visitor_lock` 与按访客初始化锁、失败清理逻辑）；`backend/app/classroom/db_migrate.py`（统一迁移初始化辅助）；`backend/app/main.py`。
- **修复方法**：全局短锁只负责读写缓存与按访客锁字典；每个访客的初始化在专属锁内完成：建库 → `upgrade_database_to_head(eng)` 建/升级完整结构并 stamp 正确版本 → 检查无 classroom 时写入演示样例并 `db.commit()` → 全部成功后才把 `factory` 放入 `_visitor_sessions`；已在缓存的访客直接复用不重建。若初始化抛错：rollback、移除半成品缓存、`eng.dispose()`，仅当库文件是本次新建（初始化前不存在）时清理本次残留的半成品文件及 `-wal/-shm/-journal`；已有库/已有进度的库绝不删除或重置，后续重试可恢复。Alembic 命令全局可重入锁避免 `alembic.context` 模块级代理在跨访客并发初始化时串扰。已存在访客库重启后走幂等迁移且不重复 seed。
- **修复后实际结果**（真实 uvicorn HTTP 并发）：
  - 同一新访客同时 `meta`+`overview` 连续 10 轮全新访客：全部 HTTP 200，且每个访客读到同一套 `K01–K04` 四幼儿完整样例。
  - 同一新访客 10 路并发业务读取（`meta/overview/children/leaves/refunds/sickness/11`）全部 200 且结果一致。
  - 8 个不同访客各自并发首次访问全部 200，互相隔离。
  - 初始化中途注入异常时回滚且不污染缓存、后续重试成功并复用同一 factory（pytest 验证）。
  - 同一访客刷新保留进度；A 重置不影响 B；多人模式操作不改主库；停止并重启 uvicorn 后 A 的续假（伙食 170 元）与 B 的晚托核定结果均原样保留。
- **对应自动化测试名称**：`test_round10_visitor_migration.py` 中 R10-16 系列（并发 meta/overview、多读取、多访客、失败重试不缓存、刷新/重置隔离、模拟重启持久化，精确名称见 `round10-new-tests-collected.txt`）。
- **证据**：`visitors-concurrency-migration.json`（`visitor_http_concurrency` 与 `visitor_restart_persistence`，`checks` 全 true）；`pytest-final.txt`；`codex-replay-after-fix.json` 的 `D1_initial` 为连续 4 组 `[[200,200],[200,200],[200,200],[200,200]]`。

### R10-17　复核旧数据库升级和启动兼容性　【最终状态：通过】

- **修前复现步骤**：用 `0f63359` 旧版结构建立含考勤确认、请假更正、退费流水、电访历史、单张打印历史、未确认批次的 0005 临时合成库，直接用第九轮应用启动。
- **修前实际结果**：`sqlite3.OperationalError: no such column: classrooms.demo_epoch`；`app/main.py` 启动用 `Base.metadata.create_all`（只建缺表，不给已有表加新列）；`alembic.ini` 写死 `./data/classroom.db`，只设 `YJM_DB_PATH` 时 CLI Alembic 与 app 不指向同一库（误升默认库风险）。
- **根本原因**：应用启动路径未执行 Alembic 迁移；`start.bat` 虽然运行 `alembic upgrade head`，但 `env.py` 固定使用 ini 相对路径，不随 `YJM_DB_PATH` 变化；空库初始化、旧库升级与 `create_all` 未 stamp 库未区分。
- **修改文件及关键函数**：`backend/app/main.py`（`_ensure_schema_and_seed` 改为调用 `upgrade_database_to_head(engine)`，且仅在 `classroom` 不存在时 seed）；新建 `backend/app/classroom/db_migrate.py`（`upgrade_database_to_head`，程序化 URL/连接与版本推断，全局 Alembic 命令锁）；`backend/migrations/env.py`（URL 优先级 `config.attributes['url']` > 显式 `set_main_option('sqlalchemy.url')` > `YJM_DB_PATH` > `alembic.ini` 默认值；支持外部传入 `connection`、绝对化 `script_location`、可关闭日志覆盖）；`backend/app/classroom/db.py` 访客初始化同样走统一迁移辅助。`scripts/start.bat` 无需改动（在 `backend/` 下执行 `alembic upgrade head`，env.py 识别 `YJM_DB_PATH` 时对齐同一库，默认情况下仍是 `backend/data/classroom.db`）；`app.config.json` 的 `uvicorn app.main:app` 入口则由 `main.py` lifespan 自动迁移同一 `engine` 目标库。
- **修复方法**：空库通过 Alembic `upgrade head` 建结构并记录 `alembic_version`（不用 `create_all` 充当升级）；已 stamp 的 0005/0006/0007 库增量 `upgrade head`；`create_all` 建好且列完整的未 stamp 临时库只做 `stamp head` 不动数据；历史 `create_all` 未 stamp 且缺列库通过与各历史迁移结构指纹比对推断旧 revision 后 stamp 再升级，无法识别则明确报错拒绝启动，绝不删库或重置数据；未修改任何已发布历史迁移 `0001–0007`，仅在 `0007` 后追加 `0008`。
- **修复后实际结果**：
  - 0005、0006 合成历史库与 0007 已有库全部直接用真实 `uvicorn` 子进程启动（不经手工 alembic 命令）：启动成功，`/api/meta` 与 `/api/refunds?month=2026-09` 均 200，原 14 张表 185 行原有列值逐行逐项一致，班级自定义名与 `demo_epoch` 保留（未重新 seed 覆盖），外键检查 `PRAGMA foreign_key_check` 为空、`integrity_check = ok`；迁移版本均到 `0008`。每个库再重启一次 uvicorn，数据仍完全保留、不重复 seed。
  - pytest 另覆盖：同结构 0005 合成历史库（原 14 张业务表）经 TestClient lifespan 启动保留原全部行与原列值（另一套含更多合成行的构造亦逐列比对保留；Codex 原 212 行库记录见 `docs/reaudit-069e374/README.md`）、0006 含非空 `rule_basis` 升级、未 stamp `create_all` 库、未 stamp 旧结构访客库推断升级、`alembic` CLI 在 ini 指向 decoy 库而 `YJM_DB_PATH` 指向 target 库时只升级 target（decoy 未创建）、`start.bat` 等价 `alembic upgrade head` 与默认库不触碰断言。
- **对应自动化测试名称**：`tests/test_round10_visitor_migration.py` 的 R10-17 迁移与启动测试（精确名称见 `round10-new-tests-collected.txt`），以及 `test_round10_print.py::test_migration_0008_empty_and_0007_upgrade_preserves_data`、更新版本断言后的 `test_round8.py::test_f8_migration_0006_rule_basis`、`test_round9.py::test_p4_migration_0007_token_and_epoch`。
- **证据**：`visitors-concurrency-migration.json` 的 `migration` 段（0005/0006/0007 各 `alembic_version:"0008"`、`rows_before_total:185` 全保留、`fk_check:[]`、`integrity_check:"ok"`）；`pytest-final.txt`；`build-env-and-dist-consistency.json` 的默认 `classroom.db` 未变记录。

---

## 第三部分：完整回归结果

### 1. 后端 pytest 全量（未改 conftest 建库方式，测试库均为临时库）

- **原有测试数量**：`114`（第九轮基线全部保留，其中 9 处旧调用点/版本号/无头访客断言按新增内部参数与本轮要求同步，业务覆盖保留并增加反例）
- **本轮新增测试数量**：`49`
  - `test_round10_finance.py`：12
  - `test_round10_print.py`：12
  - `test_round10_roster_sickness.py`：10
  - `test_round10_visitor_migration.py`：13
  - `test_round10_integration.py`：2（跨模块补验）
- **最终实际测试总数**：`163`
- **最终结果**：**通过 163、失败 0、跳过 0、警告 71**（警告为既有的 Starlette TestClient 弃用提示与 Alembic `prepend_sys_path` 格式提示，非本轮新增失败）
- **实际运行命令与输出**：`cd youjian-mingtian/backend && .venv/Scripts/python.exe -X utf8 -m pytest -p no:cacheprovider --tb=short` → `collected 163 items ... 163 passed, 71 warnings in 40.12s`（完整原文见 `evidence/pytest-final.txt`）
- **修前红测记录**：四组后端新测试在改源码前先跑红测，日志存于 `evidence/red-tests/`：
  - `r10_finance_red.txt`：`7 failed, 5 passed`
  - `r10_print_red.txt`：`12 failed`
  - `r10_rs_red.txt`：`8 failed, 2 passed`
  - `r10_vm_red.txt`：`9 failed, 3 passed`
  - 合计红测失败 `36` 个断言用例（`red-tests/red-summary.json`）。
  - 另 2 个跨模块补充测试为修后集成补验；前端修前缺陷由 Codex 在同一基线 `069e374` 的真实 Chrome 记录（`docs/reaudit-069e374/README.md`、`observations.json`）确认，本轮未回退重建旧前端 dist 冒充修前截图，前端修后以真实点击与可控延迟证明。

### 2. 前端 typecheck、build 与产物一致性

- `npm run typecheck`：实际退出码 **0**（`vue-tsc --noEmit`，日志 `evidence/npm-typecheck.log`）
- `npm run build`：实际退出码 **0**（重新生成 `frontend/dist`，日志 `evidence/npm-build.log`）
- 源码与交付产物一致：再次执行 `npm run build -- --outDir <全新临时目录>` 退出码 0，与仓内 `frontend/dist` 比对 **16 个文件名与 SHA-256 全部一致**（`evidence/build-env-and-dist-consistency.json`）。所有浏览器实测均访问由 FastAPI 提供的最新 `frontend/dist`。

### 3. A0 四人标准业务流程（真实 Chrome 点击版）

证据：`a0-crossmonth-pdf-restart.json` 的 `a0`（7 项检查全 true）与 `r10-a0-1~4-*.png` 四张截图；另有接口复跑 `prior-replays/r8-a0-replay.log`（第八轮 `a0_replay.py` 原样复跑 0 退出、ALL OK）。

| 步骤 | 全天到/部分到/全天缺/待确认 | 07（草稿标识） | 08 伙食 | 丁 06 保教 | 09 晚托合计 | 10 请假条 | 11 病缺 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 初始草稿 | 0 / 1 / 1 / 2 | 3 行 16 人次，草稿=true | 试算提示 | — | 105.26 元 | 5 张 | 乙丙 2 人 / 2 人日 / 3 时段 |
| 2 真实点击“确认其余出勤” | 2 / 1 / 1 / 0 | 3 行 16 人次，草稿清除 | 160 元 | 286 元 | 105.26 元 | 5 张 | 2/2/3 |
| 3 真实点击“续假”、日历点 25 日、确认续假 | 1 / 1 / 2 / 0 | 3 行 17 人次 | 170 元 | 457.60 元 | 105.26 元 | 5 张（丁 15 天，落款仍 9/6） | 仍乙丙 2/2/3 |
| 4 真实点击丁核定、输入 15、保存核定 | 1 / 1 / 2 / 0 | 3 行 17 人次（不变） | 170 元（不变） | 457.60 元（不变） | 110.53 元（丁 78.95 元） | 5 张 | 2/2/3 |

- 第 4 步晚托差额流水仅 1 条 `diff_cents = 527`（`+5.27` 元，而非单次 5.26 元）；第 3 步续假日期输入框值为 `2026-09-25` 由日历面板真实点击产生，未走接口兜底；续假接口扩展、按钮点击均记录在案。
- `Codex replay.py` 接口复跑（`codex-replay-after-fix.json` 的 `A0`）同样给出 `[0,1,1,2]→[2,1,1,0]→[1,1,2,0]`、`07` 16→17、`08` 160→170、`06` 286→457.60、`09` 105.26→110.53 与 `diff_cents:[527]`。

### 4. 跨月连续请假与三类退费核对

- **跨月案例**（`crossmonth` 段，全部 true）：2026-10-29、10-30、11-02 属于同一段请假（10 月与 11 月查询到同一 `id`/段号），10/31 与 11/1 休园；整段只扣首个有效整天，10 月计退日期数 1 天、11 月计退 1 天且不同；10 月与 11 月 10 号表各含同一张假条；落款 `2026-10-28`。改假别、合并、园历调整与跨月流水冲减由 `test_round7/8/9` 原测试全绿覆盖；真实园历调整钩子只升版受影响纸面且按全部受影响月份补流水。
- **三类退费**：
  - 晚托：未核定（`None`）与明确核零（`zero_confirmed`）严格区分；超次金额 `None` 且不计入确定合计（`F1.over_limit_amount=null`）；待核恢复不产生虚假差额；合法零工作日可保存但不可算、待核、不除零；园历与月配置不符时拒绝晚托核定并标记退费合计待核。
  - 保教费/通用试算差异：23 工作日、财务 80% 门槛 19 天而通用试算 `round(0.8×23)=18` 天时返回 200 保存，但 `tier_conflict=true`、`hold=true` 保留待核；工作日 0 进入 `cannot_compute`；全月 100% 档须实际整月不在园校验、账户待核提示、未确认考勤草稿状态均由 `test_round8` 与 `test_round10_finance` 回归通过。
  - 差额真实且幂等：同一操作重复提交不重复记账，三类费用互不混写。

### 5. 10 号请假条、07、11 号及其他报表打印证据

所有 PDF 均由无头 Chrome 临时输出（未实体打印），并抽取真实文字逐页核对（解析脚本 `scripts/round10/pdf_text.py`）：

| 证据 PDF | 页数/版式 | 核对到的实际内容 |
| --- | --- | --- |
| `r10-09-overlong-excluded-batch.pdf` | 2 页 A4 | 第 1 页只含第 1 页清单的 3 张假条、第 2 页只含第 2 页 2 张；60 字超长原因完全不在 PDF 中；对应 DOM 见 `r10-09-overlong-dom-pages.json` |
| `r10-10-normal-5notes-two-pages.pdf` | 2 页 A4 | 正常 5 张 3+2 分页（末格留白），逐页区间文字与各页假条对应，无串页 |
| `r10-10-reprint-2notes-one-page.pdf` | 1 页 A4 | 部分失败后待打只剩 `LS-0005, LS-0003`；补打 PDF 1 页含这 2 张，确认后队列为 0；打印前后段/金额/流水零副作用 |
| `r10-pdf-07-draft.pdf` / `r10-pdf-07-confirmed.pdf` | 各 1 页 A4 | 草稿版标题含“草稿”，确认版不含“草稿”；明细、合计行与“班主任签字”区均存在 |
| `r10-pdf-07-9rows-8plus1.pdf` | 2 页（8+1） | 构造 07 为 9 行（`api_rows=9`），打印层 DOM 实测 `{pages:2, p1:8, p2_detail:1, total:1, sign:1}`（截图 `r10-pdf-07-9rows-page2.png`）；PDF 为 2 页且合计与签字区完整保留 |
| `r10-pdf-11-single-day.pdf` | 1 页，A4 横向（宽>高） | 含 `B日期/C班级/D幼儿姓名/K备注` 完整 B–K 表头、幼儿乙与幼儿丙；未接通就医待核时纸面未打印“待核”（留空核对通过） |
| `r10-pdf-11-crossmonth.pdf` | 横向跨页 | 同一跨月区间 PDF 同时包含 9/25 与 10/9 的记录 |
| `r10-pdf-06-hold.pdf`、`r10-pdf-08-conflict.pdf`、`r10-pdf-09-multi-conflicts.pdf` | 横向/纵向 A4 | 06 保教待核标识保留；08 冲突内容非空；09 多冲突页眉不被截断（“园历”“合计待核”“收款资料待核”“超工作日”等提示均出现在真实 PDF 文字中） |

另外，第九轮 `u3_u4_p_browser.py` 原浏览器脚本在最新 dist 上复跑 0 退出（含 U3 表格中心 10 号两入口、U4 草稿/冲突多提示），第九轮 `u2_s4_sickness_browser.py` 复跑 0 退出（含 S4 电访 J 列与 U2 区间）。

### 6. 打印、病缺、并发与多人演示验证汇总

- **单张过期连点**：首次 400、后续原坐标点击/旧按钮 JS 点击 0 新请求（总计 1 请求），v2 留在队列，重预览 v2 后确认成功且历史为 v2。
- **同批同页真实 HTTP 并发**：5 轮两请求同时确认第 1 页，每轮 `[200,200]`、`applied` 合计 1、每段打印历史 1 条；不同页并发两页结果均落库、不互相覆盖；跨批次迟到失败不倒退。
- **多人演示并发初始化**：10 轮新访客 `meta`+`overview` 并发全 200 且同一套样例；10 路并发读取全 200；8 访客同时首访全 200；重启 uvicorn 后访客进度保留。
- **病缺区间与已更正**：清空区间使旧请求全部失效（含 `finally` 加载态）；已更正不能返园；有效返园只结束跟进、不抹掉 9/25 历史病缺统计；`S4` 电访“最近一次有效反馈与未接通分离”原测试和浏览器脚本均通过。
- **A0 与 F1–F8/U1–U4/S1–S4/P1–P4/D1/A0 覆盖核对**：pytest 中第八、九轮原有 18+17 项全部原样保留并通过；本轮另复跑原第八轮 `a0_replay.py`、`u1_browser_test.py` 与第九轮 `u2_s4`、`u3_u4`、`d1_visitor` 浏览器脚本全部 0 退出（`prior-regressions-summary.json`，证据重定向在 `round10-evidence/prior-replays/`）。原第九轮 `d1_visitor_browser.py` 的“无访客头访问主库”预期已按 R10-15 明确改为 400 并改为主库只读核对；原第八轮 `u1` 脚本在包装器中仅补了按钮滚入视口与点击后先读取 CDP 暂停事件（未放宽任何业务断言），以上辅助范围调整均已说明。

### 7. 数据库升级与重启持久化验证汇总

- 空库初始化：经 Alembic `upgrade head` 建表并记录 `0008`（pytest 与访客首访实测），空库服务启动自动种子样例。
- `0005` / `0006` / `0007` 合成历史库：由真实 uvicorn 直接启动自动迁移到 `0008`，原表行数与原列值逐项不变，FK 检查为空、`integrity_check=ok`，接口 200，再重启一次数据保留。
- 单人业务重启持久化：`verify_a0_and_pdfs.py` 重启 8351 服务后，续假与核定产生的 `伙食 17000 分、丁保教 45760 分、晚托 11053 分` 与全部调整流水完全一致（`restart_persistence`）。
- 服务清理：本轮所有测试脚本均自停 uvicorn 与 Chrome 进程树；最终检查无残留的本轮临时 Chrome/uvicorn 进程。仓库默认 `classroom.db` 未被修改。

---

## 第四部分：功能冻结及迁移交接说明

### 1. 功能冻结确认

**确认本轮没有新增任何业务功能**：没有新增页面、路由、菜单、业务模块、操作入口、AI 功能、Excel/Word 导入导出、账号权限/协作/云同步；没有做界面重设计或无关视觉优化；没有改技术栈、升级依赖、引入新依赖；没有修改 `kindergarten-manager-next`，没有开展主系统代码或数据库迁移；没有修改现有正常业务规则或教师操作习惯；没有通过隐藏按钮、关闭入口、修改演示样例、放宽校验、删测试或改压缩后的 dist 来规避问题（dist 全部由源码重新构建）。

### 2. 本轮实际修改和新增文件清单

以下仅列出 `youjian-mingtian` 下变更；`docs/reaudit-069e374/` 是开工前就存在的 Codex 未跟踪目录，未改动。

**后端源码（17 个修改 + 2 个新增）**
- 修改：`backend/app/main.py`
- 修改：`backend/app/classroom/db.py`
- 新增：`backend/app/classroom/db_migrate.py`
- 修改：`backend/app/classroom/models/leave.py`
- 修改：`backend/app/classroom/repositories/leaves.py`
- 修改：`backend/app/classroom/routers/leaves.py`、`routers/meta.py`、`routers/sickness.py`
- 修改：`backend/app/classroom/rules/note_rules.py`
- 修改：`backend/app/classroom/schemas/requests.py`
- 修改：`backend/app/classroom/services/attendance_service.py`、`demo_service.py`、`finance_service.py`、`leave_service.py`、`refund_service.py`、`report_service.py`、`sickness_service.py`
- 修改：`backend/migrations/env.py`
- 新增：`backend/migrations/versions/0008_leave_segment_uid_and_page_claims.py`

**后端测试（4 个既有调用/断言更新 + 5 个新增测试文件）**
- 修改：`backend/tests/test_acceptance.py`、`test_round5.py`、`test_round8.py`（迁移 head 断言更新为 `0008`）、`test_round9.py`（单张确认绑定参数、`0008` 版本断言、无头访客 400 断言并补合法头断言）
- 新增：`backend/tests/test_round10_finance.py`、`test_round10_print.py`、`test_round10_roster_sickness.py`、`test_round10_visitor_migration.py`、`test_round10_integration.py`

**前端源码与构建产物**
- 修改：`frontend/src/classroom/api/client.ts`
- 修改：`frontend/src/classroom/components/LeaveNoteDoc.vue`（仅增加非可视 `data-segment-code` 属性用于核验）、`components/PrintLayer.vue`
- 修改：`frontend/src/classroom/types/index.ts`、`utils/print.ts`
- 修改：`frontend/src/classroom/views/LeaveView.vue`、`PrintStandaloneView.vue`、`RefundView.vue`、`SettingsView.vue`、`SicknessView.vue`
- 重新构建：`frontend/dist/index.html` 与 `frontend/dist/assets/` 下带新哈希的 JS/CSS（Vite 自动替换旧哈希产物，`dist` 共 16 个文件）

**本轮文档、证据与脚本（全部新增）**
- `docs/round10-report.md`
- `docs/round10-evidence/`（JSON 结果、pytest/build 日志、UTF-8 红测日志、截图、PDF、prior-replays 复放证据）
- `scripts/round10/`：`browser_common.py`、`pdf_text.py`、`verify_refund_settings.py`、`verify_leave_sickness_print.py`、`verify_a0_and_pdfs.py`、`verify_visitors_concurrency_migration.py`、`replay_prior_regressions.py`、`final_build_and_env.py`、`run_all.py`

### 3. 必要的内部接口参数与响应变化（Codex 审查需重点同步）

1. **单张打印确认 `POST /api/leaves/{id}/print`**：
   - 请求新增内部必填绑定字段 `segment_uid`（字符串）与 `demo_epoch`（整数），且仍必须带 `content_version`；schema 中三者设为默认 `None` 以便由 service 统一返回业务 400 而非 422。缺少任一、版本过期、轮次不符（重置后旧轮次）、段实例不匹配（id 复用）、段已撤销/合并、或纸面不可打印均返回 400。
   - `GET /api/leaves/{id}/note` 响应新增 `segment_id`、`segment_uid`、`demo_epoch`；`segment_view`（`/api/leaves` 行）与 `print_queue` 行新增 `segment_uid`、`demo_epoch`。旧调用方必须更新（本轮已同步前端与 pytest；Codex 的外部脚本若直接 POST 单张确认需从 `/note` 预览响应取这三项）。
2. **批量建批 `POST /api/leaves/print-batch`**：
   - 响应 `pages` 是唯一权威固化分页清单（每页 `{page, result, notes}`，`notes` 元素含 `id/segment_id/code/content_version/segment_uid/demo_epoch/payload`），`payload` 为纯纸面快照。
   - 新增/并列返回 `excluded`（内容与 `skipped` 相同：`{segment_id, code, problems, reason}`）以及 `page_count`、`total_notes`。全部无效或空选择返回 400（不建批）。
   - 前端收到批次后不再按 `invalidNotes` 过滤重排（通过 `PrintJob.notePages` 直接按 `batch.pages` 渲染）。表格中心 `10 号` 非批次打印入口仍沿用原“仅拦该条并提示”的逻辑，本轮未改变其业务规则。
3. **批次确认 `POST /api/leaves/print-batch/{id}/confirm`**：
   - 请求仍为 `results` + `confirm_token` + `operator`；响应新增最新 `pages` 与 `status`。同批同页并发重复确认返回 200、`applied=[]`、`already_confirmed` 含该页（幂等）。空令牌的 0007 及更早历史遗留批次不可确认（400）。
4. **退费与配置校验状态码**：
   - `PUT /api/settings/month-config` 布尔/数字字符串/浮点/负数整数分或工作日等类型错误返回 **422**；业务约束（如非法分档、晚托未明确核零的 0 次/空值、超工作日、工作日 0 核定、园历冲突核定）返回 **400**。
   - `POST /api/afterschool/assess` 的 `count` 正整数且 `zero_confirmed` 默认 False 的既有调用完全兼容；只有 `count=0` 且未明确核零或 `count=None` 未核零变为 400。
5. **病缺接口**：
   - `/api/sickness` 与 `/api/reports/11` 对缺一端/非法/倒置区间统一 **400**，`month` 查询不变。
   - `POST /api/sickness/event/{id}/return`：纯已更正事件 **400**；混合事件 **200** 但只结束跟进中行；全部已返园 **200** 幂等（`rows:0, already_returned:true`）。`/api/sickness` 行新增 `in_formal_report` 布尔值。已返园历史行仍保留在 11 号历史表（遵循 `docs/illness-follow-up.md` 第 58 行）。
6. **多人演示模式请求头约定**：
   - `YJM_VISITOR_MODE=1` 时所有依赖 `get_db` 的接口（包括 `GET /api/meta` 与 `POST /api/demo/reset`）必须带合法 `X-YJM-Visitor`（1–64 位字母/数字/下划线/短横线），缺失/空/非法一律 **400**（detail 含“演示空间初始化失败或缺少有效访客标识”），初始化失败 **503**；无头探测接口现在只剩 `/api/health`。前端正常请求（包括 meta）均携带访客头，不受影响。单人模式忽略访客头。

### 4. 数据库结构变化（仅新增 0008，不动 0001–0007）

- `0008_leave_segment_uid_and_page_claims.py`（`revision="0008"`, `down_revision="0007"`）：
  1. `leave_segments` 新增可空列 `segment_uid VARCHAR(36)`，升级时为每条现有段生成唯一 UUID 回填，并建唯一索引 `uq_leave_segments_segment_uid`（ORM 新段默认生成 UUID；`0008` 升级不改变旧段任何原有列值）。
  2. 新建表 `print_batch_page_confirmations`：`id` 主键、`batch_id`（FK 到 `print_batches.id`）、`page`、`result`、`operator`、`created_at`，唯一约束 `uq_print_batch_page_result(batch_id, page, result)` 与普通 `batch_id` 索引。
- **未改动旧批次字段**：旧 `print_batches` 的 `confirm_token`、`demo_epoch`、`pages_json` 原值保持不变；`0008` 前的空令牌旧批次保留可查但拒绝确认。
- **使用既有 `audit_logs` 的内部基准记录**：`log_refund_diffs` 将“最近有效金额基准”快照写入既有 `audit_logs`（`entity="refund_baseline"`, `action="退费最近有效金额基准"`，`entity_id` 为月份），不新增列、不改表结构；`_mentions_month` 不会把它带入 `/api/attendance/audit` 业务列表，演示数据重置时随 `audit_logs` 一起清空。

### 5. 必须由 Codex 继续复审的事项（建议重点）

1. **`refund_baseline` 写入 `audit_logs` 的取舍**：为避免新增表/列，R10-03 最近有效金额基准复用了 `audit_logs`（内部快照行）。请 Codex 审查：主系统迁移或审计导出时是否应把 `entity="refund_baseline"` 归为内部状态而非教师业务审计事件，以及初始有效种子值未产生流水时的快照时点是否覆盖所有入口（当前在所有走 `log_refund_diffs` 的路径生效；绕过服务层直接改库的旧库数据无快照时回退到最后一条 `refund_adjustments` 或首次 0 基数）。
2. **R10-05 冲突拦截与 `test_round7` 既有转班规则的边界**：已确认考勤发生在生效日当天/之后、或假段延伸到生效日之后时返回 400；但未确认草稿日当天的计划/例外允许设离园生效日（如丙未确认 9/25 草稿设离园 9/25 返回 200），保存后靠 `child_valid_on` 在考勤、06、07、08、11 统一排除（保留了 `test_round7` 转班用例的 200 预期）。请 Codex 确认该“草稿冲突保留记录但统计排除”口径是否满足最终交接标准。
3. **页确认认领表的状态回收**：`confirm_print_batch` 在同页先失败后成功、成功后重复确认/迟到失败、或插入认领后发现已成功时撤回多余认领行的逻辑，建议在 Codex 侧再做一轮更高并发压力与故障注入审查（本轮已通过测试栅栏与真实 uvicorn 多轮并发）。
4. **旧前端缓存兼容性**：本轮给单张确认新增必填绑定参数并改多人无头行为；若浏览器仍缓存旧版 JS，单张确认会被 400 拒绝（安全拒绝，不会错写），刷新到新版 dist 即恢复。

### 6. 仍然存在的限制与未验证环境（如实记录，不冒称已验）

- **存储不可用时的刷新取舍**：浏览器 `localStorage` 完全不可用时，前端退回标签页内存访客 ID——同一标签页会话内所有请求带同一访客头、重置只影响自己的访客空间、绝不碰主库；若整页刷新且存储仍不可用，会生成新的内存访客 ID（进入新的独立演示空间，旧内存空间不再被该标签页引用，主库仍安全）。多人模式访客标识本身不做身份鉴权（沿用演示用途定位，不做正式账号权限）。
- **时序模拟范围**：浏览器乱序/迟到/失败测试使用 CDP Fetch 挂起与放行真实请求；其中 R10-01 场景 3 的“迟到的第一次 9 月响应”与设置同月第二次 9 月的“11 元”响应使用了 `Fetch.fulfillRequest` 合成载荷（目的是给旧响应一个可辨识的错误值以证明其被丢弃），已在各 JSON 与报告中标明；保存落库和最终 9/11 月记录核对均为真实后端与真实 SQLite。
- **表单输入方式**：按钮、下拉选项、日历日期格子、radio、开关均为 CDP 坐标真实鼠标点击；数字/文本输入框值通过原生 setter + `input/change` 事件写入（与第九轮相同，未冒称逐键键盘敲击）；A0 续假日期在日历面板真实点击完成，无接口兜底。
- **打印验证边界**：PDF 均为本机无头 Chrome 生成的临时 PDF，并核对了页数、纸张横向/纵向和逐页真实抽取文字；未连接实体打印机、未做 Windows 打印后台联调。07 九行 8+1 为任务要求的构造样例（正常业务 07 为 3 行）。
- **旧库升级验证边界**：按任务要求仅在本机全新合成 0005/0006/0007 库与临时副本上测试（未在真实园所生产库、线上存储或 AI Center 环境测试升级，未部署）。
- **其余约定范围外未验项**：未测完全断外网环境下 npm/uv 首次安装（验证时构建只用本机已安装依赖，运行时断外网访问已拦截验证）、真实多机并发、真实财务出账/银行联调、家长通知或真实 AI 调用；主系统 `kindergarten-manager-next` 的代码/数据迁移未开展。

### 7. 复验方法（供 Codex 直接重跑）

```powershell
# 一键全量（自启自停所有隔离服务与浏览器，自动断外网统计）
.\youjian-mingtian\backend\.venv\Scripts\python.exe -X utf8 `
  .\youjian-mingtian\scripts\round10\run_all.py

# 单独重跑后端全量
Push-Location .\youjian-mingtian\backend
.\.venv\Scripts\python.exe -X utf8 -m pytest -q -p no:cacheprovider --disable-warnings
Pop-Location

# 单独重跑前端类型检查与构建
Push-Location .\youjian-mingtian\frontend
npm.cmd run typecheck
npm.cmd run build
Pop-Location
```
