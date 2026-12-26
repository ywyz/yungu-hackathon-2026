# 第八轮修复报告（复审 F1–F8、U1、S1–S3）

2026 年 12 月 26 日 ｜ 基线 `0f63359`（应用业务代码与 `83fdd4f` 相同）｜ 本轮未提交（等待用户指令），工作区保留全部修改

- 实际工作路径：`C:\Users\yw980\code\hackthon\youjian-mingtian`（未触碰 `backups`、`paper-trace`、`roadshow`、`kindergarten-manager-next`）
- 证据路径：`youjian-mingtian/docs/round8-evidence/`；浏览器/接口复跑脚本：`youjian-mingtian/scripts/round8/`
- 测试环境：临时库 `C:\Users\yw980\AppData\Local\Temp\qwenwork\yjm-round8\demo.db`（pytest 经 `YJM_DB_PATH` 独立临时库；Alembic 显式指定同一 URL）；本机隔离演示服务 `127.0.0.1:8317`（本轮自启自停，端口已释放）
- 全部虚构数据；未联系家长、未付款、未实体打印、未推送、未部署、未合并

## 一、改动清单

| 层 | 文件 | 内容 |
| --- | --- | --- |
| 后端规则 | `rules/refund_rules.py` | `match_care_tier` 返回 `full_month`（命中的是否全月档） |
| 后端服务 | `services/refund_service.py` | ①晚托超次（次数>工作日）金额置空、不入确定合计、`total_pending`/`finalizable` 覆盖金额未知与超次；②次数未核（金额未知）与账户待核区分；③保教费 `cannot_compute`（0 工作日）、全月档须核实整月实际不在园（`full_month_pending`）、`hold` 扩展为分档冲突∪园历不符∪不可计算∪全月待核；④伙食/保教/07 计退日按发生日班籍过滤；⑤流水增加规则依据（`RULE_BASIS`+规则版本） |
| 后端服务 | `services/finance_service.py` | ①月配置先校验后改动（`_validate_care_tiers` 分档结构/比例/天数）；②`update_calendar_day` 按受影响的所有月份快照与补流水（跨月段不再只看修改日所在月），返回 `affected_months`/`month_conflicts` |
| 后端服务 | `services/leave_service.py` | ①`_correct_change_type` 变更前收集可能归并的相邻段及全部月份；②撤销/恢复时已返园（`returned`）病缺行一并撤下；③`_sync_attendance`/`_correct_restore` 已有考勤记录的已确认日期不再因晚于聚焦日跳过；④`_reopen_corrected_followups`：撤销后重登病假按实际考勤重开 `corrected` 行并重挂有效段 |
| 后端服务 | `services/attendance_service.py` | 考勤例外登记（无申请依据病缺）记录保教费差额流水（与业务更新同事务，重复提交零新增） |
| 后端服务 | `services/report_service.py` | 06 增 `calendar_mismatch`/`calendar_conflict`/`cannot_compute`/`full_month_pending`；07 计退日按发生日班籍过滤；09 透传 `amount_unknown` |
| 后端路由 | `routers/meta.py` | 追溯设置离园/转班生效日期：生效日之后仍有考勤记录或请假段 → 400 并明确列出日期，阻止直接保存（不静默删历史） |
| 后端模型/迁移 | `models/finance.py`、`migrations/versions/0006_refund_adjustment_rule_basis.py` | `refund_adjustments.rule_basis`（String300，旧行空值不编造） |
| 后端校验 | `schemas/requests.py` | `MonthConfigIn` 四项金额/工作日 `Field(ge=0)`（负值 422；0 合法） |
| 前端 | `views/SettingsView.vue` | U1：删除 `el-select @change` 重复触发（仅 `watch(month)` 一处）；响应/表单绑定源月份 `formMonth`，迟到响应按所属月份丢弃；加载中/加载失败/月份不匹配禁保存（`canSave`）；F8 前端同步校验（负值/空值/档位关系） |
| 前端 | `views/RefundView.vue` | 06：园历冲突/不可计算/全月待核警示与「待核」金额；09：金额未知/超次待复核、`over_workdays` 标注、合计待核说明；流水表新增「规则依据」列 |
| 前端 | `views/TablesView.vue`、`utils/printJobs.ts` | 06/09 预览与打印（meta 备注行）显示园历冲突、不可计算、全月待核、超次与合计待核 |
| 前端 | `types/index.ts` | `CareRow`/`AfterschoolRow`/`AdjustmentRow`/`RefundData` 新字段 |
| 测试 | `backend/tests/test_round8.py` | 新增 18 项（含迁移 0006 升级验证） |
| 脚本 | `scripts/round8/` | `a0_replay.py`（A0 接口复跑）、`u1_browser_test.py`（CDP 真实点击+延迟响应）、`page_screenshots.py`、`tables_preview_test.py` |

