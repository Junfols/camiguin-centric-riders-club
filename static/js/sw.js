const CACHE_NAME = "ccrc-pwa-v28";

const PRECACHE_ASSETS = [
  "/offline",
  "/manifest.webmanifest?v=3",
  "/static/css/style.css?v=37",
  "/static/js/i18n.js?v=12",
  "/static/js/auth.js?v=1",
  "/static/js/voice_call.js?v=2",
  "/static/icons/logo.png?v=3",
  "/static/icons/icon-192.png?v=3",
  "/static/icons/icon-maskable-192.png?v=3"
];

const NO_CACHE_EXACT = ["/", "/customer", "/bookings"];
const NO_CACHE_PREFIXES = ["/api/", "/admin", "/rider", "/history", "/track", "/verify", "/media/"];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => {
      return Promise.allSettled(
        PRECACHE_ASSETS.map((url) => cache.add(new Request(url, { cache: "reload" })))
      );
    })
  );
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) => {
      return Promise.all(
        keys.map((key) => {
          if (key !== CACHE_NAME) {
            return caches.delete(key);
          }
        })
      );
    }).then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  const url = new URL(req.url);

  // Only handle same-origin GET requests; skip API endpoints and private media uploads
  if (req.method !== "GET" || url.origin !== self.location.origin || url.pathname.startsWith("/api/") || url.pathname.startsWith("/media/")) {
    return;
  }

  const isSensitivePage = NO_CACHE_EXACT.includes(url.pathname) || NO_CACHE_PREFIXES.some((p) => url.pathname.startsWith(p));

  // Network-first for HTML page navigations; never cache personalized/sensitive pages
  if (req.mode === "navigate") {
    event.respondWith(
      fetch(req)
        .then((response) => {
          if (response && response.status === 200 && !isSensitivePage) {
            const clone = response.clone();
            caches.open(CACHE_NAME).then((cache) => cache.put(req, clone));
          }
          return response;
        })
        .catch(() => {
          return caches.match(req).then((cached) => {
            if (!isSensitivePage && cached) return cached;
            return caches.match("/offline").then((offRes) => offRes || Response.error());
          });
        })
    );
    return;
  }

  if (isSensitivePage) {
    return;
  }

  // Network-first for JS and CSS so PWA users always receive the latest code updates immediately
  const isCodeAsset = url.pathname.startsWith("/static/js/") || url.pathname.startsWith("/static/css/");
  if (isCodeAsset) {
    event.respondWith(
      fetch(req.url, { cache: "no-cache", credentials: "same-origin" })
        .then((networkResponse) => {
          if (networkResponse && networkResponse.status === 200) {
            const clone = networkResponse.clone();
            caches.open(CACHE_NAME).then((cache) => cache.put(req, clone));
            return networkResponse;
          }
          return caches.match(req, { ignoreSearch: true }).then((cached) => cached || networkResponse);
        })
        .catch(() => caches.match(req, { ignoreSearch: true }))
    );
    return;
  }

  // Stale-while-revalidate for static images/icons
  event.respondWith(
    caches.match(req, { ignoreSearch: true }).then((cached) => {
      const fetchPromise = fetch(req)
        .then((networkResponse) => {
          if (networkResponse && networkResponse.status === 200) {
            const clone = networkResponse.clone();
            caches.open(CACHE_NAME).then((cache) => cache.put(req, clone));
          }
          return networkResponse;
        })
        .catch(() => cached);
      return cached || fetchPromise;
    })
  );
});


// Handle PWA Notification clicks (focus existing tab or open target URL)
self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const targetUrl = (event.notification.data && event.notification.data.url) || "/";
  event.waitUntil(
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((clientList) => {
      for (const client of clientList) {
        if (client.url.includes(self.location.origin) && "focus" in client) {
          client.focus();
          if (targetUrl && targetUrl !== "/" && !client.url.endsWith(targetUrl)) {
            client.navigate(targetUrl).catch(() => {});
          }
          return;
        }
      }
      if (self.clients.openWindow) {
        return self.clients.openWindow(targetUrl);
      }
    })
  );
});

self.addEventListener("push", (event) => {
  let payload = {
    title: "Camiguin Centric Riders Club",
    body: "You have a new live trip update.",
    url: "/",
    tag: "ccrc-push",
    icon: "/static/icons/icon-192.png",
    badge: "/static/icons/icon-192.png",
  };
  if (event.data) {
    try {
      const parsed = event.data.json();
      if (parsed && typeof parsed === "object") {
        payload = Object.assign(payload, parsed);
      }
    } catch (_) {
      try {
        const txt = event.data.text();
        if (txt) payload.body = txt;
      } catch (_) {}
    }
  }
  event.waitUntil(
    self.registration.showNotification(payload.title, {
      body: payload.body,
      icon: payload.icon || "/static/icons/icon-192.png",
      badge: payload.badge || "/static/icons/icon-192.png",
      tag: payload.tag || "ccrc-push",
      renotify: true,
      requireInteraction: payload.tag === "ccrc-sos",
      vibrate: payload.tag === "ccrc-sos" ? [300, 100, 300, 100, 300] : [220, 90, 220],
      data: { url: payload.url || "/" },
    })
  );
});

self.addEventListener("message", (event) => {
  const msg = event.data || {};
  if (msg.type === "SHOW_NOTIFICATION" && self.registration && self.registration.showNotification) {
    event.waitUntil(
      self.registration.showNotification(msg.title || "Camiguin Centric Riders Club", {
        body: msg.body || "",
        icon: msg.icon || "/static/icons/icon-192.png",
        badge: "/static/icons/icon-192.png",
        tag: msg.tag || "ccrc-alert",
        renotify: true,
        vibrate: [250, 100, 250],
        data: { url: msg.url || "/" },
      })
    );
  }
});
