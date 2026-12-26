<template>
  <div>
    <h2 class="page-title">表格中心 · 一次录入，多表复用</h2>
    <p class="page-sub">同一份基础数据自动复用到 01-11 号表格；06-11 完整生成，01-05 字段映射与档案复用。虚构演示数据。</p>

    <div class="panel">
      <div style="display: flex; gap: 10px; align-items: center;">
        <span>月份</span>
        <el-select v-model="month" style="width: 130px;">
          <el-option v-for="m in months" :key="m" :value="m" :label="m" />
        </el-select>
        <span class="muted">点击「预览」查看数据；「打印」按 A4 版式输出（10 号每页三张、07 号每页 8 行、11 号横向 B-K 列）</span>
      </div>

      <div style="display: grid; grid-template-columns: repeat(auto-fill, minmax(240px, 1fr)); gap: 12px; margin-top: 14px;">
        <el-card v-for="t in templates" :key="t.code" shadow="hover" body-style="padding: 12px;">
          <div style="display: flex; justify-content: space-between; align-items: center;">
            <b>{{ t.code }} {{ t.name }}</b>
            <el-tag size="small" :type="t.full ? 'success' : 'info'" effect="plain">
              {{ t.full ? "完整生成" : "字段映射" }}
            </el-tag>
          </div>
          <p class="muted" style="margin: 8px 0 10px;">{{ t.desc }}</p>
          <el-button size="small" type="primary" plain @click="open(t)">预览</el-button>
          <el-button v-if="t.code !== '10'" size="small" @click="print(t)">打印</el-button>
          <el-button v-else size="small" @click="print10">打印全部请假条</el-button>
        </el-card>
      </div>
    </div>

    <el-drawer v-model="drawerVisible" :title="drawerTitle" size="70%">
      <div v-if="loading" style="color: #7b8a80;">加载中……</div>
      <div v-else-if="drawerError" style="color: #c96f5e;">{{ drawerError }}</div>
      <div v-else>
        <!-- 01-05：字段映射预览 -->
        <el-table v-if="['01', '02', '03', '04', '05'].includes(current.code)" :data="basicRows" size="small" border>
          <el-table-column v-for="col in basicColumns" :key="col.key" :prop="col.key" :label="col.label" min-width="90">
            <template #default="{ row }">
              {{ row[col.key] === null || row[col.key] === undefined ? "—" : row[col.key] }}
            </template>
          </el-table-column>
        </el-table>

        <!-- 06 保教费 -->
        <div v-else-if="current.code === '06'">
          <el-alert v-if="refundMeta?.care?.cannot_compute" type="error" :closable="false" style="margin-bottom: 10px;"
            title="当月工作日数为 0，保教费退费不能计算（不按全月档出确定金额）" />
          <el-alert v-if="refundMeta?.calendar_conflict" type="error" :closable="false" style="margin-bottom: 10px;"
            :title="`园历 ${refundMeta?.calendar_conflict.calendar} 个工作日与配置 ${refundMeta?.calendar_conflict.config} 天不符，保教费待核，禁止自动定案`" />
          <el-alert v-if="refundMeta?.tier_conflict" type="error" :closable="false" style="margin-bottom: 10px;"
            title="财务表与通用试算存在冲突，暂停定案，金额待核，不允许据此确定最终退费" />
          <el-alert v-if="refundMeta?.care?.full_month_pending" type="warning" :closable="false" style="margin-bottom: 10px;"
            title="全月 100% 档须核实整月实际不在园，该档金额待核" />
          <el-alert v-if="refundMeta?.attendance_pending" type="warning" :closable="false" style="margin-bottom: 10px;"
            :title="`考勤未确认（${refundMeta?.pending_dates.join('、')}），本表金额为试算`" />
          <el-table :data="careRows" size="small" border>
            <el-table-column prop="child_code" label="编号" width="60" />
            <el-table-column prop="child_name" label="姓名" width="90" />
            <el-table-column label="整天不在园工作日" min-width="240">
              <template #default="{ row }">{{ row.absent_dates.join("、") || "无" }}</template>
            </el-table-column>
            <el-table-column prop="days" label="天数" width="60" />
            <el-table-column label="执行档位" width="150">
              <template #default="{ row }">
                <span v-if="!row.matched">不足 {{ careTiers[0]?.min_days ?? 10 }} 天 · 不退</span>
                <span v-else-if="row.full_month_pending">全月 · 100% 待核</span>
                <span v-else-if="row.min_days === careWorkdays">全月 · 100%</span>
                <span v-else>满 {{ row.min_days }} 天 · {{ Math.round(row.ratio * 100) }}%</span>
              </template>
            </el-table-column>
            <el-table-column :label="`退费金额（基数 ￥${fmtCents(careBase)}）`" width="150">
              <template #default="{ row }">
                <span v-if="row.amount_cents !== null">￥{{ fmtCents(row.amount_cents) }}</span>
                <span v-else class="muted">待核</span>
              </template>
            </el-table-column>
          </el-table>
          <p class="muted" style="margin-top: 8px;">财务版本：{{ refundMeta?.config.rule_version }}</p>
        </div>

        <!-- 07 月度请假统计 -->
        <div v-else-if="current.code === '07'">
          <el-alert v-if="stat07Pending" type="warning" :closable="false" style="margin-bottom: 10px;"
            :title="`考勤未确认（${stat07PendingDates.join('、')}），本表为草稿试算`" />
          <el-table :data="stat07Rows" size="small" border>
          <el-table-column prop="class_name" label="班级" width="90" />
          <el-table-column prop="teacher_name" label="班主任" width="80" />
          <el-table-column prop="child_name" label="请假学生" width="90" />
          <el-table-column prop="count" label="人次" width="60" />
          <el-table-column label="核定请假日期" min-width="300">
            <template #default="{ row }">{{ row.dates.join("、") }}</template>
          </el-table-column>
          <el-table-column prop="receipt_date" label="收条时间" width="110" />
          </el-table>
        </div>

        <!-- 08 伙食费：按幼儿汇总，可展开各段 -->
        <div v-else-if="current.code === '08'">
          <el-alert v-if="refundMeta?.attendance_pending" type="warning" :closable="false" style="margin-bottom: 10px;"
            :title="`考勤未确认（${refundMeta?.pending_dates.join('、')}），本表金额为试算`" />
          <el-table :data="mealRows" size="small" border>
            <el-table-column type="expand">
              <template #default="{ row }">
                <div style="padding: 6px 24px;">
                  <el-table :data="row.segments" size="small" border>
                    <el-table-column prop="segment_code" label="请假段" width="100" />
                    <el-table-column label="核定请假日期（按段扣除首日）" min-width="240">
                      <template #default="{ row: seg }">{{ seg.dates.join("、") }}</template>
                    </el-table-column>
                    <el-table-column prop="days" label="天数" width="60" />
                    <el-table-column label="金额" width="100">
                      <template #default="{ row: seg }">￥{{ fmtCents(seg.amount_cents) }}</template>
                    </el-table-column>
                  </el-table>
                </div>
              </template>
            </el-table-column>
            <el-table-column prop="child_code" label="编号" width="60" />
            <el-table-column prop="child_name" label="姓名" width="90" />
            <el-table-column label="请假段" width="140">
              <template #default="{ row }">{{ row.segments.map((s: { segment_code: string }) => s.segment_code).join("、") }}</template>
            </el-table-column>
            <el-table-column label="核定请假日期" min-width="260">
              <template #default="{ row }">{{ row.dates.join("、") }}</template>
            </el-table-column>
            <el-table-column prop="days" label="天数" width="60" />
            <el-table-column label="金额" width="100">
              <template #default="{ row }">￥{{ fmtCents(row.amount_cents) }}</template>
            </el-table-column>
          </el-table>
        </div>

        <!-- 09 晚托：仅列符合条件者，独立中行核验状态 -->
        <div v-else-if="current.code === '09'">
          <el-alert v-if="refundMeta?.afterschool?.cannot_compute" type="error" :closable="false"
            title="当月工作日数为 0，晚托退费不能计算" />
          <el-alert v-if="refundMeta?.afterschool?.calendar_conflict" type="error" :closable="false"
            :title="`园历 ${refundMeta?.afterschool.calendar_conflict.calendar} 个工作日与配置 ${refundMeta?.afterschool.calendar_conflict.config} 天不符，合计待核`" />
          <el-alert v-if="refundMeta?.afterschool?.assessment_conflicts?.length" type="warning" :closable="false"
            :title="`核定次数超过当月工作日，需复核（超次者金额未知，不计入确定合计）：${refundMeta?.afterschool.assessment_conflicts.map((c) => `${c.child_name}（${c.child_code}）${c.count} 次 > ${c.workdays} 天`).join('；')}`" />
          <el-alert v-if="refundMeta?.afterschool?.amount_unknown && !refundMeta?.afterschool?.cannot_compute"
            type="warning" :closable="false"
            title="尚有次数未核定（金额未知）或超次待复核的幼儿：合计待核；已明确核零/核定正数者金额确定" />
          <el-alert v-if="refundMeta?.afterschool?.account_pending" type="warning" :closable="false"
            title="收款资料待核（中行核验状态），金额保留，暂不能完整出表" />
          <el-table :data="afterschoolRows" size="small" border style="margin-top: 8px;">
            <el-table-column prop="child_code" label="编号" width="60" />
            <el-table-column prop="child_name" label="姓名" width="90" />
            <el-table-column label="核定状态" width="120">
              <template #default="{ row }">
                {{ statusLabel(row.status, row.count) }}
                <span v-if="row.over_workdays" class="muted">（超次，待复核）</span>
              </template>
            </el-table-column>
            <el-table-column prop="workdays" label="当月工作日" width="90" />
            <el-table-column label="中行核验状态" width="110">
              <template #default="{ row }">{{ row.account_label }}</template>
            </el-table-column>
            <el-table-column label="退费金额" min-width="200">
              <template #default="{ row }">
                <span v-if="row.amount_cents !== null">￥{{ fmtCents(row.amount_cents) }}</span>
                <span v-else class="muted">{{ row.over_workdays ? "超次待复核" : "未核（待核）" }}</span>
              </template>
            </el-table-column>
          </el-table>
          <p class="muted" style="margin-top: 8px;" v-if="refundMeta?.afterschool?.total_pending">
            合计 ￥{{ fmtCents(refundMeta?.afterschool?.total_cents ?? 0) }}（合计待核，不出确定总额）
          </p>
        </div>

        <!-- 11 病缺追踪 -->
        <el-table v-else-if="current.code === '11'" :data="sicknessRows" size="small" border>
          <el-table-column prop="date" label="B 日期" width="95" />
          <el-table-column prop="class_name" label="C 班级" width="85" />
          <el-table-column prop="child_name" label="D 幼儿姓名" width="95" />
          <el-table-column prop="gender" label="E 性别" width="55" />
          <el-table-column prop="reason" label="F 缺勤原因" min-width="120" />
          <el-table-column label="G 是否就医" width="85">
            <template #default="{ row }">{{ row.medical_display }}</template>
          </el-table-column>
          <el-table-column prop="current_condition" label="H 目前状况" min-width="120" />
          <el-table-column prop="parent_name" label="I 家长姓名" width="105" />
          <el-table-column prop="caller_teacher" label="J 电访老师" width="85" />
          <el-table-column prop="remark" label="K 备注" min-width="95" />
        </el-table>

        <!-- 10 单次请假条：预览每页三张版式（与打印同一数据与版式） -->
        <div v-else-if="current.code === '10'">
          <p class="muted" style="margin-top: 0;">
            共 {{ notePages.flat().length }} 张，按名册顺序每页三张，共 {{ notePages.length }} 页；
            最后一页不足三张时留白。打印/另存 PDF 与本预览共用同一数据与版式。
          </p>
          <LeaveNotePreview :pages="notePages" />
        </div>
      </div>
      <template #footer>
        <el-button @click="drawerVisible = false">关闭预览</el-button>
        <el-button type="primary" @click="print(current)">
          {{ current.code === "10" ? "打印全部请假条" : "打印 / 另存为 PDF" }}
        </el-button>
      </template>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { ElMessage } from "element-plus";
