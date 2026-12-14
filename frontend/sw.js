/* Lumina Clinical App-Shell-Only Service Worker (BUILD stage)
 *
 * Security invariants (docs/PWA-AI-REQUIREMENTS.md):
 * - Caches ONLY static application shell assets (HTML, manifest, SVG icon).
 * - NEVER caches /api/ responses, auth tokens, captured images, drafts, or clinical data.
 * - Strictly ignores non-GET and cross-origin requests.
 */
"use strict";

const CACHE_NAME = "lumina-app-shell-v1";
const APP_SHELL_ASSETS = [
  "../clinical-workbench.html",
  "../benchmark-dashboard.html",
  "./index.html",
  "./manifest.json",
  "./icon.svg"
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => cache.addAll(APP_SHELL_ASSETS))
  );
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k)))
    )
  );
  self.clients.claim();
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;

  const url = new URL(req.url);
  // Never intercept cross-origin requests or any API / clinical data route
  if (url.origin !== self.location.origin) return;
  if (url.pathname.includes("/api/")) return;

  const isAppShell =
    url.pathname.endsWith("/clinical-workbench.html") ||
    url.pathname.endsWith("/benchmark-dashboard.html") ||
    url.pathname.endsWith("/frontend/index.html") ||
    url.pathname.endsWith("/frontend/") ||
    url.pathname.endsWith("/frontend/manifest.json") ||
    url.pathname.endsWith("/frontend/icon.svg");

  if (!isAppShell) return;

  // Network-first with cached app-shell fallback for intermittent ward connectivity
  event.respondWith(
    fetch(req)
      .then((resp) => {
        if (resp && resp.ok && resp.type === "basic") {
          const clone = resp.clone();
          caches.open(CACHE_NAME).then((cache) => cache.put(req, clone));
        }
        return resp;
      })
      .catch(() => caches.match(req))
  );
});
