import { ArrowDown, ArrowUp, BookOpen, Trash2 } from "lucide-react";
import { motion } from "motion/react";

import type { Column, Step } from "../api";
import { int } from "../format";
import { EditableName } from "./EditableName";

export function Columns({ columns, rows, onStep, onOpen, onDictionary }: {
  columns: Column[]; rows: number; onStep: (s: Step) => void; onOpen: (name: string) => void; onDictionary: () => void;
}) {
  const move = (column: string, direction: "left" | "right") => onStep({ op: "move_column", params: { column, direction } });
  return (
    <section>
      <div className="section-head">
        <div>
          <h2>Columnas</h2>
          <p className="muted">Elija un nombre para cambiarlo.</p>
        </div>
        <button className="btn" onClick={onDictionary}>
          <BookOpen size={16} /> Descargar diccionario de datos
        </button>
      </div>
      <div className="sheet-scroll">
        <table className="dictionary">
          <thead>
            <tr>
              <th>Nombre</th>
              <th>Tipo</th>
              <th>Completa</th>
              <th className="num">Distintos</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {columns.map((c, i) => {
              const complete = rows ? Math.floor(((rows - c.missing) / rows) * 100) : 0;
              return (
                <motion.tr layout key={c.name} initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ delay: Math.min(i, 12) * 0.035 }}>
                  <td>
                    <EditableName value={c.name} label="Cambiar nombre de la columna" onChange={(name) => onStep({ op: "rename", params: { column: c.name, new_name: name } })} />
                  </td>
                  <td className="muted">{c.label}</td>
                  <td>
                    <span className="complete">
                      <i>
                        <motion.b initial={{ width: 0 }} animate={{ width: `${complete}%` }} />
                      </i>
                      {complete} %
                    </span>
                  </td>
                  <td className="num">{int(c.unique)}</td>
                  <td className="actions">
                    <button className="link" onClick={() => onOpen(c.name)}>
                      Detalles
                    </button>
                    <button className="icon-btn" disabled={!i} onClick={() => move(c.name, "left")} aria-label={`Subir ${c.name}`}>
                      <ArrowUp size={15} />
                    </button>
                    <button className="icon-btn" disabled={i === columns.length - 1} onClick={() => move(c.name, "right")} aria-label={`Bajar ${c.name}`}>
                      <ArrowDown size={15} />
                    </button>
                    <button className="icon-btn" onClick={() => onStep({ op: "drop_columns", params: { columns: [c.name] } })} aria-label={`Eliminar ${c.name}`}>
                      <Trash2 size={15} />
                    </button>
                  </td>
                </motion.tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}
