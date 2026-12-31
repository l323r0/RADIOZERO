<template>
  <section class="drawer">
    <ul class="history-list">
      <li v-for="(item, idx) in history" :key="idx">
        <strong>{{ item.titre }}</strong> — {{ item.artiste }}
        <span v-if="formatHistoryTags(item.tags)" class="history-tags">
          · {{ formatHistoryTags(item.tags) }}
        </span>
      </li>
      <li v-if="!history.length">Aucun titre précédent.</li>
    </ul>
  </section>
</template>

<script setup>
defineProps({
  history: {
    type: Array,
    default: () => [],
  },
});

function formatHistoryTags(rawTags) {
  if (!rawTags) return "";
  return String(rawTags)
    .split(",")
    .map((t) => t.trim().toUpperCase())
    .filter(Boolean)
    .join(" · ");
}
</script>
