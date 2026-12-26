# 接入 kindergarten-manager-next 模块说明

本工程按与既有 `kindergarten-manager-next`（下称主系统）一致的技术栈与结构约定搭建，便于后续复用组件、业务逻辑、数据模型与测试。接入时的对照说明如下。

## 1. 可直接迁移的模块

| 本工程模块 | 路径 | 复用说明 |
| --- | --- | --- |
| 退费规则引擎 | `backend/app/classroom/rules/refund_rules.py`、`rules/calendar_rules.py`、`rules/money.py` | 纯函数、零 DB 依赖，可直接连同 `tests/test_rules.py` 一起搬入主系统，作为三类退费的唯一计算源 |
| 数据模型 | `backend/app/classroom/models/` | SQLAlchemy 2 实体（Child/LeaveSegment/AttendanceRecord/SicknessFollowup/MonthConfig/RefundAdjustment…），字段与主系统 MySQL 8.4 在线模式对齐时仅需换连接串与驱动（Alembic 迁移同步改写） |
| 请假段服务 | `services/leave_service.py` | 连续段合并/续假/跨月/打印版本逻辑与存储无关，可整体迁移 |
| 考勤例外模式 | `services/attendance_service.py` | 「例外登记 + 一次确认」的状态机可替换主系统现有逐条考勤 |
| 演示数据 | `fixtures/demo.json` | 与业务代码分离，接入真实数据时直接删除即可 |
| 前端视图 | `frontend/src/classroom/views/` | Vue 3 `<script setup>` + Element Plus + api/types 分层，与主系统组件规范一致，可逐页搬入主系统前端骨架 |
| 打印版式 | `components/LeaveNotePreview.vue`、`utils/print.ts` | A4 三张一页 / 11 号横向打印可直接复用 |

## 2. 明确的边界与差异

- 本工程仅监听 `127.0.0.1`、SQLite 单文件库；在线模式（MySQL 8.4）、pywebview/WebView2 桌面打包、PyInstaller 均按主系统计划另行实施，本次未做。
- 教师唯一性、多班级/多学期并发、权限体系留给主系统；本工程将班级/教师/学期/园历/费率设计为可替换数据源（`Classroom`、`MonthConfig`、`CalendarDay` 表），接入时替换为真实主数据即可。
- 金额统一整数分；接入 MySQL 时沿用 `BIGINT` 存分，禁止转浮点。

## 3. 建议的接入步骤

1. 将 `rules/` 包与测试并入主系统，先锁定计算口径；
2. 以 `models/` 为蓝本生成主系统 Alembic 增量迁移；
3. 将 `routers/` 挂到主系统 FastAPI 前缀（或转主系统既有网关约定）；
4. 前端按视图逐个迁移到主系统 `src/classroom/` 下；
5. 删除 `fixtures/` 与 demo 路由，接真实数据源。

## 4. 已知待补项（本次按需求暂缓）

Excel/Word 模板导入导出、批量历史查询、桌面打包与在线同步。
