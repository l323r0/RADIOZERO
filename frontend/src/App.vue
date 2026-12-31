<template>
  <div class="app-shell" :class="{ eco: isEco }">
    <AdminConsole v-if="isAdminRoute" />
    <ReservationView v-else-if="reservationToken" :token="reservationToken" />

    <main v-else-if="betaLocked" class="center-stage beta-gate">
      <h1 class="track-title">RADIO-ZERO</h1>
      <form class="gate-form" @submit.prevent="submitBetaPassword()">
        <input
          v-model="betaPassword"
          type="password"
          class="gate-input"
          placeholder="MOT DE PASSE"
          autocomplete="current-password"
          autofocus
        />
        <button type="submit" class="play-btn">ENTRER</button>
      </form>
      <p v-if="betaError" class="feedback">{{ betaError }}</p>
    </main>

    <template v-else-if="betaChecked">
      <header class="top-bar">
        <span class="brand">RADIO-ZERO</span>
        <div class="top-actions">
          <button class="pill" @click="toggleEco">
            {{ isEco ? "FULL" : "ECO" }}
          </button>
          <button
            class="pill"
            :class="{ active: !isEco && activeDrawer === 'menu' }"
            @click="toggleMenuDrawer"
            :aria-expanded="!isEco && activeDrawer === 'menu'"
            aria-controls="menu-panel"
          >
            MENU
          </button>
        </div>
      </header>

      <section v-if="!isEco && activeDrawer === 'menu'" id="menu-panel" class="drawer menu-drawer">
        <h3>Comment ça marche ?</h3>
        <p class="menu-text">
          Webradio participative 12h–00h : utilise <strong>INFLUENCER</strong> pour
          proposer des tags.
        </p>

        <div class="menu-actions">
          <div class="menu-section">
            <button
              type="button"
              class="cloud-tag menu-action-btn"
              :class="{ active: activeMenuPanel === 'suggest' }"
              :aria-expanded="activeMenuPanel === 'suggest'"
              @click="activeMenuPanel = activeMenuPanel === 'suggest' ? null : 'suggest'"
            >
              PROPOSER UN SON ?
            </button>

            <div v-if="activeMenuPanel === 'suggest'" class="menu-subpanel">
              <form class="suggest-form" @submit.prevent="submitSuggestion()">
                <input
                  v-model="suggestionUrl"
                  type="url"
                  class="gate-input"
                  placeholder="LIEN YT"
                  required
                />
                <input
                  v-model="suggestionTags"
                  type="text"
                  class="gate-input"
                  placeholder="TAGS FACULTATIF"
                  maxlength="255"
                />
                <button
                  type="submit"
                  class="play-btn"
                  :disabled="suggestionSubmitting"
                >
                  {{ suggestionSubmitting ? "ENVOI..." : "ENVOYER" }}
                </button>
              </form>
              <p
                v-if="suggestionFeedback"
                class="feedback"
                :class="{ 'feedback-ok': suggestionOk }"
              >
                {{ suggestionFeedback }}
              </p>
            </div>
          </div>

          <div class="menu-section">
            <button
              type="button"
              class="cloud-tag menu-action-btn"
              :class="{ active: activeMenuPanel === 'reserve' }"
              :aria-expanded="activeMenuPanel === 'reserve'"
              @click="toggleReservePanel"
            >
              RESERVER UN CRENEAU ?
            </button>

            <div v-if="activeMenuPanel === 'reserve'" class="menu-subpanel reserve-panel">
              <div v-if="savedReservation" class="saved-res-box">
                <p class="menu-text">
                  <strong>MA RESERVATION :</strong>
                  {{ formatSlotRange(savedReservation.debut, savedReservation.fin) }} — {{ savedReservation.raison }}
                </p>
                <div class="saved-res-actions">
                  <a :href="savedReservation.capability_url" class="cloud-tag">OUVRIR / CHECK-IN</a>
                  <button type="button" class="cloud-tag" @click="copyReservationLink">
                    {{ copyFeedback || "COPIER LE LIEN" }}
                  </button>
                </div>
              </div>

              <div v-if="upcomingSlots.length" class="upcoming-slots">
                <p class="slot-section-label">CRENEAUX DEJA RESERVES (7 JOURS)</p>
                <ul class="slot-list">
                  <li v-for="slot in upcomingSlots" :key="slot.id">
                    {{ formatSlotRange(slot.debut, slot.fin) }} · {{ slot.pseudo }} — {{ slot.raison }}
                  </li>
                </ul>
              </div>

              <form class="reserve-form" @submit.prevent="submitReservation">
                <div class="reserve-row">
                  <input
                    v-model="reserveDate"
                    type="date"
                    class="gate-input"
                    :min="minReserveDate"
                    :max="maxReserveDate"
                    required
                  />
                  <select v-model="reserveStartTime" class="gate-input" required>
                    <option v-for="opt in availableStartTimes" :key="opt" :value="opt">
                      {{ opt }}
                    </option>
                  </select>
                  <select v-model.number="reserveDurationMin" class="gate-input" required>
                    <option :value="30">30 MIN</option>
                    <option :value="60">1 H</option>
                    <option :value="90">1 H 30</option>
                    <option :value="120">2 H</option>
                  </select>
                </div>
                <div class="reserve-row">
                  <input
                    v-model="reservePseudo"
                    type="text"
                    class="gate-input"
                    placeholder="PSEUDO"
                    maxlength="150"
                    required
                  />
                  <input
                    v-model="reserveRaison"
                    type="text"
                    class="gate-input"
                    placeholder="RAISON / THEME"
                    maxlength="255"
                    required
                  />
                  <input
                    v-model="reserveContact"
                    type="text"
                    class="gate-input"
                    placeholder="CONTACT (FACULTATIF)"
                    maxlength="255"
                  />
                </div>

                <p class="slot-section-label">TAGS FOCUS (FACULTATIF, >= 15 TITRES, 20/H)</p>
                <div class="tag-cloud">
                  <button
                    v-for="tag in canonicalTags"
                    :key="tag"
                    type="button"
                    class="cloud-tag"
                    :class="{ selected: reserveTags.includes(tag) }"
                    @click="toggleReserveTag(tag)"
                  >
                    {{ tag }}
                  </button>
                </div>

                <button type="submit" class="play-btn" :disabled="reserveSubmitting">
                  {{ reserveSubmitting ? "RESERVATION..." : "RESERVER" }}
                </button>
              </form>

              <p v-if="reserveFeedback" class="feedback" :class="{ 'feedback-ok': reserveOk }">
                {{ reserveFeedback }}
              </p>
            </div>
          </div>
        </div>
      </section>

      <main class="center-stage">
        <p v-if="creneauLabel" class="creneau-banner">{{ creneauLabel }}</p>

        <h1 class="track-title">
          {{ currentTrack?.titre || "EN ATTENTE DE FLUX" }}<span v-if="currentTrack?.musical_key" class="track-key"> ~ {{ currentTrack.musical_key }}</span>
        </h1>
        <p class="track-artist">{{ currentTrack?.artiste || "RADIO-ZERO" }}</p>

        <p v-if="visibleTags.length" class="tags-line">
          {{ visibleTags.join(" · ") }}
        </p>

        <p v-if="contributorLabel" class="credit-line">
          PROPOSE PAR {{ contributorLabel }}
        </p>

        <div v-if="totalVotes > 0 && publicVoteLine" class="projection stage-projection">
          <p class="projection-line">{{ publicVoteLine }}</p>
        </div>

        <div class="stage-actions">
          <button
            class="play-btn"
            :class="{ playing: isPlaying }"
            @click="toggleAudio"
          >
            {{ audioStatusLabel }}
          </button>
          <button
            v-if="currentTrack?.can_public_skip"
            type="button"
            class="skip-public-btn"
            :disabled="skipPending"
            @click="triggerPublicSkip"
          >
            {{ skipPending ? "SKIP..." : "SKIP" }}
          </button>
        </div>
        <p v-if="skipFeedback" class="feedback">{{ skipFeedback }}</p>
      </main>

      <section v-if="!isEco && (upcomingSlots.length || savedReservation)" class="agenda-bar" aria-live="polite">
        <div class="agenda-main">
          <template v-if="upcomingSlots.length">
            <span class="agenda-label">
              AGENDA{{ upcomingSlots.length > 1 ? ` (${agendaIndex + 1}/${upcomingSlots.length})` : "" }} :
            </span>
            <span class="agenda-item">{{ currentAgendaText }}</span>
          </template>
          <span v-else class="agenda-label">AGENDA</span>
        </div>
        <a
          v-if="savedReservation"
          :href="savedReservation.capability_url"
          class="agenda-my-link"
        >
          MON CRENEAU
        </a>
      </section>

      <footer v-if="!isEco" class="bottom-bar">
        <button
          class="drawer-btn"
          :class="{ active: activeDrawer === 'history' }"
          @click="activeDrawer = activeDrawer === 'history' ? null : 'history'"
        >
          HISTORIQUE
        </button>
        <button
          class="drawer-btn"
          :class="{ active: activeDrawer === 'influence' }"
          @click="
            activeDrawer = activeDrawer === 'influence' ? null : 'influence'
          "
        >
          INFLUENCER
        </button>
      </footer>

      <section v-if="!isEco && activeDrawer === 'history'" class="drawer">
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

      <section v-if="!isEco && activeDrawer === 'influence'" class="drawer">
        <div class="tag-cloud">
          <button
            v-for="tag in displayedInfluenceTags"
            :key="tag"
            class="cloud-tag"
            :class="{ selected: selectedTags.includes(tag) }"
            @click="toggleTag(tag)"
          >
            {{ tag }}
          </button>
          <button
            type="button"
            class="cloud-tag cloud-toggle"
            @click="showAllTags = !showAllTags"
          >
            {{ showAllTags ? "- REDUIRE" : "+ TOUS LES TAGS" }}
          </button>
        </div>

        <p v-if="voteFeedback" class="feedback">{{ voteFeedback }}</p>
      </section>
    </template>

    <audio
      ref="audioEl"
      :src="streamUrl"
      preload="none"
      @playing="handleAudioPlaying"
      @pause="handleAudioPause"
      @waiting="handleAudioBuffering"
      @stalled="handleAudioBuffering"
      @error="handleAudioFailure"
      @ended="handleAudioFailure"
    />
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import AdminConsole from "./components/AdminConsole.vue";
import ReservationView from "./components/ReservationView.vue";

