import { Braces, ChevronDown, Code, Database, Download, FileSpreadsheet, FileText, type LucideIcon, Package, Table } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useState } from "react";

import { type BigSummary, download, type Step } from "../api";
import { int } from "../format";
import { useToast } from "./ui";

type Item = { format: string; title: string; text: string; icon: LucideIcon };
const MAIN: Item[] = [
  { format: "xlsx", title: "Excel", text: "Para abrir y revisar", icon: FileSpreadsheet },
  { format: "csv", title: "CSV", text: "Funciona en todos lados", icon: Table },
];
const MORE: Item[] = [
  { format: "parquet", title: "Parquet", text: "Para análisis de datos", icon: Database },
  { format: "json", title: "JSON", text: "Para aplicaciones", icon: Braces },
  { format: "jsonl", title: "JSON Lines", text: "Un registro por línea", icon: Braces },
  { format: "tsv", title: "TSV", text: "Separado por tabuladores", icon: Table },
  { format: "feather", title: "Feather", text: "Para Python y R", icon: Database },
  { format: "sqlite", title: "SQLite", text: "Base de datos SQL", icon: Database },
];
const DOCS: Item[] = [
  { format: "report", title: "Reporte", text: "Antes y después", icon: FileText },
  { format: "changes", title: "Bitácora", text: "Celda por celda", icon: Table },
  { format: "dictionary", title: "Diccionario", text: "Qué hay en cada columna", icon: FileText },
  { format: "script", title: "Script Python", text: "Para repetirlo", icon: Code },
  { format: "zip", title: "Todo junto", text: "Datos y documentos", icon: Package },
];
const BIG = ["csv", "tsv", "parquet", "script"];
const EASE = [0.22, 1, 0.36, 1] as const;

function Progress({ done }: { done: boolean }) {
  return (
    <svg className="dl" viewBox="0 0 96 96" aria-hidden>
      <circle cx="48" cy="48" r="42" className="dl-track" />
      {done ? (
        <>
          <motion.circle cx="48" cy="48" r="42" className="dl-ring" initial={{ pathLength: 0 }} animate={{ pathLength: 1 }} transition={{ duration: 0.5, ease: EASE }} />
          <motion.path d="M31 50l12 12 23-26" className="dl-ring" initial={{ pathLength: 0, opacity: 0 }} animate={{ pathLength: 1, opacity: 1 }} transition={{ delay: 0.35, duration: 0.4, ease: EASE }} />
        </>
      ) : (
        <>
          <circle cx="48" cy="48" r="42" className="dl-ring dl-spin" pathLength="1" />
          <path d="M48 28v30M36 47l12 12 12-12" className="dl-ring dl-arrow" />
          <path d="M34 69h28" className="dl-ring" />
        </>
      )}
    </svg>
  );
}

type Props = { id: string; steps: Step[]; big?: boolean; name: string; onName: (name: string) => void; onClose: () => void };

export function ExportDialog({ id, steps, big, name, onName, onClose }: Props) {
  const toast = useToast();
  const [format, setFormat] = useState(big ? "csv" : "xlsx");
  const [more, setMore] = useState(false);
  const [nulls, setNulls] = useState("");
  const [safe, setSafe] = useState(false);
  const [state, setState] = useState<{ phase: "idle" | "working" | "done"; file?: string }>({ phase: "idle" });
  const [summary, setSummary] = useState<BigSummary | null>(null);
  const offered = (list: Item[]) => (big ? list.filter((e) => BIG.includes(e.format)) : list);

  const run = async () => {
    setState({ phase: "working" });
    setSummary(null);
    try {
      // Un mínimo de tiempo para que la animación no sea un parpadeo.
      const [file] = await Promise.all([download(id, steps, { format, safe, name, nulls }, setSummary), new Promise((r) => setTimeout(r, 900))]);
      setState({ phase: "done", file });
    } catch (e) {
      toast((e as Error).message, "error");
      setState({ phase: "idle" });
    }
  };

  const tiles = (list: Item[]) => (
    <div className="export-grid">
      {offered(list).map((e) => (
        <button key={e.format} type="button" className={`export ${format === e.format ? "on" : ""}`} aria-pressed={format === e.format} onClick={() => setFormat(e.format)}>
          <e.icon size={20} />
          <strong>{e.title}</strong>
          <span>{e.text}</span>
        </button>
      ))}
    </div>
  );

  return (
    <AnimatePresence mode="wait" initial={false}>
      {state.phase === "idle" ? (
        <motion.form key="form" className="form" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onSubmit={(e) => { e.preventDefault(); void run(); }}>
          <label className="field">
            <span>Nombre del archivo</span>
            <input type="text" value={name} maxLength={120} onChange={(e) => onName(e.target.value)} />
          </label>
          {tiles(MAIN)}
          <button type="button" className="link" onClick={() => setMore(!more)} aria-expanded={more}>
            Más formatos y documentos <ChevronDown size={14} style={{ transform: more ? "rotate(180deg)" : "none" }} />
          </button>
          {more && (
            <motion.div className="form" initial={{ opacity: 0, height: 0 }} animate={{ opacity: 1, height: "auto" }}>
              {tiles(MORE)}
              <h4>Documentos de su limpieza</h4>
              {tiles(DOCS)}
            </motion.div>
          )}
          {["xlsx", "csv", "tsv"].includes(format) && (
            <label className="field">
              <span>Las celdas vacías (null) se escriben como</span>
              <select value={nulls} onChange={(e) => setNulls(e.target.value)}>
                <option value="">Celda vacía (recomendado)</option>
                <option value="NULL">NULL</option>
                <option value="NA">NA</option>
                <option value="NaN">NaN</option>
              </select>
            </label>
          )}
          {(format === "csv" || format === "tsv") && (
            <label className="toggle">
              <input type="checkbox" checked={safe} onChange={(e) => setSafe(e.target.checked)} />
              <span className="track" />
              Proteger contra fórmulas si los datos vienen de terceros
            </label>
          )}
          {big && <p className="hint">Archivo grande: se limpia completo al descargar y puede tardar varios minutos.</p>}
          <button className="btn primary big" type="submit">
            <Download size={18} /> Descargar
          </button>
        </motion.form>
      ) : (
        <motion.div key="progress" className="dl-box" role="status" initial={{ opacity: 0, scale: 0.96 }} animate={{ opacity: 1, scale: 1 }} exit={{ opacity: 0 }}>
          <Progress done={state.phase === "done"} />
          <h3>{state.phase === "done" ? "Descarga lista" : "Preparando su archivo…"}</h3>
          {state.phase === "done" && (
            <>
              <p>
                <strong>{state.file}</strong>
                <br />
                <span className="muted">Búsquelo en su carpeta de Descargas.</span>
              </p>
              {summary && (
                <p className="hint">
                  Archivo completo verificado: {int(summary.rows_in)} filas leídas, {int(summary.rows_out)} escritas, {int(summary.changed)} celdas modificadas, {int(summary.emptied)} valores
                  vaciados, {int(summary.duplicates_removed)} repetidas eliminadas.
                </p>
              )}
              {summary?.warnings.map((w) => <p key={w} className="error">{w}</p>)}
              <div className="row-actions">
                <button className="btn" onClick={() => setState({ phase: "idle" })}>
                  Descargar otro
                </button>
                <button className="btn primary" onClick={onClose}>
                  Cerrar
                </button>
              </div>
            </>
          )}
        </motion.div>
      )}
    </AnimatePresence>
  );
}
