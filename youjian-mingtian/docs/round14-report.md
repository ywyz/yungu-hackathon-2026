# 《幼见明天》第十四轮业务逻辑修复报告

- 仓库：`C:\Users\yw980\code\hackthon`，应用目录：`youjian-mingtian/`
- Git HEAD：`069e37412215f3b0a017179250fe9d6313c83052`（未 `git add`、未 commit / push / merge / deploy）
- 范围：严格只做复审清单指定的四组业务错误修复；未新增页面、模块、菜单、业务接口、技术依赖或业务规则；未改迁移链、`db_migrate.py`、建库与演示重置规则；未做系统接入；未改前十三轮未提交成果。
- 证据目录：`youjian-mingtian/docs/round14-evidence/`；门禁汇总：`final-gates-summary.json`。
- 默认库保护：`backend/data/classroom.db` 修前修后 SHA-256 均为 `3F501784229F4D1667C115B767B04FDDF51F043EDF0E23E74DB66F3FBDBAFF05`，大小 `110592` 字节、mtime 未变。全部测试、复现与浏览器验证均使用独立临时新库、虚构数据、自启临时端口服务（结束后仅终止本次启动的进程），未使用实体打印机。

## 1. 修改文件清单（本轮实际改动）

### 业务源码（6 个文件）
1. `backend/app/classroom/services/leave_service.py`
   - `_orig_merge_members`（L205）、`_restore_reopened_calendar_merges`（L231）、`reconcile_full_segments_for_calendar`（L294）：园历归并记录原始组成段身份与原始起止（存入既有 `audit_logs` 表，entity=`leave_calendar_merge`，不新增列/迁移）；桥接休园日重新成为工作日时恢复原组成段为独立有效段；归并循环禁止跨过其它假别的有效请假段包络。
2. `backend/app/classroom/services/refund_service.py`
   - L263、L351、L357：`compute` 增加 `flag_exited_assessment`（已有有效晚托核定但幼儿因 `afterschool_paid` 或 `afterschool_enrolled` 关闭退出当前 09 清单），并入既有 `total_pending` / `finalizable` 判定。
3. `backend/app/classroom/services/sickness_service.py`
   - `ensure_followups`（L147、L179）：新增内部参数 `explicit_reason=False`；教师主动提交的非空原因在无申请行上更新原行原因，自动确认/重算（默认 `False`）继续保留原原因。
   - `event_return`（L496 起）：事务内先按 `followup_id`（可选）与 `date` 核实老师点击的原登记行是否属于本事件/本幼儿且当前仍具有效病缺事实，再只结束同事件内当前仍有效的跟进中行；同事件休园历史行不再否决有效行，也不再被误写。
4. `backend/app/classroom/services/attendance_service.py`
   - L134：无申请病缺的「登记例外」调用 `ensure_followups(..., explicit_reason=True)`；`_ensure_confirmed_day_followups`（重复确认考勤路径）不传该标记，保留已有原因。
5. `backend/app/classroom/schemas/requests.py`
   - `EventReturnIn`（L89–95）：在既有返园接口请求体上增加可选字段 `followup_id: int | None = None`、`date: str = ""`（未新增接口）。
6. `frontend/src/classroom/views/SicknessView.vue`
   - L358–361：`confirmReturn` 提交返园时同步携带 `followup_id: row.id, date: row.date`，与 `child_id`、`demo_epoch` 一起绑定弹窗打开时的原登记行。
   - `frontend/dist` 已按 `npm run build` 正常重建。

