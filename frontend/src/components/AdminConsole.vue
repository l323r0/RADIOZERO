<template>
  <section class="admin-console">
    <header class="admin-head">
      <h2>Console Maître</h2>
      <div v-if="authenticated" class="head-actions">
        <label class="auto-toggle">
          <input v-model="autoRefresh" type="checkbox" />
          Auto 10s
        </label>
        <button class="btn-ghost" @click="logout">Déconnexion</button>
      </div>
    </header>

    <div v-if="!authenticated" class="row">
      <input
        v-model="token"
        type="password"
        placeholder="ADMIN_TOKEN"
        autocomplete="current-password"
        @keyup.enter="login"
      />
      <button @click="login">Connexion</button>
    </div>

    <template v-else>
      <nav class="tab-bar" role="tablist">
        <button
          class="tab-btn"
          :class="{ active: activeTab === 'live' }"
          @click="activeTab = 'live'"
        >
          Live
        </button>
        <button
          class="tab-btn"
          :class="{ active: activeTab === 'suggestions' }"
          @click="activeTab = 'suggestions'"
        >
          Propositions ({{ pendingSuggestionsCount }})
        </button>
        <button
          class="tab-btn"
          :class="{ active: activeTab === 'creneaux' }"
          @click="activeTab = 'creneaux'"
        >
          Créneaux ({{ creneaux.length }})
        </button>
        <button
          class="tab-btn"
          :class="{ active: activeTab === 'catalogue' }"
          @click="openCatalogueTab()"
        >
          Catalogue
        </button>
      </nav>

      <!-- ONGLET LIVE -->
      <div v-if="activeTab === 'live'" class="tab-panel">
        <div v-if="status" class="kpi-grid">
          <div class="kpi-card">
            <span class="kpi-label">Icecast</span>
            <strong class="kpi-val" :class="{ off: !status.icecast?.online }">
              {{ status.icecast?.online ? `${status.icecast.listeners_total} auditeur(s)` : 'HORS LIGNE' }}
            </strong>
            <span v-if="status.icecast?.online" class="kpi-sub">
              opus {{ status.icecast.mounts?.['/live.opus'] ?? 0 }} · mp3 {{ status.icecast.mounts?.['/live.mp3'] ?? 0 }}
            </span>
          </div>

          <div class="kpi-card">
            <span class="kpi-label">Catalogue</span>
            <strong class="kpi-val">{{ status.tracks_available }} / {{ status.tracks_total }}</strong>
            <span class="kpi-sub">Matrice {{ status.matrix_size }}×{{ status.matrix_size }}</span>
          </div>

          <div class="kpi-card">
            <span class="kpi-label">Moteur Arc</span>
            <strong class="kpi-val">α {{ status.selection?.alpha ?? '-' }}</strong>
            <span class="kpi-sub">{{ status.selection?.active_votes ?? 0 }} vote(s) actif(s)</span>
          </div>
        </div>

        <div v-if="status?.current_track" class="now-card">
          <span class="kpi-label">En diffusion · #{{ status.current_track.id }}</span>
          <div class="now-title">{{ status.current_track.titre }}</div>
          <div class="now-sub">
            {{ status.current_track.artiste }}
            <span v-if="status.current_track.bpm"> · {{ status.current_track.bpm }} BPM</span>
          </div>
          <div v-if="status.current_track.tags" class="now-tags">{{ status.current_track.tags }}</div>
          <div class="now-actions">
            <button class="btn-ghost" @click="openCatalogueTab(String(status.current_track.id))">
              Éditer cette piste
            </button>
          </div>
        </div>

        <div v-if="status?.selection" class="meta-strip">
          <div v-if="status.selection.slot_tags?.length">
            <strong>Créneau :</strong> {{ status.selection.slot_tags.join(', ') }}
          </div>
          <div v-if="status.selection.target_tags?.length">
            <strong>Public :</strong> {{ status.selection.target_tags.join(', ') }}
          </div>
          <div v-if="status.selection.arc_tags?.length">
            <strong>Arc prévu :</strong> {{ status.selection.arc_tags.join(' → ') }}
          </div>
        </div>

        <div class="action-grid">
          <button class="skip-btn" :disabled="busy" @click="triggerSkip">SKIP IMMÉDIAT</button>
          <button :disabled="busy" @click="triggerCatalogSync">SYNC MATRIX</button>
          <button :disabled="busy" @click="loadStatus">ACTUALISER</button>
        </div>
      </div>

      <!-- ONGLET PROPOSITIONS -->
      <div v-else-if="activeTab === 'suggestions'" class="tab-panel">
        <p v-if="!suggestions.length" class="empty-msg">Aucune proposition YouTube.</p>
        <ul v-else class="suggestions-list">
          <li v-for="item in suggestions" :key="item.id" class="suggestion-item">
            <div class="suggestion-meta">
              <a :href="item.youtube_url" target="_blank" rel="noopener noreferrer">
                {{ item.youtube_url }}
              </a>
              <span v-if="item.tags" class="suggestion-tags"> · {{ item.tags }}</span>
              <span class="suggestion-status"> [{{ item.status }}]</span>
            </div>
            <div class="suggestion-actions">
              <button @click="setSuggestionStatus(item.id, 'approved')">Valider</button>
              <button @click="setSuggestionStatus(item.id, 'rejected')">Refuser</button>
              <button @click="removeSuggestion(item.id)">Supprimer</button>
            </div>
          </li>
        </ul>
      </div>

      <!-- ONGLET CRÉNEAUX -->
      <div v-else-if="activeTab === 'creneaux'" class="tab-panel">
        <p v-if="!creneaux.length" class="empty-msg">Aucun créneau à venir.</p>
        <ul v-else class="suggestions-list">
          <li v-for="c in creneaux" :key="c.id" class="suggestion-item">
            <div class="suggestion-meta">
              <strong>{{ c.pseudo }}</strong> — {{ c.raison }}
              <div>{{ formatSlot(c.debut, c.fin) }}</div>
              <div v-if="c.tags_focus?.length" class="kpi-sub">{{ c.tags_focus.join(', ') }}</div>
              <div>[{{ c.checkin_ok ? 'CHECK-IN OK' : 'EN ATTENTE' }}]</div>
            </div>
            <div class="suggestion-actions">
              <button @click="removeCreneau(c.id)">Supprimer</button>
            </div>
          </li>
        </ul>
      </div>

      <!-- ONGLET CATALOGUE -->
      <div v-else class="tab-panel">
        <div class="row">
          <input
            v-model="trackQuery"
            type="text"
            class="search-input"
            placeholder="Titre, artiste, tag ou #id..."
            @keyup.enter="searchTracks"
          />
          <button :disabled="busy" @click="searchTracks">Chercher</button>
        </div>

        <p v-if="!tracks.length" class="empty-msg">Aucun morceau trouvé.</p>
        <ul v-else class="suggestions-list">
          <li
            v-for="t in tracks"
            :key="t.id"
            class="suggestion-item"
            :class="{ disabled: !t.is_available }"
          >
            <div class="suggestion-meta">
              <strong>#{{ t.id }} · {{ t.titre }}</strong>
              <div class="kpi-sub">
                {{ t.artiste }}
                <span v-if="t.bpm"> · {{ t.bpm }} BPM</span>
                · {{ t.play_count }} diff.
                · [{{ t.is_available ? 'ACTIF' : 'DÉSACTIVÉ' }}]
              </div>
            </div>
            <div class="tag-picker">
              <button
                v-for="tg in ALL_TAGS"
                :key="tg"
                type="button"
                class="tag-pill"
                :class="{ selected: t.selectedTags.includes(tg) }"
                @click="toggleTrackTag(t, tg)"
              >
                {{ tg }}
              </button>
            </div>
            <div class="track-edit-row">
              <button :disabled="busy" @click="saveTrackTags(t)">Enregistrer</button>
              <button
                :disabled="busy"
                :class="{ 'skip-btn': t.is_available }"
                @click="toggleTrackAvailability(t)"
              >
                {{ t.is_available ? 'Désactiver' : 'Réactiver' }}
              </button>
            </div>
          </li>
        </ul>
      </div>

      <p v-if="message" class="msg">{{ message }}</p>
    </template>
  </section>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'

