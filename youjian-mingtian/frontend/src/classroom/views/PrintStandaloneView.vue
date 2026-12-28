<template>
  <div class="standalone-status" style="padding: 24px; color: #7b8a80;">
    <p v-if="loading">正在加载打印内容……</p>
    <p v-else-if="error" style="color: #c96f5e; font-size: 16px;">{{ error }}</p>
  </div>
</template>

<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from "vue";
import { useRoute } from "vue-router";
import { openStandalonePrint, requestPrint, resetPrintState } from "../utils/print";
import { notesPrintJob, tablePrintJob } from "../utils/printJobs";

const route = useRoute();
const loading = ref(true);
const error = ref("");
let loadSeq = 0;

function clearStandalone(): void {
  // 同时清理打印层任务、分页、@page 样式、standalone 类与 body 隐藏规则
  resetPrintState();
}

onBeforeUnmount(() => {
  loadSeq += 1;
  clearStandalone();
});

async function loadPrintTarget(): Promise<void> {
  const seq = ++loadSeq;
  // 目标变化先结束并清空旧打印任务，避免旧打印层与 standalone 样式遮蔽新状态提示
  clearStandalone();
  const kind = String(route.params.kind ?? "");
  const month = String(route.query.month ?? "2026-09");
  // 11 号表支持显式日期区间（页眉为所选区间）；10 号支持只打印指定段号
  const dateFrom = String(route.query.date_from ?? "");
  const dateTo = String(route.query.date_to ?? "");
  const codes = String(route.query.codes ?? "");
  const auto = route.query.auto === "1";
  loading.value = true;
  error.value = "";
  try {
    const job = kind === "notes"
      ? await notesPrintJob(month, codes)
      : /^(0[1-9]|1[01])$/.test(kind)
        ? await tablePrintJob(kind, month, dateFrom, dateTo, codes)
        : null;
    if (seq !== loadSeq) return;
    if (!job) {
      error.value = `未知的打印类型：${kind}`;
      return;
    }
    if (job.kind === "notes" && (job.notes?.length ?? 0) === 0) {
      // 0 张请假条不产生任何打印页，也不启用 standalone 隐藏样式
      error.value = `${month} 暂无请假条，无需打印`;
      return;
    }
    if (job.kind === "table" && !(job.rows && job.rows.length)) {
      error.value = `${dateFrom && dateTo ? `${dateFrom} ~ ${dateTo}` : month} 暂无数据，无需打印`;
      return;
    }
    await openStandalonePrint(job);
    if (seq !== loadSeq) {
      clearStandalone();
      return;
    }
    if (auto) {
      // 手动访问 ?auto=1 时直接唤起打印对话框；无头浏览器由 --print-to-pdf 输出
      await requestPrint(job);
    }
  } catch (e) {
    if (seq !== loadSeq) return;
    clearStandalone();
    error.value = `打印内容加载失败：${(e as Error).message}`;
  } finally {
    if (seq === loadSeq) loading.value = false;
  }
}

onMounted(loadPrintTarget);

// 同一路由（/print/:kind）参数或查询变化时组件不重挂：必须按新目标重新加载
watch(() => route.fullPath, (nv, ov) => {
  if (nv !== ov && String(route.params.kind ?? "") !== "") {
    void loadPrintTarget();
  }
});
</script>
