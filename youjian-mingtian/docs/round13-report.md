# 第十三轮（业务逻辑最终收尾）修复报告

- 仓库：`C:\Users\yw980\code\hackthon`，应用目录：`youjian-mingtian/`
- Git HEAD：`069e37412215f3b0a017179250fe9d6313c83052`（未 `git add`、未 commit/push/merge/deploy）
- 范围：仅做用户指定 6 项业务逻辑修复；未新增功能/页面/菜单/业务接口/依赖，未改建库与迁移逻辑（`db_migrate.py`、`migrations/`、`db.py` 在第十三轮相对第十二轮结束态均零改动），未改演示数据重置/序号复用规则或 `demo_service.py`，未改既有测试文件与断言，未动 `kindergarten-manager-next`、真实库 `backend/data/classroom.db`（SHA-256、大小、mtime 修前修后完全一致）或外部打印机。
- 证据目录：`youjian-mingtian/docs/round13-evidence/`；R13 前源码备份与完整 R13 diff：`docs/round13-evidence/round13-source-diff.patch`、`round13-changed-files.json`。

## 1. 原问题与根因

1. **R13-1 伙食按先后顺序产生差异（假包络未重算 + 打印页冻结版本未随班改刷新）**
   - `finance_service.update_calendar_day` 只改 `CalendarDay` 和升纸面版本，未重算“跨休园归并”的同假别全天连续段：先设休园后请假时两段保持独立 `[9/2–9/3]`、`[9/7–9/9]`，先请假后设休园时两段归并为一段 `LS-0006 [9/2–9/9]`（休园日不计工作日），导致 `07/08/10` 可退天数（2 天 20 元 vs 3 天 30 元）与假条张数（2 张 vs 1 张）随操作顺序不同。
   - 版本又未与纸面内容变更严格同步，退费差额也可能跨次写入旧段或漏算净差。
2. **R13-2 晚托资格/账表不一致**
   - `refund_service.afterschool_month_eligible` 未对“有效班籍区间与核算月交集非空”做严格判定：11 月已离园/未来班籍（`roster_days=0`）幼儿 K05 仍被 04 号表判为“已缴费未核定”（`codes=['K03','K04','K05']`）；在月内离园核定完成后把出园日期或班籍追溯改到核算月前（`retroactive`），重算时 `04` 金额从 20000 掉到 10000，但旧流水仍留 K04 +10000、也无任何标记拦截，出现账表不一致与假 `finalizable=true`。
3. **R13-3 未来离园幼儿按当前状态被拒登记异常/请假**
   - `attendance_service.register_exception` 用 `child.status != 'active'` 一刀切拒绝非 active 幼儿；未来 12/1 才离园的幼儿在 9 月发生日时实际仍在园（`basic.child_valid_on(child, d)` 为真），却被错误拒绝（`exception_http=400`）。转班同理。
4. **R13-4 返园后再次病缺，旧事件返园误改新事件**
   - `sickness_service` 事件编号仅按当前现存最大 `id+1` 生成：9/23 事件（id=6）经病假段归并后只剩 1 行，再次 9/24 留空桥接生成新段、再实际返园后，10/9 新事件复用了编号 `6`（`before.rows[0].event_id=6`），用旧 `event_id=6` 调返园返回 **HTTP 200** 并把 10/9 改成 `returned`。
   - 休园日成为该幼儿唯一病缺事实日时，旧非桥接状态标记/历史 `returned` 仍会让返园接口返回 **HTTP 200** 并误标 `returned`；恢复 9/25 为工作日后行仍是 `returned` 而 `connected=false`（`restored.status='returned'`，`pending` 漏了 K03）。