const token = ref('')
const authenticated = ref(false)
const activeTab = ref('live')
const autoRefresh = ref(true)
const busy = ref(false)
const status = ref(null)
const suggestions = ref([])
const creneaux = ref([])
const tracks = ref([])
const trackQuery = ref('')
const message = ref('')

let refreshTimer = null
const apiBase = import.meta.env.VITE_API_URL || '/api/v1'

const ALL_TAGS = [
  'afro', 'jazz', 'fusion', 'rock', 'freestyle', 'rap', 'g-funk',
  'hyperpop', 'reggae', 'funk', 'disco', 'pop', 'dnb', 'breakbeat',
  'house', 'techno', 'sample', 'typebeat', 'acoustic', 'drumless',
  'fouronthefloor',
]

async function apiFetch(path, options = {}) {
  const res = await fetch(`${apiBase}${path}`, {
    credentials: 'include',
    ...options,
  })
  if (res.status === 401) {
    authenticated.value = false
    status.value = null
    throw new Error('Session expirée, reconnecte-toi.')
  }
  if (!res.ok) {
    const err = await res.json().catch(() => ({}))
    throw new Error(err.detail || `HTTP ${res.status}`)
  }
  return res.json()
}

const pendingSuggestionsCount = computed(
  () => suggestions.value.filter((s) => s.status === 'pending').length
)