## 二、分项结果（修前实测 → 修后实测）

### F1 晚托超次与收款待核阻断定案

- 修前实测（复现）：确认 9/25 → 丁核 19 次（19 天时 100 元）→ 丙账户已核、9/10 改休园、配置改 18 天后，丁仍退 105.56 元（10556 分）、合计 138.89 元（10556+3333）、`finalizable=true`，可定案。
- 修后实测（`test_f1_overlimit_count_blocks_finalize`）：丁保留原 19 次与核定备注（不封顶、不改 18 次）；丁 `amount_cents=null`、`assessment_conflicts=[{K04,19 次>18 天}]`；09 与 `/api/refunds` 均 `total_pending=true`、`finalizable=false`；丙（次数合法、账户已核）金额保留 33.33 元可算；确定合计 33.33 元。重新合法核定 18 次 → 冲突解除、丁 100 元、`total_pending=false`、`finalizable=true`；重复提交核定，晚托流水数不增（重复提交不重复记账）。
- 页面：`refund-afterschool.png`、`f1-afterschool-overlimit-pending.png`（丁「19（超次，待复核）」、金额列「超次待复核」、警示条与「合计待核（不出确定总额）」）；表格中心预览抽屉真实点击：`f1-tables-09-preview.png`（打印版式同数据的 meta 行见 `printJobs.ts`，typecheck+build 通过）。

### F2 11 月未核状态语义

- 修前实测（复现）：丙丁已报名已缴费、账户均已核、次数均未核 → 合计按 0 元且 `finalizable=true`（可定案）。
- 修后实测（`test_f2_unassessed_states_not_zero_finalize` 等 3 用例）：未核 → 金额未知（`amount_cents=null`）+ `total_pending=true`、`finalizable=false`；明确核零 → 确定零元；已核正数 5 次 → 23.81 元确定；输入超次 25 → 400 可读报错；配置 0 工作日 → 09/06 均 `cannot_compute=true`、金额全部置空、不做除法/不套全月档、`hold=true`；园历 21 vs 配置 20 → `calendar_conflict={21,20}`、合计待核；白天续假/改假别后丁晚托仍 14 次、无晚托流水（`test_f2_day_leave_does_not_change_afterschool`）。

### F3 园历与配置冲突：hold 与全月档

- 修前实测（复现）：园历 19 天、丁缺勤 14 天、配置改 14 天门槛 7/11 后，丁按全月 100% 退 572 元且 `hold=false`。
- 修后实测（`test_f3_calendar_config_conflict_blocks_full_month`）：`calendar_conflict={19,14}`、`hold=true`；丁行 `full_month_pending=true`、金额 `null`（页面显示「全月·100% 待核」与「待核」），`care.total_cents=0`；06 号表透传同状态（`f3-report06.json`）。23 天场景（`test_f3_finance_vs_generic_tier_conflict_23_workdays`）：11 月补两个工作日 → 园历 23 天，财务表 80% 档 19 天 vs 试算 18 天 → `tier_conflicts` 保留差异提示、`hold=true`、禁止自动定案。页面/预览：`f3-care-conflict-hold.png`、`f3-tables-06-preview.png`。
- 保留项：财务表与通用试算合理差异不被当格式错误（`tier_conflicts` 仅提示+hold）。

### F4 追溯离园班籍冲突

