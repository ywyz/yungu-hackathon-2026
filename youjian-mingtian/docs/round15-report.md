# 《幼见明天》第十五轮限定业务逻辑修复报告

- 仓库：`C:\Users\yw980\code\hackthon`，应用目录：`youjian-mingtian/`
- Git HEAD：`069e37412215f3b0a017179250fe9d6313c83052`（未 `git add`、未 commit / push / merge / deploy）
- 范围：严格只修本轮指定的两组问题（恢复工作日后的请假段/伙食退费、已返园后恢复中间工作日的病缺事件与待办）。未新增功能、页面、菜单、模块、业务接口、业务规则或依赖；未做架构重构、界面/打印排版调整、迁移改造、演示重置改造或系统接入；未移动/清理项目目录。
- 前十四轮未提交成果完整保留；晚托资格与报名/缴费开关、无申请病缺原因更正仅做回归验证，业务代码零改动。
- 默认库 `backend/data/classroom.db` 修前修后 SHA-256 均为 `3F501784229F4D1667C115B767B04FDDF51F043EDF0E23E74DB66F3FBDBAFF05`，大小 `110592` 字节、mtime 未变；未触碰在用服务与实体打印机；临时服务与浏览器在脚本结束后均已自停。
- 证据目录：`youjian-mingtian/docs/round15-evidence/`；门禁汇总：`final-gates-summary.json`。

## 1. 修改文件清单

### 业务源码（仅 2 个文件）
1. `backend/app/classroom/services/leave_service.py`
   - `_load_calendar_merge_members`（L205）、`_group_members_or_self`、`_save_calendar_merge`：归并成分记录增加显式 `active_merge` 标记与组成段 `row_id/code/start/end`，解除归并时写入关闭记录（复用既有 `audit_logs` 表，不新增列、不改迁移）。
   - `_restore_reopened_calendar_merges`（L252）：桥接休园日重开为工作日时，**不再用旧起止快照直接覆盖**，而是按成员分界锚点 + 当前组包络末端（末段右端取 `a.end_date`，保留续假/截断）+ 当前实际考勤（剔除已恢复出勤 `present` 等非本假别记录日）+ 开放工作日相邻性重新计算有效段区间；假别以当前更正后的组假别 `a.leave_type` 为准。原段行优先按原行 `id` 复用重挂，确实无对应段行（先改休再两次登记）才补建对应事假段行；恢复后写入解除标记保证重复保存幂等。
   - `reconcile_full_segments_for_calendar`（L372）：保留跨异类假段不吞并保护；重新归并时合并最新有效组成成分并写 `active_merge=True` 记录。
   - `_plan_upsert_merge_members`（L541）与 `_upsert_full`（L582）：登记/续假走 `_upsert_full` 合并路径时也同步维护归并成分——新合并多个不相交申请（先改休再分别登记两段假）时记录各自分界；已归并组后续假时只扩展首末外边界，不抹平内部原申请分界。
2. `backend/app/classroom/services/sickness_service.py`
   - `reconcile_child_followups`（L79、L114–119）：人工返园边界规则改为「任一方带人工返园标记时，仅当相邻工作日且**双方共享同一 `event_id`** 才连接」。同一事件内当时休园未标 returned、仍带原 `event_id` 的中间历史行恢复工作日时归回原事件并统一为 `returned`；人工返园后新发生的新病缺（新建行分配新 `event_id`）仍不合并。
   - `ensure_followups`（L183）：曾 `corrected` 撤下后又重新发生病缺（reopening）的行分配新事件号起点，避免以旧 `event_id` 并回此前已结束的人工返园事件。

**未改动前端源码**（本轮改动全部在后端两个服务文件）。按要求补跑了 `typecheck` 与 `build`，均 exit 0（构建产物正常更新）。

### 测试与验证脚本（非业务功能）
- `backend/tests/test_round15_business.py`：新增 8 项后端测试（五组伙食各 1 项 + 已接通/未接通参数化返园恢复中间日 2 项 + 返园后新病缺独立事件边界 1 项）。
- `scripts/round15/run_r13_browser_regression.py`、`run_r14_browser_regression.py`：原样复用 R13（5 项）与 R14（6 项）浏览器断言，仅把证据输出重定向到 `round15-evidence/`，不覆盖原轮次证据。
- `scripts/round15/verify_round15_browser.py`：本轮两组问题的真实 Chrome 鼠标点击返园与 08/10 打印预览验证（7 组检查）。
- `scripts/round15/verify_reaudit14_values.py`：运行**未修改**的 `docs/reaudit-round14/check.py` 并逐项核对金额、日期、分段、流水与事件/待办状态。
- `docs/reaudit-round13/` 与 `docs/reaudit-round14/` 原复审脚本及材料均零改动。

## 2. 根因与修前修后实测值

