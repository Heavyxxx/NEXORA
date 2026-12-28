import { useEffect, useRef } from "react";

// El trazo del logo, para repartir sobre él las celdas.
const STROKE = "M208.5 598V341A162.5 162.5 0 0 1 533.5 341V668A163 163 0 0 0 859.5 668V161";
const BOX = { x: 106, y: 64, w: 851, h: 891 };

type Tile = { tx: number; ty: number; sx: number; sy: number; delay: number; spin: number; wrong: boolean; dot: boolean; tone: number };

/** Azar repetible: la obra es la misma en cada visita. */
function random(seed: number) {
  return () => {
    seed = (seed * 16807) % 2147483647;
    return seed / 2147483647;
  };
}

function tiles(step: number): Tile[] {
  const probe = document.createElement("canvas").getContext("2d")!;
  const path = new Path2D(STROKE);
  probe.lineWidth = 193;
  probe.lineCap = "round";
  const next = random(7);
  const out: Tile[] = [];
  for (let y = BOX.y + step / 2; y < BOX.y + BOX.h; y += step) {
    for (let x = BOX.x + step / 2; x < BOX.x + BOX.w; x += step) {
      const dot = (x - 208) ** 2 + (y - 853) ** 2 <= 102 ** 2;
      if (!dot && !probe.isPointInStroke(path, x, y)) continue;
      out.push({
        tx: (x - BOX.x) / BOX.w, ty: (y - BOX.y) / BOX.h,
        sx: next() * 1.7 - 0.35, sy: next() * 1.5 - 0.25,
        delay: ((x - BOX.x) / BOX.w) * 1.1 + next() * 0.5, spin: (next() - 0.5) * 3.4,
        wrong: next() < 0.16, dot, tone: next(),
      });
    }
  }
  return out;
}

const ease = (t: number) => 1 - (1 - t) ** 4;

/**
 * Celdas sueltas, algunas con error, que se acomodan hasta formar el logo.
 * Cuando quedan quietas, una onda las recorre; el cursor las aparta.
 */
export function Mosaic() {
  const ref = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const canvas = ref.current!;
    const ctx = canvas.getContext("2d")!;
    const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const all = tiles(34);
    const pointer = { x: -999, y: -999 };
    let colors = { ink: "", thread: "", fresh: "", flag: "" };
    let width = 0;
    let height = 0;
    let frame = 0;
    let start = 0;

    const paint = () => {
      const css = getComputedStyle(document.documentElement);
      const read = (name: string) => css.getPropertyValue(name).trim();
      colors = { ink: read("--brand-ink"), thread: read("--thread"), fresh: read("--fresh"), flag: read("--flag") };
    };
    const resize = () => {
      const ratio = Math.min(window.devicePixelRatio || 1, 2);
      width = canvas.clientWidth;
      height = canvas.clientHeight;
      canvas.width = width * ratio;
      canvas.height = height * ratio;
      ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    };
    const draw = (now: number) => {
      start ||= now;
      const t = still ? 60 : (now - start) / 1000;
      const scale = Math.min(width / BOX.w, height / BOX.h) * 0.94;
      const left = (width - BOX.w * scale) / 2;
      const top = (height - BOX.h * scale) / 2;
      const size = 34 * scale * 0.76;
      ctx.clearRect(0, 0, width, height);
      for (const tile of all) {
        const k = ease(Math.min(1, Math.max(0, (t - 0.25 - tile.delay) / 1.7)));
        let x = left + (tile.sx + (tile.tx - tile.sx) * k) * BOX.w * scale;
        let y = top + (tile.sy + (tile.ty - tile.sy) * k) * BOX.h * scale;
        const near = Math.hypot(x - pointer.x, y - pointer.y);
        if (near < 70) {
          const push = (1 - near / 70) ** 2 * 26;
          x += ((x - pointer.x) / (near || 1)) * push;
          y += ((y - pointer.y) / (near || 1)) * push;
        }
        // Onda lenta que recorre la obra ya armada.
        const wave = k === 1 && !still ? Math.max(0, Math.sin((tile.tx + tile.ty) * 5 - t * 1.3)) ** 8 : 0;
        const s = size * (0.55 + 0.45 * k + wave * 0.16);
        ctx.save();
        ctx.translate(x, y);
        ctx.rotate(tile.spin * (1 - k));
        ctx.globalAlpha = 0.35 + 0.65 * k;
        ctx.fillStyle = tile.dot ? colors.fresh : tile.wrong && k < 0.85 ? colors.flag : tile.tone < 0.2 ? colors.thread : colors.ink;
        ctx.beginPath();
        ctx.roundRect(-s / 2, -s / 2, s, s, s * 0.24);
        ctx.fill();
        if (wave > 0.02 && !tile.dot) {
          ctx.globalAlpha = wave * 0.85;
          ctx.fillStyle = colors.fresh;
          ctx.fill();
        }
        ctx.restore();
      }
      if (!still) frame = requestAnimationFrame(draw);
    };

    const move = (e: PointerEvent) => {
      const box = canvas.getBoundingClientRect();
      pointer.x = e.clientX - box.left;
      pointer.y = e.clientY - box.top;
    };
    const away = () => {
      pointer.x = pointer.y = -999;
    };
    const redraw = () => {
      paint();
      resize();
      if (still) draw(0);
    };
    redraw();
    if (!still) frame = requestAnimationFrame(draw);
    const theme = new MutationObserver(redraw);
    theme.observe(document.documentElement, { attributeFilter: ["data-theme"] });
    const sized = new ResizeObserver(redraw);
    sized.observe(canvas);
    canvas.addEventListener("pointermove", move);
    canvas.addEventListener("pointerleave", away);
    return () => {
      cancelAnimationFrame(frame);
      theme.disconnect();
      sized.disconnect();
      canvas.removeEventListener("pointermove", move);
      canvas.removeEventListener("pointerleave", away);
    };
  }, []);

  return <canvas ref={ref} className="mosaic" aria-hidden />;
}