import { get } from "../api/client";
import type {
  AfterschoolRow, CareRow, MealRow, NotePayload, RefundData, Report07Row, SicknessRow,
} from "../types";
import { fmtCents } from "../types";
import LeaveNotePreview from "../components/LeaveNotePreview.vue";
import { requestPrint } from "../utils/print";
import { notesPrintJob, tablePrintJob } from "../utils/printJobs";
import { store } from "../store";

interface TemplateDef { code: string; name: string; full: boolean; desc: string }

const templates: TemplateDef[] = [
  { code: "01", name: "学籍信息", full: false, desc: "字段映射自幼儿档案" },
  { code: "02", name: "儿童入园登记", full: false, desc: "入园信息档案复用" },
  { code: "03", name: "班级缴费", full: false, desc: "缴费人与持卡人信息" },
  { code: "04", name: "晚托缴费", full: false, desc: "晚托报名、缴费与当月核定" },
  { code: "05", name: "医保参保登记", full: false, desc: "医保登记状态映射" },
  { code: "06", name: "学期保教费退费", full: true, desc: "按整天缺勤工作日分档生成" },
  { code: "07", name: "月度请假统计", full: true, desc: "扣除首日后的核定日期，每页 8 行" },
  { code: "08", name: "伙食费退费", full: true, desc: "每段扣除首日，跨月只扣一次" },
  { code: "09", name: "延时服务费退费", full: true, desc: "晚托核定次数独立计算" },
  { code: "10", name: "单次请假条", full: true, desc: "按名册顺序每页三张" },
  { code: "11", name: "因病缺勤追踪登记表", full: true, desc: "B-K 十栏，A4 横向" },
];

