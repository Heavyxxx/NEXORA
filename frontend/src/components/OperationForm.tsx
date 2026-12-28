import { Check } from "lucide-react";
import { useState } from "react";

import type { Column, Operation, Param, Step } from "../api";

function visible(param: Param, values: Record<string, unknown>) {
  return Object.entries(param.show_if ?? {}).every(([key, wanted]) => ([] as string[]).concat(wanted).includes(String(values[key])));
}

export function OperationForm({ operation, columns, preset, onApply }: { operation: Operation; columns: Column[]; preset?: string; onApply: (step: Step) => void }) {
  const [values, setValues] = useState<Record<string, unknown>>(() =>
    Object.fromEntries(
      operation.params.map((p) => {
        if (p.name === "column") return [p.name, preset ?? columns[0]?.name ?? ""];
        if (p.name === "columns") return [p.name, preset ? [preset] : []];
        return [p.name, p.default];
      }),
    ),
  );
  const set = (name: string, value: unknown) => setValues((v) => ({ ...v, [name]: value }));
  const shown = operation.params.filter((p) => p.type !== "mapping" && visible(p, values));
  const missing = shown.some((p) => p.required && (values[p.name] === "" || values[p.name] == null || (p.type === "columns" && !(values[p.name] as string[]).length)));

  return (
    <form
      className="form"
      onSubmit={(e) => {
        e.preventDefault();
        if (!missing) onApply({ op: operation.op, params: values });
      }}
    >
      {shown.map((p) => {
        const value = values[p.name];
        if (p.type === "columns") {
          const chosen = value as string[];
          return (
            <fieldset key={p.name}>
              <legend>{p.label}</legend>
              <div className="chips">
                {columns.map((c) => {
                  const on = chosen.includes(c.name);
                  return (
                    <button type="button" key={c.name} className={`chip ${on ? "on" : ""}`} aria-pressed={on} onClick={() => set(p.name, on ? chosen.filter((x) => x !== c.name) : [...chosen, c.name])}>
                      {on && <Check size={13} />} {c.name}
                    </button>
                  );
                })}
              </div>
              <button type="button" className="link" onClick={() => set(p.name, chosen.length === columns.length ? [] : columns.map((c) => c.name))}>
                {chosen.length === columns.length ? "Quitar todas" : "Elegir todas"}
              </button>
            </fieldset>
          );
        }
        if (p.type === "bool") {
          return (
            <label className="toggle" key={p.name}>
              <input type="checkbox" checked={Boolean(value)} onChange={(e) => set(p.name, e.target.checked)} />
              <span className="track" />
              {p.label}
            </label>
          );
        }
        return (
          <label className="field" key={p.name}>
            <span>{p.label}</span>
            {p.type === "select" || p.type === "column" ? (
              <select value={String(value ?? "")} onChange={(e) => set(p.name, e.target.value)}>
                {p.type === "column" && !p.required && <option value="">—</option>}
                {p.type === "column"
                  ? columns.map((c) => <option key={c.name}>{c.name}</option>)
                  : p.options!.map((o) => (
                      <option key={o.value} value={o.value}>
                        {o.label}
                      </option>
                    ))}
              </select>
            ) : (
              <input type={p.type === "number" ? "number" : "text"} step="any" value={String(value ?? "")} onChange={(e) => set(p.name, p.type === "number" && e.target.value !== "" ? Number(e.target.value) : e.target.value)} />
            )}
          </label>
        );
      })}
      <div className="modal-actions">
        <button className="btn primary" type="submit" disabled={missing}>
          Aplicar
        </button>
      </div>
    </form>
  );
}