const apiBase = import.meta.env.VITE_API_URL || "/api/v1";
const wsUrl =
  import.meta.env.VITE_WS_URL ||
  `${window.location.protocol === "https:" ? "wss" : "ws"}://${window.location.host}/ws`;
const streamUrl = import.meta.env.VITE_STREAM_URL || "/live.opus";
const fallbackMp3Url = "/live.mp3";
let activeStreamUrl = streamUrl;

const isAdminRoute = window.location.pathname.startsWith("/admin");
const reservationMatch = window.location.pathname.match(/^\/res\/([^/]+)$/);
const reservationToken = reservationMatch ? decodeURIComponent(reservationMatch[1]) : "";
const betaChecked = ref(false);
const betaLocked = ref(false);
const betaPassword = ref("");
const betaError = ref("");
const isEco = ref(false);
const activeDrawer = ref(null);

const currentTrack = ref(null);
const history = ref([]);
const creneauLabel = ref("");

const audioEl = ref(null);
const isPlaying = ref(false);
const isConnecting = ref(false);
const STREAM_RECONNECT_BASE_MS = 1000;
const STREAM_RECONNECT_MAX_MS = 15000;
const STREAM_STALL_GRACE_MS = 7000;
let streamReconnectTimer = null;
let volumeFadeTimer = null;
let streamWatchdogTimer = null;
let lastAudioTime = 0;
let lastAudioProgressAt = 0;
const streamReconnectAttempts = ref(0);
let wantsAudioPlayback = false;