### 测试与验证脚本（非业务接口）
- `backend/tests/test_round14_business.py`：新增 10 项后端回归测试。
- `backend/tests/test_round13_business.py`：**仅**按提示词要求修正 `test_r13_1_restore_calendar_recomputes_and_keeps_history` 原 L168–178 的错误预期：4000 分改为 2000 分，并补充 9/4 已确认全天在园（`present/present/full_present`）、两段 `[9/2–9/3]` 与 `[9/7–9/8]`、07 计退 `[9/3]` 与 `[9/8]`、10 两张 `2` 天假条、流水净额 2000 分断言（原重复保存不新增流水断言继续保留）。其余既有断言零改动、零删除、零跳过。
- `scripts/round14/run_r13_browser_regression.py`：原样复用 R13 Chrome 脚本，仅将输出重定向至 `round14-evidence/r13-browser/`，不覆盖 R13 原证据。
- `scripts/round14/verify_round14_browser.py`：本轮四组反例的真实 Chrome 鼠标坐标点击验证。
- `scripts/round14/verify_reaudit13_values.py`：复跑**未修改**的 `docs/reaudit-round13/check.py`，并对输出金额、日期、记录和状态逐项断言。
- `docs/reaudit-round13/` 原复审材料零改动。

## 2. 逐组根因、修前修后实测结果

### 问题一：园历恢复后的请假段及伙食退费错误
- **根因**：
  1. R13 `reconcile_full_segments_for_calendar` 归并时直接修改首段 `start_date/end_date` 包络并把后段置 `active=False, merged_into=首段`，未记录原组成段边界；9/4 恢复为工作日时只按扩大后的 `[9/2–9/8]` 包络重算，把已在园 9/4 也包进请假段，导致计退 4 天 4000 分。
  2. `spans_connected` 只看首尾相邻工作日；当 9/4 与 9/7 同时改休时，两段事假 `[9/2–9/3]`、`[9/8–9/9]` 被跨过中间的病假段 `[9/4–9/7]` 归并成 `[9/2–9/9]`，恢复工作日后与病假段重叠，9/7 被两段重复计退（6 天 6000 分）。
- **修复方式（结构层重算，非最终金额/日期简单去重）**：
  - 归并时把各原始组成段 `{id, code, start, end}` 写入 `audit_logs` 归并成分快照；段行本身不删除、原编号与打印记录保留。
  - 归并循环增加异类假段保护：两段之间若存在其它假别的有效全天段包络，不做跨假别包络归并。
  - 每次园历调整先执行恢复检查：若某园历归并段的原始组成段之外的「桥接工作日」已重新成为工作日（如 9/4 恢复），把仍挂在该归并下的原段行恢复为各自原始起止与 `active=True, merged_into=""`，随后再按当前园历对仍被休园桥接的部分正常归并。重开的原段单次升版（已印则转 `reprint_needed`），首段包络缩小由 `bump_changed_calendar_notes` 统一升版一次，差额由 `update_calendar_day` 外层按 before/after 净额记账。
- **实测对比**（`docs/reaudit-round13/check.py` 修前 JSON 与修后实测）：
  - `two_leaves`（先确认 9/4 出勤的两段事假）：
    - 修前恢复后：9/4 在园却仍进计退，`07` 一段 dates `[3,4,7,8]`，`08` 4 天 4000 分，`10` 一张 5 天假条（9/2–9/8），流水净额 `4000`。
    - 修后恢复后：9/4 `[true,"present","present","full_present"]`；两段有效段 `[9/2–9/3]`、`[9/7–9/8]`；`07` 两行 dates `[9/3]`、`[9/8]`；`08` 2 天 `2000` 分（dates `[9/3, 9/8]`）；`10` 两张各 `"2"` 天假条（`9月2日至9月3日`、`9月7日至9月8日`）；流水净额 `2000`。改休中间态保持 3 天 `3000` 分正确结果。
  - `explicit_return`（先请 9/2–8 再更正恢复 9/4）：修后 `restored` 与 `two_leaves.restored` 完全一致（计退 9/3、9/8，2000 分，两张 2 天假条，净流水 2000）。
  - `different_types`（事 2–3 / 病 4–7 / 事 8–9，4、7 依次改休再依次恢复确认）：
    - 修后恢复后：`07` 三段分别为 `LS-0006 [9/3]`、`LS-0007 [9/7]`、`LS-0008 [9/9]`；`08` 3 天 `3000` 分（`[9/3, 9/7, 9/9]`，无重复日期）；`10` 三张各 `"2"` 天假条；`hold=false`、`pending=[]`、流水净额 `3000`。
  - 重复保存园历、重复确认 9/4 均不新增调整流水、不重复升版；补打测试确认 LS-0006 原打印历史完整保留。

