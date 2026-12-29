/* Guarda la interfaz en el dispositivo para que NEXORA abra de inmediato, aunque el servidor esté dormido.
   Los datos (/api) nunca pasan por aquí ni se guardan. vite.config.ts rellena la versión y la lista de archivos. */
const CACHE = "nexora-__VERSION__";
const FILES = [/* ARCHIVOS */];

// Mientras el servidor despierta puede contestar con una página de espera: esa nunca se guarda.
async function save(cache, url) {
  const res = await fetch(url, { cache: "reload" });
  const type = res.headers.get("Content-Type") ?? "";
  if (!res.ok) throw new Error(url);
  if (url === "/") {
    if (!(await res.clone().text()).includes('id="root"')) throw new Error("página de espera");
  } else if (type.includes("text/html")) throw new Error(url);
  await cache.put(url, res);
}

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => Promise.all(["/", ...FILES].map((f) => save(c, f)))));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(
    caches
      .keys()
      .then((keys) => Promise.all(keys.filter((k) => k.startsWith("nexora-") && k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim()),
  );
});

self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.origin !== location.origin || url.pathname.startsWith("/api")) return;
  const key = e.request.mode === "navigate" ? "/" : url.pathname;
  e.respondWith(caches.open(CACHE).then((c) => c.match(key)).then((hit) => hit ?? fetch(e.request)));
});
