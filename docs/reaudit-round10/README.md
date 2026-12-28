# 《幼见明天》第十轮独立复审

2026-12-27，`main` 分支，`069e37412215f3b0a017179250fe9d6313c83052` 加第十轮未提交修改。审阅对象是 `youjian-mingtian` 完整版。**建议暂缓验收，先修复 01 至 09，交付前确认 10。** 主系统可以继续做只读清点。暂缓把当前退费流水、打印状态和病缺结果作为 `kindergarten-manager-next` 的验收依据。

[第十一轮可复制提示词](round11.txt) · [复核观测值](observations.json) · [千问原报告](../../youjian-mingtian/docs/round10-report.md) · [上轮独立复审](../reaudit-069e374/README.md)

## 通过的回归和新增反例

在隔离副本中复跑后端，163 项通过、71 条依赖弃用警告。旧测试的修改主要是更新打印身份参数和迁移版本。前端 `npm.cmd run typecheck` 通过，`npm.cmd run build` 输出到新临时目录，16 个文件与本地 dist 逐个字节相同。复跑千问的 4 组 Chrome 验收，调整了临时副本中的 Python 路径、隔离端口及外部统计拦截，4 组均返回 `all_ok=true`，生成 11 份临时 PDF。另写脚本控制请求次序、使用旧版 API 造库并检查数据库终态。全程使用虚构样例。未验证真实打印机、在用库、线上部署或主系统。下列金额均为合成数据中的更正记录，没有真实付款。

| 上轮编号 | 已验证的路径 | 仍要修复或检查 |
|---|---|---|
| R10-01 | 晚托切月、迟到响应、来源月及弹窗保护通过 | 同库多请求见 05 |
| R10-02 | 新写入拒绝未确认的零次 | 旧库读取会误判，见 03 |
| R10-03 | 新库待核再恢复的回归通过 | 升级和并发见 04、05 |
| R10-04 | 财务配置严格类型回归通过 | 本次未见同类财务反例 |
| R10-05 | 已确认当日离园冲突被拒、有效首日回归通过 | 未确认离园日仍可打印，见 08 |
| R10-06、07 | 串行过期确认、重置和撤销保护通过 | 交错提交和预览见 06、07 |
| R10-08 | 园历和半天换版用例通过 | 整天改休后的有效性见 08 |
| R10-09 | 长原因筛除、分页与 PDF 通过 | 切批迟到见 07 |
| R10-10 | 同页同结果去重、不同页并发、失败补打回归通过 | 确认中重置、非法页码见 06 |
| R10-11 | 补录病缺、禁止已更正行返园通过 | 已更正后仍可电访、重新登记引用已撤销段，见 08、09 |
| R10-12 | 日期清空后旧名单不再回来，单端查询被拒 | 联系记录弹窗见 09 |
| R10-13 | 设置同月迟到、园历失败保护通过 | 并发保存见 05 |
| R10-14 | 独立打印页切空月用例通过 | 本次未见同类反例 |
| R10-15、16 | 存储受限、访客首访并发、主库隔离和重启用例通过 | 缺班级的访客旧库见 01 |
| R10-17 | 具有完整业务数据的 0005、0006、0007 测试库升到 0008，重启通过 | 不完整库、相对路径和启动前置迁移见 01、02 |

## 第十一轮复现和验收依据

### 01　启动误清历史，优先处理

