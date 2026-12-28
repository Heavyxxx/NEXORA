import { ChevronLeft, ChevronRight, Check, Trash2, TriangleAlert, X } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useEffect, useRef, useState } from "react";

import type { Cell, Column, Step, View } from "../api";

type Row = View["rows"][number];
const text = (v: Cell) => (v === null ? "" : String(v));

/** La columna que mejor identifica un registro. */
function titleIndex(columns: Column[]) {
  const named = columns.findIndex((c) => /nombre|name|alumno|cliente|producto|t[ií]tulo/i.test(c.name));
  if (named >= 0) return named;
  return Math.max(0, columns.findIndex((c) => c.kind === "text" || c.kind === "category"));
}

function Sheet({ row, columns, locked, onClose, onSave, onDelete, onStep }: {
  row: Row; columns: Column[]; locked: boolean; onClose: () => void; onSave: (steps: Step[]) => void; onDelete: () => void; onStep: (to: -1 | 1) => void;
}) {
  const [draft, setDraft] = useState<Record<number, string>>({});
  const changed = Object.entries(draft).filter(([i, v]) => v !== text(row.cells[Number(i)]));
  return (
    <motion.div className="record-sheet" initial={{ y: "100%" }} animate={{ y: 0 }} exit={{ y: "100%" }} transition={{ type: "spring", damping: 34, stiffness: 330 }} role="dialog" aria-label={`Fila ${row.id}`}>
      <header>
        <button className="icon-btn" onClick={() => onStep(-1)} aria-label="Fila anterior">
          <ChevronLeft size={20} />
        </button>
        <strong>Fila {row.id}</strong>
        <button className="icon-btn" onClick={() => onStep(1)} aria-label="Fila siguiente">
          <ChevronRight size={20} />
        </button>
        <span className="spacer" />
        <button className="icon-btn" onClick={onClose} aria-label="Cerrar">
          <X size={20} />
        </button>
      </header>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          onSave(changed.map(([i, value]) => ({ op: "set_cell", params: { column: columns[Number(i)].name, row: row.id, value } })));
          setDraft({});
        }}
      >
        <div className="fields">
          {columns.map((c, i) => (
            <label key={c.name} className={row.why[i] ? "bad" : ""}>
              <span>{c.name}</span>
              <input type="text" inputMode={c.kind === "integer" || c.kind === "number" ? "decimal" : "text"} disabled={locked} value={draft[i] ?? text(row.cells[i])} placeholder="vacío" onChange={(e) => setDraft({ ...draft, [i]: e.target.value })} />
              {row.why[i] && (
                <small>
                  <TriangleAlert size={12} /> {row.why[i]}
                </small>
              )}
              {i in row.before && <small className="was">Antes: {row.before[i] === null ? "vacío" : String(row.before[i])}</small>}
            </label>
          ))}
        </div>
        {!locked && (
          <footer>
            <button type="button" className="btn danger" onClick={onDelete}>
              <Trash2 size={16} /> Eliminar
            </button>
            <button type="submit" className="btn primary" disabled={!changed.length}>
              <Check size={16} /> Guardar cambios
            </button>
          </footer>
        )}
      </form>
    </motion.div>
  );
}

/** En el teléfono cada fila es un registro que se abre y se corrige con campos grandes. */
export function Records({ view, locked, onSteps, focus }: { view: View; locked: boolean; onSteps: (steps: Step[]) => void; focus?: number | null }) {
  const [open, setOpen] = useState<number | null>(null);
  const main = titleIndex(view.columns);
  const at = view.rows.findIndex((r) => r.id === open);
  const row = at >= 0 ? view.rows[at] : undefined;
  // Al llegar desde el mapa, la lista baja hasta esas filas.
  const list = useRef<HTMLUListElement>(null);
  const ready = focus != null && focus < view.rows.length;
  useEffect(() => {
    if (ready) list.current?.children[focus!]?.scrollIntoView({ block: "center" });
  }, [ready, focus]);
  return (
    <>
      <ul className="records" ref={list}>
        {view.rows.map((r, index) => {
          const others = view.columns.map((_, i) => i).filter((i) => i !== main && r.cells[i] !== null).slice(0, 3);
          const reasons = [...new Set(Object.values(r.why))];
          return (
            <li key={r.id} className={focus === index ? "focus" : ""}>
              <button onClick={() => setOpen(r.id)} className={reasons.length ? "bad" : ""}>
                <span className="row-n">{r.id}</span>
                <span className="record-text">
                  <strong>{r.cells[main] === null ? <em className="null">vacío</em> : String(r.cells[main])}</strong>
                  <small>{others.map((i) => String(r.cells[i])).join(" · ")}</small>
                  {reasons.length > 0 && (
                    <small className="why">
                      <TriangleAlert size={12} /> {reasons[0]}
                      {reasons.length > 1 ? ` (+${reasons.length - 1})` : ""}
                    </small>
                  )}
                </span>
                <ChevronRight size={17} />
              </button>
            </li>
          );
        })}
      </ul>
      {!view.rows.length && <p className="muted center">No hay filas que mostrar con este filtro.</p>}
      <AnimatePresence>
        {row && (
          <Sheet
            key={row.id}
            row={row}
            columns={view.columns}
            locked={locked}
            onClose={() => setOpen(null)}
            onSave={onSteps}
            onDelete={() => {
              setOpen(null);
              onSteps([{ op: "drop_rows", params: { rows: String(row.id) } }]);
            }}
            onStep={(to) => setOpen(view.rows[(at + to + view.rows.length) % view.rows.length].id)}
          />
        )}
      </AnimatePresence>
    </>
  );
}
