import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronLeft, ChevronRight, Download, Ellipsis, History as HistoryIcon, Pencil, Redo2, Search, ShieldAlert, SlidersHorizontal, Undo2, X } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useBlocker, useLocation, useNavigate, useParams } from "react-router";

import { type Dataset, download, get, type Health, type Operation, post, type Step, type View } from "../api";
import { int, plural } from "../format";
import { useNarrow } from "../useNarrow";
import { useStored } from "../useStored";
import { ICONS, type Screen, VIEWS } from "../views";
import { Lockup, Mark } from "./Brand";
import { Clusters } from "./Clusters";
import { ColumnPanel } from "./ColumnPanel";
import { Columns } from "./Columns";
import { DataGrid } from "./DataGrid";
import { ReadDialog, ToolSearch } from "./Dialogs";
import { ExportDialog } from "./ExportDialog";
import { Explore } from "./Explore";
import { History } from "./History";
import { LeaveDialog } from "./LeaveDialog";
import { MoreMenu } from "./MoreMenu";
import { OperationForm } from "./OperationForm";
import { Overview } from "./Overview";
import { Records } from "./Records";
import { Review } from "./Review";
import { TabBar } from "./TabBar";
import { Loading, Modal, useToast } from "./ui";

const PAGE = 100;
type Dialog = { type: "tool"; op: Operation; column?: string } | { type: "clusters"; column: string } | { type: "export" | "read" | "search" | "history" } | null;

function useHistory(key: string) {
  const [history, setHistory] = useState<{ past: Step[][]; now: Step[]; future: Step[][] }>(() => {
    let now: Step[] = [];
    try {
      now = JSON.parse(localStorage.getItem(key) ?? "[]") as Step[];
    } catch {
      /* receta guardada ilegible: se empieza de cero */
    }
    return { past: [], now, future: [] };
  });
  useEffect(() => localStorage.setItem(key, JSON.stringify(history.now)), [key, history.now]);
  return {
    steps: history.now,
    canUndo: history.past.length > 0,
    canRedo: history.future.length > 0,
    set: useCallback((next: Step[]) => setHistory((h) => ({ past: [...h.past.slice(-50), h.now], now: next, future: [] })), []),
    reset: useCallback(() => setHistory({ past: [], now: [], future: [] }), []),
    undo: useCallback(() => setHistory((h) => (h.past.length ? { past: h.past.slice(0, -1), now: h.past[h.past.length - 1], future: [h.now, ...h.future] } : h)), []),
    redo: useCallback(() => setHistory((h) => (h.future.length ? { past: [...h.past, h.now], now: h.future[0], future: h.future.slice(1) } : h)), []),
  };
}

export function Workspace() {
  const { id = "" } = useParams();
  return <Workbench key={id} id={id} />;
}

