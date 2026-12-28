import { useQuery } from "@tanstack/react-query";
import { ArrowRight } from "lucide-react";
import { motion } from "motion/react";
import { useState } from "react";

import { type Cluster, post, type Step } from "../api";
import { int } from "../format";
import { Spinner } from "./ui";

export function Clusters({ id, steps, column, onApply }: { id: string; steps: Step[]; column: string; onApply: (step: Step) => void }) {
  const [threshold, setThreshold] = useState(85);
  const [off, setOff] = useState<Set<string>>(new Set());
  const [names, setNames] = useState<Record<string, string>>({});
  const query = useQuery({
    queryKey: ["clusters", id, steps, column, threshold],
    queryFn: () => post<{ groups: Cluster[] }>(`/api/datasets/${id}/clusters`, { steps, column, threshold }),
  });
  const groups = query.data?.groups ?? [];
  const chosen = groups.filter((g) => !off.has(g.canonical));

  const apply = () => {
    const mapping: Record<string, string> = {};
    for (const g of chosen) for (const v of g.values) mapping[v.value] = names[g.canonical] ?? g.canonical;
    onApply({ op: "map_values", params: { column, mapping } });
  };

  return (
    <div className="form">
      <label className="field">
        <span>Qué tan parecidos deben ser: {threshold === 100 ? "idénticos salvo mayúsculas y acentos" : `${threshold} %`}</span>
        <input type="range" min={65} max={100} value={threshold} onChange={(e) => setThreshold(Number(e.target.value))} />
      </label>
      {query.isLoading && <Spinner label="Buscando parecidos…" />}
      {query.error && <p className="error">{query.error.message}</p>}
      {query.data && !groups.length && <p className="muted">No hay valores parecidos con esta exigencia.</p>}
      <div className="cluster-list">
        {groups.map((g) => (
          <motion.div layout key={g.canonical} className={`cluster ${off.has(g.canonical) ? "off" : ""}`} initial={{ opacity: 0 }} animate={{ opacity: 1 }}>
            <input
              type="checkbox"
              aria-label={`Unir el grupo ${g.canonical}`}
              checked={!off.has(g.canonical)}
              onChange={() => setOff((s) => { const n = new Set(s); if (!n.delete(g.canonical)) n.add(g.canonical); return n; })}
            />
            <div className="cluster-values">
              {g.values.map((v) => (
                <span key={v.value}>
                  {v.value} <small>{int(v.count)}</small>
                </span>
              ))}
            </div>
            <ArrowRight size={16} />
            <input type="text" aria-label="Escribir como" value={names[g.canonical] ?? g.canonical} onChange={(e) => setNames((n) => ({ ...n, [g.canonical]: e.target.value }))} />
          </motion.div>
        ))}
      </div>
      <div className="modal-actions">
        <button className="btn primary" disabled={!chosen.length} onClick={apply}>
          Unificar {chosen.length} {chosen.length === 1 ? "grupo" : "grupos"}
        </button>
      </div>
    </div>
  );
}