const selectedTags = ref([]);
const showAllTags = ref(false);
const totalVotes = ref(0);
const voteFeedback = ref("");
const voteRemainingSec = ref(0);

const activeMenuPanel = ref(null);
const suggestionUrl = ref("");
const suggestionTags = ref("");
const suggestionSubmitting = ref(false);
const suggestionFeedback = ref("");
const suggestionOk = ref(false);
const skipPending = ref(false);
const skipFeedback = ref("");

function localDateInputValue(d) {
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

const minReserveDate = computed(() => localDateInputValue(new Date()));
const maxReserveDate = computed(() => {
  const d = new Date();
  d.setDate(d.getDate() + 7);
  return localDateInputValue(d);
});
const reserveDate = ref(localDateInputValue(new Date()));
const reserveStartTime = ref("20:00");
const reserveDurationMin = ref(60);
const reservePseudo = ref("");
const reserveRaison = ref("");
const reserveContact = ref("");
const reserveTags = ref([]);
const reserveSubmitting = ref(false);
const reserveFeedback = ref("");
const reserveOk = ref(false);
const upcomingSlots = ref([]);
const agendaIndex = ref(0);
const copyFeedback = ref("");
let agendaRotateTimer = null;

const currentAgendaText = computed(() => {
  if (!upcomingSlots.value.length) return "";
  const idx = agendaIndex.value % upcomingSlots.value.length;
  const slot = upcomingSlots.value[idx];
  return `${formatSlotRange(slot.debut, slot.fin)} · ${slot.pseudo} — ${slot.raison}`;
});

function loadSavedReservation() {
  try {
    const raw = localStorage.getItem("radio_my_reservation");
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    if (!parsed || !parsed.fin || new Date(parsed.fin) <= new Date()) {
      localStorage.removeItem("radio_my_reservation");
      return null;
    }
    return parsed;
  } catch {
    return null;
  }
}

const savedReservation = ref(loadSavedReservation());

const availableStartTimes = computed(() => {
  const times = [];
  const maxStartMin = 24 * 60 - reserveDurationMin.value;
  for (let m = 12 * 60; m <= maxStartMin; m += 30) {
    const hh = String(Math.floor(m / 60)).padStart(2, "0");
    const mm = String(m % 60).padStart(2, "0");
    times.push(`${hh}:${mm}`);
  }
  return times;
});

watch(availableStartTimes, (opts) => {
  if (opts.length && !opts.includes(reserveStartTime.value)) {
    reserveStartTime.value = opts[0];
  }
});

const canonicalTags = [
  "afro",
  "jazz",
  "fusion",
  "rock",
  "freestyle",
  "rap",
  "g-funk",
  "hyperpop",
  "reggae",
  "funk",
  "disco",
  "pop",
  "dnb",
  "breakbeat",
  "house",
  "techno",
  "sample",
  "typebeat",
  "acoustic",
  "drumless",
  "fouronthefloor",
  "dub",
];

const visibleTags = computed(() => {
  const raw = currentTrack.value?.tags;
  if (!raw) return [];
  return String(raw)
    .split(",")
    .map((t) => t.trim())
    .filter(Boolean)
    .slice(0, 3);
});

const contributorLabel = computed(() => {
  const author = String(currentTrack.value?.propose_par || "").trim();
  if (!author || author.toUpperCase() === "RADIO-ZERO") return "";
  return author;
});

const projectionTags = ref([]);
const arcTags = ref([]);
const relatedTags = ref([]);
const audienceTags = ref([]);
const audienceTagCounts = ref([]);

const displayedInfluenceTags = computed(() => {
  const ordered = [];
  const addUnique = (tag) => {
    const normalized = String(tag || "").trim().toLowerCase();
    if (canonicalTags.includes(normalized) && !ordered.includes(normalized)) {
      ordered.push(normalized);
    }
  };
  for (const tag of visibleTags.value) addUnique(tag);
  for (const tag of relatedTags.value) addUnique(tag);
  for (const tag of canonicalTags) addUnique(tag);
  return showAllTags.value ? ordered : ordered.slice(0, 8);
});

const publicVoteLine = computed(() => {
  const parts = [];
  let totalTagVotes = 0;
  if (audienceTagCounts.value.length) {
    for (const item of audienceTagCounts.value) {
      totalTagVotes += item.count || 1;
      parts.push(item.count > 1 ? `${item.tag} x${item.count}` : item.tag);
    }
  } else {
    for (const tag of audienceTags.value) {
      totalTagVotes += 1;
      parts.push(tag);
    }
  }
  const label = totalVotes.value > 1 || totalTagVotes > 1 ? "VOTES" : "VOTE";
  return parts.length ? `${label} : ${parts.join(" · ")}` : "";
});

const audioStatusLabel = computed(() => {
  if (isConnecting.value)
    return streamReconnectAttempts.value ? "RECONNEXION" : "CONNEXION";
  return isPlaying.value ? "PAUSE / EN DIRECT" : "LECTURE";
});

let ws = null;
let wsReconnectTimer = null;
let nowPlayingPollTimer = null;
let voteDebounce = null;
let voteTtlTimer = null;
let isUnmounting = false;

function supportsOpusPlayback() {
  const audio = audioEl.value;
  if (!audio || typeof audio.canPlayType !== "function") return true;
  return audio.canPlayType('audio/ogg; codecs="opus"') !== "";
}

function freshStreamUrl() {
  const separator = activeStreamUrl.includes("?") ? "&" : "?";
  return `${activeStreamUrl}${separator}t=${Date.now()}`;
}

function toggleEco() {
  isEco.value = !isEco.value;
  if (isEco.value) {
    activeDrawer.value = null;
    activeMenuPanel.value = null;
  }
}

watch(activeDrawer, (next) => {
  if (next !== "menu") {
    activeMenuPanel.value = null;
  }
});

function toggleMenuDrawer() {
  if (isEco.value) {
    isEco.value = false;
    activeDrawer.value = "menu";
    return;
  }
  activeDrawer.value = activeDrawer.value === "menu" ? null : "menu";
}

function toggleAudio() {
  if (!audioEl.value) return;
  if (wantsAudioPlayback) {
    wantsAudioPlayback = false;
    clearStreamReconnect();
    streamReconnectAttempts.value = 0;
    audioEl.value.pause();
    isConnecting.value = false;
    isPlaying.value = false;
  } else {
    wantsAudioPlayback = true;
    streamReconnectAttempts.value = 0;
    activeStreamUrl = supportsOpusPlayback() ? streamUrl : fallbackMp3Url;
    lastAudioTime = 0;
    lastAudioProgressAt = Date.now();
    isConnecting.value = true;
    audioEl.value.src = freshStreamUrl();
    audioEl.value.play().catch(() => {
      scheduleStreamReconnect();
    });
  }
}

function clearStreamReconnect() {
  if (streamReconnectTimer !== null) {
    clearTimeout(streamReconnectTimer);
    streamReconnectTimer = null;
  }
}

function nextStreamReconnectDelay() {
  return Math.min(
    STREAM_RECONNECT_BASE_MS * 2 ** streamReconnectAttempts.value,
    STREAM_RECONNECT_MAX_MS,
  );
}

function scheduleStreamReconnect(delayMs = nextStreamReconnectDelay()) {
  if (!wantsAudioPlayback || streamReconnectTimer !== null) return;
  isConnecting.value = true;
  streamReconnectTimer = setTimeout(async () => {
    streamReconnectTimer = null;
    const audio = audioEl.value;
    if (!wantsAudioPlayback || !audio) return;

    streamReconnectAttempts.value += 1;
    if (activeStreamUrl !== fallbackMp3Url && streamReconnectAttempts.value >= 2) {
      activeStreamUrl = fallbackMp3Url;
    }
    audio.src = freshStreamUrl();
    audio.load();
    try {
      await audio.play();
    } catch {
      scheduleStreamReconnect();
      return;
    }

    if (wantsAudioPlayback && !isPlaying.value)
      scheduleStreamReconnect(nextStreamReconnectDelay());
  }, delayMs);
}

function handleAudioBuffering() {
  if (!wantsAudioPlayback) return;
  isConnecting.value = true;
  scheduleStreamReconnect(
    Math.max(STREAM_STALL_GRACE_MS, nextStreamReconnectDelay()),
  );
}

function clearVolumeFade() {
  if (volumeFadeTimer !== null) {
    clearInterval(volumeFadeTimer);
    volumeFadeTimer = null;
  }
}

function fadeInAudio(durationMs = 250) {
  const audio = audioEl.value;
  if (!audio) return;
  clearVolumeFade();
  const start = performance.now();
  try {
    audio.volume = 0;
  } catch {
    return;
  }
  volumeFadeTimer = setInterval(() => {
    const progress = Math.min(1, (performance.now() - start) / durationMs);
    try {
      audio.volume = progress;
    } catch {
      clearVolumeFade();
      return;
    }
    if (progress >= 1) {
      clearVolumeFade();
    }
  }, 25);
}

function syncMediaSession(state = null) {
  if (!("mediaSession" in navigator)) return;
  const track = currentTrack.value;
  if (track && typeof MediaMetadata !== "undefined") {
    navigator.mediaSession.metadata = new MediaMetadata({
      title: track.titre || "RADIO-ZERO",
      artist: track.artiste || "RADIO-ZERO",
      album: "RADIO-ZERO",
    });
  }
  if (state) {
    navigator.mediaSession.playbackState = state;
  }
}

function setupMediaSessionHandlers() {
  if (!("mediaSession" in navigator)) return;
  try {
    navigator.mediaSession.setActionHandler("play", () => {
      if (!wantsAudioPlayback) toggleAudio();
    });
    navigator.mediaSession.setActionHandler("pause", () => {
      if (wantsAudioPlayback) toggleAudio();
    });
  } catch {
    // certains navigateurs n'acceptent pas tous les handlers
  }
}

function handleAudioFailure() {
  scheduleStreamReconnect();
}

function handleAudioPlaying() {
  const wasReconnecting = streamReconnectAttempts.value > 0;
  clearStreamReconnect();
  streamReconnectAttempts.value = 0;
  lastAudioTime = audioEl.value?.currentTime || 0;
  lastAudioProgressAt = Date.now();
  isConnecting.value = false;
  isPlaying.value = true;
  if (wasReconnecting) {
    fadeInAudio(250);
  } else if (audioEl.value) {
    clearVolumeFade();
    try {
      audioEl.value.volume = 1;
    } catch {
      // ignore read-only volume (iOS)
    }
  }
  syncMediaSession("playing");
}

function handleAudioPause() {
  clearVolumeFade();
  isPlaying.value = false;
  if (!wantsAudioPlayback) isConnecting.value = false;
  syncMediaSession("paused");
}

function toggleTag(tag) {
  const idx = selectedTags.value.indexOf(tag);
  if (idx >= 0) {
    selectedTags.value.splice(idx, 1);
  } else {
    selectedTags.value.push(tag);
  }
  scheduleVote();
}

function scheduleVote() {
  clearTimeout(voteDebounce);
  voteDebounce = setTimeout(sendVote, 300);
}

function scheduleVoteExpiration(ttlSec = 600) {
  clearInterval(voteTtlTimer);
  voteRemainingSec.value = Math.max(0, Math.round(ttlSec));
  if (voteRemainingSec.value <= 0) return;
  voteTtlTimer = setInterval(() => {
    if (voteRemainingSec.value > 1) {
      voteRemainingSec.value -= 1;
    } else {
      clearInterval(voteTtlTimer);
      voteRemainingSec.value = 0;
      selectedTags.value = [];
      voteFeedback.value = "";
    }
  }, 1000);
}

async function fetchMyVote() {
  try {
    const res = await fetch(`${apiBase}/votes/me`, { credentials: "include" });
    if (!res.ok) return;
    const data = await res.json();
    if (data.ttl_sec > 0) {
      selectedTags.value = Array.isArray(data.tags) ? data.tags : [];
      scheduleVoteExpiration(data.ttl_sec);
    } else {
      clearInterval(voteTtlTimer);
      voteRemainingSec.value = 0;
      selectedTags.value = [];
    }
  } catch {
    // silence
  }
}

async function sendVote() {
  try {
    const res = await fetch(`${apiBase}/votes`, {
      method: "POST",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        tags: selectedTags.value,
        track_id: currentTrack.value?.id ?? null,
      }),
    });
    if (!res.ok) {
      throw new Error(`HTTP ${res.status}`);
    }
    const data = await res.json();
    totalVotes.value = data.total_votes ?? 0;
    voteFeedback.value = "";
    if (selectedTags.value.length > 0) {
      scheduleVoteExpiration(600);
    } else {
      clearInterval(voteTtlTimer);
      voteRemainingSec.value = 0;
    }
  } catch (err) {
    voteFeedback.value = `Erreur vote : ${err.message}`;
  }
}

