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
      <span v-if="mode === 'ios'" class="install-sub">
        APPUIE SUR PARTAGER &#9109; PUIS &laquo; SUR L'ÉCRAN D'ACCUEIL &raquo;
      </span>
      <span v-else class="install-sub">
        ACCÈS DIRECT PLEIN ÉCRAN SANS BARRE D'ADRESSE
      </span>
    </div>
    <div class="install-actions">
      <button
        v-if="mode === 'native'"
        type="button"
        class="install-cta"
        @click="triggerInstall"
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
import { onBeforeUnmount, onMounted, ref } from "vue";

const STORAGE_KEY = "r0_install_dismissed";

const visible = ref(false);
const mode = ref(null); // "native" | "ios"
let deferredPrompt = null;
let showTimer = null;

function isStandalone() {
  if (typeof window === "undefined") return true;
  return (
    window.matchMedia?.("(display-mode: standalone)").matches ||
    window.navigator.standalone === true
  );
}

function isIosMobile() {
  if (typeof window === "undefined") return false;
  const ua = window.navigator.userAgent || "";
  const isAppleTouch =
    /iPad|iPhone|iPod/.test(ua) ||
    (window.navigator.platform === "MacIntel" && window.navigator.maxTouchPoints > 1);
  if (!isAppleTouch) return false;
  // Exclure Chrome/Firefox/Edge iOS qui n'ont pas "Sur l'écran d'accueil" au même endroit que Safari
  const isOtherIosBrowser = /CriOS|FxiOS|EdgiOS/.test(ua);
  return !isOtherIosBrowser;
}

function isDismissed() {
  try {
    return localStorage.getItem(STORAGE_KEY) === "1";
  } catch {
    return false;
  }
}

function dismiss() {
  visible.value = false;
  try {
    localStorage.setItem(STORAGE_KEY, "1");
  } catch {
    // ignore storage errors
  }
}

async function triggerInstall() {
  if (!deferredPrompt) return;
  try {
    deferredPrompt.prompt();
    const choice = await deferredPrompt.userChoice;
    deferredPrompt = null;
    if (choice?.outcome === "accepted") {
      dismiss();
    } else {
      visible.value = false;
    }
  } catch {
    visible.value = false;
  }
}

function handleBeforeInstallPrompt(e) {
  e.preventDefault();
  if (isStandalone() || isDismissed()) return;
  deferredPrompt = e;
  mode.value = "native";
  scheduleShow();
}

function handleAppInstalled() {
  deferredPrompt = null;
  dismiss();
}

function scheduleShow() {
  if (showTimer !== null) clearTimeout(showTimer);
  showTimer = window.setTimeout(() => {
    if (!isStandalone() && !isDismissed() && mode.value) {
      visible.value = true;
    }
  }, 2500);
}

onMounted(() => {
  if (isStandalone() || isDismissed()) return;
  window.addEventListener("beforeinstallprompt", handleBeforeInstallPrompt);
  window.addEventListener("appinstalled", handleAppInstalled);
  if (isIosMobile()) {
    mode.value = "ios";
    scheduleShow();
  }
});

onBeforeUnmount(() => {
  if (showTimer !== null) clearTimeout(showTimer);
  window.removeEventListener("beforeinstallprompt", handleBeforeInstallPrompt);
  window.removeEventListener("appinstalled", handleAppInstalled);
});
</script>
