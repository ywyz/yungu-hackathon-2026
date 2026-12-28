<template>
  <div class="note-doc">
    <div v-for="(page, pi) in pages" :key="pi" class="a4-page">
      <div v-for="note in page" :key="note.segment_code" class="note-slot"
        :data-segment-code="note.segment_code">
        <div class="note-title">请假条</div>
        <div class="note-body">
          <p class="note-salutation">尊敬的{{ teacherDisplay(note.teacher) }}：</p>
          <p>
            {{ classDisplay(note.class_name) }}{{ note.child_name }}小朋友因{{ note.reason }}，需请假{{ note.days_text }}天（即{{ note.range_text }}）。恳请批准，谢谢！
          </p>
        </div>
        <div class="note-sign">
          <p>请假人：________</p>
          <p>{{ signDisplay(note.sign_date) }}</p>
        </div>
      </div>
      <!-- 最后一页不足三张时留白 -->
      <div v-for="b in 3 - page.length" :key="'blank-' + pi + '-' + b" class="note-slot note-slot-blank"></div>
    </div>
  </div>
</template>

<script setup lang="ts">
import type { NotePayload } from "../types";

defineProps<{
  pages: NotePayload[][];
}>();

/** 收条老师已含「老师」称谓时不再重复追加 */
function teacherDisplay(teacher: string): string {
  const t = (teacher ?? "").trim();
  if (!t) return "________";
  return t.endsWith("老师") || t.endsWith("老师：") ? t : `${t}老师`;
}

/** 班级名称已含「班」字时不再重复追加 */
function classDisplay(class_name: string): string {
  const c = (class_name ?? "").trim();
  if (!c) return "________";
  return c.endsWith("班") ? c : `${c}班`;
}

/** 落款日期：____年__月__日（请假人签字处留空） */
function signDisplay(signDate: string): string {
  const [y, m, d] = (signDate ?? "").split("-");
  if (!y || !m || !d) return "____年__月__日";
  return `${y}年${Number(m)}月${Number(d)}日`;
}
</script>
