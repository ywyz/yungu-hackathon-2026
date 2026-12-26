<template>
  <div>
    <h2 class="page-title">表格中心 · 一次录入，多表复用</h2>
    <p class="page-sub">同一份基础数据自动复用到 01-11 号表格；06-11 完整生成，01-05 字段映射与档案复用。虚构演示数据。</p>

    <div class="panel">
      <div style="display: flex; gap: 10px; align-items: center;">
        <span>月份</span>
        <el-select v-model="month" style="width: 130px;" @change="loadCurrent">
          <el-option v-for="m in months" :key="m" :value="m" :label="m" />
        </el-select>
        <span class="muted">当前预览：{{ currentLabel }}</span>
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
        </el-card>
      </div>
    </div>

    <el-drawer v-model="drawerVisible" :title="drawerTitle" size="72%">
      <div class="print-area" v-if="currentReport">
        <!-- 01-05 档案映射表 -->
        <div v-if="['01', '02', '03', '04', '05'].includes(current.code)" class="a4-page">
          <div class="print-doc-title">{{ current.code }} {{ current.name }}</div>
          <div class="print-meta">
            <span>班级：{{ childRows[0]?.class_name || '—' }}</span>
            <span>虚构演示数据</span>
          </div>
          <table class="sickness-print-table">
            <thead><tr><th v-for="c in currentColumns" :key="c">{{ c }}</th></tr></thead>
            <tbody>
              <tr v-for="r in childRows" :key="r.code">
                <td v-for="c in currentKeys" :key="c">{{ r[c] }}</td>
              </tr>
            </tbody>
          </table>
          <p class="muted" style="margin-top: 8px;">字段映射自幼儿名册，编辑名册后自动同步。</p>
        </div>

        <!-- 06 保教费退费 -->
        <div v-else-if="current.code === '06'" class="a4-page">
          <div class="print-doc-title">06 学期保教费退费（{{ month }}）</div>
          <div class="print-meta"><span>{{ report06?.class_name }}</span><span>虚构演示数据</span></div>
          <table class="sickness-print-table">
            <thead><tr><th>编号</th><th>姓名</th><th>整天缺勤工作日</th><th>天数</th><th>档位比例</th><th>退费金额</th></tr></thead>
            <tbody>
              <tr v-for="r in report06?.rows ?? []" :key="r.child_code">
                <td>{{ r.child_code }}</td><td>{{ r.child_name }}</td>
                <td>{{ r.absent_dates.join("、") || "无" }}</td>
                <td>{{ r.days }}</td>
                <td>{{ r.matched ? Math.round(r.ratio * 100) + "%" : "不退" }}</td>
                <td>￥{{ fmtCents(r.amount_cents) }}</td>
              </tr>
            </tbody>
          </table>
          <p style="text-align: right; margin-top: 8px;">合计：￥{{ fmtCents(report06?.total_cents ?? 0) }}</p>
        </div>

        <!-- 07 月度请假统计（每页 8 行） -->
        <div v-else-if="current.code === '07'" class="a4-page">
          <div class="print-doc-title">07 月度请假统计（{{ month }}）</div>
          <div class="print-meta"><span>{{ report07?.rows[0]?.class_name }}</span><span>虚构演示数据</span></div>
          <table class="sickness-print-table">
            <thead><tr><th>班级</th><th>班主任</th><th>请假学生</th><th>人次</th><th>核定请假日期</th><th>收条时间</th></tr></thead>
            <tbody>
              <tr v-for="r in report07?.rows ?? []" :key="r.segment_code">
                <td>{{ r.class_name }}</td><td>{{ r.teacher_name }}</td>
                <td>{{ r.child_name }}</td><td>{{ r.count }}</td>
                <td>{{ r.dates.join("、") }}</td><td>{{ r.receipt_date }}</td>
              </tr>
              <tr>
                <td colspan="3">合计</td>
                <td>{{ report07?.total_count }}</td>
                <td colspan="2"></td>
              </tr>
            </tbody>
          </table>
          <p class="muted" style="margin-top: 6px;">每页 8 行；末尾保留签字位置；单独一天或半天请假不进入本表。</p>
          <div style="margin-top: 26mm; display: flex; justify-content: space-around;">
            <span>班主任签字：__________</span><span>园务审核：__________</span>
          </div>
        </div>

        <!-- 08 伙食费退费 -->
        <div v-else-if="current.code === '08'" class="a4-page">
          <div class="print-doc-title">08 伙食费退费（{{ month }}）</div>
          <div class="print-meta"><span>{{ report08?.class_name }}</span><span>虚构演示数据</span></div>
          <table class="sickness-print-table">
            <thead><tr><th>编号</th><th>姓名</th><th>请假段</th><th>核定请假日期</th><th>天数</th><th>日单价</th><th>金额</th></tr></thead>
            <tbody>
              <tr v-for="r in report08?.rows ?? []" :key="r.segment_code + r.child_code">
                <td>{{ r.child_code }}</td><td>{{ r.child_name }}</td><td>{{ r.segment_code }}</td>
                <td>{{ r.dates.join("、") }}</td><td>{{ r.days }}</td>
                <td>￥{{ fmtCents(r.rate_cents) }}</td><td>￥{{ fmtCents(r.amount_cents) }}</td>
              </tr>
            </tbody>
          </table>
          <p style="text-align: right; margin-top: 8px;">
            合计 {{ report08?.total_days }} 天 · ￥{{ fmtCents(report08?.total_cents ?? 0) }}
          </p>
        </div>

        <!-- 09 延时（晚托）服务费退费 -->
        <div v-else-if="current.code === '09'" class="a4-page">
          <div class="print-doc-title">09 延时服务费退费（{{ month }}）</div>
          <div class="print-meta"><span>{{ report09?.class_name }}</span><span>虚构演示数据</span></div>
          <table class="sickness-print-table">
            <thead><tr><th>编号</th><th>姓名</th><th>报名缴费状态</th><th>核定次数</th><th>退费金额</th></tr></thead>
            <tbody>
              <tr v-for="r in report09?.rows ?? []" :key="r.child_code">
                <td>{{ r.child_code }}</td><td>{{ r.child_name }}</td>
                <td>{{ r.enrolled ? (r.paid ? "已报名已缴费" : "已报名未缴费") : "未参加" }}</td>
                <td>{{ r.count ?? "—" }}</td>
                <td>{{ r.amount_cents === null ? "—" : "￥" + fmtCents(r.amount_cents) }}</td>
              </tr>
            </tbody>
          </table>
          <p style="text-align: right; margin-top: 8px;">合计：￥{{ fmtCents(report09?.total_cents ?? 0) }}</p>
        </div>

        <!-- 10 请假条（每页三张） -->
        <template v-else-if="current.code === '10'">
          <LeaveNotePreview :pages="report10?.pages ?? []" />
          <p class="muted" style="text-align: center;">共 {{ report10?.notes.length ?? 0 }} 张 · 每页三张 · 最后一页留白</p>
        </template>

        <!-- 11 病缺追踪（A4 横向） -->
        <div v-else-if="current.code === '11'" class="a4-page a4-landscape">
          <div class="print-doc-title">11 因病缺勤追踪登记表</div>
          <div class="print-meta"><span>{{ report11?.rows[0]?.class_name }}</span><span>{{ report11?.from }} ~ {{ report11?.to }}</span><span>虚构演示数据</span></div>
          <table class="sickness-print-table">
            <thead><tr>
              <th>B 日期</th><th>C 班级</th><th>D 幼儿姓名</th><th>E 性别</th><th>F 缺勤原因</th>
              <th>G 是否就医</th><th>H 目前状况</th><th>I 家长姓名</th><th>J 电访老师</th><th>K 备注</th>
            </tr></thead>
            <tbody>
              <tr v-for="r in report11?.rows ?? []" :key="r.id">
                <td>{{ r.date }}</td><td>{{ r.class_name }}</td><td>{{ r.child_name }}</td>
                <td>{{ r.gender }}</td><td>{{ r.reason }}</td>
                <td>{{ r.medical_status === "unknown" ? "" : r.medical_display }}</td>
                <td>{{ r.current_condition }}</td><td>{{ r.parent_name }}</td>
                <td>{{ r.caller_teacher }}</td><td>{{ r.remark }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
      <template #footer>
        <el-button @click="drawerVisible = false">取消（不标记打印）</el-button>
        <el-button type="primary" @click="printArea(current.code === '11')">打印 / 另存为 PDF</el-button>
      </template>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { get } from "../api/client";
import type {
  CareRow, ChildRow, MealRow, NotePayload, Report07Row, SicknessRow,
} from "../types";
import { fmtCents } from "../types";
import LeaveNotePreview from "../components/LeaveNotePreview.vue";
import { printArea } from "../utils/print";
import { store } from "../store";

interface TemplateDef { code: string; name: string; full: boolean; desc: string }

const templates: TemplateDef[] = [
  { code: "01", name: "学籍信息", full: false, desc: "字段映射自幼儿档案" },
  { code: "02", name: "儿童入园登记", full: false, desc: "入园信息档案复用" },
  { code: "03", name: "班级缴费", full: false, desc: "缴费人与持卡人信息" },
  { code: "04", name: "晚托缴费", full: false, desc: "晚托报名与缴费状态" },
  { code: "05", name: "医保参保登记", full: false, desc: "医保登记状态映射" },
  { code: "06", name: "学期保教费退费", full: true, desc: "按整天缺勤工作日分档生成" },
  { code: "07", name: "月度请假统计", full: true, desc: "扣除首日后的核定日期，每页 8 行" },
  { code: "08", name: "伙食费退费", full: true, desc: "每段扣除首日，跨月只扣一次" },
  { code: "09", name: "延时服务费退费", full: true, desc: "晚托核定次数独立计算" },
  { code: "10", name: "单次请假条", full: true, desc: "按名册顺序每页三张" },
  { code: "11", name: "因病缺勤追踪登记表", full: true, desc: "B-K 十栏，A4 横向" },
];

const month = ref("2026-09");
const months = computed(() => store.meta?.months ?? [month.value]);
const current = ref<TemplateDef>(templates[0]);
const drawerVisible = ref(false);
const childRows = ref<ChildRow[]>([]);
const report06 = ref<{ class_name: string; rows: CareRow[]; total_cents: number } | null>(null);
const report07 = ref<{ rows: Report07Row[]; total_count: number } | null>(null);
const report08 = ref<{ class_name: string; rows: MealRow[]; total_days: number; total_cents: number } | null>(null);
const report09 = ref<{ class_name: string; rows: { child_code: string; child_name: string; enrolled: boolean; paid: boolean; count: number | null; amount_cents: number | null }[]; total_cents: number } | null>(null);
const report10 = ref<{ notes: NotePayload[]; pages: NotePayload[][] } | null>(null);
const report11 = ref<{ rows: SicknessRow[]; from: string; to: string } | null>(null);
const currentReport = ref(true);

const drawerTitle = computed(() => `${current.value.code} ${current.value.name}（${month.value}）`);
const currentLabel = computed(() => `${current.value.code} ${current.value.name}`);

const basicColumns: Record<string, string[]> = {
  "01": ["编号", "姓名", "性别", "出生日期", "班级", "入园日期", "在园状态"],
  "02": ["编号", "姓名", "性别", "出生日期", "入园日期", "监护人", "缴费人", "持卡人（别名）"],
  "03": ["编号", "姓名", "缴费状态", "缴费人", "持卡人（别名）", "退费账户核验"],
  "04": ["编号", "姓名", "晚托报名", "晚托缴费", "当月核定"],
  "05": ["编号", "姓名", "性别", "医保登记", "监护人"],
};

const basicKeys: Record<string, (keyof ChildRow)[]> = {
  "01": ["code", "name", "gender", "birth_date", "class_name", "enroll_date", "status"],
  "02": ["code", "name", "gender", "birth_date", "enroll_date", "guardian_name", "payer_name", "cardholder_alias"],
  "03": ["code", "name", "payment_status", "payer_name", "cardholder_alias", "refund_account_verified"],
  "04": ["code", "name", "afterschool_enrolled", "afterschool_paid", "afterschool_paid"],
  "05": ["code", "name", "gender", "insurance_status", "guardian_name"],
};

const currentColumns = computed(() => basicColumns[current.value.code] ?? []);
const currentKeys = computed(() => basicKeys[current.value.code] ?? []);

async function loadCurrent(): Promise<void> {
  const code = current.value.code;
  if (["01", "02", "03", "04", "05"].includes(code)) {
    const data = await get<{ rows: ChildRow[] }>(`/reports/${code}`);
    childRows.value = data.rows;
    return;
  }
  if (code === "06") report06.value = await get(`/reports/06?month=${month.value}`);
  else if (code === "07") report07.value = await get(`/reports/07?month=${month.value}`);
  else if (code === "08") report08.value = await get(`/reports/08?month=${month.value}`);
  else if (code === "09") report09.value = await get(`/reports/09?month=${month.value}`);
  else if (code === "10") report10.value = await get(`/reports/10?month=${month.value}`);
  else if (code === "11") report11.value = await get(`/reports/11?month=${month.value}`);
}

async function open(t: TemplateDef): Promise<void> {
  current.value = t;
  drawerVisible.value = true;
  await loadCurrent();
}

onMounted(() => {
  month.value = store.meta?.demo_focus_date.slice(0, 7) ?? "2026-09";
});
</script>
