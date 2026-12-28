# 《幼见明天》第十二轮独立验收复审

> **验收范围已调整。** 项目没有历史数据库。当前仅按[第十三轮业务逻辑修复提示词](round13.txt)验收原 06、07、08、04、05、03 中的正常业务场景。原 01 不适用，仅演示重置后出现的问题及交付细节留到接入时处理。以下保留原始复审记录。

2026-12-27，`main` 分支 `069e374` 加第十至十二轮的工作区修改。**暂不通过最终验收，继续冻结功能。** 已确认旧反例改善。当前仍能把旧操作写到新幼儿或新事件、按操作顺序算出不同的金额，且部分合法历史库无法启动。

[第十三轮完整提示词](round13.txt) · [实测输出与版本指纹](observations.json) · [千问交付报告](../../youjian-mingtian/docs/round12-report.md) · [第十一轮独立复审](../reaudit-round11/README.md)

## 本轮验证范围

- 后端在隔离副本中实跑 pytest，234 项通过、82 条警告。前端类型检查、构建通过，独立构建的 16 个文件与本地 dist 一致。第十轮四组浏览器验收、第十一轮 12 项、第十二轮 9 项和本机真实 HTTP 并发脚本通过。包括 A0、跨月、重启和 12 份临时 PDF。复跑在临时副本中调整了 Python 路径、端口、证据输出目录和统计请求拦截。
- [上轮三份复现脚本](../reaudit-round11/README.md)均已重跑。原跨轮次病缺请求被拒，同一电访只留一条，休园期间改假别和撤销、半天跟进、补录中间日、离园后单张与批次确认、重置期间确认等原反例按预期纠正。无效单张测试的打印调用均为空。原晚托全月越界被拒，1474 分与 17160 分的差额已记录。普通及演示入口并发确认均返回 200。原无版本表的两种异常结构均被拒且未盖版本。
- 干净临时包首页、懒加载页面与资源校验通过。实际 dist 为 16 个文件，按现有 Git 文件视图仅见 3 个。仍有 13 个新哈希 JS 被忽略，这是交付风险。交付时必须完整携带构建输出或在干净环境重建。未修改 Git 策略。
- 仅使用虚构样例。未执行完整 Windows 启动批处理、实体打印、真实园所数据升级、线上部署、跨设备或主系统联调。实际启动前置迁移模块已单独验证。

## 当前阻碍验收的场景

以下均为实测。原始复现顺序见[已被替代的八项清单](round13-original.txt)。补测标识与 [observations.json](observations.json) 对应。

