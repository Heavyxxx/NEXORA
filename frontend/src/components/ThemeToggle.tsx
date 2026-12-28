import { Moon, Sun } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useSyncExternalStore } from "react";

// La misma clave y los mismos nombres se leen en index.html antes de pintar la página.
const KEY = "nexora.theme";
const current = () => document.documentElement.dataset.theme ?? "lila";

export function toggleTheme() {
  const next = current() === "berenjena" ? "lila" : "berenjena";
  document.documentElement.dataset.theme = next;
  localStorage.setItem(KEY, next);
}

function watch(changed: () => void) {
  const observer = new MutationObserver(changed);
  observer.observe(document.documentElement, { attributeFilter: ["data-theme"] });
  return () => observer.disconnect();
}

export function ThemeToggle() {
  const dark = useSyncExternalStore(watch, current) === "berenjena";
  const label = dark ? "Cambiar a modo claro" : "Cambiar a modo oscuro";
  return (
    <button className="icon-btn theme" onClick={toggleTheme} aria-label={label} title={label}>
      <AnimatePresence mode="wait" initial={false}>
        <motion.span key={String(dark)} initial={{ rotate: -60, opacity: 0 }} animate={{ rotate: 0, opacity: 1 }} exit={{ rotate: 60, opacity: 0 }} transition={{ duration: 0.18 }}>
          {dark ? <Sun size={17} /> : <Moon size={17} />}
        </motion.span>
      </AnimatePresence>
    </button>
  );
}
