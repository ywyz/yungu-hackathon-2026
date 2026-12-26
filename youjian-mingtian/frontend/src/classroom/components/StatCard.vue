<template>
  <div class="stat-card">
    <div class="stat-label">{{ label }}</div>
    <div class="stat-value" :class="tone">{{ value }}</div>
    <div v-if="note" class="stat-note">{{ note }}</div>
  </div>
</template>

<script setup lang="ts">
defineProps<{
  label: string;
  value: string | number;
  note?: string;
  tone?: "" | "warn" | "danger";
}>();
</script>
