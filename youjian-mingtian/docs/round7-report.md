# 第七轮修复报告（复审 02、04、05 组）

2026 年 12 月 26 日 ｜ 基线 `33eb600`（应用交付 `f649147`）｜ 本轮提交见 git log

本轮仅处理复审报告（`docs/reaudit-33eb600`）中的 02（越界返园与改假别归段）、04（发生日有效班籍）、05（病缺事件重算）三组。每个用例独立重置演示数据，默认聚焦 2026-09-25。沿用 Vue 3 + TypeScript + Element Plus / FastAPI + SQLAlchemy 2 + Alembic + SQLite，全程虚构演示数据、临时库与本机依赖。

## 一、修复内容

### 02 · 越界返园与更正后归段

| 场景 | 修前 | 修后 |
| --- | --- | --- |
| 丁 LS-0003（9/7-9/24）提前返园填 9/1 | 200，整段误撤，07 降至 3 人次 | 400，明确拒绝（早于开始/晚于结束/休园/无效输入四类报错文案） |
| 越界失败后数据 | 段被撤、考勤/流水被改 | 07 仍 16 人次、08 仍 160 元、10 仍 5 张、版本/假条/流水全不变 |
| 合法返园 9/23 / 恢复中间日 9/15 / 撤销 | — | 各自成功，拆段留痕（9/15 拆出 LS-0006），版本 +1 |
| 丁 9/25 病假改全天事假 | 不归并：6 张、160 元，需重提同日事假才归并 | 第一次更正即按真实时段归并：LS-0006 并入 LS-0003（9/7-9/25），5 张、17 人次、170 元 |
| 重提相同内容 | — | 幂等：17 人次、170 元、5 张、版本不升、无新增流水 |
| 不合并的情况 | 无说明 | 响应含 `merge_note`：时段不同（半天 vs 全天）或无相邻同假别段均说明依据；各自独立核算，同日不重复计退 |

后端 `services/leave_service.py`（`_correct_restore` 返园日期校验、`_correct_change_type` 归并与病缺行状态）；前端 `LeaveView.vue`（返园日期须在段工作日内才可提交、归并结果提示）。

### 04 · 发生日有效班籍

| 场景 | 修前 | 修后 |
| --- | --- | --- |
| 丙离园（生效 9/26）后已确认的 9/2 | 应到 3、全天缺 0 | 应到 4、全天缺 1 |
| 9 月应到人日 | 57（按当前在园过滤） | 76 不变 |
| 06-10 号表及丁续假（至 10/8） | 可用 | 仍可用（06-10 均 200，续假 200） |
| 新建戊 9/25 入园 | 被计入此前已确认日（07 增至 19 人次、08 增至 190 元） | 不计入此前已确认日；9/21-24 登记请假 400（早于入园），不产生 30 元退费 |
| 旧库缺离园生效日期 | 历史被清掉 | 历史按既有记录保留，日/月视图返回 `roster_pending_children` 提示待核；为其新登请假 400（先补录生效日期） |
| 结构变动 | — | 迁移 0005 新增 `children.exit_date`（离园/转班生效日期）；空库与含历史旧库升级均验证通过 |

实现：`repositories/basic.py` 新增 `child_valid_on` / `roster_on`（发生日班籍判定）；`attendance_service.py` 日/月/个人视图按发生日班籍统计；`leave_service.py` 登记请假前校验班籍（入园前/生效日后/待核拒绝）；`routers/meta.py`、`schemas/requests.py` 支持 `exit_date`；前端 `RosterView.vue`（生效日期列与编辑）、`AttendanceView.vue`（班籍待核提示）、`types/index.ts`。

### 05 · 病缺事件重算

