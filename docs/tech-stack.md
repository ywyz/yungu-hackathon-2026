# 《幼见明天》技术栈与现场交付

[项目首页](../README.md)　[千问办公提示词](qwen-prompts.md)　[四人验收](acceptance.md)　[赛后接入](integration.md)

## 选型依据

[云谷第 10 题](https://hack26a.app.yungu.org/#topic10)要求从教师日常工作中选一两个场景，公开指南未指定语言、框架或数据库。行前培训纪要也允许使用自己习惯的编程助手。现场仍按最新通知核对提交入口、运行环境和可见范围。

本项目明确采用 [kindergarten-manager-next 的桌面技术栈](https://github.com/ywyz/kindergarten-manager-next/blob/b512c48c29862e89d3bae6ebd0745323f153b0d4/ARCHITECTURE.md)。千问办公负责现场制作。已安装的云谷 `aicenter-app` 对未指定技术栈的新业务应用默认选 Next.js，持久化默认选平台 PostgreSQL，允许用户指定技术栈。因此制作提示词要直接写明选型，避免生成另一套工程。

## 指定技术栈

| 层 | 现场主方案 | 赛后接入 |
| --- | --- | --- |
| 教师页面 | Vue 3 单文件组件、TypeScript 严格模式、Vite、Element Plus，npm 管理依赖 | 班务视图接入现有教师工作台，复用主题、导航和请求客户端 |
| 业务与接口 | Python 规则函数，FastAPI 提供 JSON 接口，Uvicorn 在本机提供服务 | 同一套 Python 规则供桌面和后续园所服务调用，接口接入原系统的身份、权限和版本检查 |
| 本地数据 | SQLAlchemy 2、Alembic、独立 SQLite 演示库，只放虚构案例 | 通过原系统本地迁移链建表，按正式档案、班级与学期取数 |
| 桌面与在线 | 浏览器打开本机页面，现场不另做安装包或在线协作 | Windows 沿用 pywebview、WebView2 和 PyInstaller。园所在线服务另按原系统 MySQL 8.4 的权限、事务与迁移要求验证 |

核对基线为 `b512c48`。下列版本用于复现，接入前按目标分支重新核对。独立工程只声明所需依赖并保留自己的锁文件，不复制原系统环境。

- [前端清单](https://github.com/ywyz/kindergarten-manager-next/blob/b512c48c29862e89d3bae6ebd0745323f153b0d4/frontend/package.json)与[锁文件](https://github.com/ywyz/kindergarten-manager-next/blob/b512c48c29862e89d3bae6ebd0745323f153b0d4/frontend/package-lock.json)使用 Node.js `^22.12.0 || >=24.0.0`、Vue 3.5.45、TypeScript 5.9.3、Vite 8.3.7、Element Plus 2.14.8。
- [桌面 Python 基线](https://github.com/ywyz/kindergarten-manager-next/blob/b512c48c29862e89d3bae6ebd0745323f153b0d4/backend/.python-version)为 CPython 3.14.10。[后端清单](https://github.com/ywyz/kindergarten-manager-next/blob/b512c48c29862e89d3bae6ebd0745323f153b0d4/backend/pyproject.toml)声明 Python 3.12 及以上，[uv 锁文件](https://github.com/ywyz/kindergarten-manager-next/blob/b512c48c29862e89d3bae6ebd0745323f153b0d4/backend/uv.lock)中 FastAPI 0.162.0、Uvicorn 0.54.0、SQLAlchemy 2.0.57、Alembic 1.20.1。现场若使用不同补丁版本，记录实测版本，合入前在目标环境复验。

## 把班务做成可移入的模块

1. **页面只通过一处接口取数。** 在独立工程的 `frontend/src/classroom/` 放考勤、病缺、请假条和月末核对组件。把读班级与园历、确认出勤、续假、核定晚托、追加电访和读取预览集中在带类型的客户端。组件不写死端口、教师、班级或桌面窗口对象。
2. **一笔业务只算一次。** 在 `backend/app/classroom/` 分开写规则、接口与数据访问。规则接收日期、名册、例外、费率和晚托核定等普通数据，返回明细、汇总与待核原因，不依赖 FastAPI 或数据库会话。金额以整数分传递，用精确运算到每人每月最后一步再四舍五入。Vue 只显示结果。
3. **演示资料单独放。** 在 `fixtures/` 留下[四个时点](acceptance.md)的输入、操作和预期输出，测试直接重放。用稳定编号关联幼儿与请假段，日期用 `YYYY-MM-DD`，区分未核定和已核零次。虚构园历、重置和演示入口均可独立移除。

以上是现场工程的目录建议。赛后按[接入清单](integration.md)替换数据来源和启动入口，再验算同一组案例。不得把演示数据库、迁移历史、虚构档案或模拟权限带入正式系统。

## 现场怎样选交付方式

先确认千问当前工作区能使用 Node.js、npm 和所需前端依赖。两条路线都要能构建 Vue 工程。缺前端工具或缓存时先列出缺项，在允许的独立环境补齐，或使用现场已保存的可运行副本。切换静态版只能省去 Python 后端。

| 开场核对结果 | 做法 | 验收重点 |
| --- | --- | --- |
| 本机能运行 Node.js 和 Python，允许本机演示 | 先跑通确认出勤、白天续假、晚托另核。Vite 构建后由 FastAPI 在 `127.0.0.1` 同源提供页面和 API。时间紧先用内存，持久化时再接独立 SQLite | 断开外网，重新启动服务并打开页面。核对两次更正、重置和打印预览。内存版注明重启即还原 |
| 现场只接收静态页面、无法启动 Python，或仅余一小时还没有可用版本 | 用[提示词 05](qwen-prompts.md)保留同一套 Vue 组件和接口类型，换用仅供演示的内存实现。按虚构记录在本地试算，使用 Vite 构建并通过静态服务打开 | 不请求本机后端或外部资源。注明仅前端演示，未验证后端或持久化。赛后用相同用例验收 Python 规则，移除演示计算 |

只制作当场需要的版本。保留源码、锁文件、虚构用例、构建产物、启动方法和实测记录。单个 HTML 可以作为额外展示副本，不能替代工程源码。不能构建时保留源码并写明缺失项，不把双击 `dist/index.html` 当作已验证的离线运行方式。

若决定用云谷发布，单独核对平台的构建模板、访问范围和交付回执。静态版本只提供虚构体验。按当前工具说明，平台 Python 模板使用 Python 3.12 和 `requirements.txt`，与桌面运行环境有差异。全栈发布需要另验依赖、启动和持久化，不能直接对外开放本机服务或上传演示库。现阶段不部署。
