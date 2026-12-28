import { BarChart3, Columns3, ListChecks, type LucideIcon, Table2 } from "lucide-react";

export const VIEWS = { review: "Revisar", table: "Datos", explore: "Explorar", columns: "Columnas" } as const;
export type Screen = keyof typeof VIEWS;
export const ICONS: Record<Screen, LucideIcon> = { review: ListChecks, table: Table2, explore: BarChart3, columns: Columns3 };