| 编号 | 反例及证据 | 源码定位 |
|---|---|---|
| 01 | `legacy` 中旧版应用直接生成的库无版本表，主库被拒、访客 503。经第十一轮升级为 0008 后也被拒。标准 Alembic 0007 对照组均通过。异常 0007 增加了无默认必填列，四入口均报错，实际却已经写成 0008 并增加列和表。原 74 条考勤均还在。 | [结构识别](../../youjian-mingtian/backend/app/classroom/db_migrate.py#L124) · [迁移前检查](../../youjian-mingtian/backend/app/classroom/db_migrate.py#L195) · [CLI](../../youjian-mingtian/backend/migrations/env.py#L106) |
| 02 | `stale_print` 中旧 K01 更正窗口把同号 K04 改为事假，原预览甲的按钮输出丁的纸面，随后丁变成已打印。旧队列也能建立含丁的新批，旧续假请求能延长丁的假条。 | [更正和续假](../../youjian-mingtian/frontend/src/classroom/views/LeaveView.vue#L384) · [单张](../../youjian-mingtian/frontend/src/classroom/views/LeaveView.vue#L509) · [建批](../../youjian-mingtian/backend/app/classroom/services/leave_service.py#L1082) |
| 03 | 批次使用固化快照打印前只复查当前假条有效性。重置后旧纸面被再次送入打印层。未重置时，续假至 15 天后，旧批仍输出 14 天。发起新打印与保留已发生的旧纸面历史须区分。 | [打印前校验](../../youjian-mingtian/frontend/src/classroom/views/LeaveView.vue#L732) |
| 04 | `replay.reuse` 原 9/25 事件归并后，10/9 新事件复用了其编号。原请求携带正确幼儿和轮次仍能误改新事件。`reuse_after_reset` 为不带可选绑定字段的旧接口操作，原 K01 操作改到 K02。`closed` 休园日被排除后仍可确认返园。 | [事件编号](../../youjian-mingtian/backend/app/classroom/services/sickness_service.py#L220) · [返园](../../youjian-mingtian/backend/app/classroom/services/sickness_service.py#L443) · [重置](../../youjian-mingtian/backend/app/classroom/services/demo_service.py#L115) |
| 05 | `workday_*` 把中间日改休导致连续事件错误分裂。`automatic` 同一事件两种状态，`manual_*` 重复保存相同园历把三天拆成三个事件。`repeat_confirm` 再次确认将 NEW 改成通用原因。 | [事件归并](../../youjian-mingtian/backend/app/classroom/services/sickness_service.py#L80) · [原因重写](../../youjian-mingtian/backend/app/classroom/services/sickness_service.py#L150) · [原规则](../illness-follow-up.md#L35) |
| 06 | `leave_first` 与 `calendar_first` 最终园历及考勤相同、均已确认且无冲突，分别计退 2 天和 3 天。按休息日不断段的原规则应扣首日一次，计退 9/3、7、8，共 3000 分。 | [园历更新](../../youjian-mingtian/backend/app/classroom/services/finance_service.py#L207) · [逐段扣减](../../youjian-mingtian/backend/app/classroom/services/refund_service.py#L120) · [既有规则](../refunds.md#L11) |
| 07 | `empty`、`unknown` 两组无有效归属仍可新增核定、总额多 10000 分且可定案。`retroactive` 追溯离园后金额减半，流水未变且仍可定案。不擅定月中折算或冲销规则。 | [资格与名单](../../youjian-mingtian/backend/app/classroom/services/refund_service.py#L48) · [保存入口](../../youjian-mingtian/backend/app/classroom/services/finance_service.py#L24) · [名册调整](../../youjian-mingtian/backend/app/classroom/routers/meta.py#L197) |
| 08 | `future_exit` 12 月才离园，9/25 在应到名单，同日无申请例外返回 400，正式假条返回 200。 | [登记入口](../../youjian-mingtian/backend/app/classroom/services/attendance_service.py#L98) · [班籍规则](../workbench.md#L21) |

## 复现方法

在仓库根目录运行。三个脚本各自建立临时副本及模拟库，打印脚本在 Chrome 点击实际控件并替换 `window.print` 为采集当前打印层文字。重置或续假由同库另一请求触发。脚本用于采集，不以退出码代替业务核验。修后遇到过期操作被阻止，应验证实际状态与无新增记录。

```powershell
$python = (Resolve-Path 'youjian-mingtian/backend/.venv/Scripts/python.exe').Path
& $python -B -X utf8 docs/reaudit-round12/legacy.py
& $python -B -X utf8 docs/reaudit-round12/stale_print.py
& $python -B -X utf8 docs/reaudit-round12/replay.py
```

[legacy.py](legacy.py) 默认用 Git 对象 `069e374` 生成原应用库、正常 0007 和异常 0007 三组，对四入口分别验证。可选首个参数为独立保存的第十一轮 `youjian-mingtian` 目录，补跑 `via_round11`。本次使用上轮保留的临时源码副本，后端及迁移目录指纹均与[上轮快照](../reaudit-round11/observations.json)相符。该临时副本未纳入仓库。`code` 是进程退出码，访客失败看 `http`。`stale_print` 来源于 [Chrome 脚本](stale_print.py)，`replay` 来自[接口脚本](replay.py)，`previous_replay` 来自上轮接口脚本。金额单位为分。

目录指纹按相对路径正斜杠到文件 SHA-256 的映射，取 Python `json.dumps(mapping, sort_keys=True)` 的 UTF-8 字节再求 SHA-256。排除缓存及数据库。脚本结果数组中的第一项表示 all_ok，第二项仅统计顶层 checks 或 scenarios 下的 checks，嵌套格式没有此计数时记为 0。