- 修前实测（复现）：确认 9/25 后追溯丁 9/10 生效离园 → 保存成功；个人缺勤 3 天，但 06 仍算 14 天退 286 元、08 仍按段退费、07 仍列到 9/24（生效日之后仍作有效计退日）。
- 修后实测（选项 A：阻止直接保存）：
  - `test_f4_retro_exit_conflict_rejected_with_dates`：PUT 丁 `exit_date=2026-09-10` → 400，明细列出「生效日期之后已有考勤记录：2026-09-11…」与冲突假段（LS-0003 至 9/24）；丁仍为在园、无生效日期，07/08 不变（16 人次/160 元），历史未动。
  - `test_f4_effective_exit_filters_all_refunds_by_roster`（模拟已核准/旧库的直接落库生效）：日视图 9/25 应到 3 人；个人出勤缺勤 3 天（9/7-9/9）；06 丁 3 天不足最低档 0 元；08 丁有效计退日仅 9/8、9/9（2 天 20 元）；07 丁该行仅列 9/8、9/9；考勤记录数 ≥19（历史不删）。
- 保留项：第七轮「入园前拒绝、离园前历史可查、缺生效日待核」测试全部原样通过（79 项原有测试未改）。

### F5 改假别归并补齐影响月份流水

- 修前实测（复现）：甲 10/30 病假、11/2 事假（各 0 元）；10/30 改事假归并后 11 月 0→10 元，但无 11 月流水（`_correct_change_type` 只快照本段月份）。
- 修后实测（`test_f5_change_type_merge_logs_november_meal`）：归并段 10/30-11/2、`refundable_days=["2026-11-02"]`（整段仅扣一次首日）；11 月有一笔 meal 流水 `before=0→after=1000（+10 元）`，含操作人「林老师」、原因「更正:改假别」、规则依据；10 月仍 0 元无流水。

### F6 园历调整跨月冲减流水

- 修前实测（复现）：跨月段 10/29-11/02 两月各退 10 元；10/29、10/30 改休园后两月均 0，但只补 10 月流水（11 月漏）。
- 修后实测（`test_f6_calendar_day_change_logs_both_months`）：两月均 0，各有一笔 `before=1000→after=0（−10 元）` 冲减流水（原因「园历调整」，含规则依据）；`update_calendar_day` 返回 `affected_months=["2026-10","2026-11"]`（跨月段所有归属月均快照比较，不再只看修改日所在月）。

### F7 考勤例外病缺流水（事务、幂等、不联动）

- 修前实测（复现）：确认 9/25 后从考勤例外给丁补全天病缺 → 保教费 286→457.60 元，但无差额流水（`register_exception` 未记流水）。
- 修后实测（`test_f7_exception_sick_logs_care_adjustment`）：care 流水 `before=28600→after=45760（+171.60 元）`，含幼儿/归属月/费用类型/前后值/差额/原因/操作人/规则依据；流水与业务更新同一事务（失败回滚，路由统一在 `get_db` 提交）；重复提交同一例外 → 流水仍 1 条；假段数不变（不补假条）、晚托仍 14 次 73.68 元（不联动）；病缺跟进照常生成。
- F5–F7 通用：流水字段完整（`category/child_id/month/before/after/diff/reason/detail/operator/rule_basis`），已办理记录保留原值与调整经过（流水只增不改写）。

### F8 月配置非法输入拒绝

- 修前实测（复现）：`meal_rate_cents=-1000` 返回 200，伙食费变 −160 元；非法类型/无效分档可落库。
- 修后实测（`test_f8_month_config_rejects_invalid_values`）：负费率/负工作日/负基数/负晚托费 → 422（Pydantic `ge=0`）；比例 1.5、比例 0、负天数、缺 `min_days`、空分档、非列表、比例非数字 → 400 可读中文报错；非法类型（"abc"、1.5）→ 422；原配置（1000 分/19 天）、金额（160 元）、流水（0 条）全部不变。合法 0 工作日放行且明确不可计算（09/06 `cannot_compute`、金额空、`hold=true`）。前端 `SettingsView` 同步校验（负值/空值/档位关系，`validateConfigForm`），`typecheck`/`build` 通过。

