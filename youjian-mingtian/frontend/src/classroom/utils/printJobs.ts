/** 各报表的打印任务构建：打印前实时取数，加载失败即中止，不打印旧数据。 */
import { get } from "../api/client";
import type {
  CareRow, MealRow, NotePayload, RefundData, Report07Row, SicknessRow,
} from "../types";
import { fmtCents } from "../types";
import type { PrintJob, TableColumn } from "./print";

function cols(list: [string, string][]): TableColumn[] {
  return list.map(([key, label]) => ({ key, label }));
}

export async function report07PrintJob(month: string): Promise<PrintJob> {
  const data = await get<{ rows: Report07Row[]; total_count: number; month: string;
    attendance_pending?: boolean; pending_dates?: string[] }>(`/reports/07?month=${month}`);
  const rows = data.rows.map((r) => ({
    class_name: r.class_name, teacher_name: r.teacher_name,
    child_code: r.child_code, child_name: r.child_name,
    count: r.count, dates: r.dates.join("、"), receipt_date: r.receipt_date,
  }));
  // 考勤未确认：标题与页眉明确标注草稿（U4）；确认后警示自动消失
  const draft = !!data.attendance_pending;
  const draftNote = draft
    ? `考勤未确认（${(data.pending_dates ?? []).join("、")}），本表为草稿试算`
    : "";
  return {
    kind: "table",
    title: draft
      ? `07 月度请假统计（${month}）· 考勤未确认，草稿`
      : `07 月度请假统计（${month}）`,
    columns: cols([
      ["class_name", "班级"], ["teacher_name", "班主任"], ["child_name", "请假学生"],
      ["count", "请假人次"], ["dates", "核定请假日期（扣除首日）"], ["receipt_date", "收条时间"],
    ]),
    rows,
    total: { count: data.total_count },
    meta: [rows[0]?.class_name ?? "", `合计 ${data.total_count} 人次`,
           draftNote || "虚构演示数据"],
    rowsPerPage: 8,
    signature: true,
  };
}

export async function sicknessPrintJob(month: string, dateFrom?: string,
                                      dateTo?: string): Promise<PrintJob> {
  // 优先按显式日期区间取数（页眉为所选区间）；未提供区间时按月（表格中心入口）
  const range = dateFrom && dateTo
    ? `date_from=${dateFrom}&date_to=${dateTo}`
    : `month=${month}`;
  const data = await get<{ rows: SicknessRow[]; from: string; to: string }>(
    `/reports/11?${range}`,
  );
  const rows = data.rows.map((r) => ({
    date: r.date, class_name: r.class_name, child_name: r.child_name, gender: r.gender,
    reason: r.reason,
    medical: r.medical_status === "unknown" ? "" : r.medical_display,
    condition: r.current_condition, parent_name: r.parent_name,
    caller_teacher: r.caller_teacher, remark: r.remark,
  }));
  return {
    kind: "table",
    title: "11 因病缺勤追踪登记表",
    columns: cols([
      ["date", "B 日期"], ["class_name", "C 班级"], ["child_name", "D 幼儿姓名"], ["gender", "E 性别"],
      ["reason", "F 幼儿缺勤原因"], ["medical", "G 是否就医"], ["condition", "H 目前状况"],
      ["parent_name", "I 家长姓名"], ["caller_teacher", "J 电访老师"], ["remark", "K 备注"],
    ]),
    rows,
    meta: [rows[0]?.class_name ?? "", `${data.from} ~ ${data.to}`, "虚构演示数据"],
    landscape: true,
  };
}

export async function notesPrintJob(month: string, codes?: string): Promise<PrintJob> {
  const data = await get<{ notes: NotePayload[] }>(`/reports/10?month=${month}`);
  // 可选按段号过滤（补打：只打印指定段的假条）
  const wanted = codes ? new Set(codes.split(",").map((c) => c.trim()).filter(Boolean)) : null;
  const notes = wanted ? data.notes.filter((n) => wanted.has(n.segment_code)) : data.notes;
  return { kind: "notes", notes };
}

