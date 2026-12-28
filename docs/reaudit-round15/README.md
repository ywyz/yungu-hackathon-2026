# 《幼见明天》第十五轮独立验收复审

**暂不冻结为接入版本。** 指定五组伙食、两组返园均通过。继续使用同一业务的每日考勤入口，仍能多退 20 元、漏掉一名应联系的幼儿。只保留这两项。

[第十六轮限定修复提示词](round16.txt) · [实测数据](observations.json) · [独立检查脚本](check.py) · [千问报告](../../youjian-mingtian/docs/round15-report.md)

## 一、同一考勤因录入方式或顺序不同而多计退

K01 9 月 2、3、7、8 日均全天事假，4 日已确认全天在园。每次独立调整 4 日为休园日，随后恢复工作日并重新确认。逐日登记使用页面所调用的 attendance/exception，区间登记使用 leaves。按[既有规则](../refunds.md#L11)，休园时按一段退 30 元，恢复后有明确出勤，应按两段各扣一次首日，只退 3、8 日共 20 元。

| 录入方式 | 先登记再改休后恢复 | 先改休再登记后恢复 |
|---|---:|---:|
| 2–3、7–8 两次区间登记 | 20 元 | 20 元 |
| 2 日、3 日分开，7–8 日一起 | 20 元 | **40 元** |
| 2–3 日一起，7 日、8 日分开 | 20 元 | 20 元 |
| 每天单独登记 | [20 元预览](daily_leave_first.png) | [40 元预览](daily_calendar_first.png) |

八组改休期间均为 30 元。两组失败时最后全天在园的 4 日也计入，7 日又没有作为新一段首日扣除。07 日期为 3、4、7、8 日，08 和流水净额 4000 分，10 号表为一张 5 天的假条。无待确认日期，hold=false。见实测数据 extra 中 split_first_calendar_first 和 daily_calendar_first。

[组成段更新](../../youjian-mingtian/backend/app/classroom/services/leave_service.py#L549) 对已有组成记录直接扩大末段右端，未区分后续独立申请与原段续假。[恢复工作日判断](../../youjian-mingtian/backend/app/classroom/services/leave_service.py#L271) 找不到原来间隔的 4 日，跳过实际出勤核对及重新分段。

## 二、同日重新发生的病缺沿用了之前的人工返园结论

9/23–25 连续病假。24 日改休，在 25 日有效行人工确认返园，再恢复 24 日。此时三天同事件、已返园，符合原验收要求。随后更正 25 日为实际出勤，从每日考勤页面登记当天下午新病缺 PM NEW。实际使用 Chrome 点击返园、确认、登记例外、下午、保存，并检查 11 号表和首页。

| 原事件 | 当天下午新事件实测 | 正确结果 |
|---|---|---|
| [无电访](no_call.png) | 考勤上午在园、下午病缺，新事件号 24，电访 0 条，状态却为已返园 | 跟进中、未接通、待联系 |
| [曾在 25 日电访接通](prior_call.png) | 旧事件号 27，新的事件号 30 却继承已接通和已返园 | 原电访保留在历史中，新病缺须另行跟进 |

两例均只有 K02、K03 在待联系名单，应为 K01、K02、K03，重复确认后仍漏人。见 extra.no_call 和 extra.prior_call。编号仅用于本次观测，不能用作测试常量。

[重新发生病缺](../../youjian-mingtian/backend/app/classroom/services/sickness_service.py#L183) 更换事件号，沿用同一幼儿当天的登记行。[人工返园识别](../../youjian-mingtian/backend/app/classroom/services/sickness_service.py#L64) 及[状态重算](../../youjian-mingtian/backend/app/classroom/services/sickness_service.py#L135) 按原登记行编号采信历史结论。[接通统计](../../youjian-mingtian/backend/app/classroom/repositories/sickness.py#L51) 也按登记行关联，旧电访被算入新事件。核验标准见[原病缺跟进规则](../illness-follow-up.md#L9)。

## 验收记录与复现

- 本机 main 069e374 加第十至十五轮未提交成果。与上轮指纹验证过的副本比较，业务代码只有 leave_service.py 和 sickness_service.py 变化。后端仅新增 test_round15_business.py，既有测试文件未改。前端源码、构建产物、迁移目录及虚构数据未变，被测副本与复审结束时工作区一致。
- 重新运行完整 pytest，270 项通过，82 条警告，229.79 秒。前端类型检查、生产构建通过，16 个文件逐字节相同。第十三至十五轮 Chrome 检查分别通过 5、6、7 项。第十三、十四轮独立脚本的修后数值核对均通过。
- 上轮五组退费实测为 20、20、30、10、20 元。已接通和未电访两组恢复园历后仍属一个已返园事件，历史电访分别保留 1、0 条，待联系均为 K02、K03。
- 本轮新增脚本 10 组中 6 组通过、4 组失败，实际退出码为 1。修复后应全部通过，仍须核对历史和当前事件的实际归属。
- 仅用临时独立库、虚构数据和临时 Chrome，打印验证至预览层，未调用实体打印机。未改业务代码、未提交、未打标签、未接入目标系统。没有执行生产部署、实体出纸和主系统联调。

在仓库根目录执行新增检查。

```powershell
& .\youjian-mingtian\backend\.venv\Scripts\python.exe -B -X utf8 .\docs\reaudit-round15\check.py
```