### 问题一：恢复工作日后的请假段及伙食退费
- **根本原因**：
  1. 先改休再分别登记两段假时，`_upsert_full` 直接把后一次申请并入库中唯一活跃段 `[2,3]` 并扩成 `[2,8]`，没有第二段行，也没有记录组成段分界，恢复 9/4 时缺少拆分依据，错成 4 天 40 元。
  2. R14 恢复逻辑 `_restore_reopened_calendar_merges` 用旧成员快照起止直接赋值：归并后续假到 9/9 后快照右端仍是 9/8（漏退 9/9 只退 20 元）；归并后更正 9/8 出勤后快照仍含 9/8（仍退 20 元）；归并后改假别为病假时因成员行假别/旧类型不匹配跳过恢复（留下大包络退 40 元）。
- **修前实测**（`docs/reaudit-round14/check.py` 原样运行，exit 1，`pre-fix/reaudit14-check-before.json`）：
  - `original`：ok=True，20 元（`[9/3, 9/8]`），流水净额 2000。
  - `calendar_first`：ok=False，`08` 计退 `[9/3, 9/4, 9/7, 9/8]` 4 天 **4000 分**，`10` 一张 5 天假条，流水净额 4000，打印层输出 `￥40.00`。
  - `extend`：ok=False，`08` 计退 `[9/3, 9/8]` **2000 分**（9/9 虽 `personal/personal` 却未计退），流水净额 2000。
  - `restore_day`：ok=False，`08` 计退 `[9/3, 9/8]` **2000 分**（9/8 已恢复 `present/present` 仍被计退），流水净额 2000。
  - `change_type`：ok=False，`08` 计退 `[9/3, 9/4, 9/7, 9/8]` **4000 分**，流水净额 4000。
- **修后实测**（同一未修改脚本修后运行，exit **0**，全部 7 项 `ok=true`）：

| 场景 | 恢复后有效段（假别） | 07 计退日期 | 08 天数/金额 | 10 假条区间与天数 | 伙食流水净额 |
|---|---|---|---|---|---:|
| 1 正确对照 | `[9/2–3]`、`[9/7–8]` 事假 | 3、8 | 2 天 / 2000 分（20 元） | 9/2–9/3(2天)、9/7–9/8(2天) | 2000 |
| 2 先改休再登记 | `[9/2–3]`、`[9/7–8]` 事假 | 3、8 | 2 天 / 2000 分（20 元） | 两张各 2 天（同左两区间） | 2000 |
| 3 归并后续假至 9 日 | `[9/2–3]`、`[9/7–9]` 事假 | 3、8、9 | 3 天 / 3000 分（30 元） | 9/2–9/3(2天)、9/7–9/9(3天) | 3000 |
| 4 归并后更正 9/8 出勤 | `[9/2–3]`、`[9/7–7]` 事假（9/8 保持 present） | 仅 9/3 | 1 天 / 1000 分（10 元；9/7 单天不扣退） | 9月2日至9月3日(2天)、9月7日(1天) | 1000 |
| 5 归并后更正为病假 | `[9/2–3]`、`[9/7–8]` **病假**（9/4 仍 present 在园） | 3、8 | 2 天 / 2000 分（20 元） | 两张各 2 天 | 2000 |

  - 五组恢复后均满足：9/4 `[confirmed=true, present, present, full_present]`、`hold=false`、`pending_dates=[]`。
  - 重复保存相同园历、重复确认 9/4 考勤：`refund_adjustments` 条数、`content_version`、各段起止与流水净额完全不变；跨月连续请假、半天请假、历史版本及已打印快照由全量测试回归保护（未删原段行/打印记录）。
  - 改休中间态保持既有正确口径：场景 1、2 休园合并期间仍是一段 3 天 30 元、一张 `4` 天假条（满足 R13/R14 既有断言）。

### 问题二：已返园后恢复中间工作日错误产生待办
- **根本原因**：人工确认返园只把当时有效工作日行 23、25 标为 `returned` 并写人工返园审计，9/24 休园行保留 `tracking` 且共享原 `event_id`。9/24 恢复工作日重新进入 `active_rows` 后，`reconcile_child_followups` 旧规则把「一侧有人工返园标记、另一侧无」一律视为边界断开（`linked=False`），把同一原事件拆成三个组件，并为后两个组件分配了新事件号、把 24 行保持/设为 `tracking`，使 K01 重新进入待联系名单。
- **修复要点**：区分「同一次病缺事件内因休园暂时未标返园、仍带原 `event_id` 的中间历史行」与「人工返园后新发病缺」：前者恢复工作日且与相邻人工返园行相邻并共享原 `event_id` 时归回原组件、保留原 `event_id` 并统一 `returned`；后者新建行携带新 `event_id`（及重开更正行分配新事件号），不会并入旧已结束事件。未改 `event_return` 的旧弹窗/失效原行/跨事件拦截。
- **修前实测**（独立脚本与新增 pytest 一致）：23、25 已返园（同一旧事件号），恢复 9/24 后 `reconfirmed.rows` 变为 `[23(event A, returned), 24(event B, tracking), 25(event C, returned)]`，`home_pending` 与 `report_pending` 均变为 `['K01','K02','K03']`，待联系人数 2→3；已接通组 contacts=1、未接通组 contacts=0。
- **修后实测**（未修改独立脚本两组 `ok=true`，pytest 两组全过）：
  - **已接通组**：恢复 9/24 后及重新确认 9/24 后，23、24、25 三天均在**同一 `event_id`**（且等于返园前原事件号）、全部 `status='returned'`、`connected=True`；`home_pending == ['K02','K03']`、`report_pending == ['K02','K03']`，首页/11 待联系人数均为 2；原 1 条电访记录完整保留（总数 1）。
  - **未接通组**：同样三天同一原 `event_id`、全部 `returned`；待联系名单均只有 `K02、K03`（人数 2）；联系记录仍为 0 条（未虚构电访）。
  - 重复确认考勤、刷新页面、重复保存园历均不再拆事件；人工返园审计条数与首次确认后完全一致，不重复生成返园或电访记录。
  - 边界保护：人工返园后再于 9/28 发生新病缺时，9/28 为新的 `tracking` 行且 `event_id` 与 23–25 旧事件不同，旧三天仍保持 `returned`；R12/R13/R14 关于跨事件旧请求、旧弹窗、人工返园界限的测试全部通过。

