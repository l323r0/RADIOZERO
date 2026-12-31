<template>
  <section class="drawer">
    <p class="influence-hint">
      Tes tags orientent les prochains titres pendant 10 min.
    </p>
    <div class="tag-cloud">
      <button
        v-for="tag in displayedTags"
        :key="tag"
        class="cloud-tag"
        :class="{ selected: selectedTags.includes(tag) }"
        @click="$emit('toggle-tag', tag)"
      >
        {{ tag }}
      </button>
      <button
        type="button"
        class="cloud-tag cloud-toggle"
        @click="$emit('toggle-show-all')"
      >
        {{ showAllTags ? "- REDUIRE" : "+ TOUS LES TAGS" }}
      </button>
    </div>

    <div v-if="selectedTags.length" class="vote-meta-bar">
      <span v-if="voteRemainingSec > 0" class="vote-ttl">
        ACTIF : {{ formatVoteTtl(voteRemainingSec) }}
      </span>
      <button type="button" class="cloud-tag" @click="$emit('clear-vote')">
        EFFACER MON VOTE
      </button>
    </div>

    <p v-if="voteFeedback" class="feedback">{{ voteFeedback }}</p>
  </section>
</template>

<script setup>
defineProps({
  displayedTags: {
    type: Array,
    default: () => [],
  },
  selectedTags: {
    type: Array,
    default: () => [],
  },
  showAllTags: {
    type: Boolean,
    default: false,
  },
  voteRemainingSec: {
    type: Number,
    default: 0,
  },
  voteFeedback: {
    type: String,
    default: "",
  },
});

defineEmits(["toggle-tag", "toggle-show-all", "clear-vote"]);

function formatVoteTtl(sec) {
  const m = Math.floor(sec / 60);
  const s = sec % 60;
  return `${m}:${String(s).padStart(2, "0")}`;
}
</script>
