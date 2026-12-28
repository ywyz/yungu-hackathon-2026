# 《幼见明天》第十三轮独立验收复审

**暂不通过，保持功能冻结，暂缓将当前代码定为接入基线。** 仅核对第十三轮约定的六项。六项原始反例都已改善，但其中四项继续执行现有操作仍会导致错账、跟进错误或更正丢失。

[第十四轮限定修复提示词](round14.txt) · [本轮独立实测数据](observations.json) · [可复现脚本](check.py) · [千问第十三轮报告](../../youjian-mingtian/docs/round13-report.md)

## 验收结果

| 业务 | 原反例核对 | 本次结论 |
|---|---|---|
| 1 伙食退费 | 先改园历与先登记均退 30 元，07、08、10 及流水一致 | 暂不通过。恢复工作日后实到也算请假，另有重复计退 |
| 2 晚托 | 班籍区间为空或归属不明的新增核定被拒。追溯离园引发核定冲突返回 400，保留 200 元 | 暂不通过。已核定后切换缴费或报名，金额减半仍可定案 |
| 3 班籍 | 未来离园前可登记无申请病缺和正式请假。离园、转班生效日起均按日期排除 | 通过 |
| 4 返园 | 已消失的旧事件号不再误改 10/9，唯一病缺日已休园时不允许返园 | 暂不通过。混合有效和已失效日期时，正确操作被拒、过期操作可能成功 |
| 5 连续病缺与原因 | 连续性、联系历史、自动返园、人工返园后重复保存园历及重新确认保留 NEW 均已通过 | 暂不通过。主动补填或改写病缺原因失败 |
| 6 批量打印 | 旧批次调用打印 0 次，未写打印历史。重新建批后调用 1 次，输出 9/7–25 共 15 天，正常确认保留历史 | 通过 |

## 仍影响业务的四组问题

### 1. 园历调回原状后，已在园日被算入退费