## 3. 验证门禁结果汇总

1. **修前红测**：新增 `tests/test_round15_business.py` 单独运行 **6 failed, 2 passed**（4 个伙食场景 + 已接通/未接通 2 个返园场景失败；正确对照组与新病缺边界 2 项通过）。日志 `round15-evidence/pre-fix/pytest-red.txt`。
2. **完整后端 pytest**（工作目录 `backend`：`.\.venv\Scripts\python.exe -B -X utf8 -m pytest -p no:cacheprovider --tb=short -q`）：
   - **270 passed, 82 warnings in 442.75s，exit 0**（`round15-evidence/pytest-full.log`）。原 262 项全部保留并 100% 通过，新增 8 项全部通过；无删除、无跳过、无放宽断言。警告均为既有 Starlette/Alembic 弃用告警。
3. **前端类型检查与生产构建**（本轮未改前端源码，仍补跑验证）：`npm.cmd run typecheck` exit 0；`npm.cmd run build` exit 0（日志在 `round15-evidence/`）。
4. **原第十三轮浏览器验证**：`scripts/round15/run_r13_browser_regression.py` **5/5 PASS，`all_ok=true`，exit 0**（`r13-browser/` 与 `r13-browser-run.log`）。
5. **原第十四轮浏览器验证**：`scripts/round15/run_r14_browser_regression.py` **6/6 PASS，`all_ok=true`，exit 0**（含名册 UI 晚托开关待核恢复、旧弹窗拒绝、UI 原因更正；`r14-browser/` 与 `r14-browser-run.log`）。
6. **`docs/reaudit-round13/check.py`**：exit **0**，修后值复核：两段与更正恢复均 2000 分/净额 2000、异类三段 3000 分/净额 3000、晚托开关关闭 `finalizable=false` 恢复回 20000 分、原因 `REVISED` 重确认保留、旧 9/24 弹窗目标仍 400（`reaudit-r13-check-after.json`）。
7. **`docs/reaudit-round14/check.py`**（未修改原脚本）：修前 exit 1（1 对照过、6 失败）→ 修后 **exit 0，7 项全部 `ok=true`**；`verify_reaudit14_values.py` 逐值断言修前 6 组失败、修后 **0 失败**（`reaudit14-value-check-summary.json`）。
8. **实际业务页面及打印预览验证**（`scripts/round15/verify_round15_browser.py`，真实 Chrome 鼠标坐标点击 + 打印层 DOM 采集）：**7/7 PASS，`all_ok=true`，exit 0**（`r15-browser/round15-browser-checks.json` 及截图）：
   - 五组 `/#/print/08?month=2026-09` 打印层实际刷新加载后分别显示 **20.00、20.00、30.00、10.00、20.00** 元及对应计退日期，10 号表区间同步核对通过，活动假段均为两段；
   - 已接通/未接通两组在病缺追踪页真实点击「返园→确认返园」并恢复 9/24、重新确认考勤后：页面 23/24/25 三行均显示「已返园」，11 号表同一 `event_id` 全部 `returned`，首页与 11 号表待联系名单均不含 K01（仅 K02、K03），原电访条数不变（1 / 0）。

## 4. 未验证事项与边界说明

- 本轮指定交付门槛全部通过，无未通过的指定检查项。
- 未使用实体打印机出纸（打印验证到浏览器打印层 DOM 文本与 `window.print` 拦截层）。
- 未执行完整 `scripts/start.bat` 一键长驻启动验收、生产部署或外部域名验证；未做 `kindergarten-manager-next` 接入联调（按要求未开展接入）。
- 未单独重跑 R10/R11/R12 的全套历史浏览器脚本（本轮要求清单为 R13、R14 浏览器验证）；其对应后端与业务回归已包含在 270 项全量 pytest 中并全部通过。
- 清单外问题：本轮未发现需额外报告的清单外新缺陷，也未做任何清单外业务修改。
