<template>
  <section id="menu-panel" class="drawer menu-drawer">
    <div
      class="menu-brand-row"
      :style="logoSize ? { '--menu-logo-size': `${logoSize}px` } : null"
    >
      <div ref="brandCopyRef" class="menu-brand-copy">
        <h3>Comment ça marche ?</h3>
        <p class="menu-text">
          Webradio démocratique 24/7/365 pour encore quelques jours: utilise
          <strong>INFLUENCER</strong> pour modifier la programmation en cours.
        </p>
      </div>
      <svg
        class="menu-logo"
        viewBox="0 0 440 440"
        role="img"
        aria-label="RADIO-ZERO"
      >
        <rect width="440" height="440" fill="#000000" />
        <rect x="6" y="6" width="428" height="428" fill="none" stroke="#F4E4C1" stroke-width="12" />
        <text
          x="220"
          y="256"
          text-anchor="middle"
          fill="#F4E4C1"
          font-family="IBM Plex Mono, ui-monospace, monospace"
          font-weight="700"
          font-size="220"
        >R0</text>
        <rect x="88" y="328" width="264" height="22" fill="#E02418" />
      </svg>
    </div>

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
              {{ formatSlotRange(savedReservation.debut, savedReservation.fin) }} —
              {{ savedReservation.raison }}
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

      <div class="menu-section">
        <a
          href="/carte"
          class="cloud-tag menu-action-btn"
          style="display: block; text-decoration: none; text-align: center;"
        >
          CARTOGRAPHIE DU CATALOGUE &rarr;
        </a>
      </div>

      <div v-if="!isInstalled" class="menu-section">
        <button
          type="button"
          class="cloud-tag menu-action-btn"
          :class="{ active: activeMenuPanel === 'install' }"
          :aria-expanded="activeMenuPanel === 'install'"
          @click="handleMenuInstallClick"
        >
          AJOUTER A L'ECRAN D'ACCUEIL
        </button>

        <div v-if="activeMenuPanel === 'install'" class="menu-subpanel">
          <p class="menu-text">
            <template v-if="installMode === 'ios'">
              Appuie sur <strong>Partager &#9109;</strong> dans Safari puis sur
              <strong>&laquo; Sur l'écran d'accueil &raquo;</strong>.
            </template>
            <template v-else>
              Ouvre le menu de ton navigateur puis sélectionne
              <strong>&laquo; Installer l'application &raquo;</strong> ou
              <strong>&laquo; Ajouter à l'écran d'accueil &raquo;</strong>.
            </template>
          </p>
        </div>
      </div>
    </div>
  </section>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { usePwaInstall } from "../composables/usePwaInstall.js";

const props = defineProps({
  apiBase: {
    type: String,
    required: true,
  },
  canonicalTags: {
    type: Array,
    default: () => [],
  },
  upcomingSlots: {
    type: Array,
    default: () => [],
  },
  savedReservation: {
    type: Object,
    default: null,
  },
  formatSlotRange: {
    type: Function,
    required: true,
  },
});

const emit = defineEmits(["reservation-saved", "refresh-upcoming"]);

const activeMenuPanel = ref(null);
const {
  deferredPrompt,
  installMode,
  isInstalled,
  triggerNativeInstall,
} = usePwaInstall();

async function handleMenuInstallClick() {
  if (deferredPrompt.value) {
    await triggerNativeInstall();
    activeMenuPanel.value = null;
    return;
  }
  activeMenuPanel.value = activeMenuPanel.value === "install" ? null : "install";
}
const brandCopyRef = ref(null);
const logoSize = ref(0);
let brandResizeObserver = null;

function syncLogoSize() {
  const el = brandCopyRef.value;
  if (!el) return;
  const h = Math.round(el.getBoundingClientRect().height);
  const maxW = Math.round(window.innerWidth * 0.34);
  logoSize.value = Math.max(48, Math.min(h, maxW));
}

onMounted(() => {
  syncLogoSize();
  document.fonts?.ready?.then(syncLogoSize);
  if (typeof ResizeObserver !== "undefined" && brandCopyRef.value) {
    brandResizeObserver = new ResizeObserver(syncLogoSize);
    brandResizeObserver.observe(brandCopyRef.value);
  }
  window.addEventListener("resize", syncLogoSize);
});

onBeforeUnmount(() => {
  if (brandResizeObserver) brandResizeObserver.disconnect();
  window.removeEventListener("resize", syncLogoSize);
});
const suggestionUrl = ref("");
const suggestionTags = ref("");
const suggestionSubmitting = ref(false);
const suggestionFeedback = ref("");
const suggestionOk = ref(false);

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
const copyFeedback = ref("");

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

function toggleReservePanel() {
  const opening = activeMenuPanel.value !== "reserve";
  activeMenuPanel.value = opening ? "reserve" : null;
  if (opening) {
    emit("refresh-upcoming");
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

async function copyReservationLink() {
  if (!props.savedReservation?.capability_url) return;
  const fullUrl = `${window.location.origin}${props.savedReservation.capability_url}`;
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
    const res = await fetch(`${props.apiBase}/creneaux`, {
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
    reservePseudo.value = "";
    reserveRaison.value = "";
    reserveContact.value = "";
    reserveTags.value = [];
    reserveOk.value = true;
    reserveFeedback.value = `Créneau réservé ! Lien secret : ${window.location.origin}${data.capability_url}`;
    emit("reservation-saved", saved);
    emit("refresh-upcoming");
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
    const res = await fetch(`${props.apiBase}/suggestions`, {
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
</script>
