<template>
  <div>
    <h2 class="page-title">病缺追踪 · 因病缺勤自动生成跟进</h2>
    <p class="page-sub">确认病缺后自动建立登记行，无需重复录入姓名班级；未接通不虚构信息；病缺详情不出现在首页、财务页与请假条。虚构演示数据。</p>

    <div class="panel">
      <div style="display: flex; gap: 10px; align-items: center; flex-wrap: wrap;">
        <el-date-picker v-model="range" type="daterange" value-format="YYYY-MM-DD"
          start-placeholder="开始日期" end-placeholder="结束日期" style="width: 260px;" @change="load" />
        <el-button @click="setMonth">本月（演示月）</el-button>
        <el-button @click="printVisible = true" :disabled="!rows.length || loadingSick">
          打印预览（A4 横向）</el-button>
      </div>
      <div class="stat-row" style="margin-top: 12px;" v-if="stats">
        <StatCard label="病缺幼儿" :value="stats.children" />
        <StatCard label="缺勤人日" :value="stats.person_days" />
        <StatCard label="半天时段" :value="stats.half_sessions" />
        <StatCard label="待联系家长" :value="stats.pending_contact_count" tone="warn"
          :note="stats.pending_contact_children.map(c => c.child_name).join('、') || '均已联系'" />
      </div>
    </div>

    <div class="panel">
      <el-table :data="rows" size="small" border>
        <el-table-column prop="date" label="B 日期" width="100" />
        <el-table-column prop="class_name" label="C 班级" width="90" />
        <el-table-column prop="child_name" label="D 幼儿姓名" width="95" />
        <el-table-column prop="gender" label="E 性别" width="55" />
        <el-table-column prop="reason" label="F 缺勤原因" min-width="130" />
        <el-table-column label="G 是否就医" width="90">
          <template #default="{ row }">
            <el-tag size="small" :type="row.medical_status === 'unknown' ? 'warning' : 'info'" effect="plain">
              {{ row.medical_display }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="current_condition" label="H 目前状况" min-width="130" />
        <el-table-column prop="parent_name" label="I 家长姓名" width="110" />
        <el-table-column prop="caller_teacher" label="J 电访老师" width="90" />
        <el-table-column prop="remark" label="K 备注" min-width="100" />
        <el-table-column label="跟进状态" width="90">
          <template #default="{ row }">
            <el-tag size="small" :type="row.status === 'returned' ? 'success' : row.status === 'corrected' ? 'info' : 'warning'" effect="plain">
              {{ row.status === "returned" ? "已返园" : row.status === "corrected" ? "已更正" : "跟进中" }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="260" fixed="right">
          <template #default="{ row }">
            <el-button size="small" type="primary" plain @click="openContact(row)">
              {{ row.contact_count ? "再次联系" : "联系家长" }}
            </el-button>
            <el-button size="small" @click="viewHistory(row)">联系记录</el-button>
            <el-button size="small" type="success" plain :disabled="row.status === 'returned'"
              @click="confirmReturn(row)">返园</el-button>
          </template>
        </el-table-column>
      </el-table>
      <p class="table-note">同一幼儿同一天只生成一行；连续病缺归为同一事件；同日多次联系保留全部经过。</p>
    </div>

    <el-dialog v-model="contactVisible" title="登记家长联系" width="480px">
      <p style="margin-top: 0;">{{ contactTarget?.child_name }} · {{ contactTarget?.date }} · 第 {{ (contactTarget?.contact_count ?? 0) + 1 }} 次联系</p>
      <el-form label-width="110px">
        <el-form-item label="本次电访老师">
          <el-input v-model="contactForm.teacher" placeholder="确认本次实际电访的老师姓名" style="width: 220px;" />
        </el-form-item>
        <el-form-item label="联系结果">
          <el-radio-group v-model="contactForm.outcome">
            <el-radio value="connected">已接通</el-radio>
            <el-radio value="not_connected">未接通</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="接听家长姓名" v-if="contactForm.outcome === 'connected'">
          <el-input v-model="contactForm.parent_name" placeholder="填写实际接听人姓名（不能用“爸爸/妈妈”）" />
        </el-form-item>
        <el-form-item label="是否就医" v-if="contactForm.outcome === 'connected'">
          <el-radio-group v-model="contactForm.medical_status">
            <el-radio value="">未知（待核）</el-radio>
            <el-radio value="yes">已就医</el-radio>
            <el-radio value="no">未就医</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="目前状况/反馈" v-if="contactForm.outcome === 'connected'">
          <el-input v-model="contactForm.condition" type="textarea" :rows="2" />
        </el-form-item>
        <el-form-item label="下次跟进提醒" v-if="contactForm.outcome === 'connected'">
          <el-date-picker v-model="contactForm.next_reminder" value-format="YYYY-MM-DD" style="width: 160px;" />
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="contactForm.note" />
        </el-form-item>
      </el-form>
      <el-alert v-if="contactForm.outcome === 'not_connected'" type="info" :closable="false"
        title="未接通时不能填写家长姓名、就医情况或目前状况；J 记录电访老师、K 记录备注" />
      <template #footer>
        <el-button @click="contactVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" :disabled="submitting" @click="submitContact">保存联系记录</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="historyVisible" title="联系记录（保留全部经过）" width="560px">
      <el-table :data="historyRows" size="small">
        <el-table-column prop="occurred_at" label="时间" width="150" />
        <el-table-column label="结果" width="80">
          <template #default="{ row }">{{ row.outcome === "connected" ? "已接通" : "未接通" }}</template>
        </el-table-column>
        <el-table-column prop="teacher" label="老师" width="80" />
        <el-table-column prop="parent_name" label="家长" width="120" />
        <el-table-column prop="feedback" label="反馈" min-width="150" />
      </el-table>
    </el-dialog>

    <el-dialog v-model="printVisible" title="因病缺勤追踪登记表（11 号 · A4 横向）" width="90%" top="4vh">
      <el-table :data="printRows" size="small" border v-if="printRows.length">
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
      <p class="muted" v-else>当前范围内没有病缺登记行（已更正的行不列入 11 号表，可在列表中回看）。</p>
      <template #footer>
        <el-button @click="printVisible = false">取消（不标记）</el-button>
        <el-button type="primary" :disabled="!printRows.length || loadingSick" @click="printCurrent">
          打印 / 另存为 PDF（A4 横向 B-K，页眉为所选区间 {{ range?.[0] }} ~ {{ range?.[1] }}）
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { ElMessage, ElMessageBox } from "element-plus";
import { get, post } from "../api/client";
import type { ContactLogRow, SicknessList, SicknessRow } from "../types";
import StatCard from "../components/StatCard.vue";
import { requestPrint } from "../utils/print";
import { sicknessPrintJob } from "../utils/printJobs";
import { store } from "../store";

const rows = ref<SicknessRow[]>([]);
const stats = ref<SicknessList["stats"] | null>(null);
const range = ref<[string, string] | null>(["2026-09-01", "2026-09-30"]);
const contactVisible = ref(false);
const contactTarget = ref<SicknessRow | null>(null);
const historyVisible = ref(false);
const historyRows = ref<ContactLogRow[]>([]);
const printVisible = ref(false);
// 加载状态与请求序号：迟到响应按所属请求丢弃，失败/清空不沿用旧名单（U2）
const loadingSick = ref(false);
let loadSeq = 0;

// 11 号表不列已更正（改为事假等）的行；模块列表保留可回看
const printRows = computed(() => rows.value.filter((r) => r.status !== "corrected"));

const contactForm = ref({
  outcome: "connected" as "connected" | "not_connected",
  teacher: "林老师", parent_name: "", medical_status: "", condition: "",
  next_reminder: "", note: "", submission_id: "",
});
const submitting = ref(false);

async function load(): Promise<void> {
  // 区间被清空：不发起查询，同时清掉旧名单（不得沿用）
  if (!range.value?.[0] || !range.value[1]) {
    rows.value = [];
    stats.value = null;
    return;
  }
  const seq = ++loadSeq;
  loadingSick.value = true;
  try {
    const data = await get<SicknessList>(
      `/sickness?date_from=${range.value[0]}&date_to=${range.value[1]}`,
    );
    if (seq !== loadSeq) return; // 迟到响应：丢弃，不覆盖新请求的结果
    rows.value = data.rows;
    stats.value = data.stats;
  } catch (e) {
    if (seq !== loadSeq) return;
    // 加载失败：清空旧名单，不沿用
    rows.value = [];
    stats.value = null;
    ElMessage.error(`病缺数据加载失败：${(e as Error).message}`);
  } finally {
    if (seq === loadSeq) loadingSick.value = false;
  }
}

function setMonth(): void {
  const focus = store.meta?.demo_focus_date ?? "2026-09-25";
  const [y, m] = focus.slice(0, 7).split("-").map(Number);
  // 月末按实际月份计算（覆盖 28/29/30/31 天及闰年 2 月）
  const lastDay = new Date(y, m, 0).getDate();
  const mm = String(m).padStart(2, "0");
  range.value = [`${y}-${mm}-01`, `${y}-${mm}-${String(lastDay).padStart(2, "0")}`];
  void load();
}

function openContact(row: SicknessRow): void {
  contactTarget.value = row;
  contactForm.value = {
    outcome: "connected", teacher: store.meta?.teacher_name || "林老师",
    parent_name: "", medical_status: "", condition: "", next_reminder: "", note: "",
    // 每次打开生成新的提交标识：后端按标识防重，真正再次联系可记录相同文字
    submission_id: crypto.randomUUID(),
  };
  contactVisible.value = true;
}

async function submitContact(): Promise<void> {
  if (!contactTarget.value) return;
  if (!contactForm.value.teacher.trim()) {
    ElMessage.warning("请确认本次实际电访的老师姓名");
    return;
  }
  if (submitting.value) return; // 防连点
  submitting.value = true;
  try {
    await post(`/sickness/${contactTarget.value.id}/contact`, contactForm.value);
    ElMessage.success("联系记录已保存");
    contactVisible.value = false;
    await load();
  } catch (e) {
    ElMessage.error((e as Error).message);
  } finally {
    submitting.value = false;
  }
}

async function viewHistory(row: SicknessRow): Promise<void> {
  const data = await get<{ rows: ContactLogRow[] }>(`/sickness/${row.id}/contacts`);
  historyRows.value = data.rows;
  historyVisible.value = true;
}

async function confirmReturn(row: SicknessRow): Promise<void> {
  await ElMessageBox.confirm(
    `确认 ${row.child_name} 已实际返园？确认后结束该病缺事件的跟进。`,
    "返园确认", { type: "warning", confirmButtonText: "确认返园", cancelButtonText: "取消" },
  );
  await post(`/sickness/event/${row.event_id}/return`);
  ElMessage.success("已确认返园，跟进结束");
  await load();
}

async function printCurrent(): Promise<void> {
  if (loadingSick.value) {
    ElMessage.info("数据加载中，暂不打印");
    return;
  }
  if (!printRows.value.length) return; // 无数据不打印空表
  try {
    // 打印前实时取数，按当前所选区间（不是整月）；加载失败即中止，不打印旧数据
    await requestPrint(await sicknessPrintJobFromRange());
  } catch (e) {
    ElMessage.error(`打印已取消：${(e as Error).message}`);
  }
}

async function sicknessPrintJobFromRange() {
  const [from, to] = range.value ?? [];
  if (!from || !to) throw new Error("日期区间不完整");
  const month = from.slice(0, 7);
  return sicknessPrintJob(month, from, to);
}

onMounted(() => {
  setMonth();
});
</script>
