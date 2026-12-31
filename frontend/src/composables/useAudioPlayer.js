import { computed, ref } from "vue";

export function useAudioPlayer({ streamUrl, fallbackMp3Url, currentTrack }) {
  const audioEl = ref(null);
  const isPlaying = ref(false);
  const isConnecting = ref(false);
  const streamReconnectAttempts = ref(0);

  const STREAM_RECONNECT_BASE_MS = 1000;
  const STREAM_RECONNECT_MAX_MS = 15000;
  const STREAM_STALL_GRACE_MS = 7000;

  let activeStreamUrl = streamUrl;
  let streamReconnectTimer = null;
  let volumeFadeTimer = null;
  let streamWatchdogTimer = null;
  let lastAudioTime = 0;
  let lastAudioProgressAt = 0;
  let wantsAudioPlayback = false;

  const audioStatusLabel = computed(() => {
    if (isConnecting.value)
      return streamReconnectAttempts.value ? "RECONNEXION" : "CONNEXION";
    return isPlaying.value ? "PAUSE / EN DIRECT" : "LECTURE";
  });

  function supportsOpusPlayback() {
    const audio = audioEl.value;
    if (!audio || typeof audio.canPlayType !== "function") return true;
    return audio.canPlayType('audio/ogg; codecs="opus"') !== "";
  }

  function freshStreamUrl() {
    const separator = activeStreamUrl.includes("?") ? "&" : "?";
    return `${activeStreamUrl}${separator}t=${Date.now()}`;
  }

  function clearStreamReconnect() {
    if (streamReconnectTimer !== null) {
      clearTimeout(streamReconnectTimer);
      streamReconnectTimer = null;
    }
  }

  function nextStreamReconnectDelay() {
    return Math.min(
      STREAM_RECONNECT_BASE_MS * 2 ** streamReconnectAttempts.value,
      STREAM_RECONNECT_MAX_MS,
    );
  }

  function scheduleStreamReconnect(delayMs = nextStreamReconnectDelay()) {
    if (!wantsAudioPlayback || streamReconnectTimer !== null) return;
    isConnecting.value = true;
    streamReconnectTimer = setTimeout(async () => {
      streamReconnectTimer = null;
      const audio = audioEl.value;
      if (!wantsAudioPlayback || !audio) return;

      streamReconnectAttempts.value += 1;
      if (activeStreamUrl !== fallbackMp3Url && streamReconnectAttempts.value >= 2) {
        activeStreamUrl = fallbackMp3Url;
      }
      audio.src = freshStreamUrl();
      audio.load();
      try {
        await audio.play();
      } catch {
        scheduleStreamReconnect();
        return;
      }

      if (wantsAudioPlayback && !isPlaying.value)
        scheduleStreamReconnect(nextStreamReconnectDelay());
    }, delayMs);
  }

  function toggleAudio() {
    if (!audioEl.value) return;
    if (wantsAudioPlayback) {
      wantsAudioPlayback = false;
      clearStreamReconnect();
      streamReconnectAttempts.value = 0;
      audioEl.value.pause();
      isConnecting.value = false;
      isPlaying.value = false;
    } else {
      wantsAudioPlayback = true;
      streamReconnectAttempts.value = 0;
      activeStreamUrl = supportsOpusPlayback() ? streamUrl : fallbackMp3Url;
      lastAudioTime = 0;
      lastAudioProgressAt = Date.now();
      isConnecting.value = true;
      audioEl.value.src = freshStreamUrl();
      audioEl.value.play().catch(() => {
        scheduleStreamReconnect();
      });
    }
  }

  function handleAudioBuffering() {
    if (!wantsAudioPlayback) return;
    isConnecting.value = true;
    scheduleStreamReconnect(
      Math.max(STREAM_STALL_GRACE_MS, nextStreamReconnectDelay()),
    );
  }

  function clearVolumeFade() {
    if (volumeFadeTimer !== null) {
      clearInterval(volumeFadeTimer);
      volumeFadeTimer = null;
    }
  }

  function fadeInAudio(durationMs = 250) {
    const audio = audioEl.value;
    if (!audio) return;
    clearVolumeFade();
    const start = performance.now();
    try {
      audio.volume = 0;
    } catch {
      return;
    }
    volumeFadeTimer = setInterval(() => {
      const progress = Math.min(1, (performance.now() - start) / durationMs);
      try {
        audio.volume = progress;
      } catch {
        clearVolumeFade();
        return;
      }
      if (progress >= 1) {
        clearVolumeFade();
      }
    }, 25);
  }

  function syncMediaSession(state = null) {
    if (!("mediaSession" in navigator)) return;
    const track = currentTrack.value;
    if (track && typeof MediaMetadata !== "undefined") {
      navigator.mediaSession.metadata = new MediaMetadata({
        title: track.titre || "RADIO-ZERO",
        artist: track.artiste || "RADIO-ZERO",
        album: "RADIO-ZERO",
      });
    }
    if (state) {
      navigator.mediaSession.playbackState = state;
    }
  }

  function setupMediaSessionHandlers() {
    if (!("mediaSession" in navigator)) return;
    try {
      navigator.mediaSession.setActionHandler("play", () => {
        if (!wantsAudioPlayback) toggleAudio();
      });
      navigator.mediaSession.setActionHandler("pause", () => {
        if (wantsAudioPlayback) toggleAudio();
      });
    } catch {
      // certains navigateurs n'acceptent pas tous les handlers
    }
  }

  function handleAudioFailure() {
    scheduleStreamReconnect();
  }

  function handleAudioPlaying() {
    const wasReconnecting = streamReconnectAttempts.value > 0;
    clearStreamReconnect();
    streamReconnectAttempts.value = 0;
    lastAudioTime = audioEl.value?.currentTime || 0;
    lastAudioProgressAt = Date.now();
    isConnecting.value = false;
    isPlaying.value = true;
    if (wasReconnecting) {
      fadeInAudio(250);
    } else if (audioEl.value) {
      clearVolumeFade();
      try {
        audioEl.value.volume = 1;
      } catch {
        // ignore read-only volume (iOS)
      }
    }
    syncMediaSession("playing");
  }

  function handleAudioPause() {
    clearVolumeFade();
    isPlaying.value = false;
    if (streamReconnectTimer === null && !isConnecting.value) {
      wantsAudioPlayback = false;
    }
    syncMediaSession("paused");
  }

  function handleNetworkOnline() {
    if (wantsAudioPlayback && !isPlaying.value) {
      clearStreamReconnect();
      streamReconnectAttempts.value = 0;
      scheduleStreamReconnect(0);
    }
  }

  function startAudioWatchdog() {
    clearInterval(streamWatchdogTimer);
    streamWatchdogTimer = setInterval(() => {
      const audio = audioEl.value;
      if (!wantsAudioPlayback || !audio || streamReconnectTimer !== null) return;
      if (audio.currentTime !== lastAudioTime && !audio.paused) {
        lastAudioTime = audio.currentTime;
        lastAudioProgressAt = Date.now();
        return;
      }
      if (!isConnecting.value && Date.now() - lastAudioProgressAt >= 10000) {
        lastAudioProgressAt = Date.now();
        scheduleStreamReconnect(0);
      }
    }, 5000);
  }

  function cleanupAudio() {
    clearInterval(streamWatchdogTimer);
    wantsAudioPlayback = false;
    clearStreamReconnect();
    clearVolumeFade();
    audioEl.value?.pause();
  }

  return {
    audioEl,
    isPlaying,
    isConnecting,
    audioStatusLabel,
    toggleAudio,
    handleAudioPlaying,
    handleAudioPause,
    handleAudioBuffering,
    handleAudioFailure,
    handleNetworkOnline,
    syncMediaSession,
    setupMediaSessionHandlers,
    startAudioWatchdog,
    cleanupAudio,
  };
}