### 问题二：晚托资格变化后错误定案
- **根因**：`afterschool_participants` 把未缴费/未报名幼儿排除在 09 清单外，`child_summary` 对其晚托置 `None`（暂不计入，基准保留、无冲销流水），但定案兜底只检查班籍区间失交集（`stranded_roster_assessment`），漏掉了开关关闭导致的退出，导致 `total_pending=false, finalizable=true`。
- **修复方式**：仅在 `refund_service.compute` 中把「存在有效核定且当前 `afterschool_enrolled=False` 或 `afterschool_paid=False`」纳入既有 `total_pending` 与 `finalizable=False` 条件。不删核定、不删流水、不写虚构冲销、不把不可算当 0 元，也不拦截名册开关保存（HTTP 仍 200）。未改晚托公式。
- **实测对比**：
  - 修前：关闭 K04 缴费或报名后 09 总额从 20000 降至 `10000`，但 `total_pending=false, finalizable=true`。
  - 修后：关闭任一开关后（API 与名册 UI 真实鼠标点击均验证）`http=200`、`total_cents=10000`（暂不计入保留）、`total_pending=true`、`finalizable=false`、`attendance_pending=false`，两笔各 `10000` 分原流水原样保留、无新增流水。
  - 恢复缴费或报名资格后：`total_cents` 回到 `20000`、`total_pending=false`、`finalizable=true`，流水仍只有原 `[K03 +10000, K04 +10000]` 两笔，不重复产生流水；数据库两条核定记录均保留。第十二轮缴费切换/价格调整/差额基准测试（`test_r12_08_late_fee_paid_toggle_preserves_baseline_and_logs_full_2105_diff` 等）全量通过。

### 问题三：病缺返园确认的有效性判断
- **根因**：`event_return` 原先未绑定点击的原登记行，且对事件内所有非 corrected/非 returned 行逐一要求 `_row_formal_facts`，导致同事件休园历史行否决有效行；而已更正失效的原行被排除后，旧请求仍继续写同事件剩余有效行。
- **修复方式**：
  - 前端返园请求携带 `followup_id` 与 `date`；后端在写事务内核对事件存在、幼儿归属、轮次、原行属于本事件、日期一致及原行 `_row_formal_facts`（工作日、班籍内、非 corrected、考勤仍有病缺）。
  - 原行无效（已更正/休园/无实际病缺）：返回 400 且零写入；原行已 `returned`：幂等返回 `already_returned` 不重复写审计。原行有效：只更新同事件内仍具有效病缺事实的 `tracking` 行并写 `_MANUAL_RETURN_ENTITY` 审计，休园历史行保持原状态与历史，联系记录不动。
  - 未携带 `followup_id` 的旧式脚本请求保留兼容：普通事件只更新有效病缺行；整组无有效事实拒绝；若事件含「已无实际病缺的 corrected 行」则视为有歧义旧操作拒绝（因此未修改的原 `check.py` 也能直接得到正确结果）。
- **实测对比**：
  - 场景一（23–25 病假，24 改休）：修前从 9/25 有效行点击返园 HTTP 400，K01 仍滞留待联系。修后**未接通与已接通两种**均 HTTP `200`：`11` 号表 9/23、9/25 两行均为 `returned`，9/24 休园行在模块历史中保留且 `in_formal_report=false`、原状态不变，K01 从待联系名单移除（概览/11/病缺统计口径一致），联系历史保留（已接通为 1 条、未接通为 0 条）；重复提交不新增人工返园审计。整段全部改休无有效病缺事实时仍 400 零写入。
  - 场景二（仅 24 病假 → 打开弹窗 → 延至 25 并把 24 更正出勤）：修前旧弹窗提交 HTTP `200` 把 9/25 改为 `returned`，K01 从待联系消失。修后旧弹窗（携带原行 `followup_id`）及原 `check.py` 裸请求均返回 HTTP `400`，9/25 保持 `tracking`、K01 仍在待联系名单、无新审计写入；刷新后对 9/25 有效行重新操作返回 HTTP `200`，9/25 变为 `returned`、K01 移出待联系。
  - 跨事件旧事件号拒绝、演示轮次校验、人工返园边界、更正行不可返园保护等 R10–R13 测试全部保留并通过。

