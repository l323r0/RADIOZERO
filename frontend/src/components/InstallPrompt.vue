<template>
  <aside
    v-if="visible"
    class="install-banner"
    role="dialog"
    aria-label="Ajouter Radio-Zero à l'écran d'accueil"
  >
    <div class="install-badge" aria-hidden="true">R0</div>
    <div class="install-copy">
      <strong class="install-title">RACCOURCI ÉCRAN D'ACCUEIL</strong>
      <span v-if="installMode === 'ios'" class="install-sub">
        APPUIE SUR PARTAGER &#9109; PUIS &laquo; SUR L'ÉCRAN D'ACCUEIL &raquo;
      </span>
      <span v-else class="install-sub">
        ACCÈS DIRECT PLEIN ÉCRAN SANS BARRE D'ADRESSE
      </span>
    </div>
    <div class="install-actions">
      <button
        v-if="installMode === 'native' && deferredPrompt"
        type="button"
        class="install-cta"
        @click="handleInstall"
      >
        AJOUTER
      </button>
      <button
        type="button"
        class="install-close"
        aria-label="Fermer"
        @click="dismiss"
      >
        &times;
      </button>
    </div>
  </aside>
</template>

<script setup>
import { onBeforeUnmount, onMounted, ref, watch } from "vue";
import { usePwaInstall } from "../composables/usePwaInstall.js";

const props = defineProps({
  hasStartedPlayback: {
    type: Boolean,
    default: false,
  },
});

const {
  deferredPrompt,
  installMode,
  isInstalled,
  isDismissedState,
  dismissInstallBanner,
  triggerNativeInstall,
} = usePwaInstall();

const visible = ref(false);
let showTimer = null;

function dismiss() {
  visible.value = false;
  dismissInstallBanner();
}

async function handleInstall() {
  const outcome = await triggerNativeInstall();
  if (outcome !== "accepted") {
    visible.value = false;
  }
}

function scheduleShow(delayMs = 15000) {
  if (showTimer !== null) clearTimeout(showTimer);
  showTimer = window.setTimeout(() => {
    if (!isInstalled.value && !isDismissedState.value && installMode.value) {
      visible.value = true;
    }
  }, delayMs);
}

watch(
  [() => props.hasStartedPlayback, installMode],
  ([started, mode]) => {
    if (mode && !isInstalled.value && !isDismissedState.value) {
      scheduleShow(started ? 1200 : 15000);
    }
  }
);

onMounted(() => {
  if (!isInstalled.value && !isDismissedState.value && installMode.value) {
    scheduleShow(props.hasStartedPlayback ? 1200 : 15000);
  }
});

onBeforeUnmount(() => {
  if (showTimer !== null) clearTimeout(showTimer);
});
</script>
