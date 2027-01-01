<script setup lang="ts">
/**
 * A time of a token table: the day, and its time on a line under it. On one line, the times pushed
 * the buttons of a row out of the card at 1366 px (issues 1115 and 1458).
 */
import { computed } from 'vue'

import { dayAndTime } from '@/lib/format'

const props = defineProps<{ iso: string }>()
const at = computed(() => dayAndTime(props.iso))
</script>

<template>{{ at.day }}<span class="when-time">{{ at.time }}</span></template>

<style scoped>
.when-time {
  display: block;
  color: var(--soft);
}
</style>
