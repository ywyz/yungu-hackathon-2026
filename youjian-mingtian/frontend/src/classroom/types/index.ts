export interface Meta {
  class_name: string;
  teacher_name: string;
  semester: string;
  school_year: string;
  demo_focus_date: string;
  months: string[];
  demo_notice: string;
}

export interface DayCounts {
  expected: number;
  full_present: number;
  partial: number;
  full_absent: number;
  pending: number;
  sick: number;
}

export interface AttendanceRow {
  child_id: number;
  child_code: string;
  child_name: string;
  gender: string;
  am: string | null;
  pm: string | null;
  category: string;
  sick: boolean;
}

export interface RosterPendingChild {
  child_code: string;
  child_name: string;
  note: string;
}

export interface DayView {
  date: string;
  day_code: string;
  is_workday: boolean;
  confirmed: boolean;
  confirmed_by: string;
  confirmed_at: string;
  class_name: string;
  rows: AttendanceRow[];
  counts: DayCounts;
  pending_children: string[];
  roster_pending_children: RosterPendingChild[];
  unconfirmed_count: number;
}

export interface Overview {
  meta: {
    class_name: string;
    teacher_name: string;
    semester: string;
    date: string;
    day_code: string;
    month: string;
    demo_notice: string;
  };
  attendance: DayCounts;
  unconfirmed_children: string[];
  todos: {
    pending_contact_count: number;
    pending_contact_children: { child_code: string; child_name: string }[];
    notes_to_print: number;
    month_end: { label: string; value: number }[];
  };
  confirm_rest_available: boolean;
}

export interface ChildRow {
  id: number;
  code: string;
  name: string;
  gender: string;
  birth_date: string;
  class_name: string;
  enroll_date: string;
  exit_date: string;
  status: string;
  guardian_name: string;
  guardian_phone_alias: string;
  payer_name: string;
  cardholder_alias: string;
  payment_status: string;
  afterschool_enrolled: boolean;
  afterschool_paid: boolean;
  insurance_status: string;
  refund_account_verified: string;
  note: string;
}

export interface SegmentView {
  id: number;
  code: string;
  child_id: number;
  child_code: string;
  child_name: string;
  gender: string;
  class_name: string;
  leave_type: string;
  reason: string;
  start_date: string;
  end_date: string;
  scope: string;
  scope_label: string;
  receiver_teacher: string;
  apply_status: string;
  print_status: string;
  content_version: number;
  active: boolean;
  merged_into: string;
  working_days: string[];
  working_days_count: number;
  refundable_days: string[];
  refundable_count: number;
  receipt_date: string;
}

export interface PrintHistoryRow {
  printed_at: string;
  printed_by: string;
  pages: number;
  result: string;
  content_version: number;
}

export interface QueueRow {
  id: number;
  segment_id: number;
  code: string;
  child_code: string;
  child_name: string;
  leave_type: string;
  reason: string;
  start_date: string;
  end_date: string;
  scope_label: string;
  content_version: number;
  print_status: string;
  valid: boolean;
  problems: string[];
}

export interface BatchNoteRef {
  segment_id: number;
  code: string;
  content_version: number;
  segment_uid?: string;
  demo_epoch?: number;
  payload: NotePayload;
}

export interface BatchPage {
  page: number;
  result: string | null;
  notes: BatchNoteRef[];
}

export interface PrintBatchView {
  id: number;
  month: string;
  created_at: string;
  created_by: string;
  status: string;
  pages: BatchPage[];
  skipped: { segment_id: number; code: string; problems: string[] }[];
  /** 建批时返回的确认令牌：按页确认必须原样携带（演示重置后旧令牌失效） */
  confirm_token?: string;
  demo_epoch?: number;
}

export interface NotePayload {
  segment_code: string;
  teacher: string;
  class_name: string;
  child_code: string;
  child_name: string;
  reason: string;
  days_text: string;
  range_text: string;
  scope_text: string;
  days_count: number;
  sign_date: string;
  content_version: number;
  segment_id?: number;
  segment_uid?: string;
  demo_epoch?: number;
  print_status?: string;
  print_history?: PrintHistoryRow[];
  active?: boolean;
  merged_into?: string;
  printable?: boolean;
  problems?: string[];
}

export interface SicknessRow {
  in_formal_report?: boolean;
  demo_epoch?: number;
  id: number;
  date: string;
  class_name: string;
  child_id: number;
  child_code: string;
  child_name: string;
  gender: string;
  reason: string;
  medical_status: string;
  medical_display: string;
  current_condition: string;
  parent_name: string;
  caller_teacher: string;
  remark: string;
  status: string;
  event_id: number;
  segment_code: string;
  contact_count: number;
  last_outcome: string;
  connected: boolean;
}

export interface SicknessList {
  from: string;
  to: string;
  rows: SicknessRow[];
  stats: {
    children: number;
    person_days: number;
    half_sessions: number;
    pending_contact_count: number;
    pending_contact_children: { child_code: string; child_name: string }[];
    tracking_children_count: number;
  };
}

