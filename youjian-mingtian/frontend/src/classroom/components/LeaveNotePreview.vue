<template>
  <LeaveNoteDoc :pages="pages" />
</template>

<script setup lang="ts">
import type { NotePayload } from "../types";
import LeaveNoteDoc from "./LeaveNoteDoc.vue";

defineProps<{
  pages: NotePayload[][];
}>();
</script>