async function fetchNowPlaying() {
  try {
    const res = await fetch(`${apiBase}/now-playing`);
    if (!res.ok) return;
    applyPayload(await res.json());
  } catch {
    // silence
  }
}

function toggleReserveTag(tag) {
  const idx = reserveTags.value.indexOf(tag);
  if (idx >= 0) {
    reserveTags.value.splice(idx, 1);
  } else {
    reserveTags.value.push(tag);
  }
}

function formatHistoryTags(rawTags) {
  if (!rawTags) return "";
  return String(rawTags)
    .split(",")
    .map((t) => t.trim().toUpperCase())
    .filter(Boolean)
    .join(" · ");
}

function formatSlotRange(debutIso, finIso) {
  const d = new Date(debutIso);
  const f = new Date(finIso);
  const day = d.toLocaleDateString("fr-FR", { day: "2-digit", month: "2-digit" });
  const t1 = d.toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" });
  const t2 = f.toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" });
  return `${day} ${t1}–${t2}`;
}

async function fetchUpcomingSlots() {
  try {
    const res = await fetch(`${apiBase}/creneaux/upcoming`);
    if (res.ok) {
      upcomingSlots.value = await res.json();
      if (agendaIndex.value >= upcomingSlots.value.length) {
        agendaIndex.value = 0;
      }
    }
  } catch {
    // silence
  }
}

