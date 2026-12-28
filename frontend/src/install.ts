import { useSyncExternalStore } from "react";

/** Instalación en el teléfono: lo que ofrece el navegador y cómo pedirlo. */
type Offer = Event & { prompt: () => Promise<void>; userChoice: Promise<{ outcome: "accepted" | "dismissed" }> };
export type Way = "button" | "ios" | "menu" | null;

let offer: Offer | null = null;
let installed = false;
const listeners = new Set<() => void>();
const tell = () => listeners.forEach((run) => run());

// El aviso del navegador llega muy pronto, a veces antes de que se dibuje la página: se guarda aquí.
window.addEventListener("beforeinstallprompt", (e) => {
  e.preventDefault(); // en su lugar se muestra el aviso de NEXORA
  offer = e as Offer;
  tell();
});
window.addEventListener("appinstalled", () => {
  installed = true;
  offer = null;
  tell();
});

function way(): Way {
  const standalone = window.matchMedia("(display-mode: standalone)").matches || (navigator as { standalone?: boolean }).standalone === true;
  if (installed || standalone || !window.matchMedia("(pointer: coarse)").matches) return null;
  if (offer) return "button";
  const agent = navigator.userAgent;
  // iPhone y iPad no permiten instalar con un botón: se explican los pasos.
  if (/iphone|ipad|ipod/i.test(agent) || (/macintosh/i.test(agent) && navigator.maxTouchPoints > 1)) return "ios";
  return /android.*firefox/i.test(agent) ? "menu" : null;
}

export async function install() {
  const current = offer;
  if (!current) return;
  await current.prompt();
  await current.userChoice;
  offer = null; // el navegador solo deja usar cada ofrecimiento una vez
  tell();
}

export function useInstall(): Way {
  return useSyncExternalStore((changed) => {
    listeners.add(changed);
    return () => listeners.delete(changed);
  }, way);
}