const BASIC_COLUMNS: Record<string, { key: string; label: string }[]> = {
  "01": [
    { key: "child_code", label: "编号" }, { key: "child_name", label: "姓名" }, { key: "gender", label: "性别" },
    { key: "birth_date", label: "出生日期" }, { key: "class_name", label: "班级" },
    { key: "enroll_date", label: "入园日期" }, { key: "status_label", label: "在园状态" },
  ],
  "02": [
    { key: "child_code", label: "编号" }, { key: "child_name", label: "姓名" }, { key: "gender", label: "性别" },
    { key: "birth_date", label: "出生日期" }, { key: "enroll_date", label: "入园日期" },
    { key: "guardian_name", label: "监护人" }, { key: "payer_name", label: "缴费人" },
    { key: "cardholder_alias", label: "持卡人（别名）" },
  ],
  "03": [
    { key: "child_code", label: "编号" }, { key: "child_name", label: "姓名" },
    { key: "payment_label", label: "缴费状态" }, { key: "payer_name", label: "缴费人" },
    { key: "cardholder_alias", label: "持卡人（别名）" }, { key: "account_label", label: "退费账户核验" },
  ],
  "04": [
    { key: "child_code", label: "编号" }, { key: "child_name", label: "姓名" },
    { key: "enrolled_label", label: "晚托报名" }, { key: "paid_label", label: "晚托缴费" },
    { key: "assess_label", label: "当月核定" },
  ],
  "05": [
    { key: "child_code", label: "编号" }, { key: "child_name", label: "姓名" }, { key: "gender", label: "性别" },
    { key: "insurance_label", label: "医保登记" }, { key: "guardian_name", label: "监护人" },
  ],
};