### U1 班级设置切月乱序（真实浏览器点击 + 可重复延迟响应）

- 修前实测（复现）：依次选 9→10→9 月、10 月响应最后到 → 表单被 10 月数据（18 天、9/14 门槛）覆盖且保存按钮可用 → 向 9 月提交 10 月数据（双重触发：`@change` + `watch`）。
- 修后实测（`scripts/round8/u1_browser_test.py`，CDP `Fetch` 拦截扣住 10 月响应 5 秒后放行，`Input.dispatchMouseEvent` 真实点击 el-select 选项）：
  - 表单仍为 9 月：工作日 19、门槛 10/15（`form_ok=true`）；
  - 点击保存捕获的实际请求体：`workdays=19、care_tiers=[{10},{15},{null}]`（`body_ok=true`，证据 `u1-settings-race.json`）；
  - 保存后重读两个月：9 月 19 天/10、15；10 月保持 18 天/9、14（`reread_ok=true`）；
  - 保存按钮在迟到响应后可用（与所选月份匹配，`button_ok=true`）；
  - 截图 `u1-settings-race.png`。
- 实现要点：仅 `watch(month)` 一处触发；请求与响应绑定发起月份，迟到/错月响应丢弃；`formMonth` 表单源月份；加载中/加载失败/月份不匹配禁保存。

### S1 撤销后重登病缺（corrected 行不得跳过）

- 修前实测（复现）：丙 LS-0005 撤销 → 重新登记 9/25 全天病假 → 确认当天：旧 `corrected` 行未重开，11 号表少丙（1 人 1 时段），考勤/段关联错误。
- 修后实测（`test_s1_revoke_then_reregister_sick_reopens_row`）：考勤全天病假；原有行复用（不重复生成，仍 1 行）重开为 `tracking` 且 `segment_code` 重挂新段；11 号表乙丙 2 人 3 个半天时段；待联系含丙（乙丙均在）；原历史保留。

### S2 已返园行撤销时正确撤下

- 修前实测（复现）：先确认丙的病缺事件已返园、再撤销 LS-0005 → 已返园行仍留在 11 号表。
- 修后实测（`test_s2_returned_rows_also_removed_on_revoke`）：丙两时段恢复出勤（present/present）；11 号表只余乙 1 人 1 个时段；丙行 `status=corrected`（撤下），联系历史仍可查（`contacts` 接口返回已接通记录）。

### S3 已确认的未来日期病假（不得因晚于聚焦日跳过）

- 修前实测（复现）：甲预登 10/9 病假 → 确认 10/9 → 撤假：考勤仍为病假（`_correct_restore` 跳过 `d > 聚焦日 9/25`）。
- 修后实测（`test_s3_future_sick_confirm_then_revoke`、`test_s3_future_sick_change_type_roundtrip`）：
  - 预登未确认：不派待办（10 月 11 号表 0 行）；
  - 确认 10/9（晚于聚焦日）：考勤/跟进正常生成；
  - 撤假：考勤恢复全天出勤；11 号表 10 月无该病缺（更正行保留痕迹）、待办无甲；
  - 改事假：考勤同步 personal、病缺撤下；再改回病假：行重开为 `tracking`；
  - 复测：拆段/无申请病缺/撤销后重登由 S1、F7、第七轮既有测试覆盖（`relink_followups_after_split` 等未动，回归全绿）。

### A0 标准流程复跑（独立临时实例）

`scripts/round8/a0_replay.py` 全部 17 项 OK（证据 `a0-*.json`）：

| 时点 | 07 | 08 | 丁保教费 | 09 全班晚托 | 10 号 |
| --- | --- | --- | --- | --- | --- |
| 草稿 | — | — | — | 105.26 元 | — |
| 确认其余两人 | 3 行 16 人次 | 160 元 | 286 元 | 105.26 元 | 5 张 |
| 丁续假至 9/25 | 3 行 17 人次 | 170 元 | 457.60 元 | 105.26 元（白天更正不动晚托） | 5 张 |
| 丁另核 15 次 | 3 行 17 人次 | 170 元 | 457.60 元 | 110.53 元（差额 5.27 元；丁 78.95=7895 分） | 5 张 |

