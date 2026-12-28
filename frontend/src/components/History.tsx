import { FileUp, Save, TriangleAlert, Undo2, X } from "lucide-react";
import { useRef } from "react";

import type { LogEntry, Step } from "../api";
import { parseRecipe, plural } from "../format";
import { useToast } from "./ui";

export function History({ log, steps, onSteps, onSaveRecipe }: { log: LogEntry[]; steps: Step[]; onSteps: (steps: Step[]) => void; onSaveRecipe: () => void }) {
  const file = useRef<HTMLInputElement>(null);
  const toast = useToast();
  return (
    <div>
      <div className="row-actions">
        <button className="btn small" disabled={!steps.length} onClick={onSaveRecipe}>
          <Save size={14} /> Guardar receta
        </button>
        <button className="btn small" onClick={() => file.current?.click()}>
          <FileUp size={14} /> Usar receta
        </button>
        {steps.length > 0 && (
          <button className="link" onClick={() => onSteps([])}>
            <Undo2 size={13} /> Volver al original
          </button>
        )}
        <input
          ref={file}
          type="file"
          accept=".json"
          hidden
          onChange={async (e) => {
            const chosen = e.target.files?.[0];
            e.target.value = "";
            if (!chosen) return;
            try {
              onSteps([...steps, ...parseRecipe(await chosen.text())]);
              toast("Receta aplicada");
            } catch (error) {
              toast((error as Error).message, "error");
            }
          }}
        />
      </div>
      {!steps.length && <p className="muted">Aún no hay cambios. La receta sirve para repetir la misma limpieza en otro archivo.</p>}
      <ul className="timeline">
        {steps.map((step, i) => {
          const entry = log[i];
          return (
            <li key={i + JSON.stringify(step)} className={entry?.error ? "failed" : ""}>
              <div>
                <strong>{entry?.description ?? "Pendiente"}</strong>
                {entry?.error ? (
                  <span className="error">
                    <TriangleAlert size={13} /> {entry.error}
                  </span>
                ) : (
                  entry && (
                    <span>
                      {[
                        entry.cells_changed && plural(entry.cells_changed, "celda", "celdas"),
                        entry.rows_removed > 0 && `${plural(entry.rows_removed, "fila", "filas")} menos`,
                        entry.columns_added && plural(entry.columns_added, "columna nueva", "columnas nuevas"),
                        entry.columns_removed && `${plural(entry.columns_removed, "columna", "columnas")} menos`,
                      ]
                        .filter(Boolean)
                        .join(" · ") || "sin cambios en los datos"}
                    </span>
                  )
                )}
                {entry?.notes.map((n) => <small key={n}>{n}</small>)}
              </div>
              <button className="icon-btn" aria-label="Quitar paso" onClick={() => onSteps(steps.filter((_, j) => j !== i))}>
                <X size={14} />
              </button>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