const month = ref("2026-09");
const months = computed(() => store.meta?.months ?? [month.value]);
const current = ref<TemplateDef>(templates[0]);
const drawerVisible = ref(false);
const loading = ref(false);
const drawerError = ref("");
const basicRows = ref<Record<string, string | null>[]>([]);
const careRows = ref<CareRow[]>([]);
const careBase = ref(0);
const careWorkdays = ref(19);
const careTiers = ref<{ ratio: number; min_days: number | null }[]>([]);
const stat07Rows = ref<Report07Row[]>([]);
const stat07Pending = ref(false);
const stat07PendingDates = ref<string[]>([]);
const mealRows = ref<MealRow[]>([]);
const afterschoolRows = ref<AfterschoolRow[]>([]);
const sicknessRows = ref<SicknessRow[]>([]);
const notePages = ref<NotePayload[][]>([]);
const refundMeta = ref<RefundData | null>(null);

const drawerTitle = computed(() => `${current.value.code} ${current.value.name}（${month.value}）`);

function statusLabel(status: string, count: number | null): string {
  if (status === "assessed") return `已核定 ${count ?? 0} 次`;
  if (status === "zero_confirmed") return "已确认零次";
  if (status === "paid_unassessed") return "已缴费未核定";
  return status;
}

const basicColumns = computed(() => BASIC_COLUMNS[current.value.code] ?? []);