## 三、测试命令与结果

| 命令 | 结果 |
| --- | --- |
| `cd backend && uv run pytest -q` | **97 通过**（原 79 + 本轮 18），0 失败；既有 TestClient 弃用警告不变 |
| `cd frontend && npm run typecheck` | 通过（vue-tsc --noEmit 无输出） |
| `cd frontend && npm run build` | 通过（vite 产物更新 dist） |
| `uv run alembic upgrade head`（空库，显式 URL） | 0001→0006 成功 |
| 0005 合成旧库（含流水）升级 | `test_f8_migration_0006_rule_basis`：版本 0006、旧流水原值保留、`rule_basis` 默认空 |
| 迁移 0006 | `backend/migrations/versions/0006_refund_adjustment_rule_basis.py`（不改历史迁移） |

## 四、浏览器实测（本轮自启服务 127.0.0.1:8317 + 无头 Chrome）

- U1 乱序：`u1-settings-race.png/.json`（见上）
- 考勤：`attendance-confirmed.png`（9/25 已确认：应到 4、全天到 2、部分到 1、全天缺 1）
- 病缺：`sickness-2children.png`（乙丙 2 人、2 人日、3 时段、待联系 2 人）
- 退费：`refund-meal.png`、`refund-care.png`、`refund-afterschool.png`
- F1/F3 待核状态：`f1-afterschool-overlimit-pending.png`、`f3-care-conflict-hold.png`、`f1-tables-09-preview.png`、`f3-tables-06-preview.png`（表格中心抽屉为真实点击打开）
- 服务与浏览器进程已全部停止，端口 8317/9222-9224 已释放；未触碰仓库 `backend/data/classroom.db` 的运行实例（见下「如实说明」）

## 五、如实说明与未验项

1. **仓库自带 `backend/data/classroom.db` 的意外迁移**：本轮首次执行 Alembic 时未先显式覆盖 URL，导致该本地库从 0004 升到 0006（`exit_date` 与 `rule_basis` 两个加列迁移）。已核验数据完整（4 名幼儿/74 条考勤/5 个假段、既有流水原值保留），且该升级本就是 `start.bat` 下次启动会执行的动作；此后所有迁移均显式指定临时库 URL。工作流上仍如实记录此失误。
2. 批量打印对话框等鼠标级交互未做自动化实测（本轮无 01/P 组改动）；09/06 的「预览」抽屉为真实点击核验，「打印/另存 PDF」按约定未实体打印，打印文案经 typecheck+build 与数据层测试覆盖。
3. 完全断外网启动、陌生电脑首次安装未测（沿用 `start.bat` 既有路径）。
4. F4 采用「阻止直接保存」方案（复审允许的两个方案之一）；「若修改生效」路径按模拟已核准落库验证（不绕过 API 编造业务数据）。如需「保留原历史转待核并禁止定案」的并行提示，可在第九轮补一条提示性返回。
5. 真实财务出账、银行联调、推送、部署、git 提交/合并均未执行（约定禁止）。

## 六、留给第九轮的交接

- 源码与未提交修改在 `youjian-mingtian/`（git 基线 `0f63359`，本轮不提交、不合并不推送）；第九轮按 `docs/reaudit-0f63359/round9.txt`（S4、U2–U4、P1–P4、D1）继续，并复跑本轮 F1–F8、U1、S1–S3。
- 本轮改动集中文件：`refund_service.py`、`finance_service.py`、`leave_service.py`、`attendance_service.py`、`report_service.py`、`routers/meta.py`、`refund_rules.py`、`schemas/requests.py`、`models/finance.py` + 迁移 0006；前端 `SettingsView.vue`、`RefundView.vue`、`TablesView.vue`、`printJobs.ts`、`types/index.ts`。
- 复验脚本可重复执行：`scripts/round8/a0_replay.py`（需先自启隔离服务并设 `YJM_DB_PATH`）、`u1_browser_test.py`、`page_screenshots.py`、`tables_preview_test.py`。