function toggleReservePanel() {
  const opening = activeMenuPanel.value !== "reserve";
  activeMenuPanel.value = opening ? "reserve" : null;
  if (opening) {
    savedReservation.value = loadSavedReservation();
    fetchUpcomingSlots();
  }
}

async function copyReservationLink() {
  if (!savedReservation.value?.capability_url) return;
  const fullUrl = `${window.location.origin}${savedReservation.value.capability_url}`;
  try {
    await navigator.clipboard.writeText(fullUrl);
    copyFeedback.value = "LIEN COPIE";
    setTimeout(() => {
      copyFeedback.value = "";
    }, 2000);
  } catch {
    copyFeedback.value = fullUrl;
  }
}

async function submitReservation() {
  if (reserveSubmitting.value) return;
  reserveSubmitting.value = true;
  reserveFeedback.value = "";
  reserveOk.value = false;
  try {
    const [y, m, d] = reserveDate.value.split("-").map(Number);
    const [hh, mm] = reserveStartTime.value.split(":").map(Number);
    const debut = new Date(y, m - 1, d, hh, mm, 0, 0);
    const fin = new Date(debut.getTime() + reserveDurationMin.value * 60000);
    const res = await fetch(`${apiBase}/creneaux`, {
      method: "POST",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        debut: debut.toISOString(),
        fin: fin.toISOString(),
        pseudo: reservePseudo.value.trim(),
        raison: reserveRaison.value.trim(),
        tags_focus: reserveTags.value,
        contact: reserveContact.value.trim() || null,
      }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);

    const saved = {
      id: data.id,
      token: data.token,
      capability_url: data.capability_url,
      debut: data.debut,
      fin: data.fin,
      pseudo: reservePseudo.value.trim(),
      raison: reserveRaison.value.trim(),
    };
    try {
      localStorage.setItem("radio_my_reservation", JSON.stringify(saved));
    } catch {
      // ignore storage failure
    }
    savedReservation.value = saved;
    reservePseudo.value = "";
    reserveRaison.value = "";
    reserveContact.value = "";
    reserveTags.value = [];
    reserveOk.value = true;
    reserveFeedback.value = `Créneau réservé ! Lien secret : ${window.location.origin}${data.capability_url}`;
    await fetchUpcomingSlots();
  } catch (err) {
    reserveOk.value = false;
    reserveFeedback.value = `Erreur réservation : ${err.message}`;
  } finally {
    reserveSubmitting.value = false;
  }
}

async function submitSuggestion() {
  const url = suggestionUrl.value.trim();
  if (!url || suggestionSubmitting.value) return;
  suggestionSubmitting.value = true;
  suggestionFeedback.value = "";
  suggestionOk.value = false;
  try {
    const res = await fetch(`${apiBase}/suggestions`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        youtube_url: url,
        tags: suggestionTags.value.trim() || null,
      }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new Error(data.detail || `HTTP ${res.status}`);
    }
    suggestionUrl.value = "";
    suggestionTags.value = "";
    suggestionOk.value = true;
    suggestionFeedback.value = "Proposition enregistrée pour validation.";
  } catch (err) {
    suggestionOk.value = false;
    suggestionFeedback.value = `Erreur proposition : ${err.message}`;
  } finally {
    suggestionSubmitting.value = false;
  }
}

