<template>
  <div style="padding: 24px; color: #7b8a80;">
    <p v-if="loading">正在加载打印内容……</p>
    <p v-else-if="error">{{ error }}</p>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from "vue";
import { useRoute } from "vue-router";
import { openStandalonePrint, requestPrint } from "../utils/print";
import { notesPrintJob, tablePrintJob } from "../utils/printJobs";

const route = useRoute();
const loading = ref(true);
const error = ref("");

onMounted(async () => {
  const kind = String(route.params.kind ?? "");
  const month = String(route.query.month ?? "2026-09");
  try {
    const job = kind === "notes"
      ? await notesPrintJob(month)
      : /^(0[1-9]|1[01])$/.test(kind)
        ? await tablePrintJob(kind, month)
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
});
</script>
