import { useState } from "react";

/** Texto que se vuelve editable al hacer clic. Enter guarda, Escape cancela. */
export function EditableName({ value, onChange, label, className = "" }: { value: string; onChange: (next: string) => void; label: string; className?: string }) {
  const [draft, setDraft] = useState<string | null>(null);
  if (draft === null)
    return (
      <button className={`editable ${className}`} onClick={() => setDraft(value)} title={label}>
        {value}
      </button>
    );
  const commit = (save: boolean) => {
    setDraft(null);
    const next = draft.trim();
    if (save && next && next !== value) onChange(next);
  };
  return (
    <input
      type="text"
      className={`editable-input ${className}`}
      autoFocus
      value={draft}
      size={Math.max(8, draft.length + 1)}
      onChange={(e) => setDraft(e.target.value)}
      onFocus={(e) => e.target.select()}
      onBlur={() => commit(true)}
      onKeyDown={(e) => {
        if (e.key === "Enter") commit(true);
        if (e.key === "Escape") commit(false);
      }}
      aria-label={label}
    />
  );
}