[主库初始化](../../youjian-mingtian/backend/app/main.py#L26) 和 [访客初始化](../../youjian-mingtian/backend/app/classroom/db.py#L102) 都用班级行是否存在来决定调用 [reset](../../youjian-mingtian/backend/app/classroom/services/demo_service.py#L34)，后者会清空业务表。用带版本的合成 0007 库，班级为空，仅有一条独立打印批次。主库启动、访客库首次访问各测试一次，均升级到 0008、接口返回 200，原批次从 1 条变为 0 条，班级从 0 变成 1。触发条件是缺班级且仍有业务历史。没有证据表明完整旧库或用户真实库已丢数据。

仅当所有业务表确实为空时可自动载入演示数据。遇到残留历史须保留记录并明确报错，访客失败不回落主库、不缓存半成品。重复启动结果一致。显式演示重置保留原行为。

### 02　应用和迁移打开不同文件

[运行引擎](../../youjian-mingtian/backend/app/classroom/db.py#L23) 用当前工作目录，[迁移助手](../../youjian-mingtian/backend/app/classroom/db_migrate.py#L33) 用 backend。复现 [平台配置](../../app.config.json) 的工作目录与导入方式，设 `YJM_DB_PATH=relative.db`。根目录库为 0 张表，backend 同名库为 16 张表、0008，应用报 `no such table: classrooms`。统一规范化一次，实际连接、迁移和访客路径指向唯一预期位置，不能静默另建空库替代旧数据。

另用去掉版本表的合成 0007 结构执行 [start.bat 中的前置命令](../../youjian-mingtian/scripts/start.bat#L38)，Alembic 返回 1，`table classrooms already exists`。同一库直接进入应用迁移助手可成功。仅复现了前置命令和应用生命周期，未执行整份批处理。两种入口对可识别的旧结构应一致。未知结构保留现场并给明确错误。

### 03　未核零的旧记录可定案

旧版 11 月 K03、K04 账户均已核验，分别提交 `count=0, zero_confirmed=false`。升级后相同的新提交已返回 400，但 [退费](../../youjian-mingtian/backend/app/classroom/services/refund_service.py#L166) 仍视旧值为有效，[04](../../youjian-mingtian/backend/app/classroom/services/report_service.py#L59) 显示“已核定 0 次”，09 的 `total_pending=false`、`finalizable=true`。[首页](../../youjian-mingtian/backend/app/classroom/services/overview_service.py#L31) 也仅判断记录存在。统一按未核定处理，保留原始记录，禁止代勾核零。明确核零和正常正数仍按原规则计算。

### 04　缺历史基准，恢复后虚增 391.26 元

在 069e374 的 0007 库将 9 月工作日从 19 改到 0，流水为空。升级后恢复 19，新增 K03 晚托 3158 分、K04 保教 28600 分、晚托 7368 分。新库同样往返无新增。[差额计算](../../youjian-mingtian/backend/app/classroom/services/refund_service.py#L386) 缺基准时回落到 0。保留真实首次核定语义。旧库恢复时优先采用可信历史，确实不可知时不得臆造 0 元差额，保存当前有效值作为以后比较依据。

### 05　同库并发重复记账

[晚托核定](../../youjian-mingtian/backend/app/classroom/services/finance_service.py#L57) 和 [月配置保存](../../youjian-mingtian/backend/app/classroom/services/finance_service.py#L125) 在写入前先读取旧值。两个请求同时把 K04 晚托改为 15 次，7368 → 7895 分重复记录。另一次双请求把伙食单价改为 1100 分，K03、K04 的两条调整重复为四条，实际增 1600 分、流水增 3200 分。仅在发请求前同步起跑，未修改后端返回值。发生频率受调度影响。

要求同库内从读基准到写配置、流水和更新基准都具备并发保护。重试不得重复记账，不同有效改动仍须保留，失败须整体回滚。按钮防连点只作辅助。

### 06　打印确认存在并发空隙和页码截断

- [单张确认](../../youjian-mingtian/backend/app/classroom/services/leave_service.py#L858) 读完历史后暂停，另一请求将 LS-0003 续假到 9 月 25 日，再放行旧确认。两个请求都成功，V2 显示 printed 并移出队列，历史仅有 V1。若第二请求也确认 V1，则成功历史有两条。
- [批次确认](../../youjian-mingtian/backend/app/classroom/services/leave_service.py#L1116) 校验完令牌、认领页之前暂停，重置演示并用 LS-0004 替换原 LS-0003 建同号新批，令牌不同。旧确认返回 200，applied 和历史写入 LS-0004，新段却仍待打。
- [页码转换](../../youjian-mingtian/backend/app/classroom/services/leave_service.py#L1136) 把 `1.9`、`true` 都当成 1，实测各写入一条成功记录。

要求在同一次受保护的写操作内读取并验证当前身份、轮次、版本、有效性、令牌及历史，再变更状态。不能让旧请求写入重置后的新批。非法页与合法页混合时整单 4xx 且零写入。保留旧版纸面快照、合法失败补打和不同页并发。

### 07　Chrome 实测预览对象和确认对象不一致

[单张](../../youjian-mingtian/frontend/src/classroom/views/LeaveView.vue#L428) 挂起 3 号请求，点 4 号，4 号先到后放行 3 号。标题仍为 LS-0004，点击确认实际向 `/api/leaves/3/print` 提交。[批次](../../youjian-mingtian/frontend/src/classroom/views/LeaveView.vue#L604) 挂起 A 的第一页确认，返回队列取消第一张，建立 B。B 第二页原本仅 LS-0003，旧响应返回后变成 LS-0005 和 LS-0003，批次号仍是 B。单张、建批、重取纸面、确认与关闭都须按当前请求与目标校验。以真实请求路径、页内清单和落库历史验收。

### 08　班籍、园历与假条和病缺的口径不一致

[离园检查](../../youjian-mingtian/backend/app/classroom/routers/meta.py#L116) 允许未确认当天离园，需兼容第七轮转班用例。在 9 月 25 日草稿中将 K03 当日离园，考勤和 11 已排除，10、队列仍有 LS-0005，建批和单张确认均成功。另一组先确认当日再改休，考勤应到和病缺均为 0，10 和队列已排除当日两段，建批被拒，单张仍可成功，11 仍计 2 人、3 半日、待联系 2 人。

核对 [单张及队列](../../youjian-mingtian/backend/app/classroom/services/leave_service.py#L887)、[病缺统计](../../youjian-mingtian/backend/app/classroom/services/sickness_service.py#L182) 和首页。保留原历史，只按有效在籍工作日计算当期结果。当天全部失效时不能新确认有效打印，跨日段保留有效日期，旧清单不得误标当前版本。

### 09　已更正病缺仍可写电访，重新登记沿用已撤销的假条

确认 9 月 25 日，LS-0005 病改事，K03 为 corrected。[电访接口](../../youjian-mingtian/backend/app/classroom/services/sickness_service.py#L252) 仍接受已接通，改回病假后测试反馈 OLDERR 出现在 11，待联系少一人。另一组撤销 LS-0005，给 K03 登记无申请全天病缺，接口返回空假条号，[重开行](../../youjian-mingtian/backend/app/classroom/services/sickness_service.py#L45) 与 [原因展示](../../youjian-mingtian/backend/app/classroom/services/sickness_service.py#L155) 却沿用已撤销编号和旧原因。

已更正行仅允许查历史，前后端均阻止新增电访。重开时关联当前有效来源，不得伪造假条或删除既有合法历史。另在 Chrome 中延迟 [联系记录](../../youjian-mingtian/frontend/src/classroom/views/SicknessView.vue#L265) 请求，清空区间再放行，两日期框为空时旧弹窗重新打开。切换或清空日期须同时使旧弹窗请求失效。

### 10　交付检查

本地构建可用。[忽略规则](../../.gitignore#L13) 排除了新文件名，13 个旧 JS 已在工作区删除。按 Git 已跟踪加未忽略新增文件、排除磁盘已删除文件的口径，dist 仅余 HTML、CSS 和一个 types 脚本，缺入口 `index-CBsYGxFC.js` 等 13 个 JS。[启动脚本](../../youjian-mingtian/scripts/start.bat#L46) 仅在整个 dist 目录不存在时构建。此项是未来按 Git 文件交付的风险，未观察到线上故障。用现有交付方式在干净临时目录验证首页、入口资源和懒加载页面，可明确列出须随包带入的产物，勿提交、暂存、部署或整目录放开忽略规则。

## 复核方法

在仓库根目录用 PowerShell 单独运行。脚本按当前接口观察现象，均使用隔离副本，输出为修前证据。`finance.py` 需要可读的 069e374 Git 对象。`browser.py` 依赖本地 Chrome、第十轮验证工具和现有 dist。`operations.py` 的停顿点绑定本版函数，修后若改动时序应调整测试，不可把未进入停顿点当作通过。

```powershell
$python = (Resolve-Path 'youjian-mingtian/backend/.venv/Scripts/python.exe').Path
& $python -B -X utf8 docs/reaudit-round10/startup.py
& $python -B -X utf8 docs/reaudit-round10/finance.py
& $python -B -X utf8 docs/reaudit-round10/operations.py
& $python -B -X utf8 docs/reaudit-round10/browser.py
```

[观测文件](observations.json) 中 `startup` 对应 01、02，`finance` 对应 03 至 05，`operations` 对应 06、08、09，`browser` 对应 07、09，`delivery` 对应 10。目录指纹使用相对路径正斜杠到文件 SHA-256 的映射，以 Python `json.dumps(mapping, sort_keys=True)` 的 UTF-8 字节再求 SHA-256，排除缓存和本地数据库。
