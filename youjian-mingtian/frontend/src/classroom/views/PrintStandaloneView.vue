<template>
  <div style="padding: 24px; color: #7b8a80;">
    <p v-if="loading">正在加载打印内容……</p>
    <p v-else-if="error">{{ error }}</p>
  </div>
</template>

<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from "vue";
import { useRoute } from "vue-router";
import { openStandalonePrint, requestPrint } from "../utils/print";
import { notesPrintJob, tablePrintJob } from "../utils/printJobs";

const route = useRoute();
const loading = ref(true);
const error = ref("");

onBeforeUnmount(() => {
  // 离开独立打印路由必须撤掉 standalone 模式，否则 SPA 内切换页面后布局仍被打印样式隐藏
  document.body.classList.remove("yjm-print-standalone");
  document.getElementById("yjm-page-style")?.remove();
});

async function loadPrintTarget(): Promise<void> {
  const kind = String(route.params.kind ?? "");
  const month = String(route.query.month ?? "2026-09");
  // 11 号表支持显式日期区间（页眉为所选区间）；10 号支持只打印指定段号
  const dateFrom = String(route.query.date_from ?? "");
  const dateTo = String(route.query.date_to ?? "");
  const codes = String(route.query.codes ?? "");
  loading.value = true;
  error.value = "";
  try {
    const job = kind === "notes"
      ? await notesPrintJob(month, codes)
      : /^(0[1-9]|1[01])$/.test(kind)
        ? await tablePrintJob(kind, month, dateFrom, dateTo, codes)
        : null;
    if (!job) {
      error.value = `未知的打印类型：${kind}`;
      return;
    }
    if (job.kind === "notes" && (job.notes?.length ?? 0) === 0) {
      // 0 张请假条不产生任何打印页
      error.value = `${month} 暂无请假条，无需打印`;
      return;
    }
    await openStandalonePrint(job);
    if (route.query.auto === "1") {
      // 手动访问 ?auto=1 时直接唤起打印对话框；无头浏览器由 --print-to-pdf 输出
      await requestPrint(job);
    }
  } catch (e) {
    error.value = `打印内容加载失败：${(e as Error).message}`;
  } finally {
    loading.value = false;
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