### 问题四：主动更正病缺原因无法保存
- **根因**：R13 为保留 `NEW` 让既有无申请行在 `ensure_followups` 中非重开分支完全不更新 `reason`，把教师从「登记例外」主动填写的新原因与自动重确认一视同仁地忽略。
- **修复方式**：给 `ensure_followups` 增加内部参数 `explicit_reason`；`register_exception`（教师表单提交）传 `True`，非空原因更新原行 `reason`（`segment_code` 保持空、不建段、不造假条、同行更新不丢联系历史）；重复确认考勤/自动补齐路径保持 `False` 保留原因。留空提交不覆盖为撤销假条旧原因。
- **实测对比**：
  - `reason_FIRST`：修前保存结果为 `[['FIRST',200,['FIRST']], ['REVISED',200,['FIRST']]]`，重确认 `['FIRST']`；修后为 `[['FIRST',200,['FIRST']], ['REVISED',200,['REVISED']]]`，重确认 `['REVISED']`。病缺追踪页 DOM、跟进接口与 `11` 号表均显示 `REVISED`。
  - `reason_empty`：首次留空显示默认 `因病缺勤`，第二次提交 `REVISED` 后变为 `['REVISED']`，重确认仍为 `['REVISED']`。
  - 同行更新：跟进记录行数保持 1、10 号表无新增假条、已做电访的联系历史 `contact_count=1` 保留；撤销 `OLD-REVOKED` 假条后留空登记不继承旧原因，再补填新原因正常保存。

## 3. 测试与验证门禁结果

1. **修前红测**（`round14-evidence/pre-fix/pytest-red.txt`）：
   - 命令：`pytest -p no:cacheprovider --tb=short -q tests/test_round14_business.py tests/test_round13_business.py`
   - 结果：**11 failed, 17 passed**——新增 10 项 R14 测试全部因对应业务错误失败，加上 R13 已修正断言按 `4000 != 2000` 失败；业务反例先行复现成立。
   - 独立 `check.py` 修前实测 JSON 用值断言核对（`verify_reaudit13_values.py` 对 before JSON 复算）：共 **24 条**业务数值/日期/状态断言失败（尽管脚本退出码为 0）。
2. **修后完整后端 pytest**：
   - 命令（工作目录 `backend`）：`.\.venv\Scripts\python.exe -B -X utf8 -m pytest -p no:cacheprovider --tb=short -q`
   - 结果：**262 passed, 82 warnings in 190.91s**，exit code 0（日志 `round14-evidence/pytest-full.log`）。原 252 项全部保留并 100% 通过（仅按指令改 R13 指定断言），新增 10 项全部通过；警告为既有 Starlette/Alembic 弃用告警。未删除、未跳过任何测试。
3. **前端 TypeScript 类型检查与生产构建**（工作目录 `frontend`）：
   - `npm.cmd run typecheck`（`vue-tsc --noEmit`）：**exit 0**（`npm-typecheck.log`）。
   - `npm.cmd run build`：**exit 0**，vite 构建成功（`npm-build.log`，`dist` 已更新并供浏览器脚本实测加载）。
