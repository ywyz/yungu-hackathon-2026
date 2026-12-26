# 第九轮修复报告（S4、U2、U3、U4、P1–P4、D1）+ 第八、九轮完整回归

2026 年 12 月 26 日 ｜ 基线：第八轮未提交工作区（业务代码同 `83fdd4f` 之上的第八轮修复）｜ 本轮未提交（等待用户指令）

- 实际工作路径：`C:\Users\yw980\code\hackthon\youjian-mingtian`（未触碰 `backups`、`paper-trace`、`roadshow`、`kindergarten-manager-next`；仓库 `backend/data/classroom.db` 本轮未动，版本仍为 0006）
- 证据路径：`youjian-mingtian/docs/round9-evidence/`；复验脚本：`youjian-mingtian/scripts/round9/`（第八轮脚本经 `scripts/round9` 同源复放，证据加 `r8-` 前缀）
- 测试环境：单人模式临时库 `C:\Users\yw980\AppData\Local\Temp\qwenwork\yjm-round9\demo.db`（服务 127.0.0.1:8319）；多人演示模式 `YJM_VISITOR_MODE=1`，访客库在 `…\yjm-round9\visitors\`（服务 127.0.0.1:8320）；Alembic 显式指定临时库 URL；pytest 经 `YJM_DB_PATH` 独立临时库
- 全部虚构数据；未联系家长、未实体打印、未付款、未推送、未部署、未合并、未提交

## 一、测试命令与结果（合并前交付检查 #1）

| 命令 | 结果 |
| --- | --- |
| `cd backend && uv run pytest -q` | **114 通过**（原 79 + 第八轮 18 + 本轮 17），0 失败；既有 TestClient 弃用警告不变 |
| `cd frontend && npm run typecheck` | 通过（vue-tsc --noEmit 无输出） |
| `cd frontend && npm run build` | 通过（vite 产物更新 dist） |
| 迁移 0007（空库 / 0006 合成旧库升级） | `test_p4_migration_0007_token_and_epoch`：空库升 head 0007（`print_batches.confirm_token`、`print_batches.demo_epoch`、`classrooms.demo_epoch` 三列齐备）；含打印批次的 0006 合成库升级后旧批次令牌为空不编造、轮次默认 1；`test_f8_migration_0006_rule_basis` 同步更新为断言 head 0007 |
| 用构建后产物验证 | 8319 服务由 FastAPI 直接提供本次构建的 `frontend/dist`，全部浏览器实测均走该产物 |
| 重启临时实例后更正仍保留 | `scripts/round9/restart_persistence.py`：更正流水 2 条、伙食费 170 元、丁保教费 457.60 元在重启后原样保留（`restart-persistence.json`） |
| 交付页面与源码一致 | dist 由本轮源码构建（typecheck+build 后未再改源码） |

调用方同步：确认接口新增 `content_version`（单张）与 `confirm_token`（批次）后，更新了全部前端调用方（`LeaveView.vue`）与既有测试调用点（`test_acceptance.py` 1 处、`test_round5.py` 8 处），保留原有成功路径并新增旧请求被拒反例（`test_round9.py` 的 P1/P2/P4）。

## 二、改动清单（本轮）

| 层 | 文件 | 内容 |
| --- | --- | --- |
| 后端服务 | `services/sickness_service.py` | S4：接通（G–J 与备注同源于本次有效反馈，清除失效未接通提示）；已有有效反馈时未接通只记尝试与提醒（ContactLog），不改 G–K；仅未接通时 J 保留真实电访老师、K 记必要备注 |
| 后端服务 | `services/report_service.py` | U2：`report_11` 直接消费路由层解析好的 date 对象，不再二次解析 |
| 后端路由 | `routers/reports.py` | U2：日期区间只解析一次；缺一端/非法/倒置 → 400 |
| 后端服务 | `services/leave_service.py` | P1：单张确认必须携带预览版本，缺失/过期拒绝，不按最新内容补造历史；P2：批次令牌 `confirm_token`+轮次 `demo_epoch`，已成功的版本不被迟到失败倒退（`already_success` 防护）；P3：合并续假时收条老师变化计入 `content_changed` 升版；新增 `bump_paper_versions`（名册/班级纸面变更升版） |
| 后端路由 | `routers/leaves.py`、`routers/meta.py`、`routers/settings.py` | 透传 `content_version`/`confirm_token`；幼儿姓名变化→该幼儿活跃段升版；班级名称变化→全部活跃段升版（重复保存不升版） |
| 后端服务 | `services/demo_service.py` | P4：`_wipe` 增清 `PrintBatch`（旧批次随重置作废）；重置自增 `demo_epoch`（区分演示轮次） |
| 后端模型/迁移 | `models/leave.py`、`models/core.py`、`migrations/versions/0007_print_batch_token_epoch.py` | `PrintBatch.confirm_token/demo_epoch`、`Classroom.demo_epoch` |
| 后端校验 | `schemas/requests.py` | `PrintConfirmIn.content_version`、`BatchConfirmIn.confirm_token` |
| 后端 DB | `db.py` | D1：多人演示模式（`YJM_VISITOR_MODE=1`，请求头 `X-YJM-Visitor` 按访客路由独立 SQLite 库，首次访问建库+载入虚构样例；单人模式行为不变）；`routers/meta.py` 的 `/meta` 增加 `visitor_mode`/`visitor_id` |
| 前端 | `api/client.ts`、`utils/printJobs.ts`、`utils/print.ts`、`components/PrintLayer.vue`、`views/PrintStandaloneView.vue` | D1 访客头；U2 病缺打印按区间取数；U3 `tablePrintJob` 补 10 号、`notesPrintJob` 支持段号过滤、超长原因（>50 字）仅拦该条其余继续；页眉 meta 全量渲染（多个冲突不截去）；独立打印路由响应路由参数变化重新加载（修复同路由陈旧渲染与离开未清理 standalone 样式两个真实缺陷） |
| 前端 | `views/SicknessView.vue` | U2：请求序号丢弃迟到响应；失败/清空清空名单不沿用；打印绑定所选区间 |
| 前端 | `views/TablesView.vue` | U3：10 号预览抽屉渲染每页三张版式；07 草稿提示带待确认日期 |
| 前端 | `views/LeaveView.vue` | P1 确认携带预览版本；P2 确认携带批次令牌；批量队列默认勾选等待表格行渲染完成（重开同样生效） |
| 测试 | `backend/tests/test_round9.py` | 新增 17 项（S4×3、U2×2、P1×1、P2×2、P3×3、P4×2、U3×1、U4×1、迁移×1、D1×2）；更新 `test_round5.py`、`test_acceptance.py` 调用点 |
| 脚本 | `scripts/round9/` | `u2_s4_sickness_browser.py`、`u3_u4_p_browser.py`、`a0_browser.py`、`d1_visitor_browser.py`、`pdf_evidence.py`、`restart_persistence.py`、`start_service_8319.bat`、`start_service_8320.bat` |

## 三、分项结果（修前 → 修后实测；全部“通过”均指本轮实测）

图例：〔接口〕=pytest/TestClient；〔点击〕=无头 Chrome CDP 真实点击；〔乱序〕=CDP Fetch 拦截模拟；〔PDF〕=无头 Chrome `--print-to-pdf` 产物；〔阅读〕=源码定位（未冒充实测）。

### S4 电访：最近有效反馈与未接通分离

- 修前（〔接口〕红测复现）：老师甲接通填写反馈后，老师乙拨打未接通 → J 列被乙覆盖（`caller_teacher` 被未接通更新）、旧“未接通提示”残留。仅未接通时的行为（真实老师+备注、不编造家长/就医/状况）原已正确；接通后未清除未接通提示的问题需特定备注路径才触发。
- 修后〔接口〕：`test_s4_latest_connected_feedback_wins`（G–J 全部来自最近一次接通、J 仍为王老师甲、两条经过保留、未接通不写回备注）；`test_s4_not_connected_only_keeps_real_teacher_no_fabrication`（仅未接通：J=李老师乙、K=备注/提醒、家长/就医/状况不编造；随后接通清除未接通提示）；`test_s4_submission_retry_and_new_contact`（相同提交标识不重复；新标识可新增；联系操作不改退费/考勤/假条）。
- 修后〔点击〕：`u2_s4_sickness_browser.py`（`s4-contact-j-teacher.png`、`s4-contact-history.png`）：真实点击“联系家长/再次联系”及表单按钮（输入框为脚本注入值），J=王老师甲，联系记录两条经过保留；接口核对 `caller_teacher=王老师甲`、历史 `[(王老师甲,connected),(李老师乙,not_connected)]`。**通过**。

### U2 病缺页日期区间

- 修前：〔接口〕红测复现 `/api/reports/11?date_from=2026-09-25&date_to=2026-09-25` 内部把已解析的 date 再解析 → 500；缺一端/倒置不拒绝。〔阅读〕前端 `SicknessView.vue` 打印任务把区间缩成月份（`range[0].slice(0,7)`），预览 9/25 单日仍按整月打印带入甲。
- 修后〔接口〕：`test_u2_report11_single_day_range_excludes_other_days`（单日只列乙丙；跨月范围 9/23、9/25、10/9 齐全；单日不含 10 月行）；`test_u2_report11_invalid_ranges_rejected`（缺一端/非法/倒置 → 400；按月仍可用）。按月导出（表格中心）回归通过（`test_round4/7/8` 原有用例未动）。
- 修后〔点击〕：`u2_s4_sickness_browser.py`：真实点击日期面板选 [9/25,9/25]（列表只有乙丙 2 行、无甲）；点击“打印/另存为 PDF”实际请求 `…/api/reports/11?date_from=2026-09-25&date_to=2026-09-25`，同一 URL 接口数据仅乙丙、页眉区间 9/25~9/25。
- 修后〔乱序〕：CDP Fetch 扣住 9/23 请求 → 10 月请求 `Fetch.failRequest` → 迟到 9/23 响应放行：列表清空（0 行），不沿用旧名单（`u2-sickness-race-cleared.png`）；清空区间：名单清空且无新请求（`u2-sickness-cleared.png`）。
- 修后〔PDF〕：`u2-11-single-day.pdf`（1 页，MediaBox 宽>高即 A4 横向，B–K 十列经独立路由 DOM 截图 `u3/u4` 组核对，就医待核纸面留空——接通前 `medical_display` 为“待核”时打印列留空）；`u2-11-crossmonth.pdf`（1 页含 9/23、9/25、10/9 三日行）。**通过**。

### P1 单张确认绑定纸面快照与版本

- 修前：〔接口〕红测复现：预览 v1 → 续假至 v2 → 旧确认（不带版本）→ 把 v2 标为已印，且按当前最新内容补造历史快照。
- 修后〔接口〕：`test_p1_stale_single_confirm_rejected_and_latest_stays_queued`：携带 v1 → 400“预览版本已过期”；缺版本 → 400“缺少可核对的纸面内容版本”；无伪造历史（打印记录 0 条）；v2 仍在待打队列；携带当前版本确认成功。
- 修后〔点击〕：`u3_u4_p_browser.py`：打开丁 LS-0003 请假条抽屉（显示 v1）→ 另一“标签页”续假（接口模拟）→ 回原抽屉点击“确认打印成功→确认”→ 页面出现“过期/重新预览”报错，段未标已印、无打印历史（`p1-stale-confirm-rejected.png`）；重新预览（v2）确认成功（`p1-current-version-printed.png`）。**通过**。

### P2 同版本多批次：已成功不倒退

- 修前：〔接口〕红测复现：B 批次成功后 A 批次失败 → `print_status` 倒退回未打印、重新入队；确认不带令牌。
- 修后〔接口〕：`test_p2_two_batches_success_then_failed_no_regression`（B 成功、A 后失败：结果不倒退、不重新入队、两次经过两条打印记录保留、重复确认同页不重记）；`test_p2_batch_confirm_requires_matching_token`（缺令牌/错令牌 → 400，正确令牌成功）。
- 修后〔点击〕：批次建立即按页确认（第 1 页成功/第 2 页失败，radio 真实选中，请求体捕获 `{page:1,success},{page:2,failed}+confirm_token`）：队列只剩 LS-0005、LS-0003，补打一页后队列为 0（`p2-*.png`）；单张/批量/首页（待办 `notes_to_print`）状态一致由 `test_round5.py` 既有断言回归。**通过**。

### P3 纸面内容变更 → 升版

- 修前：〔接口〕红测复现：改名册丁姓名/只改接收老师/改班级名，假条 `content_version` 不升版，旧批次确认后新纸面被误标。
- 修后〔接口〕：`test_p3_roster_name_change_bumps_version`（姓名改 → v2 待打，旧批次确认只留 v1 物理记录）；`test_p3_receiver_change_bumps_version_same_content_no_bump`（同区间只改收条老师 → 升版；相同内容重复保存不升版；仅改晚托/收款核验不升版）；`test_p3_class_name_change_bumps_all_versions`（班级名改 → 全部活跃段 +1）；电访不升版由 S4 测试中版本不变断言覆盖；撤销/被合并段不作为有效待印单由 `test_round5.py` 既有用例回归。**通过**（本轮接口测试；无浏览器点击项）。

### P4 重置作废旧批次

- 修前：〔接口〕红测复现：重置不清理 `print_batches`；旧确认重放（编号被复用）可写入新假条历史。
- 修后〔接口〕：`test_p4_reset_invalidates_batches_and_old_confirm_rejected`（重置后旧批次确认 400/404，新段未标已印、无伪造历史；新批次新令牌确认正常）；迁移 `test_p4_migration_0007_token_and_epoch`。
- 修后〔点击+接口〕：浏览器建批后重置并重放旧确认 → 400，未误标（`p4-replay-rejected.png`）；`demo_epoch` 区分演示轮次（批次带轮次字段）。**通过**。

### U3 表格中心 10 号两入口

- 修前：〔阅读〕`tablePrintJob` 无 "10" 分支 → 抽屉底部打印报“未知的表格编号 10”；抽屉预览为空（`loadPreview` 无 10 号分支）；超长原因会挤出单格且整单打印被拦。
- 修后〔点击〕：`u3_u4_p_browser.py`：10 号卡片“预览”抽屉显示 5 张/每页三张版式（`u3-tables10-drawer-preview.png`，含丁 15 天）；抽屉底部“打印全部请假条”与卡片直接打印均请求 `/api/reports/10` 且无报错（两入口同一数据）；独立路由核验 5 张两页、每页 3 格、末格留白（`u3-standalone-notes-layout.png`，乙 0.5 天、丁 15 天落款 9 月 6 日）；0 张（2026-10）不启动打印（提示“暂无请假条可打印”，`u3-zero-notes.png`）；超长原因（60 字）单独提示“请假原因过长…仅拦该条”、其余 5 张照常输出（`u3-long-reason-blocked.png`）；请假管理首次打开批量队列默认选中 5 项（补打时默认选中 2 项、批次“1 页 · 2 张”）。
- 修后〔PDF〕：`u3-10-two-pages.pdf`（2 页）与 `u3-10-reprint-one-page.pdf`（1 页，LS-0005+LS-0003）。
- 预览/取消/另存不记成功：`test_round5.py` 既有断言回归（批次 `status` 仅确认推进）。**通过**。

### U4 07 草稿标识与 06/08/09 多冲突显示

- 修前：〔阅读〕07 打印任务无“考勤未确认，草稿”标识（预览抽屉有“试算”字样但无“草稿”）；打印层页眉只渲染 meta 前 3 项，06/09 多个冲突提示会被截去。
- 修后〔接口〕：`test_u4_report07_draft_flag_and_clear_after_confirm`（未确认 `attendance_pending=true`+待确认日期非空；确认后清除；16 人次）。
- 修后〔点击〕：07 预览抽屉显示“考勤未确认（…），本表为草稿试算”（`u4-07-preview-draft.png`），确认后警示消失（`u4-07-preview-confirmed.png`）；独立路由标题与页眉带“考勤未确认，草稿”（`u4-standalone-07-draft.png`）。
- 修后〔PDF〕：`u4-07-draft.pdf` 与 `u4-07-confirmed.pdf`（确认版无草稿字样）。
- 修后〔构造 9 行〕：07 九行数据（3 原有 + 6 个补行段）→ 打印 8+1 两页：第 1 页 8 行、第 2 页 1 行+合计行+签字区（`u4-standalone-07-9rows-p2.png`，DOM 计数 `p1=8,p2=2 含合计,sign=1`）。注：此为构造样例（真实演示数据 07 为 3 行，A0 实测 16→17 人次），用于验证 8+1 分页与合计签字保留。
- 修后〔乱序外〕：09 多冲突（园历 18 天 vs 配置 17 天不符、K04 19 次超次、金额未知、账户待核）页眉四条提示全量渲染（`u4-standalone-09-conflicts.json`），06/08 试算显示由第八轮回归覆盖。**通过**。

### D1 多人演示模式（同一实例按访客隔离）

- 修前：不存在访客隔离（〔接口〕红测 `test_d1_*` 2 项失败：A/B 共写主库）。
- 修后〔接口〕：`test_d1_visitor_isolation`（A 确认+续假 → 170；B 初次为草稿 160、确认后 160；B 重置后 A 仍 170；B 回草稿）；`test_d1_visitor_roster_sickness_print_isolation`（名册/电访/打印批次/待打队列互不影响；无访客头走主库；非法访客标识 400）。
- 修后〔点击〕：`d1_visitor_browser.py`（两个相互独立的 Chrome 用户配置，非同窗口标签页）：A 真实点击确认出勤、标识 `yjm-visitor-id`（A≠B）；A 续假后 170（`d1-a-refund-170.png`，A 刷新后进度保持）；B 初次打开为草稿、真实点击确认后 160（`d1-b-initial-draft.png`）；B 重置后回到草稿、A 仍 170（`d1-b-after-reset.png`）；A 建批确认后 A 队列减少、B 队列不变；主库不受访客影响（`main_db_initial=true`）。
- 演示模式说明：
  - **启用方式**：单人模式（默认）不变——单一主库（`YJM_DB_PATH`）、原启动/重启/数据恢复行为一致（`start.bat` 未改）。多人演示模式：后端环境变量 `YJM_VISITOR_MODE=1`（可选 `YJM_VISITOR_DB_DIR` 指定访客库目录，默认 `<主库目录>/visitors`）；前端自动生成并经 `X-YJM-Visitor` 头携带 localStorage 中的访客标识，无需配置。
  - **数据生命周期**：每个访客一个独立 SQLite 库，首次访问自动建库并载入虚构演示样例；访客的“恢复演示数据”只清自己的库并自增 `demo_epoch`；同一访客刷新/另开标签页（同一浏览器上下文）标识不变、进度保留；服务重启后访客库与主库一样持久保留。
  - **清理范围与限制**：清理仅限当前访客库内全部业务表（含打印批次与令牌）。不扩展到正式账号、在线协同或主系统权限；访客标识未做鉴权（演示用途，任何持有标识的客户端可访问对应演示空间）；单人模式下访客头被忽略。`start_service_8320.bat` 为本机启用示例。**通过**。

## 四、A0 与第八、九轮完整回归（交付检查 #2）

- **pytest 全量**：114 项全绿 = 原 79 + 第八轮 18（F1–F8、S1–S3 接口面全部重放）+ 本轮 17。第八轮报告所列接口断言全部原样通过，无回退。
- **第八轮浏览器脚本同源复放**（经 `r8_replay.py` 重定向 8319，证据加 `r8-` 前缀）：`a0_replay.py` 17 项 ALL OK（草稿 105.26 → 确认 16 人次/160 元/286 元/105.26 → 续假 17 人次/170 元/457.60 元/105.26 → 核 15 次 110.53 元、差额 527 分、丁 7895 分）；`u1_browser_test.py` ALL OK（切月乱序表单/请求体/重读/按钮四项）；`page_screenshots.py`、`tables_preview_test.py` 完成（F1/F3 待核页面与 06/09 预览抽屉截图）。
- **本轮 A0 浏览器点击**（`a0_browser.py`）：四类人数 0/1/1/2 →（真实点击“确认其余 N 人出勤”）2/1/1/0 →（续假）1/1/2/0（`a0-1/2/3-*.png`）；07 16→17 人次、08 160→170 元、丁保教费 286→457.60 元、白天续假晚托仍 105.26 元；真实点击退费页“改核定”对话框核定 15 次后 09 合计 110.53 元、差额 5.27 元（`a0-4-refund-after-assess15.png`）。如实说明：续假对话框的日期输入框脚本注入值未生效，该步回落到接口续假（`extend_via_api_fallback=true`），续假按钮与确认按钮为真实点击；核定对话框（含次数输入）为真实点击完成。

## 五、独立样例 10 号五张两页（交付检查 #3）

`pdf_evidence.py`（独立样例）：5 张排 2 页 → 第 1 页成功、第 2 页失败 → 待打队列只剩 LS-0005、LS-0003 → 补打一页确认后队列 0；保存两页 PDF（`u3-10-two-pages.pdf`）与补打一页 PDF（`u3-10-reprint-one-page.pdf`）；07 草稿与确认版 PDF（`u4-07-*.pdf`）、11 单日与跨月 PDF（`u2-11-*.pdf`）；打印前后活跃假段 5、伙食费 16000 分、流水 0 条均不变（`pdf-evidence.json` 的 `u3_print_no_side_effects`）。

## 六、如实说明与未验项

1. **前端修前问题的复现方式**：S4/U2/P1–P4 的修前行为均以接口级红测实测复现（本轮红测 13 项失败记录在案：test_round9 首跑 13 failed 3 passed）；前端三处修前缺陷（病缺打印区间缩月、10 号抽屉空+“未知的表格编号 10”、页眉 meta 截断）以源码定位为准，未做浏览器级修前截图（修前 dist 已被本轮构建替换，按约定不回退重建旧产物冒充复现），修后以真实点击+PDF 实测证明。
2. 浏览器点击中，表单输入框（日期、家长姓名、核定次数等）由脚本注入值并派发 input/change 事件，按钮/选项/标签为 CDP 坐标真实点击（部分按钮在遮罩拦截时退回元素原生 `click()`，仍走 Vue 事件链）；以上均按“点击”如实标注，不与接口测试混淆。
3. `u3_queue_default_selected`（首次打开默认选中 5 项）与补打默认选中以“批次 1 页 · 2 张”（空选时建批按钮不可用）证明 Vue 侧选择生效；重开对话框的 DOM 复选框类名在个别时序下查询为 0，未作为通过依据。
4. U2 的“B 至 K 列完整、就医待核纸面留空”以独立打印路由 DOM 截图 + PDF 页数/横向（MediaBox）核对；未做 PDF 文本抽取（本机无 pdftotext/pdfminer 依赖，按约定不新增）。
5. 本轮顺带修复两个验证中发现的前端真实缺陷：独立打印路由 `/print/:kind` 参数变化不重挂导致内容陈旧；离开独立打印路由未移除 `yjm-print-standalone` 类导致后续页面布局异常。均已修复并在后续脚本中验证。
6. 完全断外网启动、陌生电脑首次安装、真实多机并发（两访客为同一主机两个独立浏览器上下文，符合验收要求）、正式账号/在线协同未测（约定范围外）。
7. 用户消息中第 5 条要求“完成后通过 aicenter 在线部署更新”，与本轮任务书（round9.txt 第 42 行）及同消息结尾“不要提交、推送、合并或部署”直接冲突，且此前已确认我无云谷平台写权限（发布走独立 youjian-mingtian-roadshow 项目）——本轮按“不部署”执行，未提交、未推送、未合并、未部署，等待用户指令。
8. 真实财务出账、银行联调、推送通知均未执行（约定禁止）。

## 七、留给第十轮/Codex 的交接

- 源码与未提交修改在 `youjian-mingtian/`（git 基线 `0f63359` 之上的第八、九轮工作区；本轮不提交、不合并、不推送）；迁移链 0001→0007。
- 两个自启服务（8319 单人 / 8320 多人演示）与所有无头 Chrome、CDP 端口在本轮交付后已全部停止（仅结束本轮启动的进程树）；临时库在 `…\Temp\qwenwork\yjm-round9\`（可整目录删除）。
- 本轮改动集中文件：`sickness_service.py`、`leave_service.py`、`report_service.py`、`routers/reports.py|leaves.py|meta.py|settings.py`、`demo_service.py`、`db.py`、`schemas/requests.py`、`models/leave.py|core.py` + 迁移 0007；前端 `client.ts`、`printJobs.ts`、`print.ts`、`PrintLayer.vue`、`PrintStandaloneView.vue`、`SicknessView.vue`、`TablesView.vue`、`LeaveView.vue`、`types/index.ts`、`theme.css`。
- 复验脚本：`scripts/round9/`（各浏览器脚本可重复执行；D1 脚本自带幂等重置）；第八轮脚本经 `r8_replay.py`（位于系统临时目录，思路是把 BASE/证据目录/CDP 端口重定向后 exec）复放。
