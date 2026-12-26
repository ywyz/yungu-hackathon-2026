<template>
  <div>
    <h2 class="page-title">每日考勤 · 只登记例外，一次确认</h2>
    <p class="page-sub">未确认的幼儿保持待确认状态；全班只登记例外情况，其余一键确认出勤。虚构演示数据。</p>

    <div class="panel">
      <div style="display: flex; gap: 12px; align-items: center; flex-wrap: wrap;">
        <el-date-picker v-model="date" value-format="YYYY-MM-DD" placeholder="选择日期"
          :disabled-date="disabledDate" style="width: 160px;" @change="loadDay" />
        <el-tag v-if="day?.day_code" type="success" effect="plain">{{ day.day_code }}</el-tag>
        <el-tag :type="day?.confirmed ? 'success' : 'warning'" effect="plain">
          {{ day?.confirmed ? `已确认（${day.confirmed_by}）` : "当日考勤未确认" }}
        </el-tag>
        <el-button v-if="canConfirm" type="primary" @click="confirmRest">
          {{ (day?.counts.pending ?? 0) > 0 ? `确认其余 ${day?.counts.pending} 人出勤` : "确认今日考勤" }}
        </el-button>
        <span class="muted" v-if="!day?.is_workday">所选日期不是工作日</span>
      </div>
    </div>

    <div class="panel">
      <div class="stat-row" v-if="day">
        <StatCard label="应到" :value="day.counts.expected" />
        <StatCard label="全天到" :value="day.counts.full_present" />
        <StatCard label="部分到" :value="day.counts.partial" />
        <StatCard label="全天缺" :value="day.counts.full_absent" tone="danger" />
        <StatCard label="待确认" :value="day.counts.pending" tone="warn" />
        <StatCard label="病缺（交叉统计）" :value="day.counts.sick" tone="danger" />
      </div>
      <el-alert v-if="day?.roster_pending_children?.length" type="warning" :closable="false"
        style="margin-top: 8px;" :title="`班籍待核：${day.roster_pending_children.map((p) => `${p.child_code} ${p.child_name}`).join('、')}（离园/转班生效日期缺失，当日按既有记录保留，请到名册补录）`" />

      <el-table :data="day?.rows ?? []" style="width: 100%; margin-top: 12px;" size="default">
        <el-table-column prop="child_code" label="编号" width="70" />
        <el-table-column prop="child_name" label="姓名" width="120" />
        <el-table-column prop="gender" label="性别" width="60" />
        <el-table-column label="上午" width="100">
          <template #default="{ row }">
            <el-tag :type="tagType(row.am)" effect="light" size="small">{{ statusText(row.am, day?.confirmed) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="下午" width="100">
          <template #default="{ row }">
            <el-tag :type="tagType(row.pm)" effect="light" size="small">{{ statusText(row.pm, day?.confirmed) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="归类" width="100">
          <template #default="{ row }">
            <el-tag :type="categoryTag(row.category)" effect="plain" size="small">{{ categoryText(row.category) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作">
          <template #default="{ row }">
            <el-button size="small" type="primary" plain @click="openException(row)">登记例外</el-button>
            <el-button size="small" @click="openDetail(row)">本月详情</el-button>
          </template>
        </el-table-column>
      </el-table>
      <p class="table-note">「待确认」表示尚未确认的幼儿，不会默认按出勤处理；例外登记会自动建立/合并请假段。</p>
    </div>

    <div class="panel">
      <h3 style="margin-top: 0;">{{ month }} 出勤日历</h3>
      <el-alert v-if="monthRosterPending.length" type="warning" :closable="false"
        style="margin-bottom: 8px;"
        :title="`班籍待核：${monthRosterPending.map((p) => `${p.child_code} ${p.child_name}`).join('、')}（离园/转班生效日期缺失，历史按既有记录保留，请到名册补录）`" />
      <div class="month-grid">
        <div v-for="d in monthDays" :key="d.date" class="month-cell"
          :class="{ closed: !d.is_workday, active: d.date === date, unconfirmed: d.is_workday && !d.confirmed }"
          @click="d.is_workday && selectDate(d.date)">
          <div class="d-code">{{ d.day_code || d.note || d.date.slice(5) }}</div>
          <div class="d-counts" v-if="d.counts">
            到 {{ d.counts.full_present }} / 部分 {{ d.counts.partial }}<br />
            缺 {{ d.counts.full_absent }} / 待 {{ d.counts.pending }}
          </div>
        </div>
      </div>
      <el-button size="small" style="margin-top: 10px;" @click="loadMonth">刷新日历</el-button>
    </div>

    <div class="panel">
      <h3 style="margin-top: 0;">考勤更正记录（前后对比）</h3>
      <el-table :data="audits" size="small">
        <el-table-column prop="created_at" label="时间" width="160" />
        <el-table-column prop="entity_id" label="幼儿:日期" width="140" />
        <el-table-column prop="action" label="动作" width="150" />
        <el-table-column label="更正前 → 更正后" min-width="260">
          <template #default="{ row }">
            <code style="font-size: 12px;">{{ brief(row.before) }} → {{ brief(row.after) }}</code>
          </template>
        </el-table-column>
        <el-table-column prop="operator" label="操作人" width="90" />
      </el-table>
    </div>

    <el-dialog v-model="exceptionVisible" title="登记考勤例外" width="420px">
      <el-form label-width="90px">
        <el-form-item label="幼儿">
          <el-input :model-value="`${exceptionTarget?.child_code} ${exceptionTarget?.child_name}`" disabled />
        </el-form-item>
        <el-form-item label="请假时段">
          <el-radio-group v-model="exceptionForm.scope">
            <el-radio value="full">全天</el-radio>
            <el-radio value="am">上午</el-radio>
            <el-radio value="pm">下午</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="缺勤类型">
          <el-radio-group v-model="exceptionForm.leave_type">
            <el-radio value="sick">病假</el-radio>
            <el-radio value="personal">事假</el-radio>
            <el-radio value="other">其他</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="原因">
          <el-input v-model="exceptionForm.reason" placeholder="如：身体不适 / 家中有事" />
        </el-form-item>
        <el-form-item label="收条老师">
          <el-input v-model="exceptionForm.receiver" placeholder="默认班主任" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="exceptionVisible = false">取消</el-button>
        <el-button type="primary" @click="submitException">保存例外</el-button>
      </template>
    </el-dialog>

    <el-drawer v-model="detailVisible" :title="`本月详情 · ${detailTarget?.child_name}`" size="480px">
      <div v-if="detail">
        <el-descriptions :column="2" size="small" border>
          <el-descriptions-item label="出勤天数">{{ detail.present_days }}</el-descriptions-item>
          <el-descriptions-item label="整天缺勤">{{ detail.absent_days }}</el-descriptions-item>
        </el-descriptions>
        <h4>请假段（本月）</h4>
        <el-table :data="detail.segments" size="small">
          <el-table-column prop="code" label="段编号" width="90" />
          <el-table-column label="起止" min-width="180">
            <template #default="{ row }">{{ row.start_date }} ~ {{ row.end_date }}（{{ row.scope_label }}）</template>
          </el-table-column>
          <el-table-column prop="working_days_count" label="工作日" width="70" />
          <el-table-column prop="refundable_count" label="可计退" width="60" />
        </el-table>
        <h4>每日状态</h4>
        <el-table :data="detail.rows" size="small" max-height="360">
          <el-table-column prop="date" label="日期" width="110" />
          <el-table-column prop="am" label="上午" width="80">
            <template #default="{ row }">{{ statusText(row.am, true) }}</template>
          </el-table-column>
          <el-table-column prop="pm" label="下午" width="80">
            <template #default="{ row }">{{ statusText(row.pm, true) }}</template>
          </el-table-column>
          <el-table-column prop="category" label="归类" width="90">
            <template #default="{ row }">{{ categoryText(row.category) }}</template>
          </el-table-column>
        </el-table>
      </div>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { ElMessage } from "element-plus";
import { get, post } from "../api/client";
import type { AttendanceRow, AuditRow, DayView, MonthViewDay, DayCounts, RosterPendingChild } from "../types";
import { STATUS_LABEL } from "../types";
import StatCard from "../components/StatCard.vue";
import { store } from "../store";

const date = ref<string>("");
const month = computed(() => (date.value ? date.value.slice(0, 7) : "2026-09"));
const day = ref<DayView | null>(null);
const monthDays = ref<MonthViewDay[]>([]);
const monthRosterPending = ref<RosterPendingChild[]>([]);
const audits = ref<AuditRow[]>([]);
const exceptionVisible = ref(false);
const exceptionTarget = ref<AttendanceRow | null>(null);
const detailVisible = ref(false);
const detailTarget = ref<AttendanceRow | null>(null);
const detail = ref<{
  present_days: number; absent_days: number;
  segments: { code: string; start_date: string; end_date: string; scope_label: string; working_days_count: number; refundable_count: number }[];
  rows: { date: string; am: string | null; pm: string | null; category: string }[];
} | null>(null);

const exceptionForm = ref({
  scope: "full" as "full" | "am" | "pm",
  leave_type: "sick" as "sick" | "personal" | "other",
  reason: "",
  receiver: "",
});

// 当日确认状态决定可否确认：即使剩余 0 人，未确认的工作日也能「确认今日考勤」
const canConfirm = computed(
  () => !day.value?.confirmed && !!day.value?.is_workday,
);

function statusText(status: string | null, confirmed?: boolean): string {
  if (status === null || status === undefined) return confirmed ? "出勤" : "待确认";
  return STATUS_LABEL[status] ?? status;
}

function tagType(status: string | null): "success" | "warning" | "danger" | "info" {
  if (status === null || status === undefined || status === "pending") return "warning";
  if (status === "present") return "success";
  if (status === "sick") return "danger";
  return "info";
}

function categoryText(category: string): string {
  return {
    full_present: "全天到", partial: "部分到", full_absent: "全天缺", pending: "待确认",
  }[category] ?? category;
}

function categoryTag(category: string): "success" | "warning" | "danger" | "info" {
  const map: Record<string, "success" | "warning" | "danger" | "info"> = {
    full_present: "success", partial: "info", full_absent: "danger", pending: "warning",
  };
  return map[category] ?? "info";
}

function brief(json: string): string {
  if (!json) return "无记录";
  try {
    const obj = JSON.parse(json) as { date?: string; am?: string; pm?: string };
    return `${obj.date} 上午${STATUS_LABEL[obj.am ?? ""] ?? "—"} 下午${STATUS_LABEL[obj.pm ?? ""] ?? "—"}`;
  } catch {
    return json;
  }
}

/** 本地时区安全格式化，避免 toISOString 的 UTC 偏移改变教师选择的日期 */
function localISO(d: Date): string {
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const dd = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${dd}`;
}

/** 各月园历的工作日集合：日期选择器按园历本地日期禁用非工作日 */
const workdaySets = ref(new Map<string, Set<string>>());

async function loadAllCalendars(): Promise<void> {
  const monthsList = store.meta?.months ?? [];
  const map = new Map<string, Set<string>>();
  for (const m of monthsList) {
    try {
      const data = await get<{ days: MonthViewDay[] }>(`/attendance/month?month=${m}`);
      map.set(m, new Set(data.days.filter((d) => d.is_workday).map((d) => d.date)));
    } catch {
      map.set(m, new Set());
    }
  }
  workdaySets.value = map;
}

function disabledDate(d: Date): boolean {
  const iso = localISO(d);
  const monthKey = iso.slice(0, 7);
  const set = workdaySets.value.get(monthKey);
  if (!set) return true; // 未知园历月份不提供选择
  return !set.has(iso);
}

async function loadDay(): Promise<void> {
  if (!date.value) return;
  day.value = await get<DayView>(`/attendance/day?date=${date.value}`);
  await loadAudits();
}

async function loadMonth(): Promise<void> {
  const data = await get<{ days: MonthViewDay[]; roster_pending_children?: RosterPendingChild[] }>(
    `/attendance/month?month=${month.value}`);
  monthDays.value = data.days;
  monthRosterPending.value = data.roster_pending_children ?? [];
}

async function loadAudits(): Promise<void> {
  const data = await get<{ rows: AuditRow[] }>(`/attendance/audit?month=${month.value}`);
  audits.value = data.rows;
}

function selectDate(d: string): void {
  date.value = d;
  void loadDay();
}

async function confirmRest(): Promise<void> {
  await post("/attendance/confirm", { date: date.value });
  ElMessage.success("已确认其余幼儿出勤");
  await loadDay();
  await loadMonth();
}

function openException(row: AttendanceRow): void {
  exceptionTarget.value = row;
  exceptionForm.value = { scope: "full", leave_type: "sick", reason: "", receiver: "" };
  exceptionVisible.value = true;
}

async function submitException(): Promise<void> {
  if (!exceptionTarget.value) return;
  try {
    await post("/attendance/exception", {
      child_id: exceptionTarget.value.child_id,
      date: date.value,
      ...exceptionForm.value,
    });
    ElMessage.success("例外已登记，请假段已同步");
    exceptionVisible.value = false;
    await loadDay();
    await loadMonth();
  } catch (e) {
    ElMessage.error((e as Error).message);
  }
}

async function openDetail(row: AttendanceRow): Promise<void> {
  detailTarget.value = row;
  detailVisible.value = true;
  detail.value = await get(`/attendance/child/${row.child_id}?month=${month.value}`);
}

onMounted(async () => {
  date.value = store.meta?.demo_focus_date ?? "2026-09-25";
  await loadAllCalendars();
  await loadMonth();
  await loadDay();
});

watch(month, () => {
  void loadMonth();
});
</script>
