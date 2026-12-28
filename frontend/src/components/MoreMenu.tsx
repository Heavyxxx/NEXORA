import { History, House, type LucideIcon, Settings2, SlidersHorizontal, SunMoon } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useEffect } from "react";

import { toggleTheme } from "./ThemeToggle";

type Props = { open: boolean; sheet: boolean; onClose: () => void; onTools: () => void; onHistory: () => void; onRead: () => void; onHome: () => void };

const EASE = [0.22, 1, 0.36, 1] as const;
// Cada apartado entra y sale con el mismo movimiento, uno tras otro.
const PIECE = {
  hidden: { opacity: 0, y: 14, transition: { duration: 0.14, ease: EASE } },
  shown: { opacity: 1, y: 0, transition: { duration: 0.34, ease: EASE } },
};
const panel = (sheet: boolean) => ({
  hidden: {
    ...(sheet ? { y: "102%" } : { opacity: 0, y: -10, scale: 0.97 }),
    transition: { duration: 0.24, ease: EASE, delay: 0.08, staggerChildren: 0.02, staggerDirection: -1 as const },
  },
  shown: { opacity: 1, y: 0, scale: 1, transition: { duration: 0.34, ease: EASE, delayChildren: 0.06, staggerChildren: 0.05 } },
});

/** Lo de vez en cuando. En el teléfono incluye además herramientas e historial y sube desde abajo. */
export function MoreMenu({ open, sheet, onClose, onTools, onHistory, onRead, onHome }: Props) {
  useEffect(() => {
    if (!open) return;
    const key = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [open, onClose]);

  const item = (Icon: LucideIcon, label: string, about: string, run: () => void, closes = true) => (
    <motion.button
      key={label}
      variants={PIECE}
      onClick={() => {
        if (closes) onClose();
        run();
      }}
    >
      <Icon size={19} />
      <span>
        {label}
        <small>{about}</small>
      </span>
    </motion.button>
  );

  return (
    <AnimatePresence>
      {open && <motion.div key="shade" className={`shade ${sheet ? "dim" : ""}`} initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onClick={onClose} />}
      {open && (
        <motion.nav key="more" className={`more ${sheet ? "sheet" : ""}`} variants={panel(sheet)} initial="hidden" animate="shown" exit="hidden" aria-label="Más opciones">
          {sheet && item(SlidersHorizontal, "Herramientas", "Fechas, texto, duplicados y más", onTools)}
          {sheet && item(History, "Historial de cambios", "Ver o deshacer cada paso", onHistory)}
          {item(Settings2, "Cómo se leyó el archivo", "Hoja, separador y encabezados", onRead)}
          {item(SunMoon, "Claro u oscuro", "Cambiar la apariencia", toggleTheme, false)}
          {item(House, "Volver al inicio", "Su avance se conserva", onHome)}
        </motion.nav>
      )}
    </AnimatePresence>
  );
}
