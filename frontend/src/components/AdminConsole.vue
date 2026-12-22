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
    </div>

    <div class="row">
      <input v-model.number="jingleId" type="number" min="1" placeholder="Jingle ID" />
      <button @click="triggerJingle">Déclencher Jingle</button>
    </div>

    <p v-if="message" class="msg">{{ message }}</p>
  </section>
</template>

<script setup>
import { ref } from 'vue'

const token = ref(localStorage.getItem('radio_master_token') || '')
const status = ref(null)
const message = ref('')
const jingleId = ref(1)

const apiBase = import.meta.env.VITE_API_URL || 'http://localhost:8080/api/v1'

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
  } catch (err) {
    message.value = `Erreur état : ${err.message}`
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

async function triggerJingle() {
  message.value = ''
  try {
    const res = await fetch(`${apiBase}/master/jingle/${jingleId.value}`, { method: 'POST', headers: headers() })
    if (!res.ok) throw new Error(`HTTP ${res.status}`)
    const data = await res.json()
    message.value = `Jingle déclenché : ${data.titre}`
  } catch (err) {
    message.value = `Erreur jingle : ${err.message}`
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
</style>
