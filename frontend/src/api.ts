import { answered, isAwake, silent, wake } from "./server";

const BASE = ((import.meta.env.VITE_API_BASE_URL as string | undefined) ?? "").replace(/\/$/, "");
const KEY = "nexora.workspace";

export type Cell = string | number | boolean | null;
export interface Step { op: string; params: Record<string, unknown>; auto?: boolean }
export interface Dataset {
  id: string; filename: string; size: number; rows: number; columns: number; format: string; created: number;
  sheets: string[]; notes: string[]; big?: boolean; total_rows?: number;
  options: { sheet: string | null; header_row: number | null; delimiter: string | null; encoding: string | null };
}
export type Kind = "integer" | "number" | "date" | "boolean" | "category" | "text" | "empty";
export interface Column { name: string; kind: Kind; label: string; missing: number; unique: number; is_new?: boolean }
export interface Choice { label: string; hint: string; steps: Step[]; input?: string; placeholder?: string }
export interface Issue {
  id: string; category: string; title: string; detail: string; severity: "high" | "medium" | "low";
  affected: number; recommended: boolean; columns: string[]; steps: Step[]; examples: string[]; action: "clusters" | null;
  choices: Choice[]; kind: "problem" | "suggestion";
}
export interface Stats { rows: number; columns: number; missing: number; duplicates: number; completeness: number }
export interface LogEntry {
  op: string; description: string; rows_removed: number; cells_changed: number; columns_added: number;
  columns_removed: number; notes: string[]; error: string | null;
}
export interface View {
  columns: Column[];
  rows: { id: number; cells: Cell[]; before: Record<string, Cell>; bad: number[]; why: Record<string, string> }[];
  notice: string | null;
  total: number; stats: Stats; initial_stats: Stats; health: number; initial_health: number; initial_issues: number;
  issues: Issue[]; accepted: Issue[]; cells: number; pending_cells: number; log: LogEntry[];
  tapestry: { rows: number; starts: number[]; labels: [number, number][]; columns: { name: string; pending: number[]; changed: number[]; empty: number[] }[] };
  integrity: { changed: number; emptied: number; altered: number; verified: number; rows_removed: number; emptied_columns: string[]; altered_columns: string[] };
}
export interface Profile extends Column {
  top: { value: string; count: number }[];
  stats: { label: string; value: Cell }[];
  histogram: { from: number; to: number; count: number }[];
}
export interface Preview {
  error: string | null; cells_changed: number; rows_removed: number; columns_added: string[]; columns_removed: string[];
  examples: { row: number; column: string; before: Cell; after: Cell }[];
  header: string[]; removed: { row: number; cells: Cell[] }[]; health_before: number; health_after: number;
}
export interface Insights {
  rows: number;
  columns: (Profile & { timeline: { label: string; count: number }[] })[];
  correlation: { names: string[]; values: (number | null)[][] };
}
export interface Cluster { canonical: string; values: { value: string; count: number }[]; rows: number }
export interface Param {
  name: string; type: "columns" | "column" | "select" | "text" | "number" | "bool" | "mapping";
  label: string; default: unknown; required: boolean;
  options?: { value: string; label: string }[];
  show_if?: Record<string, string | string[]>;
}
export interface Operation { op: string; category: string; label: string; hint: string; params: Param[] }
export interface Health { max_upload_mb: number; max_rows: number; ttl_hours: number; extensions: string[] }

function workspaceId(): string {
  let id = localStorage.getItem(KEY);
  if (!id) {
    // getRandomValues también funciona sin https (p. ej. al abrirlo desde otra PC de la red).
    const b = crypto.getRandomValues(new Uint8Array(16));
    b[6] = (b[6] & 0x0f) | 0x40;
    b[8] = (b[8] & 0x3f) | 0x80;
    id = [...b].map((x) => x.toString(16).padStart(2, "0")).join("").replace(/^(.{8})(.{4})(.{4})(.{4})/, "$1-$2-$3-$4-");
    localStorage.setItem(KEY, id);
  }
  return id;
}

async function request(path: string, init: RequestInit = {}): Promise<Response> {
  const headers = new Headers(init.headers);
  headers.set("X-Workspace-Id", workspaceId());
  // Nada se envía hasta que el servidor contesta: así un archivo no se pierde por mandarlo mientras despierta.
  if (!isAwake()) await wake();
  let res: Response;
  try {
    res = await fetch(BASE + path, { ...init, headers });
    // 502 y 503 los pone Render antes de llegar a la API: se puede repetir sin riesgo.
    if (res.status === 502 || res.status === 503) {
      silent();
      await wake();
      res = await fetch(BASE + path, { ...init, headers });
    }
  } catch (e) {
    silent();
    if (e instanceof Error && !(e instanceof TypeError)) throw e;
    throw new Error("No hay conexión con el servidor de NEXORA.", { cause: e });
  }
  answered();
  if (!res.ok) {
    const body = (await res.json().catch(() => null)) as { detail?: unknown } | null;
    throw new Error(typeof body?.detail === "string" ? body.detail : `El servidor respondió con error ${res.status}.`);
  }
  return res;
}

export async function get<T>(path: string): Promise<T> {
  return (await request(path)).json() as Promise<T>;
}

export async function post<T>(path: string, body?: unknown): Promise<T> {
  const init: RequestInit =
    body instanceof FormData
      ? { method: "POST", body }
      : { method: "POST", body: JSON.stringify(body ?? {}), headers: { "Content-Type": "application/json" } };
  return (await request(path, init)).json() as Promise<T>;
}

export async function remove(path: string): Promise<void> {
  await request(path, { method: "DELETE" });
}

export interface BigSummary { rows_in: number; rows_out: number; changed: number; emptied: number; duplicates_removed: number; warnings: string[] }

export interface ExportOptions { format: string; safe?: boolean; name?: string; nulls?: string }

export async function download(id: string, steps: Step[], options: ExportOptions, onSummary?: (s: BigSummary) => void): Promise<string> {
  const res = await request(`/api/datasets/${id}/export`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ steps, format: options.format, safe: options.safe ?? false, name: options.name ?? "", null_text: options.nulls ?? "" }),
  });
  const summary = res.headers.get("X-Nexora-Summary");
  if (summary) onSummary?.(JSON.parse(decodeURIComponent(summary)) as BigSummary);
  const header = res.headers.get("Content-Disposition") ?? "";
  const encoded = /filename\*=UTF-8''([^;]+)/.exec(header)?.[1];
  const name = encoded ? decodeURIComponent(encoded) : "datos_limpios";
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
  return name;
}