独立库 K01，9/2–3、9/7–8 两段事假，9/4 全天在园。按[原有退费规则](../refunds.md#L11)，实际返园分段，休息日不断段。

| 9/4 园历 | 实际核定日期 | 08 和流水净额 | 应退 |
|---|---|---:|---:|
| 原工作日 | 3、8 | 20 元 | 20 元 |
| 改休 | 3、7、8 | 30 元 | 30 元 |
| 恢复工作日，考勤仍为已确认全天在园 | 3、4、7、8 | 40 元 | 20 元 |

先请 9/2–8 再明确恢复 9/4 出勤也会失败。另测事假、病假、事假三段，9/4 和 7 改休后恢复，9/7 被两段重复计退。08 及流水净额从 30 元变 60 元，已无待确认日，hold=false。详见 two_leaves、explicit_return、different_types 及 [07 预览](meal07.png)、[08 预览](meal08.png)。

[园历归并](../../youjian-mingtian/backend/app/classroom/services/leave_service.py#L202) 扩大起止范围并停用原段，恢复工作日没有按实际出勤还原。[退费计算](../../youjian-mingtian/backend/app/classroom/services/refund_service.py#L134) 仍按起止范围内有效班籍工作日扣首日。[新增测试](../../youjian-mingtian/backend/tests/test_round13_business.py#L168) 把 4000 分写成预期，未核对实际出勤，应按业务规则修正并补充断言。

### 2. 晚托核定退出报表却仍可定案

11 月全月考勤确认，K03、K04 账户已核，各核 21 次。在名册关闭 K04 的晚托缴费或报名，09 合计 200 元降至 100 元，原先从零核定的两笔流水各 100 元，attendance_pending=false、total_pending=false、finalizable=true。恢复开关后回到 200 元。见 afterschool_paid、afterschool_enrolled。

[报表名单](../../youjian-mingtian/backend/app/classroom/services/refund_service.py#L86) 排除未报名或未缴费幼儿，[定案检查](../../youjian-mingtian/backend/app/classroom/services/refund_service.py#L255) 只检查有效核定失去班籍交集。依照[第十二轮回归](../../youjian-mingtian/backend/tests/test_round12_finance_attendance.py#L122)允许暂不计入、保留原核定及差额基准，问题是未核清仍显示可定案。流水为调整差额，不能把所有月份的累计调整额直接当作当月绝对金额。

### 3. 返园确认对有效行与失效行判断错误

- 9/23–25 连续病假，24 日改休，11 号表保留同事件的 23、25 日。从有效的 25 日点击返园，返回 400，已电访和未电访均复现。未电访的 K01 仍在待联系名单。见 contacted、uncontacted、[操作截图](return.png)。
- 原先仅 9/24 病假，打开返园确认框，另一操作将病假续至 25 日并把 24 日更正为实际出勤。此时确认旧弹窗，25 日由跟进中变为已返园，K01 从待联系名单消失。同一事件编号仍存在，但原操作针对的行已失效。见 corrected_target、[旧窗口确认后](stale.png)。

[前端返园请求](../../youjian-mingtian/frontend/src/classroom/views/SicknessView.vue#L358)只带事件号、幼儿和轮次。[事件重算](../../youjian-mingtian/backend/app/classroom/services/sickness_service.py#L99) 对休园日保留历史。[返园写入](../../youjian-mingtian/backend/app/classroom/services/sickness_service.py#L495) 遇到未更正的休园历史会否决全部跟进行，已更正的原行又会被排除而继续写其余行。须先识别原操作是否有效，再处理该事件仍然有效的记录。

### 4. 主动补填或更正无申请病缺原因被忽略

确认 9/25 后通过每日考勤“登记例外”，先保存 FIRST 再填 REVISED。两次页面均提示成功，11 号表和跟进列表仍显示 FIRST。首次留空再补填也不能保存。第十二轮副本能立即更新，重复确认会清空。第十三轮保留原值时忽略了教师主动提交的新原因。见 reason_FIRST、reason_empty、previous_round_reasons、[病缺页](reason.png)。

[登记例外](../../youjian-mingtian/backend/app/classroom/services/attendance_service.py#L134) 传入填写的原因，[再次确认考勤](../../youjian-mingtian/backend/app/classroom/services/attendance_service.py#L165) 没有新原因。[更新跟进行](../../youjian-mingtian/backend/app/classroom/services/sickness_service.py#L161) 对这两类操作没有区分。

## 验证与边界

审阅本地 main 的 069e374 加第十至十三轮未提交成果。第十二轮副本指纹与上轮记录一致，第十三轮与之相比修改 6 个后端源文件和 LeaveView.vue，新增 1 个后端测试文件。原测试、迁移目录未改。独立副本与当前工作区源文件指纹核对一致，算法同[上轮](../reaudit-round12/README.md)。

- 独立隔离副本全量 pytest 实跑 252 通过、82 条警告，242.24 秒。前端 typecheck 和 build 成功，16 个构建文件与本地 dist 逐字节一致。
- 第十三轮 Chrome 脚本 5 项通过。另在 Chrome 实际点击验证两组返园和重复填写原因，并查看 07、08 打印预览。只在临时副本调整 Python 路径，服务和浏览器使用本机临时端口、独立库和配置目录，拦截统计及实体打印调用。已结束自启服务。
- 复跑第十二轮 replay.py 的约定场景，临时副本跳过只在演示重置后触发的专项。额外脚本各案例开始时重置虚构样例，同一案例内没有跨重置操作。未访问真实档案，未做历史库升级专项、实体出纸、部署或目标系统联调。未修改业务文件，未提交或创建冻结标签。

在仓库根目录复现新增的接口反例，金额单位为分。脚本打印实测值，需对照上文判断，不能只看退出码。

```powershell
& .\youjian-mingtian\backend\.venv\Scripts\python.exe -B -X utf8 .\docs\reaudit-round13\check.py
```
