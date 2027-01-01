// Service Worker minimal "audio-safe" pour l'installabilité PWA.
// Ne met jamais en cache le flux audio (/live.opus, /live.mp3), l'API (/api/) ni /ws.

self.addEventListener("install", () => {
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(self.clients.claim());
});

self.addEventListener("fetch", () => {
  // Laisser passer 100% des requêtes directement au réseau.
});