5. **R13-5 连续病缺重算与联系原因被破坏**
   - 园历休园/恢复与段重算时，`reconcile_child_followups` 对重映射后的行未完整保留同事件连续性：`workday_after` 23 与 25 分成不同 `event_id`（16 与 17），25 的 `connected` 变 `false`，待联系名单错误包含 K01（`pending=['K01','K02','K03']`）。
   - 同一事件内部分行被标 `returned`、部分仍是 `tracking`（`automatic` 两行状态 `tracking`/`returned` 混杂）。
   - 人工返园后再次保存园历（`manual_after`）把原人工合并段拆成新事件 `23,24`，`connected` 变 `false`。
   - 重新确认实际病缺（`repeat_confirm`）把原联系原因 `NEW` 覆盖成默认文案“因病缺勤”。
6. **R13-6 批量打印旧版本假条**
   - `LeaveView.vue` 的 `printBatch` 只检查段存在与 `active`，续假从 14 天改为 15 天后 `content_version` 已变化，旧批次仍用点击时的 `noteMap` 旧快照进入打印层并调起 `window.print`（Codex `stale_print` 中 `batch old ver print` 打出了“需请假14天（即9月7日至9月24日）”）。

## 2. 修改文件

第十三轮相对第十二轮结束态的精确变更（以 R13 前源码备份逐文件 diff 生成）：

**修改（7 个源文件）**
- `backend/app/classroom/routers/meta.py`（+11）：`update_child` 修改班籍/状态/入离园日时，若已有有效晚托核定按新班籍参数将失去核算月班籍交集，按冲突拒绝（HTTP 400，零写入）。
- `backend/app/classroom/services/attendance_service.py`（+7/-4）：`register_exception` 改为按发生日 `child_valid_on`（含生效入离园区间/状态有效日规则）判断班籍，不再按当前 `status != 'active'` 一刀切。
- `backend/app/classroom/services/leave_service.py`（+62）：新增 `reconcile_full_segments_for_calendar`：按园历重算段结构，同幼儿同假别活跃全天段满足 `spans_connected`（中间无开放工作日，含存在已离园/实际返园开放日的段不归并）时归并为一段（被并入原段 `active=False`、`merged_into` 留痕不删除）；段工作日口径统一为段包络 × 当前工作日（与 `_plan_statuses`、`working_days_in_range`、07/08/10 完全一致）。
- `backend/app/classroom/services/finance_service.py`（+7/-4）：`update_calendar_day` 记录受影响月份原 `compute` 快照；改园历后先 `reconcile_full_segments_for_calendar`，再 `bump_changed_calendar_notes` 按纸面指纹真实变化统一单次升版，随后复核 R12 预登记假条关联，最后对受影响月份统一 `log_refund_diffs` 记净差额。
- `backend/app/classroom/services/refund_service.py`（+32/-14）：`afterschool_month_eligible` 严格按班籍有效区间与核算月是否相交判定（覆盖非 active 无 exit_date 等边界，支持入参预检新班籍日期）；`compute` 增加防御性兜底：若发现追溯数据本身已存在失去班籍交集却带有效核定的悬空记录，则 `total_pending=True`、`finalizable=False`，不删核定、不删流水、不返新增响应字段。
- `backend/app/classroom/services/sickness_service.py`（+88/-41）：
  - 事件编号持久高水位 floor（记入 `audit_logs.after_json` 纯数字，不污染审计月份查询）：正常业务中事件编号一旦分配永不回退/复用，旧事件归并消失后新事件取得更大新号，旧 `event_id` 返园请求查无事件返回 400、零写入。
  - `reconcile_child_followups`：活跃集排除已更正、非当前工作日、班籍外或已无实际病缺事实的行；同事件人工行与同事件其它行保持同事件连接（`manual_ids` 集合内同 `event_id` 链接），按“是否所有行均处于返园之后”统一设置整段 `returned` 或整段 `tracking`（`returned` 事件内一致、原因保留）；非活跃闭园原行不改状态/event_id（历史保留、不进 11 号表与待联系名单）。
  - `refresh_return_status`：按非 corrected 事件统一标记非人工行 `returned`。
  - `ensure_followups`：仅当原非空 `segment_code` 失效或带段 reopen 时重写来源/原因；无申请段行重复确认时保留原人工填写原因（如 `NEW`）。
  - `event_return`：对 tracking 行检查正式有效病缺事实（`_row_formal_facts`），若唯一病缺日已闭园等无有效事实则 400 零写入、不写 manual audit；闭园恢复后重新走正常跟进/返园流程。