async function checkSession() {
  try {
    const res = await fetch(`${apiBase}/master/session`, { credentials: 'include' })
    authenticated.value = res.ok
    if (res.ok) {
      await loadStatus()
    }
  } catch {
    authenticated.value = false
  }
}

async function login() {
  message.value = ''
  try {
    const res = await fetch(`${apiBase}/master/login`, {
      method: 'POST',
      credentials: 'include',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ token: token.value }),
    })
    if (!res.ok) {
      const err = await res.json().catch(() => ({}))
      throw new Error(err.detail || `HTTP ${res.status}`)
    }
    token.value = ''
    authenticated.value = true
    await loadStatus()
  } catch (err) {
    message.value = `Connexion refusée : ${err.message}`
  }
}

async function logout() {
  await fetch(`${apiBase}/master/logout`, { method: 'POST', credentials: 'include' }).catch(() => {})
  authenticated.value = false
  status.value = null
  suggestions.value = []
  creneaux.value = []
  message.value = ''
}

async function loadStatus() {
  message.value = ''
  try {
    const res = await fetch(`${apiBase}/master/status`, { credentials: 'include' })
    if (res.status === 401) {
      authenticated.value = false
      return
    }
    if (!res.ok) throw new Error(`HTTP ${res.status}`)
    status.value = await res.json()
    await Promise.all([loadSuggestions(), loadCreneaux()])
  } catch (err) {
    message.value = `Erreur état : ${err.message}`
  }
}

function formatSlot(debutIso, finIso) {
  const d = new Date(debutIso)
  const f = new Date(finIso)
  return `${d.toLocaleDateString('fr-FR', { day: '2-digit', month: '2-digit' })} ${d.toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit' })}–${f.toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit' })}`
}

async function loadCreneaux() {
  try {
    creneaux.value = await apiFetch('/master/creneaux')
  } catch (err) {
    message.value = `Erreur créneaux : ${err.message}`
  }
}

async function removeCreneau(id) {
  message.value = ''
  try {
    await apiFetch(`/master/creneaux/${id}`, { method: 'DELETE' })
    await loadCreneaux()
  } catch (err) {
    message.value = `Erreur suppression créneau : ${err.message}`
  }
}

async function loadSuggestions() {
  try {
    suggestions.value = await apiFetch('/master/suggestions')
  } catch (err) {
    message.value = `Erreur propositions : ${err.message}`
  }
}

