<template>
  <Teleport to="body">
    <div id="yjm-print-layer">
      <!-- 10 号单次请假条：A4 纵向，每页三张 -->
      <template v-if="job?.kind === 'notes'">
        <LeaveNoteDoc :pages="notePages" />
      </template>

      <!-- 通用表格（01-09、11 号） -->
      <template v-else-if="job?.kind === 'table' && tableJob">
        <div
          v-for="(chunk, ci) in tableChunks"
          :key="ci"
          class="table-print-page"
          :class="{ 'table-print-page-flow': !tableJob.rowsPerPage }"
        >
          <div class="print-doc-title">{{ tableJob.title }}</div>
          <div class="print-meta">
            <span>{{ (tableJob.meta ?? [])[0] ?? "" }}</span>
            <span>{{ (tableJob.meta ?? [])[1] ?? "" }}</span>
            <span>{{ (tableJob.meta ?? [])[2] ?? "" }}</span>
          </div>
          <table class="print-table">
            <thead>
              <tr>
                <th v-for="col in tableJob.columns" :key="col.key">{{ col.label }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="(row, ri) in chunk" :key="ri">
                <td v-for="col in tableJob.columns" :key="col.key">{{ cellText(row[col.key]) }}</td>
              </tr>
              <tr v-if="tableJob.total && ci === tableChunks.length - 1" class="print-table-total">
                <td v-for="(col, idx) in tableJob.columns" :key="col.key">
                  {{ idx === 0 ? "合计" : cellText(tableJob.total?.[col.key]) }}
                </td>
              </tr>
            </tbody>
          </table>
          <div v-if="tableJob.signature && ci === tableChunks.length - 1" class="print-sign-area">
            <span>班主任签字：____________</span>
            <span>园务审核：____________</span>
          </div>
        </div>
      </template>
    </div>
  </Teleport>
</template>

<script setup lang="ts">
import { computed } from "vue";
import { printStore, type PrintJob } from "../utils/print";
import type { NotePayload } from "../types";
import LeaveNoteDoc from "./LeaveNoteDoc.vue";

const job = computed<PrintJob | null>(() => printStore.job);

const notePages = computed<NotePayload[][]>(() => {
  const notes = job.value?.notes ?? [];
  const pages: NotePayload[][] = [];
  for (let i = 0; i < notes.length; i += 3) {
    pages.push(notes.slice(i, i + 3));
  }
  return pages;
});

const tableJob = computed(() => {
  if (job.value?.kind !== "table") return null;
  return job.value;
});

const tableChunks = computed<Record<string, unknown>[][]>(() => {
  const t = tableJob.value;
  if (!t) return [];
  const rows = t.rows ?? [];
  if (!t.rowsPerPage) return [rows];
  const size = t.rowsPerPage;
  const chunks: Record<string, unknown>[][] = [];
  for (let i = 0; i < rows.length; i += size) {
    chunks.push(rows.slice(i, i + size));
  }
  return chunks.length ? chunks : [[]];
});

function cellText(value: unknown): string {
  if (value === null || value === undefined) return "";
  return String(value);
}
</script>