- `frontend/src/classroom/views/LeaveView.vue`（+17/-5）：`printBatch` 点击时重新请求批次内每个 `segment_id` 的最新 `/note`，与批次冻结的 `content_version` 比对，并检查 `segment_uid`、是否仍 `active`/`merged_into`/`days_count>0`/`printable`；任一不符（如续假 14→15 天导致版本变化）整批 `ElMessage.warning`（提示重新建立打印批次）并 `return`，不调 `requestPrint`/`window.print`、不改当前批次选择、不写入打印历史、不静默替换；重新建立批次后按最新 15 天内容正常打印并记合法打印历史。

**新增（测试与验证脚本，非业务接口）**
- `backend/tests/test_round13_business.py`：18 个回归用例。
- `scripts/round13/verify_round13_browser.py`：5 组真实 Chrome 页面鼠标点击验证脚本。

未修改：建库与迁移逻辑（`db_migrate.py`、`migrations/*`、`db.py` 的迁移部分）、演示重置防复用实现、`demo_service.py`、任何既有测试文件及断言、报告字段定义与既有 API 响应字段。

## 3. 修前结果（第十二轮结束后基线实测）

- Codex 独立复审脚本（输出存 `round13-evidence/pre-fix-replays/`，`replay.py` 与 `stale_print.py` 均 exit 0）：
  - `leave_first`：07 两段（9/3、9/8），08 `2 天 2000 分`，10 两张假条，流水净额 2000；`calendar_first`：07 一段（9/3、9/7、9/8），08 `3 天 3000 分`，10 一张假条 `4天 / 9月2日至9月8日`，流水净额 3000。
  - `empty` / `unknown`：K05 在 11 月无有效班籍（`roster_days=0`）仍进 `codes=['K03','K04','K05']`、04 表显示“已缴费未核定”，核定 `http=200`、总额从 10526 涨到 **20526**、多出 K05 +10000 流水。
  - `retroactive`：改 K04 离园日为 11/3 后 `http=200`，总额从 20000 变 **10000**、`codes=['K03']`，但流水仍是 `[['K03',10000],['K04',10000]]`，且 `finalizable=true`。
  - `future_exit`：`in_roster=true`，但异常登记 `exception_http=400`（请假 200）。
  - `reuse`：10/9 新事件复用 `event_id=6`，旧事件返园请求 `http=200` 并把 10/9 改为 `returned`。
  - `closed`：唯一病缺日闭园时 `in_form=false`，但返园 `http=200`；恢复 9/25 后行状态错为 `returned` 且 `pending` 只剩 `['K02']`。
  - `workday_after`：23、25 分裂成 event 16 与 17，25 `connected=false`，`pending=['K01','K02','K03']`；`workday_restored` 事件恢复为 16。
  - `automatic`：同 event 19 两行状态分别为 `tracking` 与 `returned`（不一致）。
  - `manual_before` vs `manual_after`：再次保存园历前 event 均 22 且 `connected=true`，保存后变成 event 22、23、24 且后两行 `connected=false`。
  - `repeat_confirm`：`['NEW', '因病缺勤']`（人工原因被覆盖）。
  - `stale_print.py`：`batch old ver print` 实际调用打印，输出含幼儿丁“需请假14天（即9月7日至9月24日）”旧版本内容。
- 修前 Chrome 真实鼠标点击检查（`pre-fix-replays/round13-browser-checks-before.json`）：5 项中 **3 FAIL / 2 PASS**（`r13_6_stale_batch_stops...`、`r13_1_meal_08...`、`r13_5_closed_midday...` 为 FAIL）。
- 修前 R13 新后端测试（`red-tests/pytest-r13-red.txt`）：18 项中 **14 failed, 4 passed**。