async function setSuggestionStatus(id, nextStatus) {
  message.value = ''
  try {
    await apiFetch(`/master/suggestions/${id}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ status: nextStatus }),
    })
    await loadSuggestions()
  } catch (err) {
    message.value = `Erreur mise à jour : ${err.message}`
  }
}

async function removeSuggestion(id) {
  message.value = ''
  try {
    await apiFetch(`/master/suggestions/${id}`, { method: 'DELETE' })
    await loadSuggestions()
  } catch (err) {
    message.value = `Erreur suppression : ${err.message}`
  }
}

async function triggerSkip() {
  message.value = ''
  busy.value = true
  try {
    const data = await apiFetch('/master/skip', { method: 'POST' })
    if (data.status !== 'skip_requested') throw new Error('Réponse de skip inattendue')
    message.value = 'Skip envoyé'
    await loadStatus()
  } catch (err) {
    message.value = `Erreur skip : ${err.message}`
  } finally {
    busy.value = false
  }
}

async function triggerCatalogSync() {
  message.value = ''
  busy.value = true
  try {
    const data = await apiFetch('/master/catalog-sync', { method: 'POST' })
    message.value = `Matrice synchronisée (${data.matrix_size} titres)`
    await loadStatus()
  } catch (err) {
    message.value = `Erreur sync : ${err.message}`
  } finally {
    busy.value = false
  }
}

async function openCatalogueTab(initialQuery = null) {
  activeTab.value = 'catalogue'
  if (initialQuery !== null) {
    trackQuery.value = initialQuery
  }
  await searchTracks()
}

async function searchTracks() {
  message.value = ''
  busy.value = true
  try {
    const qs = encodeURIComponent(trackQuery.value.trim())
    const rows = await apiFetch(`/master/tracks?q=${qs}&limit=30`)
    tracks.value = rows.map((r) => ({
      ...r,
      selectedTags: String(r.tags || '')
        .split(',')
        .map((x) => x.trim().toLowerCase())
        .filter(Boolean),
    }))
  } catch (err) {
    message.value = `Erreur recherche : ${err.message}`
  } finally {
    busy.value = false
  }
}

function toggleTrackTag(track, tag) {
  const idx = track.selectedTags.indexOf(tag)
  if (idx >= 0) {
    track.selectedTags.splice(idx, 1)
  } else {
    track.selectedTags.push(tag)
  }
}

async function saveTrackTags(track) {
  message.value = ''
  busy.value = true
  try {
    const updated = await apiFetch(`/master/tracks/${track.id}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ tags: track.selectedTags.join(',') }),
    })
    track.tags = updated.tags
    track.selectedTags = String(updated.tags || '')
      .split(',')
      .map((x) => x.trim().toLowerCase())
      .filter(Boolean)
    message.value = `#${track.id} tags enregistrés (Matrice ${updated.matrix_size})`
    await loadStatus()
  } catch (err) {
    message.value = `Erreur tags : ${err.message}`
  } finally {
    busy.value = false
  }
}