const BASIC_TABLES: Record<string, { title: string; columns: [string, string][] }> = {
  "01": {
    title: "01 学籍信息",
    columns: [["child_code", "编号"], ["child_name", "姓名"], ["gender", "性别"], ["birth_date", "出生日期"], ["class_name", "班级"], ["enroll_date", "入园日期"], ["status_label", "在园状态"]],
  },
  "02": {
    title: "02 儿童入园登记",
    columns: [["child_code", "编号"], ["child_name", "姓名"], ["gender", "性别"], ["birth_date", "出生日期"], ["enroll_date", "入园日期"], ["guardian_name", "监护人"], ["payer_name", "缴费人"], ["cardholder_alias", "持卡人（别名）"]],
  },
  "03": {
    title: "03 班级缴费",
    columns: [["child_code", "编号"], ["child_name", "姓名"], ["payment_label", "缴费状态"], ["payer_name", "缴费人"], ["cardholder_alias", "持卡人（别名）"], ["account_label", "退费账户核验"]],
  },
  "04": {
    title: "04 晚托缴费",
    columns: [["child_code", "编号"], ["child_name", "姓名"], ["enrolled_label", "晚托报名"], ["paid_label", "晚托缴费"], ["assess_label", "当月核定"]],
  },
  "05": {
    title: "05 医保参保登记",
    columns: [["child_code", "编号"], ["child_name", "姓名"], ["gender", "性别"], ["insurance_label", "医保登记"], ["guardian_name", "监护人"]],
  },
};

export async function basicTablePrintJob(code: string, month: string): Promise<PrintJob> {
  const def = BASIC_TABLES[code];
  if (!def) throw new Error(`未知的表格编号 ${code}`);
  const data = await get<{ rows: Record<string, string | null>[]; class_name: string }>(
    `/reports/${code}?month=${month}`,
  );
  return {
    kind: "table",
    title: `${def.title}（${month}）`,
    columns: cols(def.columns),
    rows: data.rows,
    meta: [data.class_name, month, "虚构演示数据"],
  };
}

export async function carePrintJob(month: string): Promise<PrintJob> {
  const data = await get<RefundData>(`/refunds?month=${month}`);
  const rows: Record<string, string | number>[] = data.care.rows.map((r: CareRow) => ({
    child_code: r.child_code, child_name: r.child_name,
    absent_dates: r.absent_dates.join("、") || "无",
    days: r.days,
    ratio: !r.matched ? "不退（不足最低档）"
      : r.full_month_pending ? "全月 100% 待核"
      : r.min_days === data.config.workdays ? "全月 100%" : `${Math.round(r.ratio * 100)}%`,
    amount: r.amount_cents === null || r.amount_cents === undefined ? "待核" : `￥${fmtCents(r.amount_cents)}`,
  }));
  const conflict = data.tier_conflict
    ? `待核：${data.tier_conflicts.map((c) => `${Math.round(c.ratio * 100)}% 档财务表 ${c.finance_min_days} 天 / 试算 ${c.generic_min_days} 天`).join("；")}`
    : "";
  const statusParts = [
    conflict,
    data.care.cannot_compute ? "当月工作日数为 0，保教费退费不能计算" : "",
    data.calendar_conflict ? `园历 ${data.calendar_conflict.calendar} 个工作日与配置 ${data.calendar_conflict.config} 天不符，待核、禁止自动定案` : "",
    data.care.full_month_pending ? "全月 100% 档须核实整月实际不在园，该档金额待核" : "",
    data.attendance_pending ? "考勤未确认，金额为试算" : "",
  ].filter(Boolean);
  const statusNote = statusParts.join("；") || "虚构演示数据";
  return {
    kind: "table",
    title: `06 学期保教费退费（${month}）`,
    columns: cols([
      ["child_code", "编号"], ["child_name", "姓名"], ["absent_dates", "整天不在园工作日"],
      ["days", "天数"], ["ratio", "执行档位"], ["amount", `退费金额（基数 ￥${fmtCents(data.config.care_base_cents)}）`],
    ]),
    rows,
    total: { amount: `￥${fmtCents(data.care.total_cents)}` },
    meta: [
      data.class_name,
      `规则版本 ${data.config.rule_version} · 当月工作日 ${data.config.workdays} 天`,
      statusNote,
    ],
  };
}

