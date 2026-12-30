<template>
  <section class="admin-console">
    <h2>Console Maître</h2>

    <div class="row">
      <input
        v-model="token"
        type="password"
        placeholder="X-Api-Token"
      />
      <button @click="loadStatus">Actualiser état</button>
    </div>

    <div v-if="status" class="status-box">
      <span>Matrice M : {{ status.matrix_size }}x{{ status.matrix_size }}</span>
      <span>Piste active ID : {{ status.current_track_id ?? '-' }}</span>
    </div>

    <div class="row">
      <button class="skip-btn" @click="triggerSkip">SKIP IMMEDIAT</button>
      <button @click="loadSuggestions">Propositions ({{ suggestions.length }})</button>
      <button @click="loadCreneaux">Créneaux ({{ creneaux.length }})</button>
    </div>

    <div v-if="creneaux.length" class="suggestions-box">
      <h3>Créneaux à venir (privé)</h3>
      <ul class="suggestions-list">
        <li v-for="c in creneaux" :key="c.id" class="suggestion-item">
          <div class="suggestion-meta">
            <strong>{{ c.pseudo }}</strong> — {{ c.raison }}
            <span> ({{ formatSlot(c.debut, c.fin) }})</span>
            <span v-if="c.tags_focus?.length"> · {{ c.tags_focus.join(', ') }}</span>
            <span> [{{ c.checkin_ok ? 'CHECK-IN OK' : 'EN ATTENTE' }}]</span>
          </div>
          <div class="suggestion-actions">
            <button @click="removeCreneau(c.id)">Supprimer</button>
          </div>
        </li>
      </ul>
    </div>

    <div v-if="suggestions.length" class="suggestions-box">
      <h3>Propositions YouTube (privé)</h3>
      <ul class="suggestions-list">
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

    <p v-if="message" class="msg">{{ message }}</p>
  </section>
</template>

<script setup>
import { ref } from 'vue'

const token = ref(localStorage.getItem('radio_master_token') || '')
const status = ref(null)
const suggestions = ref([])
const creneaux = ref([])
const message = ref('')

const apiBase = import.meta.env.VITE_API_URL || '/api/v1'

function headers() {
  localStorage.setItem('radio_master_token', token.value)
  return {
    'Content-Type': 'application/json',
    'X-Api-Token': token.value,
  }
}

async function loadStatus() {
  message.value = ''
  try {
    const res = await fetch(`${apiBase}/master/status`, { headers: headers() })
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
    const res = await fetch(`${apiBase}/master/creneaux`, { headers: headers() })
    if (!res.ok) throw new Error(`HTTP ${res.status}`)
    creneaux.value = await res.json()
  } catch (err) {
    message.value = `Erreur créneaux : ${err.message}`
  }
}

async function removeCreneau(id) {
  message.value = ''
  try {
    const res = await fetch(`${apiBase}/master/creneaux/${id}`, {
      method: 'DELETE',
      headers: headers(),
    })
    if (!res.ok) throw new Error(`HTTP ${res.status}`)
    await loadCreneaux()
  } catch (err) {
    message.value = `Erreur suppression créneau : ${err.message}`
  }
}

async function loadSuggestions() {
  try {
    const res = await fetch(`${apiBase}/master/suggestions`, { headers: headers() })
    if (!res.ok) throw new Error(`HTTP ${res.status}`)
    suggestions.value = await res.json()
  } catch (err) {
    message.value = `Erreur propositions : ${err.message}`
  }
}

async function setSuggestionStatus(id, nextStatus) {
  message.value = ''
  try {
    const res = await fetch(`${apiBase}/master/suggestions/${id}`, {
      method: 'PATCH',
      headers: headers(),
      body: JSON.stringify({ status: nextStatus }),
    })
    if (!res.ok) throw new Error(`HTTP ${res.status}`)
    await loadSuggestions()
  } catch (err) {
    message.value = `Erreur mise à jour : ${err.message}`
  }
}

async function removeSuggestion(id) {
  message.value = ''
  try {
    const res = await fetch(`${apiBase}/master/suggestions/${id}`, {
      method: 'DELETE',
      headers: headers(),
    })
    if (!res.ok) throw new Error(`HTTP ${res.status}`)
    await loadSuggestions()
  } catch (err) {
    message.value = `Erreur suppression : ${err.message}`
  }
}

async function triggerSkip() {
  message.value = ''
  try {
    const res = await fetch(`${apiBase}/master/skip`, { method: 'POST', headers: headers() })
    if (!res.ok) throw new Error(`HTTP ${res.status}`)
    const data = await res.json()
    if (data.status !== 'skip_requested') throw new Error('Réponse de skip inattendue')
    await loadStatus()
  } catch (err) {
    message.value = `Erreur skip : ${err.message}`
  }
}
</script>

<style scoped>
.admin-console {
  max-width: 640px;
  margin: 2rem auto;
  padding: 1.25rem;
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
.admin-console h2 {
  margin: 0 0 1rem;
  font-size: 1rem;
  letter-spacing: 0.12em;
  text-transform: uppercase;
  border-bottom: 2px solid #f4e4c1;
  padding-bottom: 0.5rem;
}
.row {
  display: flex;
  gap: 0.5rem;
  margin: 0.75rem 0;
  flex-wrap: wrap;
}
input, button {
  padding: 0.55rem 0.85rem;
  border-radius: 0;
  border: 1px solid #f4e4c1;
  background: #000000;
  color: #f4e4c1;
  font-family: inherit;
  font-size: 0.82rem;
}
button {
  cursor: pointer;
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 0.08em;
}
.skip-btn {
  background: #e02418;
  border-color: #e02418;
  color: #000000;
  font-weight: 800;
}
.status-box {
  display: flex;
  gap: 1.5rem;
  padding: 0.65rem 0.85rem;
  background: #000000;
  border: 1px solid #f4e4c1;
  border-radius: 0;
  font-size: 0.85rem;
}
.msg {
  font-size: 0.85rem;
  color: #e02418;
  margin-top: 0.5rem;
}
.suggestions-box {
  margin-top: 1rem;
  border-top: 1px solid #f4e4c1;
  padding-top: 0.75rem;
}
.suggestions-box h3 {
  margin: 0 0 0.6rem;
  font-size: 0.85rem;
  letter-spacing: 0.08em;
  text-transform: uppercase;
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
  padding: 0.6rem;
  display: flex;
  flex-direction: column;
  gap: 0.45rem;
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
</style>
