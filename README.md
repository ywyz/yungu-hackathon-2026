# 幼见明天 · 幼儿园班级管理工作台

**独立版 R16 已冻结 · 2026-12-28**

[下载冻结包](https://github.com/ywyz/yungu-hackathon-2026/releases/download/youjian-mingtian-r16/youjian-mingtian-r16-20261228.zip) · [SHA-256 校验文件](https://github.com/ywyz/yungu-hackathon-2026/releases/download/youjian-mingtian-r16/youjian-mingtian-r16-20261228.zip.sha256) · [发布记录](docs/releases/youjian-mingtian-r16.md) · [验收报告](docs/reaudit-round16/README.md)

**云谷教师黑客松设计稿 v0.6**

班主任和配班教师共用一份名册。学籍、入园、缴费和医保按用途取数。每天只记白天考勤例外，一次确认其余出勤。确认因病缺勤后，老师可从当天名单直接登记电访和返园情况。晚托另由老师核定。月末生成请假明细，复核伙食费、保教费和晚托退费。

**技术栈已指定，沿用 kindergarten-manager-next。** 前端用 Vue 3、TypeScript、Vite 和 Element Plus，后端用 Python 和 FastAPI，本地持久化用 SQLAlchemy 2、Alembic 和 SQLite。现场保留可构建源码、虚构案例和可断网运行的演示。赛后将班务接入原教师工作台。

**现场资料**　[六段千问提示词、11 份空白模板与两份 PDF](materials/README.md) · [下载整个仓库 ZIP](https://github.com/ywyz/yungu-hackathon-2026/archive/refs/heads/main.zip)。解压后从 `materials` 目录开始，只把本轮需要的虚构案例和空白模板交给千问。

## 先看一个例子

一名幼儿请两天假，返园后再请三天。两段各保留一张请假条。伙食费分别扣除第一天，合计退三天。保教费看这个月实际整天不在园的工作日数和本学期财务表。即便这五天都未到园，晚托究竟退几次仍须单独核实。

如果老师只更正白天考勤，工作台指出哪几笔退费要重看，已经核定的晚托次数不变。每一张表都可以回看所用档案、日期和规则版本。

| 想确认的事情 | 文档 |
| --- | --- |
| 千问用什么技术栈、现场交付什么、哪些代码能带回原系统 | [技术栈与现场交付](docs/tech-stack.md) |
| 哪些资料只录一次、各表怎样取数 | [逐表核对与跨表复用](docs/templates.md) |
| 请半天病假怎样跟进，没打通电话如何继续追踪 | [11 因病缺勤追踪登记表](docs/illness-follow-up.md) |
| 如何自动填写请假条，每页三张，月末去重与补打 | [单次请假条与批量打印](docs/leave-printing.md) |
| 一次点名、续假、病缺和两位老师怎样配合 | [班级工作台](docs/workbench.md) |
| 伙食费、保教费、晚托和请假人次怎样核对 | [退费规则与边界](docs/refunds.md) |
| 一个人怎样在 20:00 前完成演示 | [现场计划与验收](docs/acceptance.md) |
| 逐段复制给千问办公和一小时备用方案 | [现场提示词](docs/qwen-prompts.md) |
| 赛后如何接入已有系统并保护档案 | [接入 kindergarten-manager-next](docs/integration.md) |

暂用《幼见明天》项目名，建议聚焦[第 10 题「打造你最想拥有的教师工作台」](https://hack26a.app.yungu.org/#topic10)。已核对 10 份 Excel 表和 1 份 Word 请假条。新增的病缺登记表编号为 11，原有编号不变。黑客松由一人使用千问办公制作虚构演示，赛后再接入正式系统。[教学探究旧方案](docs/archive/bridge/README.md)仅供回顾。

公开资料包括规划、提示词、重建的空白模板和虚构验收案例。原始表样、填报件、真实档案和具体收款信息均不上传。尚未开发应用、联调、正式套表或发布应用。
