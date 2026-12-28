/** 独立打印层：脱离抽屉/滚动容器，按纸张分页，等待布局与字体就绪后再触发打印。 */
import { nextTick, reactive } from "vue";
import { ElMessage } from "element-plus";
import type { NotePayload } from "../types";

export interface TableColumn {
  key: string;
  label: string;
}

export interface PrintJob {
  kind: "notes" | "table";
  /** 请假条（kind=notes） */
  notes?: NotePayload[];
  /** 已固化的批次分页清单（传入时 PrintLayer 严格按此逐页渲染，不再过滤或重排） */
  notePages?: NotePayload[][];
  /** 表格（kind=table） */
  title?: string;
  columns?: TableColumn[];
  rows?: Record<string, unknown>[];
  /** 合计行（追加在最后一个分页块末尾） */
  total?: Record<string, unknown> | null;
  /** 页眉左右两侧的元信息（班级 / 月份 / 虚构演示数据等） */
  meta?: string[];
  /** 固定每页行数（07 号表：8 行）；不传则表格自然跨页、表头自动重复 */
  rowsPerPage?: number;
  /** 末页签名区（07 号表） */
  signature?: boolean;
  landscape?: boolean;
}

export const printStore = reactive<{ job: PrintJob | null; standalone: boolean }>({
  job: null,
  standalone: false,
});

const PAGE_STYLE_ID = "yjm-page-style";

function applyPageStyle(job: PrintJob): void {
  removePageStyle();
  const el = document.createElement("style");
  el.id = PAGE_STYLE_ID;
  const size = job.landscape ? "A4 landscape" : "A4 portrait";
  // 请假条三张一页需要精确 10mm/15mm 边距，由 .a4-page 自身内边距控制；
  // 表格类使用 @page 边距，方便多页表头重复与自然换页。
  const margin = job.kind === "table" ? (job.landscape ? "10mm 12mm" : "12mm 15mm") : "0";
  el.textContent = `@media print { @page { size: ${size}; margin: ${margin}; } }`;
  document.head.appendChild(el);
}

function removePageStyle(): void {
  document.getElementById(PAGE_STYLE_ID)?.remove();
}

/** 单张请假条版面的原因长度上限：超长会挤出单格、挤入下一张，必须拦截提示而不是静默截字 */
const REASON_MAX = 50;

function invalidNotes(notes: NotePayload[]): string[] {
  const problems: string[] = [];
  for (const n of notes) {
    if (n.active === false) problems.push(`${n.segment_code}（${n.child_name}）：请假段已撤销，不能进入打印层`);
    if (n.merged_into) problems.push(`${n.segment_code}（${n.child_name}）：已合并至其他假条，原段不能打印`);
    if (n.days_count <= 0 || n.days_text === "0") {
      problems.push(`${n.segment_code}（${n.child_name}）：无有效请假工作日，不得输出 0 天假条`);
    }
    if (!n.teacher) problems.push(`${n.segment_code}（${n.child_name}）：缺少收条老师`);
    if (!n.reason || !n.reason.trim()) problems.push(`${n.segment_code}（${n.child_name}）：缺少请假原因`);
    else if (n.reason.length > REASON_MAX) {
      problems.push(
        `${n.segment_code}（${n.child_name}）：请假原因过长（${n.reason.length} 字 > ${REASON_MAX} 字，` +
        "会超出单张版面）。仅拦该条，请精简原因后重新打印，其他单据不受影响",
      );
    }
    if (!n.sign_date) problems.push(`${n.segment_code}（${n.child_name}）：缺少落款日期`);
  }
  return problems;
}

function cleanup(): void {
  printStore.job = null;
  removePageStyle();
  printStore.standalone = false;
  document.body.classList.remove("yjm-print-standalone");
}

/** 结束并清理当前全部打印状态（独立打印切目标、加载失败、离开页面时调用）。 */
export function resetPrintState(): void {
  cleanup();
}

window.addEventListener("afterprint", () => {
  cleanup();
});

/** 等待 Vue 渲染、字体与两帧布局完成后调用系统打印对话框。 */
export async function requestPrint(job: PrintJob): Promise<void> {
  if (job.kind === "notes" && job.notePages) {
    // 批次固定分页：有效项保持原固化页位不重排；仅剔除失效/0 天/资料不全项，全无效则不调用 window.print
    const allBatchNotes = job.notePages.flat();
    const blockedBatch = invalidNotes(allBatchNotes);
    if (blockedBatch.length) {
      ElMessage.warning(`批次中 ${blockedBatch.length} 张假条当前不可打印，已拦截且不进入打印层：${blockedBatch.join("；")}`);
    }
    const fixed = job.notePages
      .map((p) => p.filter((n) => !invalidNotes([n]).length))
      .filter((p) => p.length > 0);
    if (!fixed.length) {
      cleanup();
      ElMessage.info("当前没有可打印的有效请假条");
      return;
    }
    job = { ...job, notes: fixed.flat(), notePages: fixed };
  } else if (job.kind === "notes") {
    const notes = job.notes ?? [];
    if (notes.length === 0) {
      ElMessage.info("暂无请假条可打印");
      return;
    }
    // 资料不全/超长的条目仅拦该条并提示，其余单据可继续（不静默截字）
    const blocked = invalidNotes(notes);
    if (blocked.length) {
      ElMessage.warning(`以下请假条暂不打印：${blocked.join("；")}`);
    }
    const ok = notes.filter((n) => !invalidNotes([n]).length);
    if (!ok.length) {
      cleanup();
      return;
    }
    job = { ...job, notes: ok };
  }
  if (job.kind === "table" && (!job.rows || job.rows.length === 0) && !job.title) {
    ElMessage.info("暂无数据可打印");
    return;
  }

  printStore.job = job;
  await nextTick();
  await document.fonts.ready;
  await new Promise<void>((resolve) => {
    requestAnimationFrame(() => requestAnimationFrame(() => resolve()));
  });
  applyPageStyle(job);
  window.print();
  // Chrome 的 window.print() 在对话框关闭后才返回；兜底再清理一次
  cleanup();
}

/** 独立打印路由使用：渲染后不主动调用打印，由外部（如无头浏览器）输出 PDF。 */
export async function openStandalonePrint(job: PrintJob): Promise<void> {
  if (job.kind === "notes") {
    const ok = (job.notes ?? []).filter((n) => !invalidNotes([n]).length);
    if (!ok.length) {
      cleanup();
      return;
    }
    job = { ...job, notes: ok, notePages: job.notePages?.map((p) => p.filter((n) => ok.includes(n))).filter((p) => p.length) };
  }
  printStore.standalone = true;
  printStore.job = job;
  document.body.classList.add("yjm-print-standalone");
  // 独立路由同样需要 @page 规则（纸张方向与边距），否则浏览器默认边距会吞掉页面高度
  applyPageStyle(job);
  await nextTick();
  await document.fonts.ready;
}
