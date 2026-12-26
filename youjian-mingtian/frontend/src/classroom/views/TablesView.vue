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
        <el-table v-else-if="current.code === '06'" :data="careRows" size="small" border>
          <el-table-column prop="child_code" label="编号" width="60" />
          <el-table-column prop="child_name" label="姓名" width="90" />
          <el-table-column label="整天不在园工作日" min-width="240">
            <template #default="{ row }">{{ row.absent_dates.join("、") || "无" }}</template>
          </el-table-column>
          <el-table-column prop="days" label="天数" width="60" />
          <el-table-column label="执行档位" width="150">
            <template #default="{ row }">
              <span v-if="!row.matched">不足 {{ careTiers[0]?.min_days ?? 10 }} 天 · 不退</span>
              <span v-else-if="row.min_days === careWorkdays">全月 · 100%</span>
              <span v-else>满 {{ row.min_days }} 天 · {{ Math.round(row.ratio * 100) }}%</span>
            </template>
          </el-table-column>
          <el-table-column :label="`退费金额（基数 ￥${fmtCents(careBase)}）`" width="150">
            <template #default="{ row }">￥{{ fmtCents(row.amount_cents) }}</template>
          </el-table-column>
        </el-table>

        <!-- 07 月度请假统计 -->
        <el-table v-else-if="current.code === '07'" :data="stat07Rows" size="small" border>
          <el-table-column prop="class_name" label="班级" width="90" />
          <el-table-column prop="teacher_name" label="班主任" width="80" />
          <el-table-column prop="child_name" label="请假学生" width="90" />
          <el-table-column prop="count" label="人次" width="60" />
          <el-table-column label="核定请假日期" min-width="300">
            <template #default="{ row }">{{ row.dates.join("、") }}</template>
          </el-table-column>
          <el-table-column prop="receipt_date" label="收条时间" width="110" />
        </el-table>

        <!-- 08 伙食费 -->
        <el-table v-else-if="current.code === '08'" :data="mealRows" size="small" border>
          <el-table-column prop="child_code" label="编号" width="60" />
          <el-table-column prop="child_name" label="姓名" width="90" />
          <el-table-column prop="segment_code" label="请假段" width="90" />
          <el-table-column label="核定请假日期" min-width="280">
            <template #default="{ row }">{{ row.dates.join("、") }}</template>
          </el-table-column>
          <el-table-column prop="days" label="天数" width="60" />
          <el-table-column label="金额" width="100">
            <template #default="{ row }">￥{{ fmtCents(row.amount_cents) }}</template>
          </el-table-column>
        </el-table>

        <!-- 09 晚托 -->
        <el-table v-else-if="current.code === '09'" :data="afterschoolRows" size="small" border>
          <el-table-column prop="child_code" label="编号" width="60" />
          <el-table-column prop="child_name" label="姓名" width="90" />
          <el-table-column label="报名缴费状态" width="110">
            <template #default="{ row }">
              {{ row.enrolled ? (row.paid ? "已报名已缴费" : "已报名未缴费") : "未参加晚托" }}
            </template>
          </el-table-column>
          <el-table-column label="核定状态" width="120">
            <template #default="{ row }">{{ statusLabel(row.status, row.count) }}</template>
          </el-table-column>
          <el-table-column label="退费金额" min-width="200">
            <template #default="{ row }">{{ row.amount_cents === null ? "—" : "￥" + fmtCents(row.amount_cents) }}</template>
          </el-table-column>
        </el-table>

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
  AfterschoolRow, CareRow, MealRow, RefundData, Report07Row, SicknessRow,
} from "../types";
import { fmtCents } from "../types";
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
const mealRows = ref<MealRow[]>([]);
const afterschoolRows = ref<AfterschoolRow[]>([]);
const sicknessRows = ref<SicknessRow[]>([]);

const drawerTitle = computed(() => `${current.value.code} ${current.value.name}（${month.value}）`);

function statusLabel(status: string, count: number | null): string {
  if (status === "assessed") return `已核定 ${count ?? 0} 次`;
  if (status === "zero_confirmed") return "已确认零次";
  if (status === "paid_unassessed") return "已缴费未核定";
  if (status === "enrolled_unpaid") return "已报名未缴费";
  return "未参加晚托";
}

const basicColumns = computed(() => BASIC_COLUMNS[current.value.code] ?? []);

async function loadPreview(): Promise<void> {
  loading.value = true;
  drawerError.value = "";
  const code = current.value.code;
  try {
    if (["01", "02", "03", "04", "05"].includes(code)) {
      const data = await get<{ rows: Record<string, string | null>[] }>(`/reports/${code}?month=${month.value}`);
      basicRows.value = data.rows;
    } else if (code === "06") {
      const data = await get<RefundData>(`/refunds?month=${month.value}`);
      careRows.value = data.care.rows;
      careBase.value = data.config.care_base_cents;
      careWorkdays.value = data.config.workdays;
      careTiers.value = data.config.care_tiers;
    } else if (code === "07") {
      const data = await get<{ rows: Report07Row[] }>(`/reports/07?month=${month.value}`);
      stat07Rows.value = data.rows;
    } else if (code === "08") {
      const data = await get<RefundData>(`/refunds?month=${month.value}`);
      mealRows.value = data.meal.rows;
    } else if (code === "09") {
      const data = await get<RefundData>(`/refunds?month=${month.value}`);
      afterschoolRows.value = data.afterschool.rows;
    } else if (code === "11") {
      const data = await get<{ rows: SicknessRow[] }>(`/reports/11?month=${month.value}`);
      sicknessRows.value = data.rows;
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
