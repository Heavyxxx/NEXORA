import { ChevronDown, ShieldAlert, ShieldCheck, Wand2 } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useState } from "react";

import type { View } from "../api";
import { int, percent, plural } from "../format";
import { Tapestry } from "./Tapestry";
import { CountUp } from "./ui";

type Props = {
  view: View; touch: boolean; big: boolean; cleaning: boolean; canSave: boolean;
  onClean: () => void; onChanges: () => void; onPick: (segment: number) => void; onColumn: (name: string) => void;
};

/** Cómo está el archivo: cuánto falta, dónde, y la prueba de que nada se alteró. */
export function Overview({ view, touch, big, cleaning, canSave, onClean, onChanges, onPick, onColumn }: Props) {
  const [details, setDetails] = useState(false);
  const [map, setMap] = useState(false);
  const pending = view.issues.filter((i) => i.kind === "problem").length;
  const bad = view.integrity.emptied + view.integrity.altered > 0;
  const facts = [
    ["Celdas modificadas", int(view.integrity.changed)],
    ["Valores vaciados", `${int(view.integrity.emptied)}${view.integrity.emptied ? ` en ${view.integrity.emptied_columns.join(", ")}` : ""}`],
    ["Cifras o fechas que no coinciden", `${int(view.integrity.altered)}${view.integrity.altered ? ` en ${view.integrity.altered_columns.join(", ")}` : ""}`],
    ["Filas eliminadas", int(view.integrity.rows_removed)],
    ["Al subir el archivo", `${percent(view.initial_health)} %`],
  ];
  return (
    <section className="overview" aria-label="Estado del archivo">
      <div className="score">
        <strong role="img" aria-label={`${percent(view.health)} por ciento de las celdas sin pendientes`}>
          <CountUp value={view.health} format={percent} />
          <i>%</i>
        </strong>
        <p>
          {big ? "de la muestra sin pendientes" : "de las celdas sin pendientes"}
          <small>{cleaning ? "Limpiando…" : pending ? `${plural(pending, "hallazgo", "hallazgos")} en ${plural(view.pending_cells, "celda", "celdas")}` : "Todo revisado"}</small>
        </p>
        {view.issues.some((i) => i.recommended) && (
          <button className="btn small primary" onClick={onClean} disabled={cleaning}>
            <Wand2 size={14} /> Limpiar automáticamente
          </button>
        )}
      </div>

      <div className="canvas-side">
        <Tapestry data={view.tapestry} touch={touch} open={map} onToggle={() => setMap(true)} onPick={onPick} onColumn={onColumn} />
        {touch && (
          <button className="map-toggle" onClick={() => setMap(!map)} aria-expanded={map}>
            {map ? "Ocultar el mapa" : "Ver mi archivo por columna"}
            <ChevronDown size={16} />
          </button>
        )}
        <div className="legend">
          <span className="k-flag">Por revisar</span>
          <span className="k-fresh">Corregido</span>
          <span className="k-hole">Vacío</span>
          <span className="k-thread">Intacto</span>
          {view.tapestry.rows > view.tapestry.starts.length && <em>cada marca resume unas {int(Math.round(view.tapestry.rows / view.tapestry.starts.length))} filas</em>}
          <button className={`proof-toggle ${bad ? "warn" : ""}`} onClick={() => setDetails(!details)} aria-expanded={details}>
            {bad ? <ShieldAlert size={15} /> : <ShieldCheck size={15} />}
            {bad ? "Revise antes de entregar" : "Cambios verificados"}
            <ChevronDown size={14} />
          </button>
        </div>
      </div>

      <AnimatePresence initial={false}>
        {details && (
          <motion.div className="proof" initial={{ height: 0, opacity: 0 }} animate={{ height: "auto", opacity: 1 }} exit={{ height: 0, opacity: 0 }}>
            <dl>
              {facts.map(([label, value]) => (
                <div key={label}>
                  <dt>{label}</dt>
                  <dd>{value}</dd>
                </div>
              ))}
            </dl>
            <p className="muted">
              {int(view.stats.rows)} filas · {view.stats.columns} columnas · {percent(view.stats.completeness * 100)} % con dato
            </p>
            <button className="link" disabled={!canSave} onClick={onChanges}>
              Descargar la bitácora, celda por celda
            </button>
          </motion.div>
        )}
      </AnimatePresence>
    </section>
  );
}
