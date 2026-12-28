import { AlignLeft, ArrowDown, ArrowUp, ArrowUpDown, Ban, Calendar, ChevronDown, Hash, type LucideIcon, Tag, ToggleLeft, Trash2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import type { Cell, Column, Kind, View } from "../api";
import { int } from "../format";
import { EditableName } from "./EditableName";

const ICONS: Record<Kind, LucideIcon> = { integer: Hash, number: Hash, date: Calendar, boolean: ToggleLeft, category: Tag, text: AlignLeft, empty: Ban };

function Value({ value }: { value: Cell }) {
  if (value === null) return <span className="null">vacío</span>;
  if (typeof value === "string") {
    // Los espacios sobrantes se ven como puntos para que se noten.
    const edges = /^(\s*)([\s\S]*?)(\s*)$/.exec(value)!;
    return (
      <>
        {edges[1] && <span className="ws">{"·".repeat(edges[1].length)}</span>}
        {edges[2]}
        {edges[3] && <span className="ws">{"·".repeat(edges[3].length)}</span>}
      </>
    );
  }
  return <>{String(value)}</>;
}

export function Editor({ start, onDone }: { start: string; onDone: (value: string | null) => void }) {
  const [text, setText] = useState(start);
  return (
    <input
      className="cell-input"
      autoFocus
      value={text}
      onChange={(e) => setText(e.target.value)}
      onFocus={(e) => e.target.select()}
      onBlur={() => onDone(text === start ? null : text)}
      onKeyDown={(e) => {
        if (e.key === "Enter") e.currentTarget.blur();
        if (e.key === "Escape") onDone(null);
      }}
      aria-label="Nuevo valor"
    />
  );
}

type Props = { view: View; selected: string | null; onColumn: (c: Column) => void; onEdit?: (row: number, column: string, value: string) => void; onRename: (column: string, name: string) => void; onDeleteRow?: (row: number) => void; focus?: number | null; sort: { column: string; desc: boolean } | null; onSort: (column: string) => void };

export function DataGrid({ view, selected, onColumn, onEdit, onRename, onDeleteRow, sort, onSort, focus }: Props) {
  const [editing, setEditing] = useState<string | null>(null);
  const total = view.stats.rows || 1;
  // Al llegar desde el tapiz, la tabla baja hasta las filas que se tocaron.
  const box = useRef<HTMLDivElement>(null);
  const ready = focus != null && focus < view.rows.length;
  useEffect(() => {
    const row = ready ? box.current?.querySelectorAll<HTMLTableRowElement>("tbody tr")[focus!] : undefined;
    if (row) box.current!.scrollTop = row.offsetTop - 60;
  }, [ready, focus]);
  return (
    <div className="grid-scroll" ref={box}>
      <table className="grid">
        <thead>
          <tr>
            <th className="row-id">Fila</th>
            {view.columns.map((c) => {
              const Icon = ICONS[c.kind];
              const filled = 100 - (c.missing / total) * 100;
              return (
                <th key={c.name} className={selected === c.name ? "selected" : ""}>
                  <div className="head" title={`${c.label} · ${int(c.missing)} vacíos · ${int(c.unique)} distintos`}>
                    <span className="type-icon">
                      <Icon size={13} />
                    </span>
                    <EditableName value={c.name} label="Cambiar nombre de la columna" className="col-name" onChange={(name) => onRename(c.name, name)} />
                    {c.is_new && <span className="new">nueva</span>}
                    <button className={`icon-btn sort ${sort?.column === c.name ? "on" : ""}`} onClick={() => onSort(c.name)} aria-label={`Ordenar por ${c.name}`} title="Ordenar la vista (no cambia el archivo)">
                      {sort?.column !== c.name ? <ArrowUpDown size={13} /> : sort.desc ? <ArrowDown size={13} /> : <ArrowUp size={13} />}
                    </button>
                    <button className="icon-btn" onClick={() => onColumn(c)} aria-label={`Opciones de ${c.name}`}>
                      <ChevronDown size={15} />
                    </button>
                  </div>
                  <div className="fill">
                    <i style={{ width: `${filled}%` }} />
                  </div>
                </th>
              );
            })}
          </tr>
        </thead>
        <tbody>
          {view.rows.map((row, index) => (
            <tr key={row.id} className={focus === index ? "focus" : ""}>
              <td className="row-id">
                <span>{row.id}</span>
                {onDeleteRow && (
                  <button onClick={() => onDeleteRow(row.id)} aria-label={`Eliminar fila ${row.id}`} title="Eliminar fila">
                    <Trash2 size={13} />
                  </button>
                )}
              </td>
              {row.cells.map((value, i) => {
                const changed = i in row.before;
                const column = view.columns[i].name;
                const cell = `${row.id}:${i}`;
                return (
                  <td
                    key={i}
                    onDoubleClick={onEdit && (() => setEditing(cell))}
                    className={`${changed ? "changed" : ""} ${row.bad.includes(i) ? "bad" : ""} ${typeof value === "number" ? "num" : ""}`}
                    title={[row.why[i], changed && `Antes: ${row.before[i] === null ? "vacío" : `«${row.before[i]}»`}`].filter(Boolean).join(" · ") || (typeof value === "string" && value.length > 40 ? value : undefined)}
                  >
                    {editing === cell ? (
                      <Editor
                        start={value === null ? "" : String(value)}
                        onDone={(next) => {
                          setEditing(null);
                          if (next !== null) onEdit?.(row.id, column, next);
                        }}
                      />
                    ) : (
                      <Value value={value} />
                    )}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
      {!view.rows.length && <p className="muted center">No hay filas que mostrar con este filtro.</p>}
    </div>
  );
}