## 4. 修后结果（同一 Codex 脚本与 Chrome 脚本实测）

- Codex `replay.py`（`replay-after.json`）与 `stale_print.py`（`stale_print-after.txt`）修后复跑均 exit 0：
  - 顺序无关：`leave_first` 与 `calendar_first` 完全一致：07 单段 `LS-0006`（`['2026-09-03','2026-09-07','2026-09-08']`），08 `days=3, amount_cents=3000`，10 一张假条 `LS-0006`（`days_text='4'`，`9月2日至9月8日`），K01 伙食流水净额 `3000`。补测的 close→restore 场景也保证相同最终园历得到相同结果且净流水等于最终 4000 分。
  - 晚托：`empty`、`unknown` 对 K05 核定 `http=400` 零写入，总额保持 `10526`，`codes=['K03','K04']`，04 表为“当月无有效班籍”，K03/K04 原有合法记录 `finalizable=true`；`retroactive` 班籍追溯冲突 `http=400`，总额保持 `20000`，`codes=['K03','K04']` 与流水 `[['K03',10000],['K04',10000]]` 完全一致（如绕过接口直写库制造悬空核定，兜底逻辑强制 `finalizable=False` 且不删核定与流水）。
  - 未来离园发生日：`future_exit` 为 `in_roster=true, exception_http=200, leave_http=200`；转班生效日同理按发生日判定。
  - 旧事件与新事件隔离：`reuse` 中 10/9 新事件编号为 `8`（旧事件 6 不复用），带旧 event 的请求 `http=400` 且 10/9 保持 `tracking`。
  - 唯一病缺日闭园：`closed` 为 `in_form=false`，闭园期间返园 `http=400`，恢复工作日后行状态为 `tracking`、`pending=['K02','K03']`（正式核对有效事实后可正常返园）。
  - 园历调整连续性与统一状态：`workday_after` 23、25 同属 `event_id=18`、均 `connected=true`、`pending=['K02','K03']`；恢复 9/24 后三天同属事件 18；`automatic` 同事件两行均 `returned`；`manual_before` 与 `manual_after` 完全一致（event 均 `24`、全 `returned`、全 `connected=true`）；`repeat_confirm` 为 `['NEW', 'NEW']`。
  - 旧批次打印：`batch old ver print` 结果为 `[]`（未调 `window.print`、未打印任何内容）；真实 Chrome 中点击拦截后页面不静默替换批次，用户手动重新建立批次后打印出最新 **15 天**（9月7日至9月28日）内容，合法打印历史保留且支持正常补打。
- 修后真实 Chrome 脚本 5 项检查全部 PASS（`round13-browser-checks.json`）：
  - `r13_6_stale_batch_stops_no_window_print_no_silent_replace`：PASS
  - `r13_6_rebuilt_batch_prints_latest_15_days`：PASS
  - `r13_6_legal_print_history_preserved_and_reprint_ok`：PASS
  - `r13_1_meal_08_print_layer_30yuan_dates`：PASS（08 金额 30 元与打印层日期一致）
  - `r13_5_closed_midday_ui_rows_and_pending_consistent`：PASS（11 号表恰为 9/23、9/25 两行同事件且已接通，待联系人数为 2（幼儿乙、幼儿丙）不含幼儿甲；模块历史列表保留闭园原行展示且状态为“跟进中”——符合既有“历史行不进正式统计”规则）

## 5. 新增测试及结果

