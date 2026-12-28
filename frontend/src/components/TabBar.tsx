import { Ellipsis } from "lucide-react";
import { motion } from "motion/react";

import { ICONS, type Screen, VIEWS } from "../views";

/** Barra inferior del teléfono: las vistas quedan siempre al alcance del pulgar. */
export function TabBar({ screen, pending, menu, onScreen, onMenu }: { screen: Screen; pending: number; menu: boolean; onScreen: (s: Screen) => void; onMenu: () => void }) {
  return (
    <nav className="tabbar" aria-label="Vistas">
      {(Object.keys(VIEWS) as Screen[]).map((key) => {
        const Icon = ICONS[key];
        return (
          <button key={key} role="tab" aria-selected={screen === key} onClick={() => onScreen(key)}>
            {screen === key && <motion.span layoutId="tab-mark" className="tab-mark" transition={{ type: "spring", damping: 30, stiffness: 380 }} />}
            <span className="tab-icon">
              <Icon size={20} />
              {key === "review" && pending > 0 && <b>{pending}</b>}
            </span>
            {VIEWS[key]}
          </button>
        );
      })}
      <button onClick={onMenu} aria-expanded={menu}>
        <span className="tab-icon">
          <Ellipsis size={20} />
        </span>
        Más
      </button>
    </nav>
  );
}