4. **原第十三轮浏览器回归**（`scripts/round14/run_r13_browser_regression.py`）：**5/5 PASS，`all_ok=true`**（`r13-browser/round13-browser-checks.json`、截图及 `r13-browser-run.log`）：
   - `r13_6_stale_batch_stops_no_window_print_no_silent_replace` PASS
   - `r13_6_rebuilt_batch_prints_latest_15_days` PASS
   - `r13_6_legal_print_history_preserved_and_reprint_ok` PASS
   - `r13_1_meal_08_print_layer_30yuan_dates` PASS
   - `r13_5_closed_midday_ui_rows_and_pending_consistent` PASS
5. **本轮四组新增业务反例**：后端 10 项测试全 PASS；独立复现值断言 24 条修前失败 → **修后 0 失败，`post_fix_business_ok=true`**（`reaudit13-value-check-summary.json`，脚本 exit 0 且所有数值人工/程序双重核对）。
6. **实际浏览器操作验证**（`scripts/round14/verify_round14_browser.py`，真实 CDP 鼠标坐标点击 + 真实确认弹窗/表单输入，`window.print` 拦截不触打印机）：**6/6 PASS，`all_ok=true`**（`r14-browser/round14-browser-checks.json` 及 4 张现场截图）：
   - `r14_1_ui_print_layers_07_08_10_restored_20yuan_two_notes`：PASS（07/08/10 打印层 DOM 显示 20 元与对应两段/两张 2 天假条，无 9/4）
   - `r14_2_roster_ui_toggle_afterschool_pending_and_restore_no_dup_ledger`：PASS（名册 UI 点击「编辑→晚托缴费开关→保存」两轮真实操作）
   - `r14_3_ui_click_valid_row_return_with_closed_sibling_uncontacted`：PASS
   - `r14_3_ui_click_valid_row_return_with_closed_sibling_contacted`：PASS
   - `r14_3_ui_stale_dialog_rejected_then_fresh_row_return_ok`：PASS（真实打开 9/24 弹窗、另一窗口更正后点旧弹窗「确认返园」，页面显示零写入拒绝提示且 9/25 仍跟进中；随后点击 9/25「返园→确认返园」成功）
   - `r14_4_ui_exception_reason_first_revised_reconfirm_and_blank_fill`：PASS（每日考勤 UI「登记例外→填原因→保存例外」真实输入保存 FIRST、REVISED 及 K02 留空补填，病缺追踪页 DOM 与 11 号表同步）
7. **独立复现脚本修后结果核对**：未修改 `docs/reaudit-round13/check.py` 本身，`verify_reaudit13_values.py` 直接运行该原脚本并断言全部关键值，`post_fix_business_ok=true`（exit 0）。

## 4. 未验证事项与边界说明（如实单列）

- **清单外问题**：本轮未接收、未修复清单外业务缺陷；若后续独立复审发现其它反例，留待下一轮清单处理。前端病缺模块列表中休园日原行继续显示原 `tracking` 状态（`in_formal_report=false`，不进 11 号表与待联系统计）为项目既有历史保留口径，本轮按要求保留未改。
- **接口参数兼容边界**：`POST /api/sickness/event/{event_id}/return` 端点未变，`followup_id`/`date` 为可选新增请求字段；前端已全量携带。外部若绕过页面发送不带 `followup_id` 且目标事件含「已无实际病缺的已更正行」的旧式请求，会被作为有歧义旧操作拒绝（400），需按当前有效行重新发起——这是防止场景二旧操作误写的刻意保护。
- **未做的验证**：
  1. 未使用实体打印机出纸（打印验证止于打印层 DOM 文本与 `window.print` 调用拦截）。
  2. 未重新跑完整 `scripts/start.bat` 一键启动与长时间驻留服务验收，未做生产部署或外部域名验证；所有浏览器验证服务均已在脚本 `finally` 中停止，无残留测试进程。
  3. 未逐页重跑 R10/R11/R12 的全套历史浏览器脚本（不在本轮要求清单内）；其对应后端与财务/病缺回归已包含在全量 262 项 pytest 中并全部通过。
  4. 未涉及 `kindergarten-manager-next` 系统接入或联调；未触碰真实业务数据库与真实档案。
