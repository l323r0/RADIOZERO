<template>
  <section class="res-view">
    <div class="res-header">
      <h2>RESERVATION CRENEAU</h2>
      <a href="/" class="res-link">RETOUR RADIO</a>
    </div>

    <p v-if="loading" class="res-info">Chargement...</p>
    <p v-else-if="error" class="res-error">{{ error }}</p>

    <div v-else-if="cancelled" class="res-card">
      <p class="res-info">Réservation annulée.</p>
      <a href="/" class="res-btn">RETOURNER A L'ANTENNE</a>
    </div>

    <div v-else-if="creneau" class="res-card">
      <p class="res-status" :class="{ active: creneau.checkin_ok }">
        {{
          creneau.checkin_ok
            ? "CHECK-IN VALIDE"
            : creneau.expired
              ? "CRENEAU TERMINE"
              : creneau.checkin_open
                ? "CHECK-IN OUVERT (T-60 MIN)"
                : "EN ATTENTE DE CHECK-IN (OUVRE A T-60 MIN)"
        }}
      </p>

      <p class="res-line"><strong>QUAND :</strong> {{ formatRange(creneau.debut, creneau.fin) }}</p>
      <p class="res-line"><strong>PSEUDO :</strong> {{ creneau.pseudo }}</p>
      <p class="res-line"><strong>RAISON :</strong> {{ creneau.raison }}</p>
      <p v-if="creneau.tags_focus?.length" class="res-line">
        <strong>FOCUS :</strong> {{ creneau.tags_focus.join(" · ") }}
      </p>

      <div class="res-actions">
        <button
          v-if="creneau.checkin_open"
          type="button"
          class="res-btn res-btn-primary"
          :disabled="busy"
          @click="doCheckin"
        >
          {{ busy ? "..." : "CHECK-IN MAINTENANT" }}
        </button>
        <button
          v-if="!creneau.expired"
          type="button"
          class="res-btn res-btn-danger"
          :disabled="busy"
          @click="doCancel"
        >
          ANNULER LA RESERVATION
        </button>
      </div>
      <p v-if="feedback" class="res-error">{{ feedback }}</p>
    </div>
  </section>
</template>

<script setup>
import { onMounted, ref } from "vue";

const props = defineProps({
  token: { type: String, required: true },
});

const apiBase = import.meta.env.VITE_API_URL || "/api/v1";
const loading = ref(true);
const busy = ref(false);
const error = ref("");
const feedback = ref("");
const creneau = ref(null);
const cancelled = ref(false);

function formatRange(debutIso, finIso) {
  const d = new Date(debutIso);
  const f = new Date(finIso);
  const dateStr = d.toLocaleDateString("fr-FR", {
    weekday: "short",
    day: "2-digit",
    month: "2-digit",
  });
  const t1 = d.toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" });
  const t2 = f.toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" });
  return `${dateStr} · ${t1}–${t2}`;
}

async function loadReservation() {
  loading.value = true;
  error.value = "";
  try {
    const res = await fetch(`${apiBase}/creneaux/${encodeURIComponent(props.token)}`);
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
    creneau.value = data;
  } catch (err) {
    error.value = `Réservation introuvable : ${err.message}`;
  } finally {
    loading.value = false;
  }
}

async function doCheckin() {
  busy.value = true;
  feedback.value = "";
  try {
    const res = await fetch(`${apiBase}/creneaux/${encodeURIComponent(props.token)}/checkin`, {
      method: "POST",
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
    await loadReservation();
  } catch (err) {
    feedback.value = `Erreur check-in : ${err.message}`;
  } finally {
    busy.value = false;
  }
}

async function doCancel() {
  busy.value = true;
  feedback.value = "";
  try {
    const res = await fetch(`${apiBase}/creneaux/${encodeURIComponent(props.token)}`, {
      method: "DELETE",
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
    try {
      const saved = JSON.parse(localStorage.getItem("radio_my_reservation") || "null");
      if (saved && saved.token === props.token) {
        localStorage.removeItem("radio_my_reservation");
      }
    } catch {
      // ignore storage error
    }
    cancelled.value = true;
  } catch (err) {
    feedback.value = `Erreur annulation : ${err.message}`;
  } finally {
    busy.value = false;
  }
}

onMounted(loadReservation);
</script>

<style scoped>
.res-view {
  width: 100%;
  max-width: 680px;
  margin: 2rem auto;
  padding: 1.5rem;
  border: 2px solid #f4e4c1;
  background: #000000;
  color: #f4e4c1;
  font-family: ui-monospace, "Cascadia Mono", "DejaVu Sans Mono", monospace;
}
.res-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 1rem;
  border-bottom: 2px solid #f4e4c1;
  padding-bottom: 0.75rem;
  margin-bottom: 1.25rem;
}
.res-header h2 {
  margin: 0;
  font-size: 1.1rem;
  letter-spacing: 0.1em;
}
.res-link {
  color: #f4e4c1;
  text-decoration: none;
  border: 1px solid #f4e4c1;
  padding: 0.45rem 0.75rem;
  font-size: 0.85rem;
  font-weight: 700;
}
.res-card {
  display: flex;
  flex-direction: column;
  gap: 0.75rem;
}
.res-status {
  display: inline-block;
  align-self: flex-start;
  margin: 0 0 0.25rem;
  padding: 0.35rem 0.65rem;
  border: 1px solid #f4e4c1;
  font-weight: 800;
  font-size: 0.85rem;
}
.res-status.active {
  background: #e02418;
  border-color: #e02418;
  color: #000000;
}
.res-line,
.res-info {
  margin: 0;
  line-height: 1.5;
}
.res-error {
  margin: 0.5rem 0 0;
  color: #e02418;
}
.res-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 0.75rem;
  margin-top: 0.75rem;
}
.res-btn {
  display: inline-block;
  padding: 0.75rem 1.2rem;
  border: 2px solid #f4e4c1;
  border-radius: 0;
  background: #000000;
  color: #f4e4c1;
  text-decoration: none;
  font-family: inherit;
  font-size: 0.9rem;
  font-weight: 800;
  letter-spacing: 0.08em;
  cursor: pointer;
}
.res-btn-primary {
  background: #f4e4c1;
  color: #000000;
}
.res-btn-danger {
  border-color: #e02418;
  color: #e02418;
}
.res-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
</style>