export interface ContactLogRow {
  id: number;
  occurred_at: string;
  teacher: string;
  outcome: string;
  parent_name: string;
  feedback: string;
  medical_status: string;
  next_reminder: string;
  note: string;
}

export interface MealSegmentRow {
  segment_code: string;
  leave_type: string;
  reason: string;
  dates: string[];
  days: number;
  amount_cents: number;
}

export interface MealRow {
  child_id: number;
  child_code: string;
  child_name: string;
  payment_label: string;
  days: number;
  amount_cents: number;
  rate_cents: number;
  dates: string[];
  segments: MealSegmentRow[];
}

export interface CareRow {
  child_code: string;
  child_name: string;
  absent_dates: string[];
  days: number;
  ratio: number;
  matched: boolean;
  min_days: number | null;
  full_month: boolean;
  full_month_pending: boolean;
  amount_cents: number | null;
}

export interface AfterschoolRow {
  child_id: number;
  child_code: string;
  child_name: string;
  enrolled: boolean;
  paid: boolean;
  status: string;
  count: number | null;
  amount_cents: number | null;
  workdays: number;
  over_workdays: boolean;
  account_status: string;
  account_label: string;
}

export interface AdjustmentRow {
  id: number;
  category: string;
  child_code: string;
  child_name: string;
  month: string;
  before_cents: number;
  after_cents: number;
  diff_cents: number;
  reason: string;
  detail: string;
  operator: string;
  rule_basis: string;
  created_at: string;
}

export interface RefundData {
  month: string;
  class_name: string;
  teacher_name: string;
  config: {
    meal_rate_cents: number;
    workdays: number;
    care_base_cents: number;
    afterschool_fee_cents: number;
    care_tiers: { ratio: number; min_days: number | null }[];
    rule_version: string;
    calendar_workdays: number;
  };
  attendance_pending: boolean;
  pending_dates: string[];
  tier_conflict: boolean;
  tier_conflicts: { ratio: number; finance_min_days: number; generic_min_days: number }[];
  hold: boolean;
  calendar_mismatch: boolean;
  calendar_conflict: { calendar: number; config: number } | null;
  meal: { rows: MealRow[]; total_days: number; total_cents: number };
  care: {
    rows: CareRow[];
    total_cents: number;
    cannot_compute: boolean;
    full_month_pending: boolean;
    calendar_mismatch: boolean;
    calendar_conflict: { calendar: number; config: number } | null;
  };
  afterschool: {
    rows: AfterschoolRow[];
    total_cents: number;
    cannot_compute: boolean;
    calendar_mismatch: boolean;
    calendar_conflict: { calendar: number; config: number } | null;
    total_pending: boolean;
    amount_unknown: boolean;
    account_pending: boolean;
    finalizable: boolean;
    assessment_conflicts: { child_code: string; child_name: string; count: number; workdays: number }[];
  };
  adjustments: AdjustmentRow[];
}

export interface MonthViewDay {
  date: string;
  is_workday: boolean;
  day_code: string;
  note: string;
  counts: DayCounts | null;
  confirmed: boolean;
}

export interface AuditRow {
  id: number;
  entity: string;
  entity_id: string;
  action: string;
  before: string;
  after: string;
  operator: string;
  created_at: string;
}

export interface Report07Row {
  class_name: string;
  teacher_name: string;
  child_code: string;
  child_name: string;
  segment_code: string;
  count: number;
  dates: string[];
  receipt_date: string;
}

export interface MonthConfig {
  month: string;
  meal_rate_cents: number;
  workdays: number;
  care_base_cents: number;
  afterschool_fee_cents: number;
  care_tiers: { ratio: number; min_days: number | null }[];
  rule_version: string;
}

export function fmtCents(cents: number | null | undefined): string {
  if (cents === null || cents === undefined) return "—";
  return (cents / 100).toFixed(2);
}

export function yuanToCents(yuan: number): number {
  return Math.round(yuan * 100);
}

export const CATEGORY_LABEL: Record<string, string> = {
  meal: "伙食费退费",
  care: "保教费退费",
  afterschool: "晚托退费",
};

export const STATUS_LABEL: Record<string, string> = {
  present: "出勤",
  sick: "病假",
  personal: "事假",
  other: "其他",
  pending: "待确认",
};

export const CHILD_STATUS_LABEL: Record<string, string> = {
  active: "在园",
  left: "离园",
  transferred: "转班",
};

export const AFTERSCHOOL_STATUS_LABEL: Record<string, string> = {
  not_enrolled: "未参加晚托",
  enrolled_unpaid: "已报名未缴费",
  paid_unassessed: "已缴费未核定",
  zero_confirmed: "已确认零次",
  assessed: "已核定次数",
};

export const ACCOUNT_STATUS_LABEL: Record<string, string> = {
  verified: "已核验",
  pending: "待核",
  unverified: "未核验",
};

export const PAYMENT_STATUS_LABEL: Record<string, string> = {
  paid: "已缴费",
  pending: "待核",
  none: "未登记",
};
