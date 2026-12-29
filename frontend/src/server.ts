import { useSyncExternalStore } from "react";

/** El servidor gratuito se duerme si nadie lo usa y tarda cerca de un minuto en despertar.
    La interfaz abre sin esperarlo: aquí se le despierta por detrás y se avisa cuando ya contesta. */
const BASE = ((import.meta.env.VITE_API_BASE_URL as string | undefined) ?? "").replace(/\/$/, "");
const GIVE_UP = 4 * 60_000;
const ASLEEP = 14 * 60_000; // Render lo duerme a los 15 minutos sin visitas

let waiting: Promise<void> | null = null;
let lastAnswer = 0;
const listeners = new Set<() => void>();
const tell = () => listeners.forEach((run) => run());
const pause = (ms: number) => new Promise((done) => setTimeout(done, ms));

export const isAwake = () => lastAnswer > 0 && Date.now() - lastAnswer < ASLEEP;
export function answered() {
  const before = isAwake();
  lastAnswer = Date.now();
  if (!before) tell();
}
export function silent() {
  lastAnswer = 0;
  tell();
}

async function knock(): Promise<boolean> {
  const stop = new AbortController();
  const timer = setTimeout(() => stop.abort(), 75_000);
  try {
    const res = await fetch(`${BASE}/api/health`, { signal: stop.signal, cache: "no-store" });
    // Al despertar, Render puede contestar con una página de espera en lugar de la API.
    return res.ok && ((await res.json()) as { status?: string }).status === "ok";
  } catch {
    return false;
  } finally {
    clearTimeout(timer);
  }
}

/** Se cumple cuando el servidor contesta. Si ya está despierto, de inmediato. */
export function wake(): Promise<void> {
  if (isAwake()) return Promise.resolve();
  waiting ??= (async () => {
    const start = Date.now();
    while (Date.now() - start < GIVE_UP) {
      if (await knock()) return answered();
      await pause(navigator.onLine ? 1500 : 4000);
    }
    throw new Error(
      navigator.onLine ? "El servidor de NEXORA no contesta. Inténtelo otra vez en un momento." : "No hay conexión a internet.",
    );
  })().finally(() => {
    waiting = null;
  });
  return waiting;
}

export function useAwake(): boolean {
  return useSyncExternalStore((changed) => {
    listeners.add(changed);
    return () => listeners.delete(changed);
  }, isAwake);
}

// Mientras la app está a la vista no se deja dormir: los archivos son temporales y se perderían.
setInterval(() => {
  if (document.visibilityState === "visible" && lastAnswer && Date.now() - lastAnswer > 9 * 60_000) void knock().then((ok) => ok && answered());
}, 60_000);
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible" && !isAwake()) {
    tell();
    void wake().catch(() => undefined);
  }
});

export function registerShell() {
  if (import.meta.env.PROD && "serviceWorker" in navigator) {
    void navigator.serviceWorker.register(`${import.meta.env.BASE_URL}sw.js`, { updateViaCache: "none" }).catch(() => undefined);
  }
}
