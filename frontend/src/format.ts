import type { Cell } from "./api";

const integer = new Intl.NumberFormat("es-MX", { maximumFractionDigits: 0 });
const decimal = new Intl.NumberFormat("es-MX", { maximumFractionDigits: 4 });

export const int = (n: number) => integer.format(n);
export const num = (v: Cell) => (typeof v === "number" ? decimal.format(v) : String(v ?? "—"));
export const bytes = (n: number) => (n < 1024 * 1024 ? `${Math.max(1, Math.round(n / 1024))} KB` : `${(n / 1024 / 1024).toFixed(1)} MB`);
export const plural = (n: number, one: string, many: string) => `${int(n)} ${n === 1 ? one : many}`;

/** Lee una receta guardada; lanza un error claro si el archivo no lo es. */
export function parseRecipe(text: string): { op: string; params: Record<string, unknown> }[] {
  let data: unknown;
  try {
    data = JSON.parse(text);
  } catch {
    throw new Error("El archivo no es una receta válida de NEXORA.");
  }
  const steps = (data as { steps?: unknown } | null)?.steps;
  if (!Array.isArray(steps) || !steps.every((s) => typeof (s as { op?: unknown })?.op === "string")) {
    throw new Error("El archivo no es una receta válida de NEXORA.");
  }
  return steps as { op: string; params: Record<string, unknown> }[];
}

/** Porcentaje con un decimal, redondeado hacia abajo: nunca muestra 100 si falta algo. */
export const percent = (n: number) => (n >= 100 ? "100" : (Math.floor(n * 10 + 1e-6) / 10).toFixed(1));
