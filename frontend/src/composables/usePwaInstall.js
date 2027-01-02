import { onBeforeUnmount, onMounted, ref } from "vue";

const STORAGE_KEY = "r0_install_dismissed";

const deferredPrompt = ref(null);
const installMode = ref(null); // "native" | "ios" | null
const isInstalled = ref(false);
const isDismissedState = ref(false);

let listenersAttached = 0;

function checkStandalone() {
  if (typeof window === "undefined") return true;
  return (
    window.matchMedia?.("(display-mode: standalone)").matches ||
    window.navigator.standalone === true
  );
}

function checkIosMobile() {
  if (typeof window === "undefined") return false;
  const ua = window.navigator.userAgent || "";
  const isAppleTouch =
    /iPad|iPhone|iPod/.test(ua) ||
    (window.navigator.platform === "MacIntel" && window.navigator.maxTouchPoints > 1);
  if (!isAppleTouch) return false;
  return !/CriOS|FxiOS|EdgiOS/.test(ua);
}

function readDismissed() {
  try {
    return localStorage.getItem(STORAGE_KEY) === "1";
  } catch {
    return false;
  }
}

function onBeforeInstallPrompt(e) {
  e.preventDefault();
  if (checkStandalone()) return;
  deferredPrompt.value = e;
  installMode.value = "native";
}

function onAppInstalled() {
  deferredPrompt.value = null;
  isInstalled.value = true;
  dismissInstallBanner();
}

export function dismissInstallBanner() {
  isDismissedState.value = true;
  try {
    localStorage.setItem(STORAGE_KEY, "1");
  } catch {
    // ignore storage errors
  }
}

export async function triggerNativeInstall() {
  if (!deferredPrompt.value) return "unavailable";
  try {
    deferredPrompt.value.prompt();
    const choice = await deferredPrompt.value.userChoice;
    deferredPrompt.value = null;
    if (choice?.outcome === "accepted") {
      dismissInstallBanner();
      isInstalled.value = true;
      return "accepted";
    }
    return "dismissed";
  } catch {
    return "error";
  }
}

export function usePwaInstall() {
  onMounted(() => {
    isInstalled.value = checkStandalone();
    isDismissedState.value = readDismissed();
    if (!isInstalled.value && !installMode.value && checkIosMobile()) {
      installMode.value = "ios";
    }
    if (listenersAttached === 0 && typeof window !== "undefined") {
      window.addEventListener("beforeinstallprompt", onBeforeInstallPrompt);
      window.addEventListener("appinstalled", onAppInstalled);
    }
    listenersAttached += 1;
  });

  onBeforeUnmount(() => {
    listenersAttached = Math.max(0, listenersAttached - 1);
    if (listenersAttached === 0 && typeof window !== "undefined") {
      window.removeEventListener("beforeinstallprompt", onBeforeInstallPrompt);
      window.removeEventListener("appinstalled", onAppInstalled);
    }
  });

  return {
    deferredPrompt,
    installMode,
    isInstalled,
    isDismissedState,
    dismissInstallBanner,
    triggerNativeInstall,
  };
}