async function triggerPublicSkip() {
  if (!currentTrack.value?.can_public_skip || skipPending.value) return;
  skipPending.value = true;
  skipFeedback.value = "";
  try {
    const res = await fetch(`${apiBase}/skip`, { method: "POST" });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new Error(data.detail || `HTTP ${res.status}`);
    }
  } catch (err) {
    skipFeedback.value = `Skip impossible : ${err.message}`;
  } finally {
    skipPending.value = false;
  }
}

function scheduleWsReconnect() {
  if (isUnmounting || wsReconnectTimer) return;
  wsReconnectTimer = setTimeout(() => {
    wsReconnectTimer = null;
    fetchNowPlaying();
    connectWs();
  }, 2000);
}

function connectWs() {
  if (isUnmounting) return;
  try {
    ws = new WebSocket(wsUrl);
    ws.onmessage = (event) => {
      try {
        applyPayload(JSON.parse(event.data));
      } catch {
        // silence
      }
    };
    ws.onclose = () => {
      ws = null;
      scheduleWsReconnect();
    };
    ws.onerror = () => {
      if (ws) ws.close();
    };
  } catch {
    scheduleWsReconnect();
  }
}

function applyPayload(data) {
  const next = data.current || data.track || null;
  if (next && next.id !== currentTrack.value?.id) {
    voteFeedback.value = "";
    skipFeedback.value = "";
  }
  if (next) {
    currentTrack.value = next;
    syncMediaSession();
  }
  if (data.history || data.previous)
    history.value = data.history || data.previous;
  if (Array.isArray(data.projection_tags)) projectionTags.value = data.projection_tags;
  if (Array.isArray(data.arc_tags)) arcTags.value = data.arc_tags;
  if (Array.isArray(data.related_tags)) relatedTags.value = data.related_tags;
  if (Array.isArray(data.audience_tags)) audienceTags.value = data.audience_tags;
  if (Array.isArray(data.audience_tag_counts))
    audienceTagCounts.value = data.audience_tag_counts;
  if (typeof data.votes_consideres === "number")
    totalVotes.value = data.votes_consideres;
  if ("creneau_actif" in data) {
    if (data.creneau_actif?.actif) {
      const focus = (data.creneau_actif.focus_tags || []).join(", ");
      if (data.creneau_actif.en_cours === false && data.creneau_actif.debut) {
        const startTime = new Date(data.creneau_actif.debut).toLocaleTimeString("fr-FR", {
          hour: "2-digit",
          minute: "2-digit",
        });
        creneauLabel.value = `BIENTÔT (${startTime}) · ${data.creneau_actif.raison}${focus ? ` · Focus : ${focus}` : ""}`;
      } else {
        creneauLabel.value = `Créneau dédié · ${data.creneau_actif.raison}${focus ? ` · Focus : ${focus}` : ""}`;
      }
    } else {
      creneauLabel.value = "";
    }
  }
}

function handleVisibilityChange() {
  if (document.visibilityState === "visible") {
    fetchNowPlaying();
    if (!ws || ws.readyState === WebSocket.CLOSED) {
      connectWs();
    }
  }
}

function handleNetworkOnline() {
  if (wantsAudioPlayback && !isPlaying.value) {
    clearStreamReconnect();
    streamReconnectAttempts.value = 0;
    scheduleStreamReconnect(0);
  }
}

let pollTicks = 0;

function startRadioLoop() {
  setupMediaSessionHandlers();
  fetchNowPlaying();
  fetchMyVote();
  fetchUpcomingSlots();
  connectWs();
  document.addEventListener("visibilitychange", handleVisibilityChange);
  window.addEventListener("online", handleNetworkOnline);
  nowPlayingPollTimer = setInterval(() => {
    pollTicks += 1;
    if (pollTicks % 6 === 0) {
      fetchUpcomingSlots();
    }
    if (ws && ws.readyState === WebSocket.OPEN && pollTicks % 6 !== 0) {
      return;
    }
    fetchNowPlaying();
  }, 5000);
  agendaRotateTimer = setInterval(() => {
    if (upcomingSlots.value.length > 1) {
      agendaIndex.value = (agendaIndex.value + 1) % upcomingSlots.value.length;
    }
  }, 4500);
  streamWatchdogTimer = setInterval(() => {
    const audio = audioEl.value;
    if (!wantsAudioPlayback || !audio || streamReconnectTimer !== null) return;
    if (audio.currentTime !== lastAudioTime && !audio.paused) {
      lastAudioTime = audio.currentTime;
      lastAudioProgressAt = Date.now();
      return;
    }
    if (!isConnecting.value && Date.now() - lastAudioProgressAt >= 10000) {
      lastAudioProgressAt = Date.now();
      scheduleStreamReconnect(0);
    }
  }, 5000);
}

async function submitBetaPassword(candidate = betaPassword.value) {
  betaError.value = "";
  try {
    const res = await fetch(`${apiBase}/beta/unlock`, {
      method: "POST",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ password: candidate }),
    });
    if (!res.ok) {
      betaError.value = "MOT DE PASSE INCORRECT";
      return false;
    }
    betaLocked.value = false;
    betaChecked.value = true;
    startRadioLoop();
    return true;
  } catch {
    betaError.value = "ERREUR CONNEXION";
    return false;
  }
}

async function initBetaGate() {
  const params = new URLSearchParams(window.location.search);
  const urlCode = params.get("k") || params.get("pass");
  if (urlCode) {
    params.delete("k");
    params.delete("pass");
    const cleanQuery = params.toString();
    const cleanUrl = `${window.location.pathname}${cleanQuery ? `?${cleanQuery}` : ""}`;
    window.history.replaceState({}, "", cleanUrl);
    if (await submitBetaPassword(urlCode)) return;
  }
  try {
    const res = await fetch(`${apiBase}/beta/status`, { credentials: "include" });
    if (res.ok) {
      const data = await res.json();
      if (data.required) {
        betaLocked.value = true;
        betaChecked.value = true;
        return;
      }
    }
  } catch {
    // repli direct si statut indisponible
  }
  betaLocked.value = false;
  betaChecked.value = true;
  startRadioLoop();
}

