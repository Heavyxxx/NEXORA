import { useEffect, useRef, useState } from "react";

import type { View } from "../api";
import { int, plural } from "../format";

type Data = View["tapestry"];
type Spot = { column: number; segment: number; x: number; y: number };

/**
 * Todo el archivo de un vistazo: un hilo por columna, de la primera fila a la última.
 * Cada color sale de cuentas exactas del motor; no es una ilustración.
 */
type Props = { data: Data; touch: boolean; open: boolean; onToggle: () => void; onPick: (segment: number) => void; onColumn: (name: string) => void };

export function Tapestry({ data, touch, open, onToggle, onPick, onColumn }: Props) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const shown = useRef<string[]>([]);
  const [spot, setSpot] = useState<Spot | null>(null);
  const columns = data.columns;
  const segments = data.starts.length;
  // En el teléfono: plegado es una miniatura; abierto, cada columna es un renglón que se puede tocar con el dedo.
  const folded = touch && !open;
  const row = touch ? (open ? 46 : Math.max(3, Math.min(8, Math.round(72 / columns.length)))) : columns.length <= 10 ? 15 : Math.max(9, Math.round(150 / columns.length));

  useEffect(() => {
    const node = canvas.current!;
    const ctx = node.getContext("2d")!;
    const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    let frame = 0;

    const draw = (weave: boolean) => {
      cancelAnimationFrame(frame);
      const css = getComputedStyle(document.documentElement);
      const read = (name: string) => css.getPropertyValue(name).trim();
      const color = { flag: read("--flag"), fresh: read("--fresh"), thread: read("--thread"), hole: read("--line-strong") };
      const ratio = Math.min(window.devicePixelRatio || 1, 2);
      const width = node.clientWidth;
      const height = columns.length * row;
      node.width = width * ratio;
      node.height = height * ratio;
      ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
      const cell = width / Math.max(1, segments);
      const gap = cell > 5 ? 1.5 : 0.6;
      const tall = touch && open;
      let start = 0;
      const step = (now: number) => {
        start ||= now;
        const p = weave && !still ? Math.min(1, (now - start) / 1100) : 1;
        ctx.clearRect(0, 0, width, height);
        columns.forEach((c, j) => {
          for (let k = 0; k < segments; k++) {
            const grow = Math.min(1, Math.max(0, p * (segments + 30) - k - (j % 2) * 8) / 30);
            if (!grow) continue;
            const state = c.pending[k] ? "flag" : c.changed[k] ? "fresh" : c.empty[k] ? "hole" : "thread";
            const full = tall ? 18 : row - (folded ? 1.5 : 3);
            const h = full * (state === "thread" ? 0.7 : 1);
            // Abierto en teléfono, el hilo va bajo el nombre de la columna.
            const middle = tall ? row - 14 : row / 2;
            ctx.globalAlpha = state === "thread" ? 0.3 + ((k * 7 + j * 13) % 11) / 40 : 1;
            ctx.fillStyle = color[state];
            ctx.beginPath();
            ctx.roundRect(k * cell, j * row + middle - h / 2, Math.max(1, cell - gap) * grow, h, Math.min(3, cell / 2));
            // Lo vacío se dibuja hueco, para que no se confunda con lo intacto.
            if (state === "hole") {
              ctx.strokeStyle = color.hole;
              ctx.lineWidth = 1;
              ctx.stroke();
            } else ctx.fill();
          }
        });
        ctx.globalAlpha = 1;
        if (p < 1) frame = requestAnimationFrame(step);
      };
      step(performance.now());
    };

    // Solo se vuelve a tejer al abrir; después los colores cambian en su sitio.
    const names = columns.map((c) => c.name);
    draw(shown.current.join() !== names.join());
    shown.current = names;
    const theme = new MutationObserver(() => draw(false));
    theme.observe(document.documentElement, { attributeFilter: ["data-theme"] });
    let last = node.clientWidth;
    const sized = new ResizeObserver(() => {
      if (node.clientWidth !== last) {
        last = node.clientWidth;
        draw(false);
      }
    });
    sized.observe(node);
    return () => {
      cancelAnimationFrame(frame);
      theme.disconnect();
      sized.disconnect();
    };
  }, [columns, segments, row, touch, open, folded]);

  const at = (e: React.PointerEvent | React.MouseEvent): Spot | null => {
    const box = canvas.current!.getBoundingClientRect();
    const x = e.clientX - box.left;
    const y = e.clientY - box.top;
    const column = Math.floor(y / row);
    const segment = Math.floor((x / box.width) * segments);
    return columns[column] && segment >= 0 && segment < segments ? { column, segment, x, y: column * row } : null;
  };

  const info = spot && columns[spot.column] && data.labels[spot.segment] ? { c: columns[spot.column], rows: data.labels[spot.segment] } : null;
  return (
    <div className={`tapestry ${touch ? (open ? "open" : "folded") : ""}`}>
      {!folded && <ul className="threads" style={{ gridAutoRows: row }}>
        {columns.map((c) => (
          <li key={c.name}>
            <button onClick={() => onColumn(c.name)} title={`Ver la columna ${c.name}`}>
              {c.name}
            </button>
          </li>
        ))}
      </ul>}
      <div className="loom">
        <canvas
          ref={canvas}
          style={{ height: columns.length * row }}
          onPointerMove={(e) => e.pointerType === "mouse" && setSpot(at(e))}
          onPointerLeave={() => setSpot(null)}
          onClick={(e) => {
            if (folded) return onToggle();
            const found = at(e);
            if (found) onPick(found.segment);
          }}
          role="img"
          aria-label={`Mapa de ${int(data.rows)} filas y ${columns.length} columnas`}
        />
        {info && spot && (
          <div className="spot" style={{ left: `clamp(90px, ${spot.x}px, 100% - 90px)`, top: spot.y }}>
            <strong>{info.c.name}</strong>
            <span>{info.rows[0] === info.rows[1] ? `Fila ${int(info.rows[0])}` : `Filas ${int(info.rows[0])} a ${int(info.rows[1])}`}</span>
            <span>
              {[
                info.c.pending[spot.segment] && `${int(info.c.pending[spot.segment])} por revisar`,
                info.c.changed[spot.segment] && plural(info.c.changed[spot.segment], "celda corregida", "celdas corregidas"),
                info.c.empty[spot.segment] && plural(info.c.empty[spot.segment], "vacía", "vacías"),
              ]
                .filter(Boolean)
                .join(" · ") || "Sin cambios ni pendientes"}
            </span>
          </div>
        )}
      </div>
    </div>
  );
}
