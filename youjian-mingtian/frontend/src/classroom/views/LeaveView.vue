<template>
  <div>
    <h2 class="page-title">请假管理 · 连续请假、续假与请假条</h2>
    <p class="page-sub">休息日不中断连续请假段；跨月仍属同一段；续假更新原段不另建。虚构演示数据。</p>

    <div class="panel">
      <el-button type="primary" @click="createVisible = true">新建请假</el-button>
      <el-button type="warning" plain @click="openBatch">批量打印待打假条</el-button>
      <el-table :data="segments" style="width: 100%; margin-top: 12px;" size="small" border>
        <el-table-column prop="code" label="段编号" width="90" />
        <el-table-column prop="child_code" label="编号" width="60" />
        <el-table-column prop="child_name" label="姓名" width="90" />
        <el-table-column label="类型" width="70">
          <template #default="{ row }">
            <el-tag size="small" :type="row.leave_type === 'sick' ? 'danger' : 'info'" effect="plain">
              {{ row.leave_type === "sick" ? "病假" : row.leave_type === "personal" ? "事假" : "其他" }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="reason" label="原因" min-width="110" />
        <el-table-column label="起止（日历）" min-width="200">
          <template #default="{ row }">{{ row.start_date }} ~ {{ row.end_date }}</template>
        </el-table-column>
        <el-table-column prop="scope_label" label="时段" width="60" />
        <el-table-column prop="working_days_count" label="工作日" width="70" />
        <el-table-column prop="refundable_count" label="可计退天数" width="90" />
        <el-table-column prop="receipt_date" label="收条日期" width="105" />
        <el-table-column label="打印状态" width="100">
          <template #default="{ row }">
            <el-tag size="small" :type="printTag(row.print_status)" effect="plain">{{ printText(row.print_status) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="content_version" label="版本" width="55" />
        <el-table-column label="操作" width="290" fixed="right">
          <template #default="{ row }">
            <el-button size="small" type="primary" plain @click="openNote(row)">请假条</el-button>
            <el-button size="small" plain @click="openExtend(row)">续假</el-button>
            <el-button size="small" type="warning" plain :disabled="!row.active" @click="openCorrect(row)">更正</el-button>
            <el-button size="small" :disabled="!row.active" @click="viewDetail(row)">明细</el-button>
          </template>
        </el-table-column>
      </el-table>
      <p class="table-note">「可计退天数」为扣除首日后的天数（伙食费口径）；半天段不计入。全表数据均可追溯原始考勤。</p>
    </div>

    <el-dialog v-model="createVisible" title="新建请假段" width="460px">
      <el-form label-width="100px">
        <el-form-item label="幼儿">
          <el-select v-model="createForm.child_id" style="width: 200px;">
            <el-option v-for="c in children" :key="c.id" :value="c.id"
              :label="`${c.code} ${c.name}`" />
          </el-select>
        </el-form-item>
        <el-form-item label="开始日期">
          <el-date-picker v-model="createForm.start" value-format="YYYY-MM-DD" style="width: 180px;" />
        </el-form-item>
        <el-form-item label="结束日期">
          <el-date-picker v-model="createForm.end" value-format="YYYY-MM-DD" style="width: 180px;" />
        </el-form-item>
        <el-form-item label="时段">
          <el-radio-group v-model="createForm.scope">
            <el-radio value="full">全天</el-radio>
            <el-radio value="am">上午</el-radio>
            <el-radio value="pm">下午</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="类型">
          <el-radio-group v-model="createForm.leave_type">
            <el-radio value="sick">病假</el-radio>
            <el-radio value="personal">事假</el-radio>
            <el-radio value="other">其他</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="原因"><el-input v-model="createForm.reason" /></el-form-item>
        <el-form-item label="收条老师"><el-input v-model="createForm.receiver" placeholder="默认班主任" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createVisible = false">取消</el-button>
        <el-button type="primary" @click="submitCreate">保存请假段</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="batchVisible" title="批量打印 · 待打队列（按页确认结果）" width="860px" top="3vh" :before-close="onBatchBeforeClose">
      <div v-if="!batchData">
        <p class="muted" style="margin-top: 0;">
          默认选择与当月相交、已核实且未打印的有效版本（每页三张）；已打印、已撤销或被合并的段不再入选。
        </p>
        <el-table ref="queueTable" :data="queueRows" size="small" border max-height="360"
          @selection-change="handleSelectionChange">
          <el-table-column type="selection" width="40" :selectable="(row: QueueRow) => row.valid" />
          <el-table-column prop="code" label="段编号" width="90" />
          <el-table-column prop="child_code" label="编号" width="60" />
          <el-table-column prop="child_name" label="姓名" width="90" />
          <el-table-column prop="scope_label" label="时段" width="60" />
          <el-table-column label="起止" min-width="180">
            <template #default="{ row }">{{ row.start_date }} ~ {{ row.end_date }}</template>
          </el-table-column>
          <el-table-column prop="content_version" label="版本" width="55" />
          <el-table-column label="打印状态" width="90">
            <template #default="{ row }">
              <el-tag size="small" :type="printTag(row.print_status)" effect="plain">
                {{ printText(row.print_status) }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="提示" min-width="160">
            <template #default="{ row }">
              <span v-if="row.valid" class="muted">—</span>
              <span v-else style="color: #c96f5e;">{{ row.problems.join("、") }}（仅拦该条）</span>
            </template>
          </el-table-column>
        </el-table>
      </div>

      <div v-else>
        <el-descriptions :column="3" size="small" border style="margin-bottom: 10px;">
          <el-descriptions-item label="批次">#{{ batchData.id }}</el-descriptions-item>
          <el-descriptions-item label="共">{{ batchData.pages.length }} 页 · {{ batchNotes.length }} 张</el-descriptions-item>
          <el-descriptions-item label="状态">{{ batchData.status === "done" ? "已全部确认" : "待确认结果" }}</el-descriptions-item>
        </el-descriptions>
        <el-alert v-if="batchData.skipped.length" type="warning" :closable="false" style="margin-bottom: 10px;"
          :title="`已拦下：${batchData.skipped.map((s) => `${s.code}（${s.problems.join('、')}）`).join('；')}`" />
        <el-table :data="batchData.pages" size="small" border>
          <el-table-column prop="page" label="页" width="60" />
          <el-table-column label="本页假条" min-width="220">
            <template #default="{ row }">
              {{ row.notes.map((n: BatchNoteRef) => `${n.code}（v${n.content_version}）`).join("、") }}
            </template>
          </el-table-column>
          <el-table-column label="确认结果" width="200">
            <template #default="{ row }">
              <span v-if="row.result">{{ row.result === "success" ? "已确认成功" : "已确认部分失败" }}</span>
              <el-radio-group v-else v-model="pageResults[Number(row.page)]">
                <el-radio value="success">成功</el-radio>
                <el-radio value="failed">部分失败（需补打）</el-radio>
              </el-radio-group>
            </template>
          </el-table-column>
        </el-table>
        <div class="quick-actions" style="margin-top: 12px;">
          <el-button @click="printBatch">打印预览（浏览器打印/另存 PDF，不记成功）</el-button>
        </div>
        <p class="muted" style="margin-top: 6px;">
          老师逐页确认：仅对应版本变为已打印；确认失败页可稍后从待打队列补打，补打不新增请假段或退费。
        </p>
      </div>

      <template #footer>
        <el-button v-if="!batchData" @click="closeBatchDialog">取消（不记打印）</el-button>
        <el-button v-if="!batchData" type="warning" plain @click="previewQueue">打印预览说明</el-button>
        <el-button v-if="!batchData" type="primary" :disabled="!selectedQueue.length || creatingBatch" :loading="creatingBatch" @click="createBatch">
          建立打印批次（{{ selectedQueue.length }} 张）
        </el-button>
        <el-button v-else @click="backToQueue">返回队列</el-button>
        <el-button v-if="batchData" type="primary" :disabled="confirmingBatch" :loading="confirmingBatch" @click="confirmBatch">确认打印结果</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="correctVisible" title="请假更正（保留旧版本与审计）" width="460px">
      <p>
        幼儿：{{ correctTarget?.child_code }} {{ correctTarget?.child_name }} ·
        段 {{ correctTarget?.code }}（{{ correctTarget?.start_date }} ~ {{ correctTarget?.end_date }}）
      </p>
      <el-form label-width="110px">
        <el-form-item label="更正操作">
          <el-select v-model="correctForm.action" style="width: 200px;">
            <el-option value="change_type" label="改假别" />
            <el-option value="early_return" label="提前返园" />
            <el-option value="restore_days" label="恢复出勤（指定日）" />
            <el-option value="revoke" label="撤销请假" />
          </el-select>
        </el-form-item>
        <el-form-item v-if="correctForm.action === 'change_type'" label="新假别">
          <el-select v-model="correctForm.leave_type" style="width: 200px;">
            <el-option value="sick" label="病假" />
            <el-option value="personal" label="事假" />
            <el-option value="other" label="其他" />
          </el-select>
        </el-form-item>
        <el-form-item v-if="correctForm.action === 'early_return'" label="返园日期">
          <el-date-picker v-model="correctForm.date" value-format="YYYY-MM-DD" style="width: 180px;" />
        </el-form-item>
        <el-form-item v-if="correctForm.action === 'restore_days'" label="恢复日期">
          <el-date-picker v-model="correctForm.dates" type="dates" value-format="YYYY-MM-DD"
            style="width: 220px;" placeholder="选择该段内要恢复的日期" />
        </el-form-item>
        <el-form-item label="更正原因">
          <el-input v-model="correctForm.reason" type="textarea" :rows="2"
            placeholder="保存操作者、原因与更正前后值" />
        </el-form-item>
      </el-form>
      <el-alert type="info" :closable="false" style="margin-top: 4px;"
        title="更正会重建受影响的段并记录前后值；打印过的假条会提示重新打印，旧版本保留可回看。" />
      <template #footer>
        <el-button @click="correctVisible = false">取消</el-button>
        <el-button type="warning" @click="submitCorrect">确认更正</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="extendVisible" title="续假（更新原请假段）" width="420px">
      <p>幼儿：{{ extendTarget?.child_code }} {{ extendTarget?.child_name }}</p>
      <p>当前区间：{{ extendTarget?.start_date }} ~ {{ extendTarget?.end_date }}（{{ extendTarget?.working_days_count }} 个工作日）</p>
      <el-form label-width="100px">
        <el-form-item label="新结束日期">
          <el-date-picker v-model="extendForm.end_date" value-format="YYYY-MM-DD" style="width: 180px;" />
        </el-form-item>
      </el-form>
      <el-alert v-if="extendTarget?.print_status === 'printed'" type="warning" :closable="false"
        title="原假条已打印，续假后需重新打印；旧打印版本会保留。" />
      <template #footer>
        <el-button @click="extendVisible = false">取消</el-button>
        <el-button type="primary" @click="submitExtend">确认续假</el-button>
      </template>
    </el-dialog>

    <el-drawer v-model="noteVisible" :title="`请假条 · ${noteTarget?.code ?? ''}`" size="620px" @close="onNoteDrawerClose">
      <div v-if="!noteConsistent" class="muted" style="padding: 24px 0;">
        {{ noteLoading ? "请假条预览加载中……" : "暂无有效请假条纸面，请重新选择" }}
      </div>
      <div v-if="noteConsistent && noteData">
        <el-descriptions :column="3" size="small" border style="margin-bottom: 12px;">
          <el-descriptions-item label="打印状态">{{ printText(noteData.print_status ?? "") }}</el-descriptions-item>
          <el-descriptions-item label="内容版本">v{{ noteData.content_version }}</el-descriptions-item>
          <el-descriptions-item label="落款日期">{{ noteData.sign_date }}</el-descriptions-item>
        </el-descriptions>
        <LeaveNotePreview :pages="[[noteData]]" />
        <div class="quick-actions" style="margin-top: 12px;">
          <el-button @click="printNote">打印预览（浏览器打印/另存 PDF）</el-button>
          <el-button type="primary" @click="openPrintConfirm">确认打印成功</el-button>
          <el-button v-if="noteData.print_history?.length" @click="showHistory">打印历史</el-button>
        </div>
        <p class="muted" style="margin-top: 8px;">
          预览与取消打印不会标记为已打印；确认绑定当前预览版本（v{{ noteData.content_version }}），
          版本变化后需重新预览再确认；打印失败时只需补打失败部分。
        </p>

        <el-dialog v-model="printConfirmVisible" title="确认打印" width="380px" append-to-body :before-close="onConfirmBeforeClose">
          <el-form label-width="110px">
            <el-form-item label="确认的纸面版本">
              <span>v{{ printForm.content_version }}</span>
            </el-form-item>
            <el-form-item label="打印页数">
              <el-input-number v-model="printForm.pages" :min="1" :max="9" />
            </el-form-item>
            <el-form-item label="打印结果">
              <el-radio-group v-model="printForm.result">
                <el-radio value="success">打印成功</el-radio>
                <el-radio value="failed">部分失败（需补打）</el-radio>
              </el-radio-group>
            </el-form-item>
          </el-form>
          <template #footer>
            <el-button @click="closeConfirmDialog">取消</el-button>
            <el-button type="primary" :disabled="!confirmActive || submittingPrint" @click="submitPrint">确认</el-button>
          </template>
        </el-dialog>
      </div>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from "vue";
import { ElMessage, ElMessageBox } from "element-plus";
import { get, post, put } from "../api/client";
import type {
  BatchNoteRef, ChildRow, NotePayload, PrintBatchView, PrintHistoryRow, QueueRow, SegmentView,
} from "../types";
import LeaveNotePreview from "../components/LeaveNotePreview.vue";
import { requestPrint } from "../utils/print";
import { store } from "../store";

const segments = ref<SegmentView[]>([]);
const children = ref<ChildRow[]>([]);
const createVisible = ref(false);
const extendVisible = ref(false);
const noteVisible = ref(false);
const printConfirmVisible = ref(false);
const correctVisible = ref(false);
const batchVisible = ref(false);
const extendTarget = ref<SegmentView | null>(null);
const noteTarget = ref<SegmentView | null>(null);
const noteData = ref<NotePayload | null>(null);
const correctTarget = ref<SegmentView | null>(null);
const queueRows = ref<QueueRow[]>([]);
const queueTable = ref();
const batchData = ref<PrintBatchView | null>(null);
const pageResults = ref<Record<number, "success" | "failed">>({});
const noteLoading = ref(false);
const creatingBatch = ref(false);
const confirmingBatch = ref(false);

// 分域请求序号：列表、单张纸面、确认弹窗、批量弹窗互不错误作废
let loadSeq = 0;
let noteSeq = 0;
let confirmSeq = 0;
let batchSeq = 0;
let queueSeq = 0;

const noteConsistent = computed(() => Boolean(
  noteData.value && noteTarget.value
  && noteData.value.segment_id === noteTarget.value.id
  && noteData.value.segment_code === noteTarget.value.code,
));

const createForm = ref({
  child_id: null as number | null, start: "", end: "", scope: "full" as "full" | "am" | "pm",
  leave_type: "personal" as "sick" | "personal" | "other", reason: "", receiver: "",
});
const extendForm = ref({ end_date: "" });
// 确认弹窗冻结的快照：提交只读取该快照，绝不随 noteData 刷新而换成新版本
const printForm = ref({
  pages: 1, result: "success" as "success" | "failed", content_version: 1,
});
const confirmSnapshot = ref<{
  segment_id: number; content_version: number; segment_uid: string; demo_epoch: number;
} | null>(null);
const confirmActive = ref(false);
const submittingPrint = ref(false);
const correctForm = ref({
  action: "change_type" as "change_type" | "early_return" | "restore_days" | "revoke",
  leave_type: "personal" as "sick" | "personal" | "other",
  date: "",
  dates: [] as string[],
  reason: "",
});

function printText(status: string): string {
  return { unprinted: "未打印", printed: "已打印", reprint_needed: "需重打" }[status] ?? status;
}

function printTag(status: string): "success" | "warning" | "info" {
  const map: Record<string, "success" | "warning" | "info"> = {
    printed: "success", reprint_needed: "warning", unprinted: "info",
  };
  return map[status] ?? "info";
}

async function load(): Promise<void> {
  const seq = ++loadSeq;
  const month = store.meta?.demo_focus_date.slice(0, 7) ?? "2026-09";
  try {
    const [segData, childData] = await Promise.all([
      get<{ rows: SegmentView[] }>(`/leaves?month=${month}`),
      get<{ rows: ChildRow[] }>("/children"),
    ]);
    if (seq !== loadSeq) return;
    segments.value = segData.rows.filter((s) => s.active || s.merged_into);
    children.value = childData.rows;
  } catch { /* 列表刷新失败保留当前有效界面，调用方不重复报错 */ }
}

async function submitCreate(): Promise<void> {
  if (!createForm.value.child_id) {
    ElMessage.warning("请选择幼儿");
    return;
  }
  try {
    await post("/leaves", createForm.value);
    ElMessage.success("请假段已建立（相邻段会自动合并）");
    createVisible.value = false;
    createForm.value = { child_id: null, start: "", end: "", scope: "full", leave_type: "personal", reason: "", receiver: "" };
    await load();
  } catch (e) {
    ElMessage.error((e as Error).message);
  }
}

function openExtend(row: SegmentView): void {
  extendTarget.value = row;
  extendForm.value = { end_date: row.end_date };
  extendVisible.value = true;
}

function openCorrect(row: SegmentView): void {
  correctTarget.value = row;
  correctForm.value = {
    action: "change_type", leave_type: row.leave_type === "sick" ? "personal" : "sick",
    date: "", dates: [], reason: "",
  };
  correctVisible.value = true;
}

async function submitCorrect(): Promise<void> {
  if (!correctTarget.value) return;
  const form = correctForm.value;
  if (!form.reason.trim()) {
    ElMessage.warning("请填写更正原因（会与操作者、前后值一起留痕）");
    return;
  }
  if (form.action === "early_return" && !form.date) {
    ElMessage.warning("请选择返园日期");
    return;
  }
  if (form.action === "early_return" && form.date
      && !correctTarget.value.working_days.includes(form.date)) {
    // 前后端一致校验：返园日期必须在该段有效请假工作日内
    ElMessage.warning(
      `返园日期 ${form.date} 不在段 ${correctTarget.value.code} 的有效请假工作日内（早于开始、晚于结束或为休园日均无效）`,
    );
    return;
  }
  if (form.action === "restore_days" && !form.dates.length) {
    ElMessage.warning("请选择要恢复出勤的日期");
    return;
  }
  try {
    const payload: Record<string, unknown> = { action: form.action, reason: form.reason };
    if (form.action === "change_type") payload.leave_type = form.leave_type;
    if (form.action === "early_return") payload.date = form.date;
    if (form.action === "restore_days") payload.dates = form.dates;
    const res = await post(`/leaves/${correctTarget.value.id}/correct`, payload) as {
      changed?: boolean; start_date?: string; end_date?: string; active?: boolean; new_segments?: string[];
      merged_into?: string[]; merge_note?: string;
    };
    if (!res.changed) {
      ElMessage.info("内容未变化，未产生新版本");
    } else if (form.action === "revoke") {
      ElMessage.success("已撤销请假段，出勤已恢复");
    } else if (res.merged_into?.length) {
      ElMessage.success(`更正完成：${res.merge_note ?? "已与相邻段归并"}`);
    } else {
      const extra = res.new_segments?.length ? `，拆分出新段 ${res.new_segments.join("、")}` : "";
      const note = res.merge_note ? `（${res.merge_note}）` : "";
      ElMessage.success(`更正完成：区间调整为 ${res.start_date ?? ""} ~ ${res.end_date ?? ""}${extra}${note}`);
    }
    correctVisible.value = false;
    await load();
  } catch (e) {
    ElMessage.error((e as Error).message);
  }
}

async function submitExtend(): Promise<void> {
  if (!extendTarget.value) return;
  try {
    const res = await post(`/leaves/${extendTarget.value.id}/extend`, extendForm.value);
    const payload = res as { print_status?: string };
    if (payload.print_status === "reprint_needed") {
      ElMessage.warning("续假成功：原假条已打印，需要重新打印（旧版本已保留）");
    } else {
      ElMessage.success("续假成功");
    }
    extendVisible.value = false;
    await load();
  } catch (e) {
    ElMessage.error((e as Error).message);
  }
}

function invalidateConfirm(): void {
  confirmSeq += 1;
  confirmActive.value = false;
  confirmSnapshot.value = null;
  printConfirmVisible.value = false;
  submittingPrint.value = false;
}

function closeConfirmDialog(): void {
  invalidateConfirm();
}

function onConfirmBeforeClose(done: () => void): void {
  invalidateConfirm();
  done();
}

function onNoteDrawerClose(): void {
  noteSeq += 1;
  noteLoading.value = false;
  noteData.value = null;
  noteTarget.value = null;
  invalidateConfirm();
}

async function openNote(row: SegmentView): Promise<void> {
  const seq = ++noteSeq;
  invalidateConfirm();
  noteTarget.value = { ...row };
  noteData.value = null; // 先清空旧纸面，加载期间绝不把旧纸面/旧段按钮暴露在新标题下
  noteLoading.value = true;
  // 抽屉原本未打开时等当前有效响应到达再打开，避免提前弹出遮罩挡住用户点击列表中另一张假条；
  // 抽屉已打开时切目标则保持打开并清空纸面，仅当前 seq 响应可更新内容。
  try {
    const data = await get<NotePayload>(`/leaves/${row.id}/note`);
    if (seq !== noteSeq || noteTarget.value?.id !== row.id) return;
    if (data.segment_id !== row.id || data.segment_code !== row.code) return;
    noteData.value = data;
    noteVisible.value = true;
  } catch (e) {
    if (seq !== noteSeq) return;
    ElMessage.error(`请假条预览加载失败：${(e as Error).message}`);
  } finally {
    if (seq === noteSeq) noteLoading.value = false;
  }
}

async function refreshNoteIfCurrent(segId: number): Promise<void> {
  const seq = noteSeq;
  try {
    const fresh = await get<NotePayload>(`/leaves/${segId}/note`);
    if (seq === noteSeq && noteVisible.value && noteTarget.value?.id === segId
        && fresh.segment_id === segId) {
      noteData.value = fresh;
    }
  } catch { /* 刷新失败由下次打开预览提示 */ }
}

async function printNote(): Promise<void> {
  if (!noteConsistent.value || !noteData.value || !noteTarget.value) return;
  const segId = noteTarget.value.id;
  const seq = noteSeq;
  try {
    // 打印前重新取数，避免预览后业务更正导致打印旧内容
    const fresh = await get<NotePayload>(`/leaves/${segId}/note`);
    if (seq !== noteSeq || !noteVisible.value || noteTarget.value?.id !== segId) return;
    noteData.value = fresh;
    if (fresh.active === false || !!fresh.merged_into || fresh.days_count <= 0 || fresh.printable === false) {
      ElMessage.warning(
        `请假条 ${fresh.segment_code} 当前不可打印：${(fresh.problems && fresh.problems.length ? fresh.problems.join("、") : "已撤销、合并或无有效在籍工作日")}（历史纸面仅供查看）`,
      );
      return;
    }
    await requestPrint({ kind: "notes", notes: [fresh] });
  } catch (e) {
    if (seq !== noteSeq) return;
    ElMessage.error(`打印已取消：${(e as Error).message}`);
  }
}

function openPrintConfirm(): void {
  if (!noteConsistent.value || !noteData.value || !noteTarget.value || !noteVisible.value || noteLoading.value) return;
  const n = noteData.value;
  if (n.segment_id !== noteTarget.value.id || n.segment_code !== noteTarget.value.code) {
    ElMessage.error("纸面与当前假条不一致，请重新打开预览");
    return;
  }
  if (!n.segment_uid || n.demo_epoch === undefined || n.demo_epoch === null) {
    ElMessage.error("缺少纸面身份标识，请重新打开预览");
    return;
  }
  // 冻结打开确认弹窗时的纸面版本、段实例 UID 与演示轮次；后续刷新不得改变本次确认对象
  confirmSeq += 1;
  submittingPrint.value = false;
  confirmSnapshot.value = {
    segment_id: n.segment_id,
    content_version: n.content_version,
    segment_uid: n.segment_uid,
    demo_epoch: n.demo_epoch,
  };
  printForm.value = { pages: 1, result: "success", content_version: n.content_version };
  confirmActive.value = true;
  printConfirmVisible.value = true;
}

async function submitPrint(): Promise<void> {
  // 弹窗一旦因过期失败而失效，即使对隐藏按钮重复触发 click 也不会再次发送
  if (!confirmActive.value || submittingPrint.value || !confirmSnapshot.value) return;
  const snap = { ...confirmSnapshot.value };
  const result = printForm.value.result;
  const pages = printForm.value.pages;
  const seq = confirmSeq;
  const isCurrentSession = (): boolean =>
    seq === confirmSeq && noteVisible.value && noteTarget.value?.id === snap.segment_id;
  submittingPrint.value = true;
  try {
    await post(`/leaves/${snap.segment_id}/print`, {
      pages, result,
      content_version: snap.content_version,
      segment_uid: snap.segment_uid,
      demo_epoch: snap.demo_epoch,
    });
    if (!isCurrentSession() || !confirmActive.value) {
      void load(); // 后台列表仍同步真实落库结果，但不改动任何新窗口/新弹窗
      return;
    }
    confirmActive.value = false;
    confirmSnapshot.value = null;
    ElMessage.success(result === "success" ? "已记录打印成功" : "已记录部分失败，可补打");
    printConfirmVisible.value = false;
    await refreshNoteIfCurrent(snap.segment_id);
    await load();
  } catch (e) {
    if (!isCurrentSession() || !confirmActive.value) {
      void load();
      return;
    }
    // 过期/失败：立即使本次确认失效并关闭原确认弹窗，教师须查看最新纸面后重新确认
    confirmActive.value = false;
    confirmSnapshot.value = null;
    printConfirmVisible.value = false;
    ElMessage.error(`${(e as Error).message}（本次确认已失效，请查看最新预览后重新确认）`);
    await refreshNoteIfCurrent(snap.segment_id);
    await load();
  } finally {
    if (seq === confirmSeq) submittingPrint.value = false;
  }
}

async function showHistory(): Promise<void> {
  const rows: PrintHistoryRow[] = noteData.value?.print_history ?? [];
  const lines = rows.map(
    (r) => `${r.printed_at} · ${r.printed_by} · 第 ${r.pages} 页 · ${r.result === "success" ? "成功" : "部分失败"} · 内容 v${r.content_version}`,
  );
  await ElMessageBox.alert(lines.join("<br/>") || "无打印记录", "打印历史（旧版本保留）", {
    dangerouslyUseHTMLString: true,
  });
}

async function viewDetail(row: SegmentView): Promise<void> {
  const detail = await get<NotePayload>(`/leaves/${row.id}/note`);
  await ElMessageBox.alert(
    `工作日：${row.working_days.length} 天<br/>${row.working_days.join("、")}<br/><br/>可计退日期：${row.refundable_days.join("、") || "无"}<br/>收条日期：${detail.sign_date}`,
    `请假段明细 · ${row.code}`,
    { dangerouslyUseHTMLString: true },
  );
}

// ── 批量打印：待打队列 → 批次 → 按页确认 ──

const selectedQueue = ref<QueueRow[]>([]);
const batchNotes = ref<BatchNoteRef[]>([]);

function handleSelectionChange(rows: QueueRow[]): void {
  selectedQueue.value = rows;
}

function resetBatchState(): void {
  batchData.value = null;
  batchNotes.value = [];
  pageResults.value = {};
  creatingBatch.value = false;
  confirmingBatch.value = false;
  selectedQueue.value = [];
}

function closeBatchDialog(): void {
  batchSeq += 1;
  resetBatchState();
  batchVisible.value = false;
}

function onBatchBeforeClose(done: () => void): void {
  batchSeq += 1;
  resetBatchState();
  done();
}

function backToQueue(): void {
  // 允许确认挂起时返回队列：递增序号作废在途确认/建批回调，保留当前弹窗供建立新批次
  batchSeq += 1;
  resetBatchState();
  batchVisible.value = true;
  queueTable.value?.clearSelection?.();
}

async function openBatch(): Promise<void> {
  const seq = ++batchSeq;
  resetBatchState();
  try {
    await loadQueue();
    if (seq !== batchSeq) return;
    batchVisible.value = true;
    // 默认选中全部有效待打项：等待表格与行渲染完成后再勾选（重开对话框时同样生效）
    for (let i = 0; i < 20; i++) {
      if (seq !== batchSeq || !batchVisible.value || batchData.value) return;
      await nextTick();
      if (queueTable.value?.$el?.querySelectorAll(".el-table__row").length) {
        break;
      }
      await new Promise((resolve) => setTimeout(resolve, 50));
    }
    if (seq !== batchSeq || !batchVisible.value || batchData.value) return;
    queueRows.value.forEach((row) => {
      if (row.valid) queueTable.value?.toggleRowSelection(row, true);
    });
  } catch (e) {
    if (seq !== batchSeq) return;
    ElMessage.error(`待打队列加载失败：${(e as Error).message}`);
  }
}

async function loadQueue(): Promise<void> {
  const seq = ++queueSeq;
  const month = store.meta?.demo_focus_date.slice(0, 7) ?? "2026-09";
  const data = await get<{ rows: QueueRow[] }>(`/leaves/queue?month=${month}`);
  if (seq !== queueSeq) return;
  queueRows.value = data.rows;
}

async function previewQueue(): Promise<void> {
  if (!selectedQueue.value.length) {
    ElMessage.info("请先勾选要预览的假条");
    return;
  }
  try {
    const notes = selectedQueue.value.map((row) => ({ ...row }));
    await ElMessageBox.alert(
      `将打印 ${notes.length} 张，按每页三张排 ${Math.ceil(notes.length / 3)} 页。预览与取消均不记为打印成功；确认结果请在建立批次后逐页填写。`,
      "打印预览说明",
    );
  } catch { /* 关闭提示 */ }
}

async function createBatch(): Promise<void> {
  if (creatingBatch.value || batchData.value || !batchVisible.value || !selectedQueue.value.length) return;
  const seq = ++batchSeq; // 作废旧批次在途建批/确认回调
  const ids = selectedQueue.value.map((row) => row.id);
  creatingBatch.value = true;
  try {
    const month = store.meta?.demo_focus_date.slice(0, 7) ?? "2026-09";
    const res = await post<PrintBatchView>("/leaves/print-batch", {
      month,
      segment_ids: ids,
      operator: store.meta?.teacher_name || "林老师",
    });
    if (seq !== batchSeq || !batchVisible.value || batchData.value) return;
    batchData.value = res;
    pageResults.value = {};
    batchNotes.value = res.pages.flatMap((p) => p.notes);
    if (res.skipped.length) {
      ElMessage.warning(`已拦下 ${res.skipped.length} 张资料不全的假条，其余进入批次`);
    }
  } catch (e) {
    if (seq !== batchSeq) return; // 旧建批失败不得干扰已建立的新批次
    ElMessage.error((e as Error).message);
  } finally {
    if (seq === batchSeq) creatingBatch.value = false;
  }
}

async function printBatch(): Promise<void> {
  if (!batchData.value) return;
  const batchId = batchData.value.id;
  // 冻结本批每张假条的版本与实例标识：打印前逐张比对当前纸面，任一变更或失效则整批停止
  const frozenById = new Map(batchData.value.pages.flatMap((p) => p.notes.map((n) => [n.segment_id, n] as const)));
  try {
    const segIds = Array.from(frozenById.keys());
    const freshNotes = await Promise.all(segIds.map((sid) => get<NotePayload>(`/leaves/${sid}/note`)));
    if (!batchData.value || batchData.value.id !== batchId || !batchVisible.value) return;
    const invalidSegIds = new Set(
      freshNotes
        .filter((n) => {
          if (n.segment_id === undefined) return true;
          const frozen = frozenById.get(n.segment_id);
          const versionChanged = !!frozen && frozen.content_version !== n.content_version;
          const identityChanged = !!frozen?.segment_uid && frozen.segment_uid !== n.segment_uid;
          return (
            !n.active || !!n.merged_into || n.days_count <= 0 || n.printable === false
            || versionChanged || identityChanged
          );
        })
        .map((n) => n.segment_id),
    );
    if (invalidSegIds.size) {
      ElMessage.warning(
        `本批次有 ${invalidSegIds.size} 张假条内容已变更或失效（如续假、更正、园历/班籍调整），已停止整批打印；请重新建立打印批次后再打印`,
      );
      return;
    }
    const pages = batchData.value.pages.map((p) => p.notes.map((n) => n.payload));
    // 使用批次固化的分页清单渲染，不再由前端过滤后按 3 张重排
    await requestPrint({ kind: "notes", notes: pages.flat(), notePages: pages });
  } catch (e) {
    ElMessage.error(`打印已取消：${(e as Error).message}`);
  }
}

async function confirmBatch(): Promise<void> {
  if (confirmingBatch.value || !batchData.value || !batchVisible.value) return;
  const currentBatch = batchData.value;
  const targetId = currentBatch.id;
  const targetToken = currentBatch.confirm_token ?? "";
  const results = currentBatch.pages
    .filter((p) => !p.result && pageResults.value[p.page])
    .map((p) => ({ page: p.page, result: pageResults.value[p.page] }));
  if (!results.length) {
    ElMessage.info("请先为本批各页选择确认结果");
    return;
  }
  const seq = batchSeq;
  const isSameBatch = (): boolean =>
    seq === batchSeq && batchVisible.value && batchData.value !== null
    && batchData.value.id === targetId && (batchData.value.confirm_token ?? "") === targetToken;
  confirmingBatch.value = true;
  try {
    const res = await post<{
      status: string; applied: { page: number }[]; already_confirmed: unknown[];
      pages?: PrintBatchView["pages"];
    }>(
      `/leaves/print-batch/${targetId}/confirm`,
      {
        results, operator: store.meta?.teacher_name || "林老师",
        // 确认必须携带建批时返回的令牌（P2/P4）：演示重置后旧令牌失效
        confirm_token: targetToken,
      },
    );
    if (!isSameBatch()) return; // 旧批次迟到响应不得覆盖新批次内容/状态/令牌/页清单或关闭新窗口
    // 同步后端返回的最新批次页状态（并发重复确认时也能对齐真实状态）
    batchData.value = {
      ...batchData.value!, status: res.status,
      pages: res.pages ?? batchData.value!.pages,
    };
    batchNotes.value = batchData.value.pages.flatMap((p) => p.notes);
    ElMessage.success(
      res.applied.length
        ? `已确认 ${res.applied.length} 页；对应版本已标记，其余仍留在待打队列`
        : "该批次对应页均已确认过，未重复记录",
    );
    await load();
    if (!isSameBatch()) return;
    if (res.status === "done") {
      closeBatchDialog();
    } else {
      const data = await get<{ rows: QueueRow[] }>(
        `/leaves/queue?month=${store.meta?.demo_focus_date.slice(0, 7) ?? "2026-09"}`);
      if (!isSameBatch()) return;
      ElMessage.info(`待打队列剩余 ${data.rows.length} 张`);
    }
  } catch (e) {
    if (!isSameBatch()) return; // 旧批次迟到失败不关新窗口、不弹旧错误
    ElMessage.error((e as Error).message);
  } finally {
    if (seq === batchSeq) confirmingBatch.value = false;
  }
}

onMounted(() => {
  void load();
});

onBeforeUnmount(() => {
  loadSeq += 1;
  noteSeq += 1;
  confirmSeq += 1;
  batchSeq += 1;
  queueSeq += 1;
});
</script>
