import { ArrowRight, Check, Minus, Upload } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useEffect, useState } from "react";

// Cinco comportamientos reales de NEXORA, comprobados por las pruebas del motor.
const CASES = [
  { tab: "Matrículas", before: "00123", risk: "Al abrirlo como número, los ceros desaparecen: 123.", after: "00123", verdict: "Se conserva tal cual", note: "Un código no es una cantidad. NEXORA lo deja como texto." },
  { tab: "Fechas", before: "03/04/2024", risk: "¿3 de abril o 4 de marzo? Elegir solo puede mover meses enteros.", after: "¿Día o mes primero?", verdict: "Le pregunta", note: "Si nada en la columna lo aclara, decide usted." },
  { tab: "Nombres", before: "...", risk: "La celda no está vacía, así que parece un dato válido.", after: "Texto sin contenido", verdict: "Lo señala al instante", note: "También si lo escribe usted dentro de la plataforma." },
  { tab: "Ciudades", before: "puebla · PUEBLA ", risk: "Cuentan como dos ciudades distintas en cualquier gráfica.", after: "Puebla", verdict: "Lo unifica y lo anota", note: "Cambios seguros, con bitácora celda por celda." },
  { tab: "Cifras imposibles", before: "Edad: 430", risk: "Un solo valor así mueve el promedio de todo el grupo.", after: "Valor imposible", verdict: "Avisa, no inventa", note: "Usted elige: corregir, vaciar o dejarlo." },
];

const ROWS: [string, string, string][] = [
  ["Encuentra los problemas sin que usted los busque", "A mano", "Con consultas"],
  ["Muestra el efecto antes de aplicar un cambio", "Parcial", "Con consultas"],
  ["Señala texto sin sentido y valores imposibles", "Con reglas", "Con consultas"],
  ["Deja una receta para repetir la limpieza", "Con Power Query o macros", "Con scripts"],
  ["Sin fórmulas ni código", "No siempre", "No"],
];

const rise = { initial: { opacity: 0, y: 26 }, whileInView: { opacity: 1, y: 0 }, viewport: { once: true, margin: "-60px" }, transition: { duration: 0.6, ease: [0.22, 1, 0.36, 1] as const } };

export function Why({ onStart }: { onStart: () => void }) {
  const [at, setAt] = useState(0);
  const [touched, setTouched] = useState(false);
  const item = CASES[at];

  // Recorre los ejemplos solo, hasta que alguien elige uno.
  useEffect(() => {
    if (touched) return;
    const timer = setInterval(() => setAt((i) => (i + 1) % CASES.length), 4200);
    return () => clearInterval(timer);
  }, [touched]);

  return (
    <section className="why">
      <motion.header {...rise}>
        <h2>Limpiar no es cambiar datos. Es no equivocarse.</h2>
        <p>La mayoría de los errores al limpiar no se ven: se cuelan en silencio y aparecen cuando ya entregó. Toque un ejemplo.</p>
      </motion.header>

      <motion.div {...rise} className="demo">
        <div className="demo-tabs" role="tablist">
          {CASES.map((c, i) => (
            <button key={c.tab} role="tab" aria-selected={at === i} onClick={() => { setAt(i); setTouched(true); }}>
              {at === i && <motion.span layoutId="demo-mark" className="demo-mark" />}
              <span>{c.tab}</span>
            </button>
          ))}
        </div>
        <AnimatePresence mode="wait">
          <motion.div key={item.tab} className="demo-stage" initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -10 }} transition={{ duration: 0.28 }}>
            <div className="demo-side">
              <small>Llega así</small>
              <code>{item.before}</code>
              <p>{item.risk}</p>
            </div>
            <motion.div className="demo-arrow" initial={{ scale: 0.4, opacity: 0 }} animate={{ scale: 1, opacity: 1 }} transition={{ delay: 0.15, duration: 0.45 }}>
              <ArrowRight size={22} />
            </motion.div>
            <div className="demo-side good">
              <small>{item.verdict}</small>
              <code>{item.after}</code>
              <p>{item.note}</p>
            </div>
          </motion.div>
        </AnimatePresence>
      </motion.div>

      <motion.div {...rise} className="versus">
        <h3>Frente a lo que ya usa</h3>
        <p>Excel y SQL pueden hacer todo esto. La diferencia es cuánto trabajo le toca a usted.</p>
        <table>
          <thead>
            <tr>
              <th />
              <th>Excel</th>
              <th>SQL</th>
              <th className="us">NEXORA</th>
            </tr>
          </thead>
          <tbody>
            {ROWS.map(([what, excel, sql]) => (
              <tr key={what}>
                <th scope="row">{what}</th>
                <td data-tool="Excel">{excel === "No" ? <Minus size={15} aria-label="No" /> : excel}</td>
                <td data-tool="SQL">{sql === "No" ? <Minus size={15} aria-label="No" /> : sql}</td>
                <td className="us" data-tool="NEXORA">
                  <Check size={18} aria-label="Incluido" />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </motion.div>

      <motion.div {...rise} className="closing">
        <p>Y cuando termina, se lleva el archivo limpio a Excel, Power BI, Tableau, Python o R, con su bitácora para demostrar qué cambió.</p>
        <button className="btn primary big" onClick={onStart}>
          <Upload size={18} /> Probar con mi archivo
        </button>
      </motion.div>
    </section>
  );
}
