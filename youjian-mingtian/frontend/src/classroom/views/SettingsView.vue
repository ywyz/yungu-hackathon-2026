<template>
  <div>
    <h2 class="page-title">班级设置 · 班级、园历与财务规则</h2>
    <p class="page-sub">教师、班级、学期、园历和费率均为可替换的数据来源，不写死在页面里。虚构演示数据。</p>

    <div class="panel">
      <h3 style="margin-top: 0;">班级信息</h3>
      <el-form :model="classroomForm" label-width="100px" inline>
        <el-form-item label="班级名称"><el-input v-model="classroomForm.name" style="width: 160px;" /></el-form-item>
        <el-form-item label="班主任"><el-input v-model="classroomForm.teacher_name" style="width: 120px;" /></el-form-item>
        <el-form-item label="学期"><el-input v-model="classroomForm.semester" style="width: 180px;" /></el-form-item>
        <el-form-item label="演示聚焦日期">
          <el-date-picker v-model="classroomForm.demo_focus_date" value-format="YYYY-MM-DD" style="width: 150px;" />
        </el-form-item>
        <el-form-item>
          <el-button type="primary" @click="saveClassroom">保存班级信息</el-button>
        </el-form-item>
      </el-form>
    </div>

    <div class="panel">
      <h3 style="margin-top: 0;">月度财务与园历配置</h3>
      <div style="display: flex; gap: 10px; align-items: center;">
        <el-select v-model="month" style="width: 130px;">
          <el-option v-for="m in months" :key="m" :value="m" :label="m" />
        </el-select>
        <span v-if="loading" class="muted">配置加载中……</span>
        <span v-else-if="loadError" style="color: #c96f5e;">{{ loadError }}</span>
        <span v-else-if="formMonth && formMonth !== month" class="muted">
          表单仍为 {{ formMonth }} 的配置，与所选月份不一致，保存已禁用
        </span>
      </div>
      <el-form :model="configForm" label-width="170px" inline style="margin-top: 12px;"
        v-if="configForm">
        <el-form-item label="伙食费日单价（元）">
          <el-input-number v-model="configForm.mealYuan" :min="0" :precision="2" :step="0.5" />
        </el-form-item>
        <el-form-item label="保教费月基数（元）">
          <el-input-number v-model="configForm.careBaseYuan" :min="0" :precision="2" :step="10" />
        </el-form-item>
        <el-form-item label="晚托月费（元）">
          <el-input-number v-model="configForm.afterschoolYuan" :min="0" :precision="2" :step="10" />
        </el-form-item>
        <el-form-item label="当月工作日数">
          <el-input-number v-model="configForm.workdays" :min="0" :max="31" />
        </el-form-item>
        <el-form-item label="50% 档最低天数">
          <el-input-number v-model="configForm.tier50" :min="1" :max="31" />
        </el-form-item>
        <el-form-item label="80% 档最低天数">
          <el-input-number v-model="configForm.tier80" :min="1" :max="31" />
        </el-form-item>
        <el-form-item>
          <el-button type="primary" :disabled="!canSave" :loading="savingConfig" @click="saveConfig">保存配置（自动记录退费调整流水）</el-button>
          <span class="muted" style="margin-left: 8px;" v-if="canSaveReason">{{ canSaveReason }}</span>
        </el-form-item>
      </el-form>
      <el-alert v-if="tierConflict" type="warning" :closable="false"
        :title="`财务表门槛与通用试算（比例×工作日四舍五入）存在冲突，相关月份退费将标记待核：${conflictText}`" />
    </div>

    <div class="panel">
      <h3 style="margin-top: 0;">{{ month }} 园历（工作日 / 休园日）</h3>
      <el-table :data="calendarDays" size="small" border max-height="420">
        <el-table-column prop="date" label="日期" width="110" />
        <el-table-column prop="day_code" label="编号" width="70" />
        <el-table-column label="类型" width="110">
          <template #default="{ row }">
            <el-tag size="small" :type="row.is_workday ? 'success' : 'info'" effect="plain">
              {{ row.is_workday ? "工作日" : row.note || "休息日" }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="120">
          <template #default="{ row }">
            <el-button size="small" plain @click="toggleDay(row)">
              设为{{ row.is_workday ? "休园日" : "工作日" }}
            </el-button>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <div class="panel">
      <h3 style="margin-top: 0;">演示数据管理</h3>
      <div class="quick-actions">
        <el-button type="warning" plain @click="resetDemo">恢复初始演示数据</el-button>
        <el-button type="success" plain @click="loadCrossmonth">载入跨月演示请假（10.29-11.02）</el-button>
      </div>
      <p class="muted" style="margin-top: 10px;">
        跨月演示：2026-10-29、10-30 与 11-02 为同一段请假（10-31、11-01 休园），10 月退 1 天、11 月退 1 天、收条日期均为 10-28。
      </p>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { ElMessage, ElMessageBox } from "element-plus";
import { get, put, post } from "../api/client";
import type { MonthConfig, MonthViewDay } from "../types";
import { notifyReload, store } from "../store";

const month = ref("2026-09");
const months = computed(() => store.meta?.months ?? [month.value]);
const calendarDays = ref<MonthViewDay[]>([]);
const configForm = ref<{ mealYuan: number; careBaseYuan: number; afterschoolYuan: number; workdays: number; tier50: number; tier80: number } | null>(null);
// 表单数据所属月份（源月份）：响应乱序/迟到时旧月份数据不得写入新月份表单
const formMonth = ref("");
const loading = ref(false);
const savingConfig = ref(false);
const loadError = ref("");
const tierConflict = ref(false);
const conflictText = ref("");
const classroomForm = ref({ name: "", teacher_name: "", semester: "", school_year: "", demo_focus_date: "" });

const canSaveReason = computed((): string => {
  if (savingConfig.value) return "正在保存配置，请勿重复提交";
  if (loading.value) return "配置加载中，暂不能保存";
  if (loadError.value) return "配置加载失败，请重新选择月份后再保存";
  if (configForm.value && formMonth.value && formMonth.value !== month.value) {
    return `表单为 ${formMonth.value} 的配置，与当前所选 ${month.value} 不匹配`;
  }
  return "";
});
const canSave = computed(() => !loading.value && !savingConfig.value && !loadError.value && formMonth.value !== ""
  && formMonth.value === month.value && configForm.value !== null);

let loadSeq = 0;

async function loadSettings(): Promise<void> {
  const data = await get<{
    classroom: { name: string; teacher_name: string; semester: string; school_year: string; demo_focus_date: string };
  }>("/settings");
  classroomForm.value = { ...data.classroom };
}

async function loadConfig(): Promise<void> {
  // 每次加载（含同月重复请求）分配递增请求序号，只有最后一次有效请求可写表单；
  // 月配置与园历同批成功后才一起提交到界面，任一失败都清空并禁止保存。
  const wanted = month.value;
  const seq = ++loadSeq;
  loading.value = true;
  loadError.value = "";
  configForm.value = null;
  formMonth.value = "";
  calendarDays.value = [];
  try {
    const [cfg, cal] = await Promise.all([
      get<MonthConfig>(`/settings/month-config?month=${wanted}`),
      get<{ days: MonthViewDay[] }>(`/settings/calendar?month=${wanted}`),
    ]);
    if (seq !== loadSeq || wanted !== month.value || cfg.month !== wanted) return;
    const t50 = cfg.care_tiers.find((t) => t.ratio === 0.5);
    const t80 = cfg.care_tiers.find((t) => t.ratio === 0.8);
    configForm.value = {
      mealYuan: cfg.meal_rate_cents / 100,
      careBaseYuan: cfg.care_base_cents / 100,
      afterschoolYuan: cfg.afterschool_fee_cents / 100,
      workdays: cfg.workdays,
      tier50: t50?.min_days ?? 10,
      tier80: t80?.min_days ?? 15,
    };
    calendarDays.value = cal.days;
    formMonth.value = wanted;
    checkConflict(cfg);
  } catch (e) {
    if (seq !== loadSeq || wanted !== month.value) return;
    loadError.value = `配置或园历加载失败：${(e as Error).message}`;
    configForm.value = null;
    formMonth.value = "";
    calendarDays.value = [];
    tierConflict.value = false;
  } finally {
    if (seq === loadSeq) loading.value = false;
  }
}

function checkConflict(cfg: MonthConfig): void {
  const generic = (ratio: number): number => Math.round(ratio * cfg.workdays);
  const conflicts: string[] = [];
  for (const t of cfg.care_tiers) {
    if (t.min_days !== null && generic(t.ratio) !== t.min_days) {
      conflicts.push(`比例 ${Math.round(t.ratio * 100)}%：财务表 ${t.min_days} 天 / 试算 ${generic(t.ratio)} 天`);
    }
  }
  tierConflict.value = conflicts.length > 0;
  conflictText.value = conflicts.join("；");
}

async function saveClassroom(): Promise<void> {
  await put("/settings/classroom", classroomForm.value);
  ElMessage.success("班级信息已保存");
  notifyReload();
}

function validateConfigForm(): string {
  const f = configForm.value;
  if (!f) return "配置未加载";
  const validYuan = (v: number | null | undefined): boolean =>
    typeof v === "number" && Number.isFinite(v) && v >= 0
    && Number.isInteger(Math.round(v * 100)) && Math.abs(v * 100 - Math.round(v * 100)) < 1e-6;
  if (!validYuan(f.mealYuan)) return "伙食费日单价不能为空、为负或超过两位小数";
  if (!validYuan(f.careBaseYuan)) return "保教费月基数不能为空、为负或超过两位小数";
  if (!validYuan(f.afterschoolYuan)) return "晚托月费不能为空、为负或超过两位小数";
  if (f.workdays === null || f.workdays === undefined || f.workdays < 0 || !Number.isInteger(f.workdays)) {
    return "当月工作日数必须为 0-31 的整数（0 表示零工作日，相关退费将标记不可计算）";
  }
  if (f.workdays > 31) return "当月工作日数不能超过 31 天";
  if (!Number.isInteger(f.tier50) || f.tier50 < 1 || f.tier50 > 31) return "50% 档最低天数须为 1-31 的整数";
  if (!Number.isInteger(f.tier80) || f.tier80 < 1 || f.tier80 > 31) return "80% 档最低天数须为 1-31 的整数";
  if (f.tier80 < f.tier50) return "80% 档最低天数不应低于 50% 档";
  if (f.workdays > 0 && f.tier50 > f.workdays) return "50% 档最低天数超过当月工作日数";
  return "";
}

async function saveConfig(): Promise<void> {
  // 保存中禁止重复提交（处理函数与按钮双重门禁）；保存函数自身校验表单归属
  if (savingConfig.value) return;
  if (!canSave.value || !configForm.value || formMonth.value !== month.value) {
    ElMessage.error(canSaveReason.value || "当前配置不可保存，请重新加载后再试");
    return;
  }
  const saveMonth = formMonth.value;
  const problem = validateConfigForm();
  if (problem) {
    ElMessage.error(problem);
    return;
  }
  const f = { ...configForm.value };
  savingConfig.value = true;
  try {
    await put(`/settings/month-config?month=${saveMonth}`, {
      meal_rate_cents: Math.round(f.mealYuan * 100),
      care_base_cents: Math.round(f.careBaseYuan * 100),
      afterschool_fee_cents: Math.round(f.afterschoolYuan * 100),
      workdays: f.workdays,
      care_tiers: [
        { ratio: 0.5, min_days: f.tier50 },
        { ratio: 0.8, min_days: f.tier80 },
        { ratio: 1.0, min_days: null },
      ],
    });
    ElMessage.success("配置已保存，退费调整流水已记录");
    await loadConfig();
    notifyReload();
  } catch (e) {
    ElMessage.error((e as Error).message);
  } finally {
    savingConfig.value = false;
  }
}

async function toggleDay(row: MonthViewDay): Promise<void> {
  await put("/settings/calendar-day", { date: row.date, is_workday: !row.is_workday });
  ElMessage.success(`已将 ${row.date} 设为${row.is_workday ? "休园日" : "工作日"}`);
  await loadConfig();
}

async function resetDemo(): Promise<void> {
  await ElMessageBox.confirm("将清空当前数据并恢复初始虚构演示数据，确定？", "恢复演示数据", {
    type: "warning", confirmButtonText: "恢复", cancelButtonText: "取消",
  });
  await post("/demo/reset");
  ElMessage.success("已恢复初始演示数据");
  await loadConfig();
  notifyReload();
}

async function loadCrossmonth(): Promise<void> {
  const res = await post<{ segment_code: string }>("/demo/crossmonth");
  ElMessage.success(`跨月演示请假段 ${res.segment_code} 已载入，可在退费核对切换 2026-10 / 2026-11 查看`);
}

onMounted(() => {
  month.value = store.meta?.demo_focus_date.slice(0, 7) ?? "2026-09";
  void loadSettings();
  void loadConfig();
});

// 唯一的切月触发：不与 el-select @change 重复绑定，避免同月双请求与乱序竞态
watch(month, () => {
  void loadConfig();
});
</script>