export async function mealPrintJob(month: string): Promise<PrintJob> {
  const data = await get<RefundData>(`/refunds?month=${month}`);
  // 按幼儿和月份汇总；段编号合并展示（可核对原始段）
  const rows: Record<string, string | number>[] = data.meal.rows.map((r: MealRow) => ({
    child_code: r.child_code, child_name: r.child_name,
    segments: r.segments.map((s) => s.segment_code).join("、"),
    dates: r.dates.join("、"), days: r.days,
    rate: `￥${fmtCents(r.rate_cents)}`, amount: `￥${fmtCents(r.amount_cents)}`,
  }));
  return {
    kind: "table",
    title: `08 伙食费退费（${month}）`,
    columns: cols([
      ["child_code", "编号"], ["child_name", "姓名"], ["segments", "请假段"],
      ["dates", "核定请假日期（按段扣除首日）"], ["days", "天数"], ["rate", "日单价"], ["amount", "金额"],
    ]),
    rows,
    total: { days: data.meal.total_days, amount: `￥${fmtCents(data.meal.total_cents)}` },
    meta: [
      data.class_name,
      `日单价 ￥${fmtCents(data.config.meal_rate_cents)}`,
      data.attendance_pending ? "考勤未确认，金额为试算" : "虚构演示数据",
    ],
  };
}

export async function afterschoolPrintJob(month: string): Promise<PrintJob> {
  const data = await get<RefundData>(`/refunds?month=${month}`);
  // 清单仅列已报名已缴费者；核验为各自的中行核验状态
  const rows: Record<string, string | number>[] = data.afterschool.rows.map((r) => ({
    child_code: r.child_code, child_name: r.child_name,
    status: r.status === "assessed" && typeof r.count === "number" && r.count > 0
      ? `已核定 ${r.count} 次${r.over_workdays ? "（超次，待复核）" : ""}`
      : r.status === "zero_confirmed" ? "已确认零次" : "已缴费未核定",
    count: r.status === "assessed" && typeof r.count === "number" && r.count > 0 ? r.count
      : r.status === "zero_confirmed" ? 0 : "—",
    workdays: data.config.workdays,
    account: r.account_label,
    amount: r.amount_cents === null || r.amount_cents === undefined
      ? (r.over_workdays ? "超次待复核" : "未核（待核）")
      : `￥${fmtCents(r.amount_cents)}`,
  }));
  const notes: string[] = [data.class_name, `月费 ￥${fmtCents(data.config.afterschool_fee_cents)} · 当月工作日 ${data.config.workdays} 天`];
  if (data.afterschool.cannot_compute) notes.push("当月工作日数为 0，不能计算确定总额");
  if (data.afterschool.calendar_conflict) {
    notes.push(`园历 ${data.afterschool.calendar_conflict.calendar} 天与配置 ${data.afterschool.calendar_conflict.config} 天不符，合计待核`);
  }
  if (data.afterschool.account_pending) notes.push("收款资料待核，金额保留，暂不能完整出表");
  if (data.afterschool.assessment_conflicts.length) {
    notes.push(`核定次数超工作日：${data.afterschool.assessment_conflicts.map((c) => `${c.child_code} ${c.count}次`).join("、")}（需复核，金额未知不计入确定合计）`);
  }
  if (data.afterschool.amount_unknown && !data.afterschool.cannot_compute) {
    notes.push("尚有次数未核定（金额未知）或超次待复核的幼儿：合计待核");
  }
  if (!notes.some((n) => n.includes("待核") || n.includes("不能"))) notes.push(data.attendance_pending ? "考勤未确认，金额为试算" : "虚构演示数据");
  const totalNote = data.afterschool.total_pending ? "（合计待核，不出确定总额）" : "";
  return {
    kind: "table",
    title: `09 延时服务费退费（${month}）`,
    columns: cols([
      ["child_code", "编号"], ["child_name", "姓名"],
      ["status", "核定状态"], ["count", "核定次数"], ["workdays", "当月工作日"],
      ["account", "中行核验状态"], ["amount", `退费金额（￥${fmtCents(data.config.afterschool_fee_cents)} × 次数 ÷ ${data.config.workdays} 个工作日）`],
    ]),
    rows,
    total: { amount: `￥${fmtCents(data.afterschool.total_cents)}${totalNote}` },
    meta: notes,
  };
}

export async function tablePrintJob(code: string, month: string,
                                    dateFrom?: string, dateTo?: string,
                                    codes?: string): Promise<PrintJob> {
  if (["01", "02", "03", "04", "05"].includes(code)) return basicTablePrintJob(code, month);
  if (code === "06") return carePrintJob(month);
  if (code === "07") return report07PrintJob(month);
  if (code === "08") return mealPrintJob(month);
  if (code === "09") return afterschoolPrintJob(month);
  if (code === "10") return notesPrintJob(month, codes);
  if (code === "11") return sicknessPrintJob(month, dateFrom, dateTo);
  throw new Error(`未知的表格编号 ${code}`);
}
