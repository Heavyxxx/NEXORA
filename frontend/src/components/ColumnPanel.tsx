import { useQuery } from "@tanstack/react-query";
import { X } from "lucide-react";
import { motion } from "motion/react";

import { type Operation, post, type Profile, type Step } from "../api";
import { int, num } from "../format";
import { Spinner } from "./ui";

const QUICK = ["fill_missing", "map_values", "replace", "change_case", "to_number", "to_date", "to_boolean", "outliers", "split_column", "extract", "missing_flag", "rename", "move_column", "drop_columns"];

export function ColumnPanel({ id, steps, column, operations, onClose, onTool, onClusters }: {
  id: string; steps: Step[]; column: string; operations: Operation[];
  onClose: () => void; onTool: (op: Operation) => void; onClusters: () => void;
}) {
  const query = useQuery({
    queryKey: ["column", id, steps, column],
    queryFn: () => post<Profile>(`/api/datasets/${id}/column`, { steps, column }),
  });
  const p = query.data;
  const numeric = p?.kind === "number" || p?.kind === "integer";
  const textual = p?.kind === "text" || p?.kind === "category";
  const usable = (op: string) => {
    if (op === "outliers") return numeric;
    if (op === "to_number" || op === "to_date" || op === "to_boolean" || op === "change_case" || op === "replace" || op === "split_column" || op === "extract") return textual;
    return true;
  };
  const peak = Math.max(1, ...(p?.histogram.map((b) => b.count) ?? []));
  const top = Math.max(1, ...(p?.top.map((t) => t.count) ?? []));

  return (
    <motion.aside className="drawer" initial={{ x: "105%" }} animate={{ x: 0 }} exit={{ x: "105%" }} transition={{ type: "spring", damping: 30, stiffness: 300 }}>
      <header>
        <div>
          <h2>{column}</h2>
          {p && <span className={`type ${p.kind}`}>{p.label}</span>}
        </div>
        <button className="icon-btn" onClick={onClose} aria-label="Cerrar columna">
          <X size={18} />
        </button>
      </header>
      {query.isLoading && <Spinner />}
      {query.error && <p className="error">{query.error.message}</p>}
      {p && (
        <div className="drawer-body">
          <div className="mini">
            <div>
              <strong>{int(p.unique)}</strong>
              <span>distintos</span>
            </div>
            <div>
              <strong>{int(p.missing)}</strong>
              <span>vacíos</span>
            </div>
          </div>
          <div className="chips">
            {(textual || p.kind === "boolean") && (
              <button className="chip" onClick={onClusters}>
                Unir parecidos
              </button>
            )}
            {QUICK.filter((q) => q !== "map_values" && usable(q)).map((q) => {
              const op = operations.find((o) => o.op === q);
              return (
                op && (
                  <button className="chip" key={q} onClick={() => onTool(op)}>
                    {op.label}
                  </button>
                )
              );
            })}
          </div>
          {p.histogram.length > 0 && (
            <>
              <h3>Distribución</h3>
              <div className="histogram">
                {p.histogram.map((b, i) => (
                  <motion.i key={i} initial={{ height: 0 }} animate={{ height: `${(b.count / peak) * 100}%` }} transition={{ delay: i * 0.015 }} title={`${num(b.from)} a ${num(b.to)}: ${int(b.count)}`} />
                ))}
              </div>
              <div className="axis">
                <span>{num(p.histogram[0].from)}</span>
                <span>{num(p.histogram[p.histogram.length - 1].to)}</span>
              </div>
            </>
          )}
          {p.stats.length > 0 && (
            <dl className="stat-list">
              {p.stats.map((s) => (
                <div key={s.label}>
                  <dt>{s.label}</dt>
                  <dd>{num(s.value)}</dd>
                </div>
              ))}
            </dl>
          )}
          <h3>Valores más frecuentes</h3>
          <ul className="bars">
            {p.top.map((t) => (
              <li key={t.value}>
                <motion.i initial={{ width: 0 }} animate={{ width: `${(t.count / top) * 100}%` }} />
                <span>{t.value}</span>
                <b>{int(t.count)}</b>
              </li>
            ))}
          </ul>
        </div>
      )}
    </motion.aside>
  );
}