| 场景 | 修前 | 修后 |
| --- | --- | --- |
| 甲 9/23-25 病假、23 日已接通、恢复 24 日出勤 | 25 日仍指旧段旧事件（LS-0006/事件 3），显示已接通，待联系仅乙丙 2 人 | 25 日指向新段 LS-0007、新事件，未联系、跟进中；23 日原联系保留；待联系甲乙丙共 3 人；9/24 出勤恢复；9/24 行标“已更正”（保留历史不删除） |
| 丙 LS-0005 病改事再改回病 | 11 号只余乙 1 人 | 考勤 2 人、11 号 2 人 3 时段，丙重新待联系 |
| 先确认返园再改事 | 残留“已返园”病缺行 | 行标“已更正”，11 号不再列丙 |
| 甲 10/9 无申请病缺 + 确认当天 | 10 月 11 号 0 行 | 确认后进入跟进（1 行、跟进中、无假条：10 月 0 张、9 月 5 张不变） |
| 仅预登未来请假 | — | 不派待办（待联系仍为乙丙 2 人） |
| 例 4：乙重复下午 | — | 仍 LS-0004、0.5 天；丁重叠病事假 400；07/08/10 不变（正序/倒序/补中间、返园复发沿用第四轮既有 11 项测试） |

实现：`sickness_service.py` 新增 `relink_followups_after_split`（拆段重挂新段代码、按组重算事件，组间返园界限阻断归并，联系记录随行保留）；`leave_service.py` 改假别时撤下/重开病缺行并刷新返园状态；`attendance_service.py` 确认当日对例外登记的实际病缺也生成跟进（无申请依据不建假段）。

## 二、验证

- 后端：`pytest` 79 项通过（原 64 项 + 本轮新增 `tests/test_round7.py` 15 项），1 条既有的 TestClient 弃用警告。
- 前端：`npm run typecheck`（vue-tsc）与 `npm run build` 生产构建通过。
- 迁移：`0005_child_exit_date` 在空库 `alembic upgrade head` 通过；含历史的 0004 旧虚构库副本（经 `uv run alembic upgrade head`，与 `start.bat` 同路径）升级后版本 0005、4 名幼儿/5 假段/74 考勤/2 跟进行完整保留，`exit_date` 为空（不编造生效日期）。
- 隔离服务：本机 127.0.0.1:8317 临时 SQLite 演示库启动（PID 33748，实测后已停止、端口已释放，未触碰仓库 `backend/data/classroom.db` 与其他服务）。
- 页面实测：无头 Chrome（159）逐状态截图核验：
  - `evidence/leave-merged.png` — 请假管理：LS-0003 已归并为 9/7-9/25、可计退 14 天，LS-0006 显示已并入。
  - `evidence/attendance-roster-pending.png` — 每日考勤：班籍待核警示（K03），应到 4/部分到 1/全天缺 1/待确认 2。
  - `evidence/roster-exit-date.png` — 幼儿名册：「离园/转班生效」列，丙显示“待核”。
  - `evidence/sickness-split-event.png` — 病缺追踪：甲 9/23 已接通、9/24 已更正、9/25 待联系（新段），待联系甲乙丙 3 人。
- 接口证据：`evidence/round7-api-evidence.json` 及分项 `04-*.json`、`05-*.json`、`migration-0005-legacy-upgrade.json`。

## 三、改动文件

- 后端：`services/leave_service.py`、`services/attendance_service.py`、`services/sickness_service.py`、`repositories/basic.py`、`routers/meta.py`、`schemas/requests.py`、`models/core.py`
- 迁移：`migrations/versions/0005_child_exit_date.py`
- 测试：`tests/test_round7.py`（新增 15 项）
- 前端：`src/classroom/views/LeaveView.vue`、`views/RosterView.vue`、`views/AttendanceView.vue`、`types/index.ts`
- 证据：`docs/round7-evidence/`

## 四、未验项（如实列示）

1. 批量打印对话框等鼠标级交互未做自动化点击实测（本轮无 01/11 组改动；截图为渲染核验 + 接口级断言，未冒充鼠标交互）。
2. 未做完全断外网启动、陌生电脑首次安装验证（沿用交付脚本路径，`start.bat` 内置 `alembic upgrade head`）。
3. 仓库自带 `backend/data/classroom.db`（0004）未在本轮直接升级，交由下次正常启动流程迁移；升级路径已用其副本验证。
4. 真实财务出账、真实打印、推送、部署均未执行（约定禁止）。
