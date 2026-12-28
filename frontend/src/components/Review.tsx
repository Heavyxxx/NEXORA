import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { ArrowLeft, ArrowRight, Check, ChevronRight, CircleCheck, Download, Pencil, Table2, Undo2 } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useDeferredValue, useState } from "react";
import { useLocation, useNavigate, useSearchParams } from "react-router";

import { type Cell, type Issue, post, type Preview, type Step, type View } from "../api";
import { int, percent, plural } from "../format";
import { Editor } from "./DataGrid";
import { Spinner } from "./ui";

export const accept = (issue: Issue): Step => ({ op: "accept", params: { issue: issue.id, count: issue.affected, title: issue.title } });
const reopen = (issue: Issue): Step => ({ op: "accept", params: { issue: issue.id, count: -1, title: issue.title } });
const SEVERITY = { high: "Importante", medium: "Media", low: "Menor" } as const;

const shown = (v: Cell) => (v === null ? <span className="null">vacío</span> : typeof v === "string" ? v.replace(/^ +| +$/g, (s) => "·".repeat(s.length)) : String(v));

/** Las filas exactas que causan el hallazgo. */
function Affected({ id, steps, issue, onAll, onEdit }: { id: string; steps: Step[]; issue: Issue; onAll: () => void; onEdit?: (step: Step) => void }) {
  const [editing, setEditing] = useState("");
  const query = useQuery({
    queryKey: ["affected", id, steps, issue.id],
    queryFn: () => post<View>(`/api/datasets/${id}/view`, { steps, issue: issue.id, limit: 4 }),
  });
  const data = query.data;
  if (query.isLoading) return <Spinner />;
  if (!data?.rows.length) return null;
  const names = data.columns.map((c) => c.name);
  const own = issue.columns.length ? issue.columns.slice(0, 4) : names.slice(0, 5);
  // Una o dos columnas vecinas ayudan a reconocer el registro.
  const picked = [...new Set([...names.filter((n) => !own.includes(n)).slice(0, issue.columns.length ? 2 : 0), ...own])].sort((a, b) => names.indexOf(a) - names.indexOf(b));
  return (
    <section className="block">
      <div className="block-head">
        <h4>
          {plural(data.total, "fila afectada", "filas afectadas")}
        </h4>
        <button className="link" onClick={onAll}>
          <Table2 size={14} /> Ver todas en la tabla
        </button>
      </div>
      <div className="mini-table">
        <table>
          <thead>
            <tr>
              <th>Fila</th>
              {picked.map((n) => (
                <th key={n}>{n}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {data.rows.map((r) => (
              <tr key={r.id}>
                <td className="row-n">{r.id}</td>
                {picked.map((n) => {
                  const i = names.indexOf(n);
                  const wrong = r.bad.includes(i) && own.includes(n);
                  const key = `${r.id}:${n}`;
                  return (
                    <td key={n} className={wrong ? "bad" : ""}>
                      {editing === key ? (
                        <Editor
                          start={r.cells[i] === null ? "" : String(r.cells[i])}
                          onDone={(next) => {
                            setEditing("");
                            if (next !== null) onEdit?.({ op: "set_cell", params: { column: n, row: r.id, value: next } });
                          }}
                        />
                      ) : wrong && onEdit ? (
                        <button className="fix-cell" onClick={() => setEditing(key)} title="Escribir el dato correcto">
                          {shown(r.cells[i])}
                          <Pencil size={12} />
                        </button>
                      ) : (
                        shown(r.cells[i])
                      )}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function Summary({ preview, fetching, big }: { preview?: Preview; fetching: boolean; big: boolean }) {
  if (!preview) return <Spinner label="Calculando…" />;
  if (preview.error) return <p className="error">{preview.error}</p>;
  const facts = [
    preview.cells_changed > 0 && `cambian ${plural(preview.cells_changed, "celda", "celdas")}`,
    preview.rows_removed > 0 && `se eliminan ${plural(preview.rows_removed, "fila", "filas")}`,
    preview.columns_added.length > 0 && `columna nueva: ${preview.columns_added.join(", ")}`,
    preview.columns_removed.length > 0 && `se quita: ${preview.columns_removed.join(", ")}`,
  ].filter(Boolean);
  return (
    <motion.p className={`outcome ${fetching ? "stale" : ""}`} initial={{ opacity: 0 }} animate={{ opacity: 1 }}>
      <strong>
        {big ? "En la muestra: " : "Al aplicar: "}
        {facts.join(" · ") || "no cambiaría nada"}
      </strong>
      <span className="delta">
        {percent(preview.health_before)} % <ArrowRight size={14} /> <b>{percent(preview.health_after)} %</b>
      </span>
    </motion.p>
  );
}

function Examples({ preview }: { preview: Preview }) {
  if (!preview.examples.length && !preview.removed.length) return null;
  return (
    <section className="block">
      <h4>Antes y después</h4>
      <ul className="diffs">
        {preview.examples.slice(0, 5).map((e) => (
          <li key={`${e.row}-${e.column}`}>
            <small>
              fila {e.row} · {e.column}
            </small>
            <del>{shown(e.before)}</del>
            <ArrowRight size={13} />
            <ins>{shown(e.after)}</ins>
          </li>
        ))}
        {preview.removed.slice(0, 3).map((r) => (
          <li key={r.row}>
            <small>se elimina la fila {r.row}</small>
            <del>{r.cells.filter((c) => c !== null).slice(0, 4).join(" · ") || "(sin datos)"}</del>
          </li>
        ))}
      </ul>
    </section>
  );
}

type DetailProps = {
  id: string; steps: Step[]; issue: Issue; kept: boolean; big: boolean;
  onApply: (steps: Step[]) => void; onEdit: (step: Step) => void; onRows: (issue: Issue) => void; onClusters: (column: string) => void; onColumn: (column: string) => void;
};

function Detail({ id, steps, issue, kept, big, onApply, onEdit, onRows, onClusters, onColumn }: DetailProps) {
  const [picked, setPicked] = useState<number | null>(issue.recommended && issue.choices.length ? 0 : null);
  const [text, setText] = useState("");
  const typed = useDeferredValue(text);
  const choice = picked === null ? undefined : issue.choices[picked];
  const ready = choice && (!choice.input || typed.trim());
  const add = ready
    ? choice.steps.map((s, i) => (choice.input && i === choice.steps.length - 1 ? { ...s, params: { ...s.params, [choice.input]: typed.trim() } } : s))
    : [];
  const preview = useQuery({
    queryKey: ["preview", id, steps, add],
    queryFn: () => post<Preview>(`/api/datasets/${id}/preview`, { steps, add }),
    enabled: add.length > 0,
    placeholderData: keepPreviousData,
  });

  return (
    <motion.article className="detail" initial={{ opacity: 0, x: 14 }} animate={{ opacity: 1, x: 0 }} transition={{ duration: 0.3, ease: [0.22, 1, 0.36, 1] }}>
      <header>
        <p className={`tag ${issue.severity}`}>
          {issue.kind === "suggestion" ? "Mejora opcional" : SEVERITY[issue.severity]} · {issue.category}
        </p>
        <h2>{issue.title}</h2>
        <p className="muted">{issue.detail}</p>
      </header>

      {kept ? (
        <div className="block">
          <p className="kept-note">
            <Check size={16} /> Usted decidió dejarlo así. Queda anotado en el historial y en el reporte.
          </p>
          <div>
            <button className="btn" onClick={() => onApply([reopen(issue)])}>
              <Undo2 size={15} /> Volver a revisarlo
            </button>
          </div>
        </div>
      ) : (
        <>
          <section className="block">
            <h4>Elija cómo resolverlo</h4>
            <div className="options" role="radiogroup">
              {issue.choices.map((c, i) => (
                <label key={c.label} className={picked === i ? "on" : ""} title={c.hint}>
                  <input type="radio" name="choice" checked={picked === i} onChange={() => setPicked(i)} />
                  {c.label}
                  {i === 0 && issue.recommended && <em>recomendada</em>}
                </label>
              ))}
            </div>
          </section>

          <section className="decide">
            <div className="decide-text">
              <p className="muted">{choice ? choice.hint : issue.choices.length ? "Al elegir una opción verá aquí qué pasaría, antes de aplicarla." : "Corrija la celda marcada o déjela como está."}</p>
              {choice?.input && <input type="text" autoFocus className="value" value={text} onChange={(e) => setText(e.target.value)} placeholder={choice.placeholder} aria-label="Valor" />}
              {add.length > 0 && <Summary preview={preview.data} fetching={preview.isFetching} big={big} />}
            </div>
            <div className="detail-actions">
              <button className="btn primary" disabled={!add.length || text !== typed || preview.isFetching || Boolean(preview.data?.error)} onClick={() => onApply(add)}>
                <Check size={16} /> Aplicar
              </button>
              <button className="btn" onClick={() => onApply([accept(issue)])} title="No cambia sus datos; queda registrado que usted lo revisó">
                Dejar como está
              </button>
            </div>
          </section>

          <div className="extra-actions">
            {issue.action === "clusters" && (
              <button className="link" onClick={() => onClusters(issue.columns[0])}>
                Elegir uno por uno
              </button>
            )}
            {issue.columns.length === 1 && (
              <button className="link" onClick={() => onColumn(issue.columns[0])}>
                Más herramientas para «{issue.columns[0]}»
              </button>
            )}
          </div>
        </>
      )}

      {issue.kind === "problem" && <Affected id={id} steps={steps} issue={issue} onAll={() => onRows(issue)} onEdit={big ? undefined : onEdit} />}
      {!kept && add.length > 0 && preview.data && !preview.data.error && <Examples preview={preview.data} />}
    </motion.article>
  );
}

type Props = Omit<DetailProps, "issue" | "kept" | "onEdit"> & { view: View; narrow: boolean; onDownload: () => void };

export function Review({ view, narrow, onDownload, ...rest }: Props) {
  const [picked, setPicked] = useState("");
  // En el teléfono el hallazgo abierto va en la dirección: así el botón «atrás» regresa a la lista.
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const { state } = useLocation();
  const opened = params.get("ver");
  const close = () => ((state as { detail?: boolean } | null)?.detail ? navigate(-1) : setParams({}, { replace: true }));
  const problems = view.issues.filter((i) => i.kind === "problem");
  const ideas = view.issues.filter((i) => i.kind === "suggestion");
  const all = [...problems, ...ideas, ...view.accepted];
  const current = all.find((i) => i.id === picked) ?? problems[0];
  const shownOnPhone = all.find((i) => i.id === opened);
  const empties = problems.filter((i) => i.id.startsWith("nulls:"));
  const groups = [
    { title: "Por resolver", items: problems },
    { title: "Mejoras opcionales", items: ideas },
    { title: "Dejado como está", items: view.accepted },
  ].filter((g) => g.items.length);

  const done = (
        <motion.div className="detail done" initial={{ opacity: 0, scale: 0.97 }} animate={{ opacity: 1, scale: 1 }}>
          <CircleCheck size={48} />
          <h2>Todo revisado: 100 %</h2>
          <p className="muted">Cada hallazgo quedó corregido o aceptado por usted. Ya puede llevar el archivo a su herramienta de análisis.</p>
          <button className="btn primary big" onClick={onDownload}>
            <Download size={18} /> Descargar datos limpios
          </button>
        </motion.div>
  );

  return (
    <div className="desk">
      <nav className="findings" aria-label="Hallazgos">
        {groups.map((g) => (
          <section key={g.title}>
            <h3>
              {g.title} <b>{g.items.length}</b>
            </h3>
            <ul>
              <AnimatePresence initial={false}>
                {g.items.map((i) => (
                  <motion.li layout key={i.id} initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0, x: -30 }}>
                    <button
                      className={`${!narrow && current?.id === i.id ? "on" : ""} ${view.accepted.includes(i) ? "kept" : i.severity}`}
                      onClick={() => {
                        setPicked(i.id);
                        if (narrow) setParams({ ver: i.id }, { state: { detail: true } });
                      }}
                      aria-current={!narrow && current?.id === i.id}
                    >
                      <span>{i.title}</span>
                      {i.kind === "problem" && <small>{int(i.affected)}</small>}
                      {narrow && <ChevronRight size={16} />}
                    </button>
                  </motion.li>
                ))}
              </AnimatePresence>
            </ul>
          </section>
        ))}
        {empties.length > 1 && (
          <button className="btn small" onClick={() => rest.onApply(empties.map(accept))}>
            Dejar vacías las {empties.length} columnas con huecos
          </button>
        )}
      </nav>

      {narrow ? (
        <>
          {!problems.length && done}
          <AnimatePresence>
            {shownOnPhone && (
              <motion.div key="detail" className="detail-screen" initial={{ x: "100%" }} animate={{ x: 0 }} exit={{ x: "100%" }} transition={{ type: "spring", damping: 34, stiffness: 330 }}>
                <button className="back" onClick={close}>
                  <ArrowLeft size={18} /> Hallazgos
                </button>
                <Detail
                  key={shownOnPhone.id}
                  issue={shownOnPhone}
                  kept={view.accepted.includes(shownOnPhone)}
                  {...rest}
                  onApply={(steps) => {
                    rest.onApply(steps);
                    close();
                  }}
                  onEdit={(step) => rest.onApply([step])}
                  onRows={(issue) => {
                    close();
                    rest.onRows(issue);
                  }}
                />
              </motion.div>
            )}
          </AnimatePresence>
        </>
      ) : current ? (
        <Detail key={current.id} issue={current} kept={view.accepted.includes(current)} {...rest} onEdit={(step) => rest.onApply([step])} />
      ) : (
        done
      )}
    </div>
  );
}