- 后端 `backend/tests/test_round13_business.py`：**18 项新增测试全部 PASS**（修前 14 failed / 4 passed，修后 18 passed，含于全量运行与单独复跑中，精确按用例前缀分布如下）：
  - `test_r13_1_*`（4 项）：先休园后请假与先请假后休园 07/08/10/流水精确一致（均 3 天 3000 分）；园历恢复后重算与历史保留、close→restore 净流水等于最终 4000 分；跨月连续请假与闭园合并每段只扣首日；中间实际返园后再次请假保持独立段不归并。
  - `test_r13_2_*`（4 项）：11 月无班籍与未知班籍状态 K05 不能核定晚托（400、零流水）；已有当月实际考勤归属依据的行按既有口径保留；追溯离园使历史核定失交集时拦截且账表流水保持一致；防御性直写库制造悬空核定时 `finalizable=False`、总额待核保护且不删除核定与流水。
  - `test_r13_3_*`（2 项）：未来离园幼儿发生日登记异常按发生日班籍判定；转班生效日按发生日判定班籍。
  - `test_r13_4_*`（3 项）：事件桥接归并后旧事件请求在新 10/9 事件后返回 400 不误改；唯一病缺日闭园返园 400 零写入且恢复后状态干净、正常返园可用；正常业务内退役事件编号永不复用。
  - `test_r13_5_*`（4 项）：闭园再开放保持事件连续与联系结果；同事件返园状态统一；人工返园重复保存园历幂等且返园后再次实际病缺另起新事件 `tracking`；重复确认保留联系原因且撤销重填不继承 `TEST-OLD`。
  - `test_r13_6_*`（1 项）：续假使版本与天数变化，旧批次保留原冻结快照内容（供前端打印前比对），最新假条为续假后版本与天数。
  - R13-6 点击拦截、不静默替换、重新建立批次打印最新 15 天与合法打印历史/补打共 3 组场景由下方真实 Chrome 脚本验证。
- 前端真实浏览器验证：`scripts/round13/verify_round13_browser.py` 使用 Chrome DevTools Protocol 真实鼠标点击（非接口直改触发），5 组全部 PASS，外部统计脚本请求在测试内拦截。

## 6. 全量后端 pytest

- 命令（工作目录 `youjian-mingtian/backend`）：`.\.venv\Scripts\python.exe -B -X utf8 -m pytest -p no:cacheprovider --tb=short -q`
- 最终结果（`docs/round13-evidence/pytest-final.txt`）：**252 passed, 82 warnings, exit code 0**（用时 156.87s）。
  - 原有 **234 项测试 100% 保留并全部通过**，既有测试文件零改动、无删除/跳过/弱化断言。
  - 新增第十三轮 **18 项**全部通过（`234 + 18 = 252`）。
  - 警告为 StarletteDeprecationWarning 与 Alembic `path_separator` DeprecationWarning 既有告警，与本轮无关。

## 7. 前端 typecheck 与 build

- 工作目录 `youjian-mingtian/frontend`：
  - `npm run typecheck`（`vue-tsc --noEmit`）：**exit 0，无错误**（日志 `npm-typecheck.log`）。
  - `npm run build`（`vue-tsc --noEmit && vite build`）：**exit 0，构建成功**（日志 `npm-build.log`，已更新 `frontend/dist` 供真实浏览器脚本加载最新产物）。
- 修后 Chrome 检查加载最新构建产物后 5/5 PASS（`round13-browser-checks.json`）。

## 8. 未验证/未通过项

- 本轮指定交付门槛（18 项新测试、原 234 项全量回归、typecheck、build、6 项对应 Codex 观测与真实 Chrome 检查）**全部通过，无未通过项**。
- 未验证项（本轮范围未做或未需要）：
  1. 未重新执行完整 `scripts/start.bat` 一键启动引导与长时间驻留验收（后端进程、测试库与前端产物均已在独立端口/临时库验证，未触碰用户运行中的服务）。
  2. 未使用实体打印机出纸；打印验证到浏览器打印层内容与 `window.print` 调用拦截/放行层面。
  3. 未做生产部署、外部域名或线上环境验证。
  4. 演示重置后同号复用按本轮明确要求未改（沿用第十二轮 `demo_epoch`/水位线保护）；R13 已覆盖的是正常业务操作链（不归并、不重置）下事件编号不复用。
  5. 清单外仅记录项：未做任何扩展清理；现有前端 `dist` 产物按 `npm run build` 正常更新，工作区保持未提交状态供审阅。
