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
        <el-select v-model="month" style="width: 130px;" @change="loadConfig">
          <el-option v-for="m in months" :key="m" :value="m" :label="m" />
        </el-select>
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
          <el-button type="primary" @click="saveConfig">保存配置（自动记录退费调整流水）</el-button>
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
const tierConflict = ref(false);
const conflictText = ref("");
const classroomForm = ref({ name: "", teacher_name: "", semester: "", school_year: "", demo_focus_date: "" });

async function loadSettings(): Promise<void> {
  const data = await get<{
    classroom: { name: string; teacher_name: string; semester: string; school_year: string; demo_focus_date: string };
  }>("/settings");
  classroomForm.value = { ...data.classroom };
}

async function loadConfig(): Promise<void> {
  const cfg = await get<MonthConfig>(`/settings/month-config?month=${month.value}`);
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
  await checkConflict(cfg);
  await loadCalendar();
}

async function checkConflict(cfg: MonthConfig): Promise<void> {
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

async function loadCalendar(): Promise<void> {
  const data = await get<{ days: MonthViewDay[] }>(`/settings/calendar?month=${month.value}`);
  calendarDays.value = data.days;
}

async function saveClassroom(): Promise<void> {
  await put("/settings/classroom", classroomForm.value);
  ElMessage.success("班级信息已保存");
  notifyReload();
}

async function saveConfig(): Promise<void> {
  if (!configForm.value) return;
  try {
    await put(`/settings/month-config?month=${month.value}`, {
      meal_rate_cents: Math.round(configForm.value.mealYuan * 100),
      care_base_cents: Math.round(configForm.value.careBaseYuan * 100),
      afterschool_fee_cents: Math.round(configForm.value.afterschoolYuan * 100),
      workdays: configForm.value.workdays,
      care_tiers: [
        { ratio: 0.5, min_days: configForm.value.tier50 },
        { ratio: 0.8, min_days: configForm.value.tier80 },
        { ratio: 1.0, min_days: null },
      ],
    });
    ElMessage.success("配置已保存，退费调整流水已记录");
    await loadConfig();
    notifyReload();
  } catch (e) {
    ElMessage.error((e as Error).message);
  }
}

async function toggleDay(row: MonthViewDay): Promise<void> {
  await put("/settings/calendar-day", { date: row.date, is_workday: !row.is_workday });
  ElMessage.success(`已将 ${row.date} 设为${row.is_workday ? "休园日" : "工作日"}`);
  await loadCalendar();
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

watch(month, () => {
  void loadConfig();
});
</script>