function Workbench({ id }: { id: string }) {
  const toast = useToast();
  const client = useQueryClient();
  const { steps, set, reset, undo, redo, canUndo, canRedo } = useHistory(`nexora.steps.${id}`);
  const [dialog, setDialog] = useState<Dialog>(null);
  const [column, setColumn] = useState<string | null>(null);
  const [screen, setScreen] = useState<Screen>("review");
  const [chosenName, setName] = useStored<string | null>(`nexora.name.${id}`, null);
  const narrow = useNarrow();
  const [more, setMore] = useState(false);
  const [focus, setFocus] = useState<{ offset: number; row: number } | null>(null);
  const [only, setOnly] = useState<"all" | "changed" | "missing" | "pending">("all");
  const [issue, setIssue] = useState<{ id: string; title: string } | null>(null);
  const [sort, setSort] = useState<{ column: string; desc: boolean } | null>(null);
  const [search, setSearch] = useState("");
  const [needle, setNeedle] = useState("");
  const [offset, setOffset] = useState(0);
  const [cleaning, setCleaning] = useState(false);

  useEffect(() => {
    const timer = setTimeout(() => {
      setNeedle(search);
      setOffset(0);
    }, 300);
    return () => clearTimeout(timer);
  }, [search]);

  const dataset = useQuery({ queryKey: ["dataset", id], queryFn: () => get<Dataset>(`/api/datasets/${id}`) });
  const catalog = useQuery({ queryKey: ["catalog"], queryFn: () => get<Operation[]>("/api/catalog"), staleTime: Infinity });
  const query = useQuery({
    queryKey: ["view", id, steps, offset, needle, only, issue?.id, sort],
    queryFn: () => post<View>(`/api/datasets/${id}/view`, { steps, offset, limit: PAGE, search: needle, only, issue: issue?.id ?? "", sort: sort?.column ?? "", desc: sort?.desc ?? false }),
    placeholderData: keepPreviousData,
  });
  const view = query.data;
  // Corregir una celda se hace sobre la tabla, no desde el menú.
  const operations = (catalog.data ?? []).filter((o) => !["set_cell", "drop_rows", "map_values", "accept", "fix_values"].includes(o.op));

  const change = useCallback(
    (next: Step[]) => {
      set(next);
      setOffset(0);
      setDialog(null);
    },
    [set],
  );
  const add = useCallback((more: Step[]) => change([...steps, ...more]), [change, steps]);

  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (!(e.ctrlKey || e.metaKey)) return;
      const k = e.key.toLowerCase();
      if (k === "k") {
        e.preventDefault();
        setDialog({ type: "search" });
        return;
      }
      if ((e.target as HTMLElement).closest("input, textarea, select")) return;
      if (k === "z" && !e.shiftKey) {
        e.preventDefault();
        undo();
      } else if (k === "y" || (k === "z" && e.shiftKey)) {
        e.preventDefault();
        redo();
      }
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [undo, redo]);

  // Un valor escrito a mano que no encaja con la columna se avisa y se retira.
  useEffect(() => {
    const at = (view?.log.length ?? 0) - 1;
    const last = view?.log[at];
    if (query.isPlaceholderData || !last?.error || !["set_cell", "rename", "missing_flag"].includes(last.op)) return;
    toast(last.error, "error");
    set(steps.filter((_, i) => i !== at));
  }, [view, query.isPlaceholderData, steps, set, toast]);

  // Lo que se escribe a mano se revisa al momento: si quedó mal, se dice en ese instante.
  const warned = useRef("");
  useEffect(() => {
    const key = JSON.stringify(steps);
    if (!view?.notice || query.isPlaceholderData || warned.current === key) return;
    warned.current = key;
    toast(`Revise esa celda: ${view.notice}`, "error");
  }, [view, query.isPlaceholderData, steps, toast]);

  // Si una columna se renombra o elimina, su panel se cierra solo.
  const openColumn = column && view?.columns.some((c) => c.name === column) ? column : null;

  const autoClean = async () => {
    setCleaning(true);
    try {
      const result = await post<{ steps: Step[] }>(`/api/datasets/${id}/auto`, { steps });
      if (result.steps.length) {
        add(result.steps);
        toast(`Listo: ${plural(result.steps.length, "corrección aplicada", "correcciones aplicadas")}. Puede verlas en «Historial».`);
      } else toast("No quedan correcciones automáticas. Revise las sugerencias restantes.");
    } catch (e) {
      toast((e as Error).message, "error");
    }
    setCleaning(false);
  };

  // Al llegar con un archivo nuevo, se limpia automáticamente una sola vez.
  const { state: arrival, pathname } = useLocation();
  const navigate = useNavigate();
  const started = useRef(false);
  const autoRef = useRef(autoClean);
  useEffect(() => {
    autoRef.current = autoClean;
  });
  const fresh = Boolean((arrival as { fresh?: boolean } | null)?.fresh);
  useEffect(() => {
    if (!fresh || started.current || !view) return;
    started.current = true;
    navigate(pathname, { replace: true, state: null });
    if (!steps.length) void autoRef.current();
  }, [fresh, view, steps.length, navigate, pathname]);

  const closeMore = useCallback(() => setMore(false), []);
  const ready = Boolean(view && dataset.data);
  const blocker = useBlocker(useCallback(({ nextLocation }: { nextLocation: { pathname: string } }) => ready && nextLocation.pathname === "/", [ready]));
  const health = useQuery({ queryKey: ["health"], queryFn: () => get<Health>("/api/health"), staleTime: Infinity });
  const [mobileTable, setMobileTable] = useState(false);

  if (dataset.error || (query.error && !view)) {
    return (
      <div className="fail">
        <Mark size={56} />
        <h2>{(dataset.error ?? query.error)!.message}</h2>
        <Link className="btn primary" to="/">
          Volver al inicio
        </Link>
      </div>
    );
  }
  if (!view || !dataset.data) return <div className="fail"><Loading label="Analizando sus datos…" /></div>;

  const big = Boolean(dataset.data.big);
  const name = chosenName ?? `${dataset.data.filename.replace(/\.[^.]+$/, "")}_limpio`;
  const pending = view.issues.filter((i) => i.kind === "problem").length;
  const rename = (column: string, next: string) => add([{ op: "rename", params: { column, new_name: next } }]);
  const save = (format: string) => download(id, steps, { format, name: chosenName ?? "" }).catch((e: Error) => toast(e.message, "error"));
  const sortBy = (column: string) => {
    // ascendente → descendente → orden original
    setSort(sort?.column !== column ? { column, desc: false } : sort.desc ? null : { column, desc: true });
    setOffset(0);
  };
  const showRows = (found: { id: string; title: string }) => {
    setIssue({ id: found.id, title: found.title });
    setOnly("all");
    setSearch("");
    setOffset(0);
    setScreen("table");
  };

  const goTo = (next: Screen) => {
    setFocus(null);
    setScreen(next);
    setMore(false);
    window.scrollTo({ top: 0 });
  };
  // Un toque en el tapiz lleva a esas mismas filas en la tabla.
  const showSegment = (segment: number) => {
    setIssue(null);
    setOnly("all");
    setSearch("");
    setSort(null);
    const at = view.tapestry.starts[segment];
    const page = Math.floor(at / PAGE) * PAGE;
    setOffset(page);
    setFocus({ offset: page, row: at - page });
    setMore(false);
    setScreen("table");
    window.scrollTo({ top: 0 });
  };

  return (
    <div className={`workspace ${narrow ? "phone" : ""}`}>
      <header className="dock">
        <div className="identity">
          <Link to="/" aria-label="Inicio" className="brand">
            {narrow ? <Mark size={28} /> : <Lockup size={27} />}
          </Link>
          <label className="rename" title="Nombre con el que se descargará">
            <input type="text" value={name} size={Math.min(30, Math.max(10, name.length))} maxLength={120} onChange={(e) => setName(e.target.value)} onBlur={() => !name.trim() && setName(null)} aria-label="Nombre del archivo limpio" />
            <Pencil size={13} />
          </label>
        </div>

        {!narrow && (
          <nav className="views" aria-label="Vistas">
            {(Object.keys(VIEWS) as Screen[]).map((key) => {
              const Icon = ICONS[key];
              return (
                <button key={key} role="tab" aria-selected={screen === key} onClick={() => goTo(key)}>
                  <Icon size={16} />
                  {VIEWS[key]}
                  {key === "review" && pending > 0 && <b>{pending}</b>}
                  {screen === key && <motion.i layoutId="view-mark" transition={{ type: "spring", damping: 32, stiffness: 340 }} />}
                </button>
              );
            })}
          </nav>
        )}

        <div className="actions">
          <button className="icon-btn" disabled={!canUndo} onClick={undo} title="Deshacer (Ctrl+Z)" aria-label="Deshacer">
            <Undo2 size={17} />
          </button>
          {!narrow && (
            <>
              <button className="icon-btn" disabled={!canRedo} onClick={redo} title="Rehacer (Ctrl+Y)" aria-label="Rehacer">
                <Redo2 size={17} />
              </button>
              <button className="tool" onClick={() => setDialog({ type: "search" })} title="Herramientas (Ctrl+K)" aria-label="Herramientas">
                <SlidersHorizontal size={16} /> <span>Herramientas</span>
              </button>
              <button className="tool" onClick={() => setDialog({ type: "history" })} title="Historial de cambios" aria-label="Historial">
                <HistoryIcon size={16} /> <span>Historial</span>
                {steps.length > 0 && <small>{steps.length}</small>}
              </button>
              <button className="icon-btn" onClick={() => setMore(!more)} aria-expanded={more} aria-label="Más opciones" title="Más opciones">
                <Ellipsis size={19} />
              </button>
            </>
          )}
          <button className="btn primary download" onClick={() => setDialog({ type: "export" })} aria-label="Descargar">
            <Download size={16} /> <span>Descargar</span>
          </button>
        </div>
      </header>

      <MoreMenu
        open={more}
        sheet={narrow}
        onClose={closeMore}
        onTools={() => setDialog({ type: "search" })}
        onHistory={() => setDialog({ type: "history" })}
        onRead={() => setDialog({ type: "read" })}
        onHome={() => navigate("/")}
      />

      {big && (
        <p className="notice">
          <ShieldAlert size={18} />
          Archivo grande: el porcentaje, los hallazgos y las gráficas salen de una muestra de sus {int(dataset.data.total_rows ?? 0)} filas. El archivo completo se limpia y verifica al descargar.
        </p>
      )}

      {query.error && <p className="error center">{query.error.message}</p>}
      <motion.main key={screen} className={`screen ${screen}`} initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.35, ease: [0.22, 1, 0.36, 1] }}>
        {screen === "review" && (
          <Overview
            view={view}
            touch={narrow}
            big={big}
            cleaning={cleaning}
            canSave={steps.length > 0}
            onClean={autoClean}
            onChanges={() => save("changes")}
            onPick={showSegment}
            onColumn={setColumn}
          />
        )}
        {screen === "review" && (
          <Review
            view={view}
            narrow={narrow}
            big={big}
            id={id}
            steps={steps}
            onApply={add}
            onRows={showRows}
            onClusters={(c) => setDialog({ type: "clusters", column: c })}
            onColumn={setColumn}
            onDownload={() => setDialog({ type: "export" })}
          />
        )}

        {screen === "explore" && <Explore id={id} steps={steps} onOpen={setColumn} />}

        {screen === "table" && (
          <section className={`table-card ${narrow && !mobileTable ? "as-records" : ""}`}>
            <div className="table-head">
              <div className="filters">
                {([["all", "Todo"], ["pending", "Con pendientes"], ["changed", "Lo que cambió"], ["missing", "Con vacíos"]] as const).map(([key, label]) => (
                  <button key={key} className={`chip ${only === key ? "on" : ""}`} onClick={() => { setOnly(key); setIssue(null); setOffset(0); }}>
                    {label}
                  </button>
                ))}
                {issue && (
                  <button className="chip issue-chip" onClick={() => { setIssue(null); setOffset(0); }} title="Quitar este filtro">
                    Solo: {issue.title} <X size={13} />
                  </button>
                )}
              </div>
              <label className="search-box">
                <Search size={15} />
                <input type="text" value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Buscar en los datos" aria-label="Buscar en los datos" />
              </label>
            </div>
            <p className="hint">
              Lo marcado en ámbar tiene algo pendiente. {narrow ? "Toque" : "Clic en"} el nombre de una columna para cambiarlo.{big ? "" : ` ${narrow ? "Toque dos veces" : "Doble clic en"} una celda para corregirla; si la borra, queda vacía (null).`}
            </p>
            <div className={`loading-bar ${query.isFetching ? "on" : ""}`} />
            {narrow && (
              <button className="link view-as" onClick={() => setMobileTable(!mobileTable)}>
                {mobileTable ? "Ver como fichas" : "Ver como tabla"}
              </button>
            )}
            {narrow && !mobileTable ? (
              <Records view={view} locked={big} onSteps={add} focus={focus && focus.offset === offset && !query.isPlaceholderData ? focus.row : null} />
            ) : (
              <DataGrid
                focus={focus && focus.offset === offset && !query.isPlaceholderData ? focus.row : null}
                view={view}
                sort={sort}
                onSort={sortBy}
                selected={openColumn}
                onColumn={(c) => setColumn(c.name)}
                onRename={rename}
                onEdit={big ? undefined : (row, column, value) => add([{ op: "set_cell", params: { column, row, value } }])}
                onDeleteRow={
                  big
                    ? undefined
                    : (row) => {
                        add([{ op: "drop_rows", params: { rows: String(row) } }]);
                        toast(`Fila ${row} eliminada. Puede deshacer.`);
                      }
                }
              />
            )}
            <footer className="pager">
              <span>
                {int(view.total ? offset + 1 : 0)}–{int(Math.min(offset + PAGE, view.total))} de {int(view.total)} filas
                <em>Lo resaltado cambió: pase el cursor para ver el valor anterior.</em>
              </span>
              <button className="icon-btn" disabled={!offset} onClick={() => setOffset(Math.max(0, offset - PAGE))} aria-label="Página anterior">
                <ChevronLeft size={17} />
              </button>
              <button className="icon-btn" disabled={offset + PAGE >= view.total} onClick={() => setOffset(offset + PAGE)} aria-label="Página siguiente">
                <ChevronRight size={17} />
              </button>
            </footer>
          </section>
        )}

        {screen === "columns" && <Columns columns={view.columns} rows={view.stats.rows} onStep={(s) => add([s])} onOpen={setColumn} onDictionary={() => save("dictionary")} />}
      </motion.main>

      <AnimatePresence>
        {openColumn && (
          <ColumnPanel
            key={openColumn}
            id={id}
            steps={steps}
            column={openColumn}
            operations={operations}
            onClose={() => setColumn(null)}
            onTool={(op) => setDialog({ type: "tool", op, column: openColumn })}
            onClusters={() => setDialog({ type: "clusters", column: openColumn })}
          />
        )}
      </AnimatePresence>

      {narrow && <TabBar screen={screen} pending={pending} menu={more} onScreen={goTo} onMenu={() => setMore(!more)} />}

      <LeaveDialog
        open={blocker.state === "blocked"}
        hours={health.data?.ttl_hours}
        changes={steps.length}
        onStay={() => blocker.reset?.()}
        onLeave={() => blocker.proceed?.()}
        onDownload={() => {
          blocker.reset?.();
          setDialog({ type: "export" });
        }}
      />

      <Modal open={dialog?.type === "tool"} onClose={() => setDialog(null)} title={dialog?.type === "tool" ? dialog.op.label : ""} subtitle={dialog?.type === "tool" ? dialog.op.hint : ""}>
        {dialog?.type === "tool" && <OperationForm key={dialog.op.op} operation={dialog.op} columns={view.columns} preset={dialog.column} onApply={(s) => add([s])} />}
      </Modal>
      <Modal open={dialog?.type === "clusters"} onClose={() => setDialog(null)} wide title="Unir valores parecidos" subtitle={dialog?.type === "clusters" ? `Columna «${dialog.column}». Desmarque lo que no deba unirse.` : ""}>
        {dialog?.type === "clusters" && <Clusters id={id} steps={steps} column={dialog.column} onApply={(s) => add([s])} />}
      </Modal>
      <Modal open={dialog?.type === "export"} onClose={() => setDialog(null)} title="Descargar datos limpios" subtitle={`${int(view.stats.rows)} filas · ${view.stats.columns} columnas`}>
        <ExportDialog id={id} steps={steps} big={big} name={name} onName={setName} onClose={() => setDialog(null)} />
      </Modal>
      <Modal open={dialog?.type === "history"} onClose={() => setDialog(null)} title="Historial de cambios" subtitle="Puede quitar cualquier paso.">
        <History log={view.log} steps={steps} onSteps={(s) => { set(s); setOffset(0); }} onSaveRecipe={() => save("recipe")} />
      </Modal>
      <Modal open={dialog?.type === "read"} onClose={() => setDialog(null)} title="Cómo se leyó el archivo">
        <ReadDialog
          dataset={dataset.data}
          onDone={() => {
            reset();
            setDialog(null);
            setOffset(0);
            client.invalidateQueries();
          }}
        />
      </Modal>
      <Modal open={dialog?.type === "search"} onClose={() => setDialog(null)} wide title="Herramientas">
        <ToolSearch
          operations={operations}
          columns={view.columns}
          onTool={(op) => setDialog({ type: "tool", op })}
          onColumn={(c) => {
            setColumn(c);
            setDialog(null);
          }}
        />
      </Modal>
    </div>
  );
}
