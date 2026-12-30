/* Guarda la interfaz en el dispositivo para que NEXORA abra de inmediato, aunque el servidor esté dormido.
   Los datos (/api) nunca pasan por aquí ni se guardan. vite.config.ts rellena la versión y la lista de archivos. */
const CACHE = "nexora-__VERSION__";
const FILES = [/* ARCHIVOS */];
// Carpeta donde vive la app: / en Render, /NEXORA/ en GitHub Pages.
const HOME = new URL("./", location).pathname;

// Mientras el servidor despierta puede contestar con una página de espera: esa nunca se guarda.
async function save(cache, url) {
  const res = await fetch(url, { cache: "reload" });
  const type = res.headers.get("Content-Type") ?? "";
  if (!res.ok) throw new Error(url);
  if (url === HOME) {
    if (!(await res.clone().text()).includes('id="root"')) throw new Error("página de espera");
  } else if (type.includes("text/html")) throw new Error(url);
  await cache.put(url, res);
}

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => Promise.all([HOME, ...FILES.map((f) => HOME + f)].map((f) => save(c, f)))).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(
    caches
      .keys()
      // Se conserva la versión anterior por si quedó una pantalla abierta que todavía usa sus archivos.
      .then((keys) => Promise.all(keys.filter((k) => k.startsWith("nexora-") && k !== CACHE).slice(0, -1).map((k) => caches.delete(k))))
      .then(() => self.clients.claim()),
  );
});

self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.origin !== location.origin || url.pathname.startsWith("/api") || !url.pathname.startsWith(HOME)) return;
  // La ficha de instalación y los iconos siempre se piden a internet: con una copia vieja, Android instala lo viejo.
  if (/\.(json|png)$/.test(url.pathname)) return;
  const key = e.request.mode === "navigate" ? HOME : url.pathname;
  e.respondWith(caches.open(CACHE).then((c) => c.match(key)).then((hit) => hit ?? (key === HOME ? undefined : caches.match(key))).then((hit) => hit ?? fetch(e.request)));
});
