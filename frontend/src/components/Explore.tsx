import { useQuery } from "@tanstack/react-query";
import { motion } from "motion/react";
import { useState } from "react";

import { type Insights, post, type Step } from "../api";
import { int, num, percent } from "../format";
import { Spinner } from "./ui";

type Mark = { label: string; count: number };
type Profile = Insights["columns"][number];
const rowsText = (n: number) => `${int(n)} ${n === 1 ? "fila" : "filas"}`;

/** Columnas verticales con lectura al pasar el cursor. */
function Bars({ marks, name }: { marks: Mark[]; name: string }) {
  const [hover, setHover] = useState<Mark | null>(null);
  const peak = Math.max(1, ...marks.map((m) => m.count));
  const most = marks.reduce((a, b) => (b.count > a.count ? b : a), marks[0]);
  const read = hover ?? most;
  return (
    <>
      <div className="vbars" role="img" aria-label={`Distribución de ${name}`} onMouseLeave={() => setHover(null)}>
        {marks.map((m, i) => (
          <span key={m.label + i} onMouseEnter={() => setHover(m)} className={hover === m ? "on" : ""}>
            <motion.i initial={{ height: 0 }} animate={{ height: m.count ? `${Math.max(2, (m.count / peak) * 100)}%` : 0 }} transition={{ duration: 0.5, delay: i * 0.008 }} />
          </span>
        ))}
      </div>
      <div className="axis">
        <span>{marks[0].label.split(" a ")[0]}</span>
        <span>{marks[marks.length - 1].label.split(" a ").at(-1)}</span>
      </div>
      <p className="readout">
        {hover ? "" : "Máximo: "}
        {read.label} · <b>{rowsText(read.count)}</b>
      </p>
    </>
  );
}

function Ranking({ profile, rows }: { profile: Profile; rows: number }) {
  const top = profile.top.slice(0, 7);
  const rest = rows - profile.missing - top.reduce((sum, t) => sum + t.count, 0);
  const peak = Math.max(1, ...top.map((t) => t.count));
  return (
    <ul className="hbars">
      {top.map((t) => (
        <li key={t.value} title={`${t.value}: ${rowsText(t.count)}`}>
          <span>{t.value}</span>
          <i>
            <motion.b initial={{ width: 0 }} animate={{ width: `${(t.count / peak) * 100}%` }} />
          </i>
          <em>{int(t.count)}</em>
        </li>
      ))}
      {rest > 0 && (
        <li className="rest">
          <span>Otros ({int(profile.unique - top.length)})</span>
          <i />
          <em>{int(rest)}</em>
        </li>
      )}
    </ul>
  );
}

function Chart({ profile, rows, onOpen }: { profile: Profile; rows: number; onOpen: (name: string) => void }) {
  const filled = rows - profile.missing;
  const hist = profile.histogram.map((b) => ({ label: `${num(Number(b.from.toPrecision(4)))} a ${num(Number(b.to.toPrecision(4)))}`, count: b.count }));
  const stat = (label: string) => profile.stats.find((s) => s.label === label)?.value ?? null;
  const marks = profile.timeline.length > 1 ? profile.timeline : hist;
  const identifier = profile.unique > 30 && profile.unique > filled * 0.9 && !marks.length;
  return (
    <motion.figure initial={{ opacity: 0, y: 14 }} animate={{ opacity: 1, y: 0 }}>
      <figcaption>
        <button className="col-title" onClick={() => onOpen(profile.name)}>
          {profile.name}
        </button>
        <span>{profile.label}</span>
      </figcaption>
      {!filled ? (
        <p className="muted">Sin datos.</p>
      ) : identifier ? (
        <p className="big-fact">
          <b>{int(profile.unique)}</b> valores distintos en {rowsText(filled)}. No se grafica: casi cada fila es diferente.
        </p>
      ) : marks.length ? (
        <Bars marks={marks} name={profile.name} />
      ) : (
        <Ranking profile={profile} rows={rows} />
      )}
      {hist.length > 0 && (
        <p className="summary">
          mín {num(stat("Mínimo"))} · mediana {num(stat("Mediana"))} · promedio {num(stat("Media"))} · máx {num(stat("Máximo"))}
        </p>
      )}
      {marks.length > 0 && (
        <details>
          <summary>Ver cifras</summary>
          <table>
            <tbody>
              {marks.filter((m) => m.count).map((m, i) => (
                <tr key={m.label + i}>
                  <td>{m.label}</td>
                  <td>{int(m.count)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </details>
      )}
    </motion.figure>
  );
}

export function Explore({ id, steps, onOpen }: { id: string; steps: Step[]; onOpen: (name: string) => void }) {
  const query = useQuery({ queryKey: ["insights", id, steps], queryFn: () => post<Insights>(`/api/datasets/${id}/insights`, { steps }) });
  const data = query.data;
  if (query.error) return <p className="error center">{query.error.message}</p>;
  if (!data) return <div className="center"><Spinner label="Dibujando sus datos…" /></div>;
  const { names, values } = data.correlation;

  return (
    <div className="insights">
      <section>
        <h2>¿Cuánto dato hay en cada columna?</h2>
        <p className="muted">Porcentaje de filas con información. Elija una columna para ver el detalle.</p>
        <ul className="completeness">
          {data.columns.map((c) => {
            const share = data.rows ? ((data.rows - c.missing) / data.rows) * 100 : 0;
            return (
              <li key={c.name}>
                <button onClick={() => onOpen(c.name)} title={`${int(c.missing)} vacías`}>
                  <span>{c.name}</span>
                  <i>
                    <motion.b initial={{ width: 0 }} animate={{ width: `${share}%` }} transition={{ duration: 0.7 }} />
                  </i>
                  <em>{percent(share)} %</em>
                </button>
              </li>
            );
          })}
        </ul>
      </section>

      <section>
        <h2>Cómo se reparten los valores</h2>
        <p className="muted">Sirve para detectar a simple vista categorías repetidas, cifras raras o huecos en las fechas.</p>
        <div className="charts">
          {data.columns.map((c) => (
            <Chart key={c.name} profile={c} rows={data.rows} onOpen={onOpen} />
          ))}
        </div>
      </section>

      {names.length > 1 && (
        <section>
          <h2>Relación entre columnas numéricas</h2>
          <p className="muted">Correlación de Pearson: 1 = suben juntas, −1 = una sube cuando la otra baja, 0 = sin relación lineal. No implica causa.</p>
          <div className="heat-scroll">
            <table className="heat">
              <thead>
                <tr>
                  <th />
                  {names.map((n) => (
                    <th key={n}>{n}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {names.map((n, i) => (
                  <tr key={n}>
                    <th>{n}</th>
                    {values[i].map((v, j) => (
                      <td
                        key={names[j]}
                        className={v !== null && Math.abs(v) > 0.55 ? "strong" : ""}
                        title={`${n} y ${names[j]}: ${v ?? "sin datos"}`}
                        style={v === null ? undefined : { background: `color-mix(in srgb, var(${v < 0 ? "--neg" : "--pos"}) ${Math.round(Math.abs(v) * 100)}%, var(--mid))` }}
                      >
                        {v === null ? "—" : v.toFixed(2)}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </div>
  );
}
