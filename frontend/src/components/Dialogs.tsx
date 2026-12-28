import { Search } from "lucide-react";
import { useState } from "react";

import { type Column, type Dataset, type Operation, post } from "../api";
import { useToast } from "./ui";

export function ReadDialog({ dataset, onDone }: { dataset: Dataset; onDone: () => void }) {
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const [sheet, setSheet] = useState(dataset.options.sheet ?? "");
  const [header, setHeader] = useState(String(dataset.options.header_row ?? ""));
  const [delimiter, setDelimiter] = useState(dataset.options.delimiter ?? "");
  const [encoding, setEncoding] = useState(dataset.options.encoding ?? "");
  return (
    <form
      className="form"
      onSubmit={async (e) => {
        e.preventDefault();
        setBusy(true);
        try {
          await post(`/api/datasets/${dataset.id}/reparse`, {
            sheet: sheet || null,
            // Al cambiar de hoja se vuelve a detectar el encabezado.
            header_row: header === "" || sheet !== (dataset.options.sheet ?? "") ? null : Number(header),
            delimiter: delimiter || null,
            encoding: encoding || null,
          });
          onDone();
        } catch (error) {
          toast((error as Error).message, "error");
          setBusy(false);
        }
      }}
    >
      <ul className="notes">{dataset.notes.map((n) => <li key={n}>{n}</li>)}</ul>
      {dataset.sheets.length > 0 && (
        <label className="field">
          <span>Hoja o tabla</span>
          <select value={sheet} onChange={(e) => setSheet(e.target.value)}>
            {dataset.sheets.map((s) => <option key={s}>{s}</option>)}
          </select>
        </label>
      )}
      {dataset.options.header_row !== null && (
        <label className="field">
          <span>Fila del encabezado (0 = no tiene)</span>
          <input type="number" min={0} value={header} onChange={(e) => setHeader(e.target.value)} />
        </label>
      )}
      {dataset.format === "csv" && (
        <>
          <label className="field">
            <span>Separador</span>
            <select value={delimiter} onChange={(e) => setDelimiter(e.target.value)}>
              <option value=",">Coma</option>
              <option value=";">Punto y coma</option>
              <option value={"\t"}>Tabulador</option>
              <option value="|">Barra vertical</option>
            </select>
          </label>
          <label className="field">
            <span>Codificación</span>
            <select value={encoding} onChange={(e) => setEncoding(e.target.value)}>
              {[...new Set([encoding, "utf-8", "cp1252", "latin-1", "utf-16"])].filter(Boolean).map((v) => <option key={v}>{v}</option>)}
            </select>
          </label>
        </>
      )}
      <p className="muted">Al releer el archivo se descartan los cambios hechos.</p>
      <div className="modal-actions">
        <button className="btn primary" disabled={busy}>{busy ? "Leyendo…" : "Volver a leer"}</button>
      </div>
    </form>
  );
}

export function ToolSearch({ operations, columns, onTool, onColumn }: { operations: Operation[]; columns: Column[]; onTool: (o: Operation) => void; onColumn: (c: string) => void }) {
  const [query, setQuery] = useState("");
  const q = query.toLowerCase();
  const tools = operations.filter((o) => `${o.label} ${o.hint} ${o.category}`.toLowerCase().includes(q));
  const found = q ? columns.filter((c) => c.name.toLowerCase().includes(q)) : [];
  const categories = [...new Set(tools.map((o) => o.category))];
  return (
    <div className="form">
      <form
        className="search-box"
        onSubmit={(e) => {
          e.preventDefault();
          if (tools[0]) onTool(tools[0]);
          else if (found[0]) onColumn(found[0].name);
        }}
      >
        <Search size={17} />
        <input type="text" autoFocus value={query} onChange={(e) => setQuery(e.target.value)} placeholder="¿Qué necesita? fecha, repetidas, correo…" />
      </form>
      <div className="tool-list">
        {found.map((c) => (
          <button key={c.name} onClick={() => onColumn(c.name)}>
            <strong>{c.name}</strong>
            <span>Ver esta columna</span>
          </button>
        ))}
        {categories.map((category) => (
          <section key={category}>
            <h4>{category}</h4>
            <div>
              {tools.filter((o) => o.category === category).map((o) => (
                <button key={o.op} onClick={() => onTool(o)}>
                  <strong>{o.label}</strong>
                  <span>{o.hint}</span>
                </button>
              ))}
            </div>
          </section>
        ))}
        {!tools.length && !found.length && <p className="muted">Nada coincide.</p>}
      </div>
    </div>
  );
}