async function toggleTrackAvailability(track) {
  message.value = ''
  busy.value = true
  try {
    const updated = await apiFetch(`/master/tracks/${track.id}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ is_available: !track.is_available }),
    })
    track.is_available = updated.is_available
    message.value = `#${track.id} ${updated.is_available ? 'réactivé' : 'désactivé'} (Matrice ${updated.matrix_size})`
    await loadStatus()
  } catch (err) {
    message.value = `Erreur disponibilité : ${err.message}`
  } finally {
    busy.value = false
  }
}

function startPolling() {
  stopPolling()
  if (!authenticated.value || !autoRefresh.value) return
  refreshTimer = window.setInterval(() => {
    if (!document.hidden && activeTab.value === 'live') {
      loadStatus()
    }
  }, 10000)
}

function stopPolling() {
  if (refreshTimer !== null) {
    clearInterval(refreshTimer)
    refreshTimer = null
  }
}

watch([authenticated, autoRefresh], startPolling)

onMounted(() => {
  localStorage.removeItem('radio_master_token')
  checkSession()
})

onBeforeUnmount(() => {
  stopPolling()
})
</script>

<style scoped>
.admin-console {
  max-width: 720px;
  margin: 1rem auto;
  padding: 1rem;
  border: 2px solid #f4e4c1;
  border-radius: 0;
  background: #000000;
  color: #f4e4c1;
  font-family:
    ui-monospace,
    "Cascadia Mono",
    "DejaVu Sans Mono",
    monospace;
  font-variant-numeric: tabular-nums;
}
.admin-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 0.75rem;
  flex-wrap: wrap;
  border-bottom: 2px solid #f4e4c1;
  padding-bottom: 0.65rem;
  margin-bottom: 0.85rem;
}
.admin-head h2 {
  margin: 0;
  font-size: 1rem;
  letter-spacing: 0.12em;
  text-transform: uppercase;
}
.head-actions {
  display: flex;
  align-items: center;
  gap: 0.6rem;
}
.auto-toggle {
  display: inline-flex;
  align-items: center;
  gap: 0.35rem;
  font-size: 0.75rem;
  text-transform: uppercase;
}
.tab-bar {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  border: 1px solid #f4e4c1;
  margin-bottom: 0.9rem;
}
.tab-btn {
  border: none;
  border-right: 1px solid #f4e4c1;
  padding: 0.65rem 0.4rem;
  font-size: 0.74rem;
}
.tab-btn:last-child {
  border-right: none;
}
.tab-btn.active {
  background: #f4e4c1;
  color: #000000;
}
.kpi-grid {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 0.6rem;
  margin-bottom: 0.75rem;
}
.kpi-card {
  border: 1px solid #f4e4c1;
  padding: 0.6rem 0.7rem;
  display: flex;
  flex-direction: column;
  gap: 0.2rem;
}
.kpi-label {
  font-size: 0.68rem;
  text-transform: uppercase;
  letter-spacing: 0.08em;
  color: rgba(244, 228, 193, 0.68);
}
.kpi-val {
  font-size: 0.95rem;
  color: #ffffff;
}
.kpi-val.off {
  color: #e02418;
}
.kpi-sub {
  font-size: 0.72rem;
  color: rgba(244, 228, 193, 0.78);
}
.now-card {
  border: 1px solid #f4e4c1;
  padding: 0.7rem 0.8rem;
  margin-bottom: 0.75rem;
}
.now-title {
  font-size: 1rem;
  font-weight: 800;
  color: #ffffff;
  margin-top: 0.2rem;
}
.now-sub {
  font-size: 0.8rem;
  margin-top: 0.15rem;
}
.now-tags {
  font-size: 0.74rem;
  color: #e02418;
  text-transform: uppercase;
  margin-top: 0.25rem;
}
.meta-strip {
  border: 1px solid rgba(244, 228, 193, 0.35);
  padding: 0.55rem 0.75rem;
  font-size: 0.76rem;
  display: flex;
  flex-direction: column;
  gap: 0.25rem;
  margin-bottom: 0.85rem;
}
.action-grid {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 0.5rem;
}
.row {
  display: flex;
  gap: 0.5rem;
  margin: 0.75rem 0;
  flex-wrap: wrap;
}
input[type="password"], input[type="text"], button {
  padding: 0.65rem 0.85rem;
  border-radius: 0;
  border: 1px solid #f4e4c1;
  background: #000000;
  color: #f4e4c1;
  font-family: inherit;
  font-size: 0.8rem;
}
.search-input,
.tag-input {
  flex: 1;
  min-width: 140px;
}
.now-actions {
  margin-top: 0.55rem;
}
.track-edit-row {
  display: flex;
  gap: 0.45rem;
  flex-wrap: wrap;
}
.tag-picker {
  display: flex;
  flex-wrap: wrap;
  gap: 0.35rem;
}
.tag-pill {
  padding: 0.35rem 0.55rem;
  font-size: 0.7rem;
  border: 1px solid rgba(244, 228, 193, 0.45);
  color: rgba(244, 228, 193, 0.8);
}
.tag-pill.selected {
  background: #f4e4c1;
  border-color: #f4e4c1;
  color: #000000;
}
.suggestion-item.disabled {
  opacity: 0.55;
  border-style: dashed;
}
button {
  cursor: pointer;
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 0.08em;
}
button:disabled {
  opacity: 0.5;
  cursor: wait;
}
.btn-ghost {
  padding: 0.4rem 0.65rem;
  font-size: 0.72rem;
}
.skip-btn {
  background: #e02418;
  border-color: #e02418;
  color: #000000;
  font-weight: 800;
}
.msg {
  font-size: 0.82rem;
  color: #e02418;
  margin-top: 0.75rem;
}
.empty-msg {
  font-size: 0.8rem;
  color: rgba(244, 228, 193, 0.7);
}
.suggestions-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 0.6rem;
}
.suggestion-item {
  border: 1px solid #f4e4c1;
  padding: 0.65rem;
  display: flex;
  flex-direction: column;
  gap: 0.5rem;
  font-size: 0.8rem;
}
.suggestion-meta a {
  color: #f4e4c1;
  word-break: break-all;
}
.suggestion-actions {
  display: flex;
  gap: 0.45rem;
  flex-wrap: wrap;
}
@media (max-width: 600px) {
  .admin-console {
    margin: 0.5rem;
    padding: 0.75rem;
  }
  .kpi-grid,
  .action-grid {
    grid-template-columns: 1fr;
  }
}
</style>
