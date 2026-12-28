# 《幼见明天》第九轮独立复审

2026-12-27 · `hackthon/main@069e374` · 对照 `0f63359` · [全功能迁移准备](migration.md) · [实测数据](observations.json) · [千问办公修复任务](round10.txt)

**建议冻结功能，退回修复。** 四人标准流程通过。切月后保存、待核转已核、病缺更正以及打印确认仍可能改变错误的记录。可以先交接需求、样例与测试，暂不把这版计算结果和打印状态定为主系统验收基准。

本次提交合并了第八、九轮。下列编号沿用[第八轮任务](../reaudit-0f63359/round8.txt)和[第九轮任务](../reaudit-0f63359/round9.txt)。列出的是当前版本能触发的问题，包含先前遗留路径。未逐项回退旧代码，不能据此断言每项都由第九轮引入。

## 先修会写错数据的问题

### 1　退费会跨月写入，未核能按零定案　U1 延伸、F2

**Chrome 实测。** 晚托页从 9 月切到 11 月再切回 9 月，让 11 月最后返回。选择框仍为 9 月，列表显示 11 月的 21 个工作日和未核记录。点丁的“核定”后直接保存，请求发出 `month=2026-09, count=0, zero_confirmed=false`，丁 9 月从 **14 次、73.68 元变成 0 次、0 元**。独立接口复查中，丙丁账户已核时，11 月两人都这样提交，09 返回 `finalizable=true`。

