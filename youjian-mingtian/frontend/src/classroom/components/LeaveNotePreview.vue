<template>
  <div class="print-area">
    <div v-for="(page, pi) in pages" :key="pi" class="a4-page">
      <div v-for="(note, ni) in page" :key="note.segment_code" class="note-slot">
        <div class="note-title">请假条</div>
        <div class="note-body">
          <p style="text-align: left; margin: 0;">尊敬的{{ note.teacher }}老师：</p>
          <p style="margin: 0;">
            {{ note.class_name }}{{ note.child_name }}小朋友因{{ note.reason }}，需请假{{
              note.days_text
            }}天（即{{ note.range_text }}）。恳请批准，谢谢！
          </p>
        </div>
        <div class="note-sign">
          <p style="margin: 0;">请假人：________</p>
          <p style="margin: 0;">{{ signDisplay(note.sign_date) }}</p>
        </div>
      </div>
      <!-- 最后一页不足三张时留白 -->
      <div
        v-for="blank in 3 - page.length"
        :key="'blank-' + pi + '-' + blank"
        class="note-slot"
        style="color: #ddd;"
      ></div>
    </div>
  </div>
</template>

<script setup lang="ts">
import type { NotePayload } from "../types";

defineProps<{
  pages: NotePayload[][];
}>();

/** 落款日期：____年__月__日（请假人签字处留空） */
function signDisplay(signDate: string): string {
  const [y, m, d] = signDate.split("-");
  return `${y}年${Number(m)}月${Number(d)}日`;
}
</script>
