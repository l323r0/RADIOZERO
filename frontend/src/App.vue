<script setup>
import { onBeforeUnmount, onMounted, ref } from 'vue'

const apiBase =
  import.meta.env.VITE_API_URL ||
  `${window.location.protocol}//${window.location.hostname}:8080`

const streamUrl =
  import.meta.env.VITE_STREAM_URL ||
  `${window.location.protocol}//${window.location.hostname}:8000/live.opus`

const audioRef = ref(null)
const isPlaying = ref(false)
const currentTrack = ref(null)
const historyTracks = ref([])
const statusText = ref('Prêt')

let ws = null
let reconnectTimer = null

async function fetchNowPlaying() {
  try {
    const res = await fetch(`${apiBase}/api/v1/now-playing`)
    if (!res.ok) return
    const data = await res.json()
    currentTrack.value = data.current
    historyTracks.value = data.history || []
  } catch {
    // Silencieux si l'API est momentanément indisponible
  }
}

function connectWebSocket() {
  const wsProto = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
  const wsBase = apiBase.replace(/^https?:/, wsProto)
  ws = new WebSocket(`${wsBase}/ws`)

  ws.onmessage = (event) => {
    try {
      const payload = JSON.parse(event.data)
      if (payload.event === 'now_playing') {
        currentTrack.value = payload.current
        historyTracks.value = payload.history || []
      }
    } catch {
      // Ignorer les messages non JSON
    }
  }

  ws.onclose = () => {
    reconnectTimer = setTimeout(connectWebSocket, 5000)
  }
}

async function togglePlay() {
  const audio = audioRef.value
  if (!audio) return

  if (isPlaying.value) {
    audio.pause()
    audio.removeAttribute('src')
    audio.load()
    isPlaying.value = false
    statusText.value = 'En pause'
    return
  }

  try {
    statusText.value = 'Connexion au flux...'
    audio.src = streamUrl
    await audio.play()
    isPlaying.value = true
    statusText.value = 'En direct'
  } catch {
    isPlaying.value = false
    statusText.value = 'Flux indisponible'
  }
}

onMounted(() => {
  fetchNowPlaying()
  connectWebSocket()
})

onBeforeUnmount(() => {
  if (reconnectTimer) clearTimeout(reconnectTimer)
  if (ws) ws.close()
})
</script>

<template>
  <main class="container">
    <header>
      <h1>RADIO</h1>
      <span class="status">{{ statusText }}</span>
    </header>

    <section class="player">
      <button class="play-btn" @click="togglePlay">
        {{ isPlaying ? 'Pause' : 'Play' }}
      </button>
      <div class="now-playing">
        <div class="label">En cours</div>
        <div v-if="currentTrack" class="track-title">
          {{ currentTrack.titre }} — {{ currentTrack.artiste }}
        </div>
        <div v-else class="track-empty">En attente de diffusion...</div>
      </div>
      <audio ref="audioRef" preload="none" />
    </section>

    <section class="history">
      <h2>Précédemment</h2>
      <ul v-if="historyTracks.length">
        <li v-for="track in historyTracks" :key="`${track.id}-${track.played_at}`">
          {{ track.titre }} — {{ track.artiste }}
        </li>
      </ul>
      <p v-else class="track-empty">Aucun historique récent.</p>
    </section>
  </main>
</template>

<style>
:root {
  color-scheme: dark;
  font-family: system-ui, -apple-system, sans-serif;
}

body {
  margin: 0;
  background: #111;
  color: #f3f3f3;
}

.container {
  max-width: 520px;
  margin: 4rem auto;
  padding: 0 1.25rem;
}

header {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  border-bottom: 1px solid #2a2a2a;
  padding-bottom: 0.75rem;
  margin-bottom: 1.5rem;
}

h1 {
  margin: 0;
  font-size: 1.4rem;
  letter-spacing: 0.08em;
}

.status {
  font-size: 0.85rem;
  color: #999;
}

.player {
  display: flex;
  align-items: center;
  gap: 1rem;
  padding: 1rem;
  background: #1a1a1a;
  border: 1px solid #2a2a2a;
  border-radius: 8px;
  margin-bottom: 1.75rem;
}

.play-btn {
  min-width: 76px;
  padding: 0.65rem 1rem;
  border: none;
  border-radius: 6px;
  background: #f3f3f3;
  color: #111;
  font-weight: 600;
  cursor: pointer;
}

.play-btn:hover {
  background: #dcdcdc;
}

.label {
  font-size: 0.75rem;
  text-transform: uppercase;
  color: #888;
  margin-bottom: 0.25rem;
}

.track-title {
  font-size: 1rem;
  font-weight: 600;
}

.track-empty {
  color: #777;
  font-size: 0.9rem;
}

.history h2 {
  font-size: 0.85rem;
  text-transform: uppercase;
  color: #888;
  margin: 0 0 0.6rem;
}

.history ul {
  list-style: none;
  padding: 0;
  margin: 0;
}

.history li {
  padding: 0.5rem 0;
  border-bottom: 1px solid #222;
  font-size: 0.92rem;
  color: #ccc;
}
</style>
