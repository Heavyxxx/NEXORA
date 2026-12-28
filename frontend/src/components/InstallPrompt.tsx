import { Download, EllipsisVertical, Share, SquarePlus, X } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useEffect, useState } from "react";

import { install, type Way } from "../install";
import { Mark } from "./Brand";

const KEY = "nexora.install.later";
const WEEK = 7 * 24 * 60 * 60 * 1000;
const recentlyDismissed = () => Date.now() - Number(localStorage.getItem(KEY) ?? 0) < WEEK;

/** Invitación a instalar: aparece sola una vez y, si se cierra, no insiste en una semana. */
export function InstallPrompt({ way, asked, onClose }: { way: Way; asked: boolean; onClose: () => void }) {
  const [ready, setReady] = useState(false);
  const [dismissed, setDismissed] = useState(recentlyDismissed);
  useEffect(() => {
    const timer = setTimeout(() => setReady(true), 2500); // primero se deja ver la portada
    return () => clearTimeout(timer);
  }, []);
  const open = Boolean(way) && (asked || (ready && !dismissed));
  const close = () => {
    localStorage.setItem(KEY, String(Date.now()));
    setDismissed(true);
    onClose();
  };

  return (
    <AnimatePresence>
      {open && (
        <motion.aside className="install" role="dialog" aria-label="Instalar NEXORA" initial={{ y: "115%" }} animate={{ y: 0 }} exit={{ y: "115%" }} transition={{ type: "spring", damping: 28, stiffness: 260 }}>
          <button className="icon-btn install-close" onClick={close} aria-label="Cerrar">
            <X size={19} />
          </button>
          <div className="install-head">
            <motion.span className="install-icon" initial={{ scale: 0.5, rotate: -12 }} animate={{ scale: 1, rotate: 0 }} transition={{ delay: 0.18, type: "spring", damping: 12 }}>
              <Mark size={34} animated />
            </motion.span>
            <div>
              <strong>Lleve NEXORA en su teléfono</strong>
              <p>Se abre como una aplicación, a pantalla completa y con su propio icono.</p>
            </div>
          </div>
          {way === "button" ? (
            <div className="install-actions">
              <button
                className="btn primary"
                onClick={() => {
                  void install().then(close);
                }}
              >
                <Download size={17} /> Instalar
              </button>
              <button className="link" onClick={close}>
                Ahora no
              </button>
            </div>
          ) : (
            <ul className="install-steps">
              {way === "ios" ? (
                <>
                  <li>
                    <Share size={18} /> <span>Toque <b>Compartir</b> en la barra del navegador</span>
                  </li>
                  <li>
                    <SquarePlus size={18} /> <span>Elija <b>Agregar a inicio</b></span>
                  </li>
                </>
              ) : (
                <>
                  <li>
                    <EllipsisVertical size={18} /> <span>Abra el menú del navegador</span>
                  </li>
                  <li>
                    <SquarePlus size={18} /> <span>Elija <b>Instalar</b></span>
                  </li>
                </>
              )}
            </ul>
          )}
        </motion.aside>
      )}
    </AnimatePresence>
  );
}
