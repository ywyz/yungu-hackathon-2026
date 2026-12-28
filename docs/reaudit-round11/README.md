# 《幼见明天》第十一轮独立复审

2026-12-27，`main` 的 `069e374` 加两轮尚未提交的修改。**建议继续冻结功能，暂缓验收及正式接入。** 本次只新增复核材料，没有修改业务源码、提交或部署。

[第十二轮完整提示词](round12.txt) · [独立观测数据](observations.json) · [千问原报告](../../youjian-mingtian/docs/round11-report.md) · [第十轮复审](../reaudit-round10/README.md)

## 复核范围

- 隔离副本后端 203 项通过、80 条警告。前端类型检查、构建通过，16 个文件与工作区 dist 逐个字节相同。第十轮 4 组浏览器脚本和第十一轮 12 项浏览器专项通过，包含 A0、跨月、重启和临时 PDF，合计生成 12 份 PDF。临时副本调整了 Python 路径、端口与外部统计拦截。没有调用实体打印机或真实业务服务。
- 重跑上轮独立的 `startup.py`、`finance.py`、`operations.py`、`browser.py`。原缺班级的主库和访客库均保住原打印批次。相对路径没有多开库。历史未核零恢复为待核，工作日恢复没有虚增 391.26 元，原财务并发用例各 10 轮无重复。原单张确认与续假交错后 V2 需补打，重置已建同号新批次时旧请求返回 400，非法页码被拒。Chrome 原单张、批次和电访迟到场景均已纠正。
- 上轮离园、改休后的单张确认被拒，已更正行直接新增电访被拒，带非空新原因重新登记通过。下表记录与这些回归不同的额外路径。
- 仍有 13 个新哈希 JS 被 Git 忽略，已在原交付报告说明。本地完整 dist 可运行。仅按 Git 文件列表交付会遗漏资源。没有执行整份 `start.bat`、真实库升级、部署或主系统联调。

## 补测结果和定位

每项的完整操作步骤和修复验收见[提示词](round12.txt)。[观测值](observations.json)中的金额单位为分。并发返回顺序可能变化。测试未联系真实家长、转账或打印。

| 编号 | 独立证据 | 代码入口 |
|---|---|---|
| 01 | `http.illness.stale_target` 中 K01、K04 先后复用 (3,3)，旧电访及返园均成功，K04 的 11 号表写入 K01-feedback。用 API 复演两个标签页的请求顺序。 | [病缺路由](../../youjian-mingtian/backend/app/classroom/routers/sickness.py#L33) · [界面提交](../../youjian-mingtian/frontend/src/classroom/views/SicknessView.vue#L275) |
| 02 | `duplicate` 同一标识出现两条历史，`correction` 更正后迟到记录被接收。`closed_contact` 非有效日能使有效日从待联系中消失。 | [写入与查重](../../youjian-mingtian/backend/app/classroom/services/sickness_service.py#L286) · [事件联系数](../../youjian-mingtian/backend/app/classroom/repositories/sickness.py#L51) |
| 03 | `reopen_personal`、`reopen_revoked` 恢复工作日后病缺重新出现。`half` 实际下午病假但 11 号表无该幼儿。 | [更正](../../youjian-mingtian/backend/app/classroom/services/leave_service.py#L535) · [园历](../../youjian-mingtian/backend/app/classroom/services/finance_service.py#L201) |
| 04 | `bridge` 同段 3 天事件号 4、3、5，错误保留已返园和待联系。`blank` 空原因仍沿用 TEST-OLD。 | [事件衔接](../../youjian-mingtian/backend/app/classroom/services/sickness_service.py#L54) · [既有规则](../illness-follow-up.md#L35) |
| 05 | `http.printing` 中同一 V1 从 2 天变为 1 天，旧确认能够改变当前状态。`restored` 恢复后已入队却无法单张确认。数组依次为版本、区间、天数和打印状态。 | [名册修改](../../youjian-mingtian/backend/app/classroom/routers/meta.py#L211) · [单张](../../youjian-mingtian/backend/app/classroom/services/leave_service.py#L866) |
| 06 | `print_calls` 是 Chrome 点击后在打印调用处截取的实际纸面，含 0 天及失效半天。`reset_without_replacement` 为旧确认 500、重置 200。 | [打印按钮](../../youjian-mingtian/frontend/src/classroom/views/LeaveView.vue#L509) · [批次确认](../../youjian-mingtian/backend/app/classroom/services/leave_service.py#L1150) |
| 07 | `http.finance.early/late` 两组均多退 100 元且可定案，`november_after` 未来离园使前月应核记录消失。按现有生效日判全月资格，未假设月中折算规则。 | [参与名单](../../youjian-mingtian/backend/app/classroom/services/refund_service.py#L69) · [核定](../../youjian-mingtian/backend/app/classroom/services/finance_service.py#L25) · [班籍生效日](../workbench.md#L21) |
| 08 | `fee_*` 净增 2105、流水仅增 631。`care_*` 保教费增加 17160、无对应差额。普通与演示确认交错时均出现 500，另查到考勤记录唯一约束冲突。 | [名册](../../youjian-mingtian/backend/app/classroom/routers/meta.py#L210) · [确认](../../youjian-mingtian/backend/app/classroom/services/attendance_service.py#L168) · [演示入口](../../youjian-mingtian/backend/app/classroom/routers/demo.py#L17) |
| 09 | `schema` 对照正常无版本表的 0008 及两种人工构造的不兼容库。必填扩展列使启动后单张确认 500。唯一索引缺失时三个入口均标 0008。未发现用户实际库存在此问题。 | [应用结构判断](../../youjian-mingtian/backend/app/classroom/db_migrate.py#L88) · [命令行识别](../../youjian-mingtian/backend/app/classroom/db_migrate.py#L142) · [启动调用](../../youjian-mingtian/backend/app/classroom/db_migrate.py#L213) |

## 复现

仓库根目录运行以下命令。脚本仅观察修前行为，退出码 0 代表完成采集。`replay.py` 通过 TestClient 做服务端操作，部分并发在读取后或写入前暂停，不改返回值。`paper.py` 依赖本地 Chrome、已有 dist 和第十轮工具，把打印动作替换为采集打印层文字。`schema.py` 运行在三组独立临时合成库中，`http` 为元数据读取和单张确认两个响应码。

```powershell
$python = (Resolve-Path 'youjian-mingtian/backend/.venv/Scripts/python.exe').Path
& $python -B -X utf8 docs/reaudit-round11/replay.py
& $python -B -X utf8 docs/reaudit-round11/paper.py
& $python -B -X utf8 docs/reaudit-round11/schema.py
```

`snapshot_and_replays` 中的目录行依次为相对路径、文件数、当前目录是否与副本相同、指纹。按相对路径正斜杠到文件 SHA-256 的映射执行 Python `json.dumps(mapping, sort_keys=True)` 后取 UTF-8 字节的 SHA-256，排除缓存与数据库。