onMounted(() => {
  if (isAdminRoute || reservationToken) return;
  initBetaGate();
});

onBeforeUnmount(() => {
  isUnmounting = true;
  document.removeEventListener("visibilitychange", handleVisibilityChange);
  window.removeEventListener("online", handleNetworkOnline);
  clearInterval(nowPlayingPollTimer);
  clearInterval(agendaRotateTimer);
  clearInterval(streamWatchdogTimer);
  clearTimeout(wsReconnectTimer);
  clearTimeout(voteDebounce);
  clearInterval(voteTtlTimer);
  wantsAudioPlayback = false;
  clearStreamReconnect();
  clearVolumeFade();
  audioEl.value?.pause();
  if (ws) ws.close();
});
</script>

<style scoped>
.app-shell {
  min-height: 100vh;
  min-height: 100dvh;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  background: #000000;
  color: #f4e4c1;
  font-family:
    ui-monospace,
    "Cascadia Mono",
    "DejaVu Sans Mono",
    monospace;
  padding: 0;
  box-sizing: border-box;
  font-variant-numeric: tabular-nums;
  overflow-x: hidden;
}
.top-bar,
.bottom-bar {
  display: flex;
  justify-content: space-between;
  align-items: stretch;
  border-bottom: 2px solid #f4e4c1;
}
.bottom-bar {
  border-bottom: none;
  border-top: 2px solid #f4e4c1;
}
.agenda-bar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 0.5rem 0.75rem;
  border-top: 2px solid #f4e4c1;
  background: #000000;
  color: #f4e4c1;
  padding: 0.6rem clamp(0.85rem, 3vw, 1.5rem);
  font-size: clamp(0.82rem, 1.8vw, 0.95rem);
  letter-spacing: 0.06em;
  text-transform: uppercase;
  overflow-wrap: anywhere;
}
.agenda-main {
  min-width: 0;
  flex: 1 1 220px;
}
.agenda-label {
  color: #e02418;
  font-weight: 800;
  margin-right: 0.45rem;
}
.agenda-my-link {
  border: 1px solid #e02418;
  color: #e02418;
  text-decoration: none;
  padding: 0.25rem 0.6rem;
  font-weight: 800;
  white-space: nowrap;
}
.agenda-my-link:hover {
  background: #e02418;
  color: #000000;
}
.history-tags {
  font-size: 0.85em;
  opacity: 0.85;
  letter-spacing: 0.06em;
}
.brand {
  font-weight: 800;
  font-size: clamp(1rem, 2.2vw, 1.2rem);
  letter-spacing: 0.16em;
  padding: 0.9rem clamp(0.85rem, 3vw, 1.5rem);
  display: flex;
  align-items: center;
}
.top-actions {
  display: flex;
  flex-wrap: wrap;
}
.pill,
.drawer-btn,
.play-btn,
.cloud-tag {
  border: none;
  border-left: 1px solid #f4e4c1;
  background: #000000;
  color: #f4e4c1;
  border-radius: 0;
  padding: 0.85rem clamp(0.75rem, 2.2vw, 1.25rem);
  cursor: pointer;
  text-decoration: none;
  font-family: inherit;
  font-size: clamp(0.88rem, 2vw, 1rem);
  font-weight: 700;
  letter-spacing: 0.08em;
  text-transform: uppercase;
}
.pill.active,
.drawer-btn.active {
  background: #f4e4c1;
  color: #000000;
}
.drawer-btn {
  flex: 1;
  min-width: 0;
  text-align: left;
  border-left: none;
  font-size: clamp(0.95rem, 2.2vw, 1.12rem);
  padding: 1rem clamp(0.85rem, 3vw, 1.5rem);
}
.drawer-btn + .drawer-btn {
  border-left: 2px solid #f4e4c1;
}
.center-stage {
  text-align: left;
  width: 100%;
  max-width: 1120px;
  margin: auto 0;
  padding: clamp(1.5rem, 4.5vw, 3.25rem) clamp(1rem, 4vw, 2.5rem);
}
.creneau-banner {
  display: inline-block;
  font-size: clamp(0.88rem, 2vw, 1rem);
  font-weight: 700;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: #000000;
  background: #e02418;
  padding: 0.35rem 0.7rem;
  margin: 0 0 1.25rem;
}
.track-title {
  font-family:
    system-ui,
    -apple-system,
    "Helvetica Neue",
    Arial,
    sans-serif;
  font-size: clamp(2.25rem, 6.8vw, 5.4rem);
  font-weight: 800;
  letter-spacing: -0.03em;
  margin: 0;
  line-height: 0.98;
  text-transform: uppercase;
  overflow-wrap: anywhere;
}
.track-key {
  font-family: inherit;
  font-size: inherit;
  font-weight: inherit;
  letter-spacing: inherit;
  text-transform: none;
  white-space: nowrap;
}
.track-artist {
  font-family:
    system-ui,
    -apple-system,
    "Helvetica Neue",
    Arial,
    sans-serif;
  font-size: clamp(1.25rem, 2.8vw, 1.95rem);
  font-weight: 600;
  color: #f4e4c1;
  margin: 0.75rem 0 1.5rem;
  padding-bottom: 1rem;
  border-bottom: 2px solid #f4e4c1;
  overflow-wrap: anywhere;
}
.tags-line {
  font-size: clamp(0.92rem, 2.1vw, 1.08rem);
  font-weight: 700;
  letter-spacing: 0.1em;
  text-transform: uppercase;
  color: #f4e4c1;
  margin: 0 0 1.25rem;
}
.credit-line {
  font-size: clamp(0.92rem, 2vw, 1.05rem);
  letter-spacing: 0.06em;
  color: #f4e4c1;
  margin: 0 0 1.25rem;
}
.play-btn {
  border: 2px solid #f4e4c1;
  margin-top: 0.5rem;
  padding: 1rem 2.35rem;
  font-size: clamp(1.05rem, 2.2vw, 1.18rem);
  font-weight: 800;
  background: #f4e4c1;
  color: #000000;
}
.play-btn.playing {
  background: #e02418;
  border-color: #e02418;
  color: #000000;
}
.stage-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 0.75rem;
  align-items: stretch;
  margin-top: 0.5rem;
}
.stage-actions .play-btn {
  margin-top: 0;
}
.skip-public-btn {
  border: 2px solid #e02418;
  border-radius: 0;
  padding: 1rem 1.75rem;
  background: #000000;
  color: #e02418;
  font-family: inherit;
  font-size: clamp(1.05rem, 2.2vw, 1.18rem);
  font-weight: 800;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  cursor: pointer;
}
.skip-public-btn:hover:not(:disabled),
.skip-public-btn:active:not(:disabled) {
  background: #e02418;
  color: #000000;
}
.skip-public-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
.gate-form {
  display: flex;
  flex-wrap: wrap;
  gap: 0.75rem;
  margin-top: 1.75rem;
  align-items: stretch;
}
.gate-input {
  flex: 1 1 220px;
  min-width: 0;
  padding: 0.95rem 1.1rem;
  border: 2px solid #f4e4c1;
  border-radius: 0;
  background: #000000;
  color: #f4e4c1;
  font-family: inherit;
  font-size: clamp(1rem, 2.2vw, 1.15rem);
  letter-spacing: 0.08em;
}
.gate-form .play-btn {
  margin-top: 0;
}
.drawer {
  margin: 0 clamp(0.75rem, 3.5vw, 2.5rem) clamp(0.9rem, 3vw, 1.5rem);
  width: calc(100% - 2 * clamp(0.75rem, 3.5vw, 2.5rem));
  max-width: 1040px;
  background: #000000;
  border: 2px solid #f4e4c1;
  border-radius: 0;
  padding: clamp(1.1rem, 3vw, 1.75rem);
  overflow-wrap: anywhere;
}
.menu-drawer {
  margin-top: clamp(0.9rem, 3vw, 1.5rem);
}
.drawer h3 {
  margin: 0 0 1.15rem;
  font-size: clamp(1.1rem, 2.4vw, 1.32rem);
  letter-spacing: 0.1em;
  text-transform: uppercase;
  border-bottom: 1px solid #f4e4c1;
  padding-bottom: 0.6rem;
}
.menu-text {
  font-size: clamp(1.02rem, 2.2vw, 1.16rem);
  line-height: 1.55;
  margin: 0;
}
.menu-actions {
  display: flex;
  flex-direction: column;
  gap: 0.9rem;
  margin-top: 1.25rem;
}
.menu-section {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 0.75rem;
}
.menu-section + .menu-section {
  border-top: 1px solid rgba(244, 228, 193, 0.25);
  padding-top: 0.9rem;
}
.menu-subpanel {
  width: 100%;
  box-sizing: border-box;
  border: 1px solid rgba(244, 228, 193, 0.4);
  padding: 0.9rem;
}
.menu-action-btn.active {
  background: #f4e4c1;
  color: #000000;
}
.menu-coming-soon {
  margin-top: 1rem;
}
.reserve-panel {
  display: flex;
  flex-direction: column;
  gap: 1rem;
}
.saved-res-box {
  border: 1px solid #e02418;
  padding: 0.85rem;
  display: flex;
  flex-direction: column;
  gap: 0.65rem;
}
.saved-res-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
}
.upcoming-slots {
  border-top: 1px solid #f4e4c1;
  padding-top: 0.75rem;
}
.slot-section-label {
  margin: 0 0 0.5rem;
  font-size: 0.85rem;
  font-weight: 700;
  letter-spacing: 0.08em;
}
.slot-list {
  margin: 0;
  padding-left: 1.1rem;
  font-size: 0.92rem;
  line-height: 1.5;
}
.reserve-form {
  display: flex;
  flex-direction: column;
  gap: 0.75rem;
}
.reserve-row {
  display: flex;
  flex-wrap: wrap;
  gap: 0.75rem;
}
.suggest-form {
  display: flex;
  flex-wrap: wrap;
  gap: 0.75rem;
  align-items: stretch;
}
.suggest-form .play-btn {
  margin-top: 0;
}
.feedback-ok {
  color: #f4e4c1;
}
.tag-cloud {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
  margin-bottom: 1.25rem;
}
.cloud-tag {
  border: 1px solid #f4e4c1;
  padding: 0.6rem 0.95rem;
  font-size: clamp(0.95rem, 2.1vw, 1.08rem);
}
.cloud-toggle {
  border-style: dashed;
}
.cloud-tag.selected {
  background: #e02418;
  color: #000000;
  border-color: #e02418;
}
.projection {
  font-size: clamp(1rem, 2.2vw, 1.16rem);
  line-height: 1.55;
  color: #f4e4c1;
  border-left: 4px solid #e02418;
  padding-left: 0.85rem;
}
.stage-projection {
  margin: 0 0 1.25rem;
}
.projection-line {
  margin: 0;
}
.projection-line + .projection-line {
  margin-top: 0.35rem;
}
.feedback {
  font-size: clamp(0.96rem, 2vw, 1.08rem);
  color: #e02418;
  margin-top: 0.65rem;
}
.history-list {
  list-style: none;
  padding: 0;
  margin: 0;
  display: flex;
  flex-direction: column;
  gap: 0.75rem;
  font-size: clamp(1.02rem, 2.2vw, 1.2rem);
  line-height: 1.45;
}
.history-list li + li {
  border-top: 1px solid #f4e4c1;
  padding-top: 0.75rem;
}
@media (max-width: 640px) {
  .top-bar {
    flex-wrap: wrap;
  }
  .brand {
    width: 100%;
    border-bottom: 1px solid #f4e4c1;
  }
  .top-actions {
    width: 100%;
  }
  .top-actions .pill {
    flex: 1;
    text-align: center;
  }
  .top-actions .pill:first-child {
    border-left: none;
  }
  .play-btn,
  .skip-public-btn {
    width: 100%;
    text-align: center;
  }
}
</style>