async function loadPreview(): Promise<void> {
  loading.value = true;
  drawerError.value = "";
  refundMeta.value = null;
  const code = current.value.code;
  try {
    if (["01", "02", "03", "04", "05"].includes(code)) {
      const data = await get<{ rows: Record<string, string | null>[] }>(`/reports/${code}?month=${month.value}`);
      basicRows.value = data.rows;
    } else if (code === "06") {
      const data = await get<RefundData>(`/refunds?month=${month.value}`);
      refundMeta.value = data;
      careRows.value = data.care.rows;
      careBase.value = data.config.care_base_cents;
      careWorkdays.value = data.config.workdays;
      careTiers.value = data.config.care_tiers;
    } else if (code === "07") {
      const data = await get<{ rows: Report07Row[]; attendance_pending?: boolean;
        pending_dates?: string[] }>(`/reports/07?month=${month.value}`);
      stat07Rows.value = data.rows;
      stat07Pending.value = !!data.attendance_pending;
      stat07PendingDates.value = data.pending_dates ?? [];
    } else if (code === "08") {
      const data = await get<RefundData>(`/refunds?month=${month.value}`);
      refundMeta.value = data;
      mealRows.value = data.meal.rows;
    } else if (code === "09") {
      const data = await get<RefundData>(`/refunds?month=${month.value}`);
      refundMeta.value = data;
      afterschoolRows.value = data.afterschool.rows;
    } else if (code === "11") {
      const data = await get<{ rows: SicknessRow[] }>(`/reports/11?month=${month.value}`);
      sicknessRows.value = data.rows;
    } else if (code === "10") {
      // 10 号预览与打印共用同一数据（/reports/10）与同一版式（每页三张、末页留白）
      const data = await get<{ notes: NotePayload[] }>(`/reports/10?month=${month.value}`);
      const pages: NotePayload[][] = [];
      for (let i = 0; i < data.notes.length; i += 3) {
        pages.push(data.notes.slice(i, i + 3));
      }
      notePages.value = data.notes.length ? pages : [];
    }
  } catch (e) {
    drawerError.value = `数据加载失败：${(e as Error).message}`;
  } finally {
    loading.value = false;
  }
}

async function open(t: TemplateDef): Promise<void> {
  current.value = t;
  drawerVisible.value = true;
  await loadPreview();
}

async function print(t: TemplateDef): Promise<void> {
  try {
    await requestPrint(await tablePrintJob(t.code, month.value));
  } catch (e) {
    ElMessage.error(`打印已取消：${(e as Error).message}`);
  }
}

async function print10(): Promise<void> {
  try {
    await requestPrint(await notesPrintJob(month.value));
  } catch (e) {
    ElMessage.error(`打印已取消：${(e as Error).message}`);
  }
}

onMounted(() => {
  month.value = store.meta?.demo_focus_date.slice(0, 7) ?? "2026-09";
});
</script>