[RefundView.vue 第 237–255 行](../../youjian-mingtian/frontend/src/classroom/views/RefundView.vue#L237)接收任何到达的响应，把空次数填成 0，保存时再取选择框月份。[finance_service.py 第 39–56 行](../../youjian-mingtian/backend/app/classroom/services/finance_service.py#L39)只拦空值。应绑定最新请求、源月份和幼儿，加载或失配时禁核定。空次数保持空，未明确核零时拒绝零次，重读两个月核对原记录和流水。

### 2　金额未知时丢失原比较基数　F1、F8

- **接口实测。** 丁从 14 次核到 19 次，晚托 73.68 → 100 元。9 月 10 日改休，工作日改 18 天，超次转待核。再核 18 次仍为 100 元，却额外产生 **0 → 100 元** 流水。这里没有实际付款。[refund_service.py 第 304–322 行](../../youjian-mingtian/backend/app/classroom/services/refund_service.py#L304)跳过新值未知，再把旧值未知视为零。应区分首次核定、明确零和暂不可算，恢复可算时对照上次可核金额。上述路径净变化只有 +26.32 元。另测恢复为不同金额和重复提交。
- **接口实测。** 月配置 `meal_rate_cents=true` 返回 200，日单价从 1000 分改成 1 分，08 从 160 元降为 0.16 元。[requests.py 第 90–97 行](../../youjian-mingtian/backend/app/classroom/schemas/requests.py#L90)要严格校验分、工作日等整数输入。非法值返回可读 4xx，配置、金额和流水不变。

### 3　追溯班籍后，各表对同一天的认定不一致　F4

**接口实测。** 确认 9 月 25 日后，将丁入园日改到 9 月 24 日，保存成功。只剩 1 个在籍整天缺勤，07/08 仍把这一天计退 10 元，丁的伙食费从 130 变 10 元、保教费从 286 变 0 元，调整流水为零。另一独立样例中，丙离园日设为 9 月 25 日，当天考勤已无丙，11 号仍有丙。

[meta.py 第 87–106、153–181 行](../../youjian-mingtian/backend/app/classroom/routers/meta.py#L87)只查离园日之后的冲突，遗漏生效日当天和入园日变更。[07](../../youjian-mingtian/backend/app/classroom/services/report_service.py#L128)和[08](../../youjian-mingtian/backend/app/classroom/services/refund_service.py#L71)先扣首日再筛班籍。建议沿用已有拒绝冲突的方式，列出日期并保留原历史。对已存在的历史冲突，先取整段在籍工作日，再扣首个有效整天，最后分月。考勤、病缺、假条和三类费用一起核对。

### 4　单张旧确认能把另一版本或另一张标为已印　P1、P4

**Chrome 实测。** 打开丁 LS-0003 v1 的确认框，另一路续假到 9 月 25 日。首次点确认返回 400，弹窗仍写 v1，再点确认发出的版本却变为 v2，返回 200，新版标为已印。期间未重新预览 v2。[LeaveView.vue 第 237、441–465 行](../../youjian-mingtian/frontend/src/classroom/views/LeaveView.vue#L441)刷新了 `noteData`，提交却取其当前值。过期后应结束这次确认，强制重新取纸面后再确认。

**接口实测。** 甲 9 月 23 日建“旧单”，重置再建“新单”，编号和 v1 复用。旧请求成功将新单标为已印。撤销丁的单据后再提交旧确认也成功。[leave_service.py 第 761–796 行](../../youjian-mingtian/backend/app/classroom/services/leave_service.py#L761)只核编号和版本，随后按当前内容生成历史。单张也要核验预览所属轮次、有效段和纸面快照，过期、撤销、合并或重置前的请求不得更改当前状态。

### 5　打印内容和按页确认的清单错位　U3、P2、P3

| 复现 | 观察结果 | 通过条件 |
| --- | --- | --- |
| Chrome 新增甲 9 月 23 日、原因 60 字，默认选择后建批，确认第 1 页成功 | 批次第一页 0006、0004、0001，实际打印层为 0004、0001、0002。**未出的 0006 出队，已出的 0002 留队** | 建批前统一剔除无效条目并提示。预览、打印、逐页确认共用同一批次页清单，禁止前端再过滤重排 |
| 丁 14 天建批，9 月 10 日改休，再确认原批次 | 变 13 天仍为 v1，旧页把现版标为已印 | 比较变动前后的真实纸面，变化才升版，旧确认只留原页历史 |
| 乙 9 月 25 日下午病假，假别和原因不变，只换收条老师 | HTTP 200，老师未变，仍为 v1 | 半天和全天使用同样的换版规则，重复保存不升版 |
| 两个请求都已读到同一未确认页，再同时提交成功 | 两次均 200 且各应用 1 页，留下 2 条打印历史 | 同批同页只应用一次，不同页并发不互相抹掉，别的批次迟到失败不冲掉成功 |

定位见[建批与页确认](../../youjian-mingtian/backend/app/classroom/services/leave_service.py#L837)、[前端过滤](../../youjian-mingtian/frontend/src/classroom/utils/print.ts#L92)、[批量预览](../../youjian-mingtian/frontend/src/classroom/views/LeaveView.vue#L555)、[园历更新](../../youjian-mingtian/backend/app/classroom/services/finance_service.py#L176)和[半天更新](../../youjian-mingtian/backend/app/classroom/services/leave_service.py#L332)。并发用测试栅栏固定读取顺序，未替换返回值。打印层在调用 `window.print` 时读取，未操作打印机。

### 6　病缺漏报或撤下后重新入表　S2、S3

- 先确认 10 月 9 日，再通过考勤例外补甲全天无申请病缺。已确认考勤有 1 人病缺，10 月 11 号表为 0 行。[attendance_service.py 第 127–128、151–153 行](../../youjian-mingtian/backend/app/classroom/services/attendance_service.py#L127)仍以演示聚焦日决定建跟进，重复确认直接返回。应按实际确认状态和病缺时段补齐，不能补造假条。
- 确认 9 月 25 日，把丙 LS-0005 病改事，11 号只剩乙。点已更正行的“返园”，丙又进入 11 号，上午下午均非病缺。[SicknessView.vue 第 54 行](../../youjian-mingtian/frontend/src/classroom/views/SicknessView.vue#L54)只禁已返园行，[sickness_service.py 第 316–324 行](../../youjian-mingtian/backend/app/classroom/services/sickness_service.py#L316)把整个事件改成已返园。只能结束跟进中的行，已更正行保留历史且继续排除。

### 7　多人演示可能重置主库，首次打开可能报错　D1

- 模拟浏览器存储不可用，[client.ts 第 9–26 行](../../youjian-mingtian/frontend/src/classroom/api/client.ts#L9)发出无访客标识的请求。临时主库先确认考勤，开启多人模式，无标识重置返回 200，切回单人后 07 已退回草稿。[db.py 第 90–99 行](../../youjian-mingtian/backend/app/classroom/db.py#L90)缺标识走主库。多人模式应阻止无归属业务操作，保留正常单人行为。
- 同一新访客并发取 `/api/meta` 和 `/api/overview`，记录在案的 4 组各有 1 个 HTTP 500，捕获到 `no such table: classrooms`。另一次复跑也出现过 400。失败请求和状态码随时序变化。[db.py 第 68–87 行](../../youjian-mingtian/backend/app/classroom/db.py#L68)在建表和样例提交前发布缓存。应按访客完成初始化后再允许复用，失败可安全重试。两个请求均须成功并读取同一套完整样例。普通双访客隔离测试通过，不能替代首次并发测试。

## 同轮修正显示与请求时序

| 位置 | 实测与修复验收 |
| --- | --- |
| [设置页 134–198 行](../../youjian-mingtian/frontend/src/classroom/views/SettingsView.vue#L134) | U1 函数模拟 9→10→9，第二次 9 月返回 11 元，首次 9 月迟到又改回 10 元。园历请求失败时 `canSave=true`。用请求序号同时约束设置、园历和保存，加载失败禁保存。 |
| [病缺页 172–196 行](../../youjian-mingtian/frontend/src/classroom/views/SicknessView.vue#L172) | U2 函数模拟从 9 月 23 日查询 25 日，等待时仍有旧行，清空区间后迟到响应又填入 25 日。清空也须作废未完成请求，并清理旧行、统计和可操作目标。只给起始日时[列表](../../youjian-mingtian/backend/app/classroom/routers/sickness.py#L16)返回 200，11 号返回 400，应统一成对校验，保留按月查询。 |
| [独立打印页 24–58 行](../../youjian-mingtian/frontend/src/classroom/views/PrintStandaloneView.vue#L24) | Chrome 从 9 月 5 张切到 10 月 0 张，打印层仍保留 5 张，[样式](../../youjian-mingtian/frontend/src/classroom/styles/theme.css#L203)隐藏了无数据提示。切换、失败、空结果、离开时清掉旧任务和样式，迟到响应不应恢复旧任务。 |

## 验证范围和升级条件

- 后端 Python 3.14.11，`python -m pytest -q -p no:cacheprovider --disable-warnings`，**114 通过、10 个警告**。前端 Node 26.12.1，`npm run typecheck` 和 `npm run build -- --outDir <独立临时目录>` 通过，16 个产物的文件名和内容与仓内 `dist` 一致。
- A0 按接口重放。四类人数 0/1/1/2 → 2/1/1/0 → 1/1/2/0。确认到续假，07 为 3 行 16→17 人次，08 为 160→170 元，丁 06 为 286→457.60 元。晚托 105.26 元不动，再核 15 次才到 110.53 元，差额 5.27 元。10 号始终 5 张，11 号 3 个半天时段。
- 用 `0f63359` 源码经接口创建带更正、退费流水、电访、单张历史和待确认批次的 0005 合成库。新版直接启动会报 `no such column: classrooms.demo_epoch`。对同一份临时库显式运行 Alembic 到 0007，14 表 212 行原列值逐项相同，外键检查为空，元数据和退费接口均 200。若复用旧库，须先备份并向同一库执行迁移。[平台启动命令](../../app.config.json)直接运行 Uvicorn，[启动逻辑](../../youjian-mingtian/backend/app/main.py#L24)的 `create_all` 不升级已有列。[Alembic 配置](../../youjian-mingtian/backend/alembic.ini)与 `YJM_DB_PATH` 分开取值。未核验线上存储或部署。
- 无头 Chrome 在独立本机服务访问构建产物，移除外部统计请求。退费切月、单张重试、批次打印层和空月切换为浏览器复现。接口负责构造续假等前置条件。设置、病缺乱序和存储故障为转译 Vue/TS 后模拟。未重做全部 PDF、实体打印、真实园所、多机、主系统升级或生产验收。

在仓库根目录使用现有项目依赖可复查下列观察值。脚本只打印结果，退出成功代表脚本完成。`observations.json` 中除 A0 等正常路径外，缺陷值仅用于对照，不能作为修后预期。

```powershell
.\youjian-mingtian\backend\.venv\Scripts\python.exe -X utf8 -B .\docs\reaudit-069e374\replay.py
node .\docs\reaudit-069e374\responses.cjs
```

[接口复查脚本](replay.py)每次新建临时库。[前端模拟脚本](responses.cjs)不发网络请求。Chrome 与旧库升级过程单独执行，未包含在这两条命令中。

**下一轮只修复。** 按上述案例先补失败断言，再修源码，保留既有 114 项的有效业务覆盖。将不同月份、错误输入、迟到重试与并发结果写成断言。涉及表结构时另加迁移，旧库和新库分别复跑。重新核对前端构建、A0、受影响的打印页与确认记录。保留交接证据，不增加业务入口，不接入真实资料，不在主系统内实施本轮修复。
