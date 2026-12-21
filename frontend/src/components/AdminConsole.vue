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
      <span>Matrice M : {{ status.matrix_size }}×{{ status.matrix_size }}</span>
      <span>Piste active ID : {{ status.current_track_id ?? '—' }}</span>
    </div>

    <div class="row">
      <button class="skip-btn" @click="triggerSkip">⏭ Skip immédiat</button>
    </div>

    <div class="row">
      <input v-model.number="fxId" type="number" min="1" placeholder="FX ID" />
      <button @click="triggerFx">Déclencher FX</button>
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
const fxId = ref(3)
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
    message.value = 'Skip demandé à Liquidsoap; le prochain titre sera affiché à son démarrage.'
    await loadStatus()
  } catch (err) {
    message.value = `Erreur skip : ${err.message}`
  }
}

async function triggerFx() {
  message.value = ''
  try {
    const res = await fetch(`${apiBase}/master/fx/${fxId.value}`, { method: 'POST', headers: headers() })
    if (!res.ok) throw new Error(`HTTP ${res.status}`)
    const data = await res.json()
    message.value = `FX mis en file pour la prochaine transition : ${data.name}`
  } catch (err) {
    message.value = `Erreur FX : ${err.message}`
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
  max-width: 560px;
  margin: 1rem auto;
  padding: 1rem;
  border: 1px solid #333;
  border-radius: 8px;
  background: #141414;
  color: #f0f0f0;
  font-family: system-ui, sans-serif;
}
.row {
  display: flex;
  gap: 0.5rem;
  margin: 0.75rem 0;
  flex-wrap: wrap;
}
input, button {
  padding: 0.45rem 0.75rem;
  border-radius: 4px;
  border: 1px solid #444;
  background: #1f1f1f;
  color: #fff;
}
button {
  cursor: pointer;
}
.skip-btn {
  background: #b91c1c;
  border-color: #ef4444;
  font-weight: 600;
}
.status-box {
  display: flex;
  gap: 1.5rem;
  padding: 0.5rem 0.75rem;
  background: #1b1b1b;
  border-radius: 4px;
  font-size: 0.9rem;
}
.msg {
  font-size: 0.9rem;
  color: #93c5fd;
  margin-top: 0.5rem;
}
</style>
