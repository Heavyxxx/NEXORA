import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowRight, Trash2, Upload } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router";

import { type Dataset, get, type Health, post, remove } from "../api";
import { bytes, int } from "../format";
import { useInstall } from "../install";
import { useAwake, wake } from "../server";
import { Lockup } from "./Brand";
import { InstallPrompt } from "./InstallPrompt";
import { Mosaic } from "./Mosaic";
import { ThemeToggle } from "./ThemeToggle";
import { Loading, Modal, useToast } from "./ui";
import { Why } from "./Why";

const RISE = { hidden: { opacity: 0, y: 16 }, shown: { opacity: 1, y: 0, transition: { duration: 0.7, ease: [0.22, 1, 0.36, 1] as const } } };

// Los límites de la última visita se muestran de inmediato, aunque el servidor siga despertando.
const LIMITS = "nexora.limits";
function remember(h: Health): Health {
  localStorage.setItem(LIMITS, JSON.stringify(h));
  return h;
}
function remembered(): Health | undefined {
  try {
    return (JSON.parse(localStorage.getItem(LIMITS) ?? "null") as Health | null) ?? undefined;
  } catch {
    return undefined;
  }
}

export function Home() {
  const navigate = useNavigate();
  const toast = useToast();
  const client = useQueryClient();
  const input = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const [busy, setBusy] = useState("");
  const [pasting, setPasting] = useState(false);
  const [pasted, setPasted] = useState("");
  const way = useInstall();
  const [asked, setAsked] = useState(false);
  const health = useQuery({ queryKey: ["health"], queryFn: () => get<Health>("/api/health").then(remember), retry: 20, retryDelay: 3000, placeholderData: remembered });
  const awake = useAwake();
  const recent = useQuery({ queryKey: ["datasets"], queryFn: () => get<Dataset[]>("/api/datasets") });

  const open = useCallback(
    async (label: string, action: () => Promise<Dataset>) => {
      setBusy(label);
      try {
        await wake();
        const ds = await action();
        client.removeQueries({ queryKey: ["datasets"] });
        // Un archivo recién subido se limpia solo (únicamente cambios seguros).
        navigate(`/d/${ds.id}`, { state: { fresh: true } });
      } catch (e) {
        toast((e as Error).message, "error");
        setBusy("");
      }
    },
    [client, navigate, toast],
  );

  const upload = useCallback(
    (file?: File) => {
      if (!file) return;
      const limit = health.data?.max_upload_mb;
      if (limit && file.size > limit * 1024 * 1024) return toast(`El archivo supera los ${limit} MB.`, "error");
      const form = new FormData();
      form.append("file", file);
      open(`Leyendo ${file.name}…`, () => post<Dataset>("/api/datasets", form));
    },
    [health.data, open, toast],
  );

  useEffect(() => {
    const paste = (e: ClipboardEvent) => {
      if ((e.target as HTMLElement).closest("input, textarea")) return;
      const file = e.clipboardData?.files[0];
      const text = e.clipboardData?.getData("text/plain");
      if (file) upload(file);
      else if (text?.includes("\n")) open("Leyendo lo que pegó…", () => post<Dataset>("/api/paste", { text }));
    };
    window.addEventListener("paste", paste);
    return () => window.removeEventListener("paste", paste);
  }, [open, upload]);

  return (
    <div
      className={`home ${over ? "over" : ""}`}
      onDragOver={(e) => {
        e.preventDefault();
        setOver(true);
      }}
      onDragLeave={(e) => !e.currentTarget.contains(e.relatedTarget as Node) && setOver(false)}
      onDrop={(e) => {
        e.preventDefault();
        setOver(false);
        upload(e.dataTransfer.files[0]);
      }}
    >
      <section className="stage">
        <nav className="home-nav">
          <Lockup size={34} animated />
          <div className="spacer" />
          {!awake && <span className="server">preparando…</span>}
          <ThemeToggle />
        </nav>

        <div className="gallery">
        <div className="center-stage">
          {busy ? (
            <>
              <Loading label={awake ? busy : "Preparando el motor…"} />
              {!awake && <p className="waking">Se abrirá solo en cuanto esté listo. Si nadie había entrado en un rato, tarda cerca de un minuto.</p>}
            </>
          ) : (
            <motion.div initial="hidden" animate="shown" transition={{ staggerChildren: 0.11 }}>
              <motion.h1 variants={RISE}>{over ? "Suéltelo aquí." : "Sus datos, en su lugar."}</motion.h1>
              <motion.p variants={RISE} className="lead">
                Suba un archivo. NEXORA corrige lo seguro, le muestra lo dudoso y no inventa nada.
              </motion.p>
              <motion.div variants={RISE} className="start">
                <button className="btn primary big" onClick={() => input.current?.click()}>
                  <Upload size={18} /> Elegir archivo
                </button>
                <span className="muted drag-hint">o arrástrelo a cualquier parte de la ventana</span>
              </motion.div>
              <motion.div variants={RISE} className="drop-actions">
                <button className="link" onClick={() => setPasting(true)}>
                  Pegar datos
                </button>
                <button className="link" onClick={() => open("Preparando el ejemplo…", () => post<Dataset>("/api/sample"))}>
                  Probar con un ejemplo
                </button>
                {way && (
                  <button className="link" onClick={() => setAsked(true)}>
                    Instalar la aplicación
                  </button>
                )}
              </motion.div>
              <motion.p variants={RISE} className="formats">
                Excel · CSV · JSON · Parquet · PDF · SPSS · Stata · SAS
                {health.data && <><br />Hasta {health.data.max_upload_mb} MB. Los archivos se borran a las {health.data.ttl_hours} horas.</>}
              </motion.p>
            </motion.div>
          )}
          <input
            ref={input}
            type="file"
            hidden
            // Algunos teléfonos apagan archivos válidos si se filtra por extensión: ahí se deja elegir cualquiera.
            accept={window.matchMedia("(pointer: coarse)").matches ? undefined : health.data?.extensions.map((e) => `.${e}`).join(",")}
            onChange={(e) => {
              upload(e.target.files?.[0]);
              e.target.value = "";
            }}
          />
        </div>
        <figure className="artwork">
          <Mosaic />
          <figcaption>Cada cuadro es un dato: sueltos y con errores al llegar, en orden al terminar.</figcaption>
        </figure>
        </div>
      </section>

      {!!recent.data?.length && (
        <section className="recent">
          <h2>Seguir donde lo dejó</h2>
          <ul>
            <AnimatePresence>
              {recent.data.map((d) => (
                <motion.li layout key={d.id} initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }}>
                  <Link to={`/d/${d.id}`}>
                    <strong>{d.filename}</strong>
                    <small>
                      {int(d.rows)} filas · {d.columns} columnas · {bytes(d.size)}
                    </small>
                    <ArrowRight size={16} className="go" />
                  </Link>
                  <button
                    className="icon-btn"
                    aria-label={`Eliminar ${d.filename}`}
                    onClick={async () => {
                      if (!window.confirm(`¿Eliminar «${d.filename}»?`)) return;
                      await remove(`/api/datasets/${d.id}`).catch((e: Error) => toast(e.message, "error"));
                      localStorage.removeItem(`nexora.steps.${d.id}`);
                      recent.refetch();
                    }}
                  >
                    <Trash2 size={15} />
                  </button>
                </motion.li>
              ))}
            </AnimatePresence>
          </ul>
        </section>
      )}

      <Why
        onStart={() => {
          window.scrollTo({ top: 0, behavior: "smooth" });
          input.current?.click();
        }}
      />

      <InstallPrompt way={way} asked={asked} onClose={() => setAsked(false)} />

      <Modal open={pasting} onClose={() => setPasting(false)} title="Pegar datos" subtitle="Copie celdas de Excel o Google Sheets, texto CSV o JSON.">
        <textarea className="paste" autoFocus value={pasted} onChange={(e) => setPasted(e.target.value)} placeholder={"nombre\tedad\nAna\t31"} />
        <div className="modal-actions">
          <button
            className="btn primary"
            disabled={!pasted.trim()}
            onClick={() => {
              setPasting(false);
              open("Leyendo lo que pegó…", () => post<Dataset>("/api/paste", { text: pasted }));
            }}
          >
            Limpiar estos datos
          </button>
        </div>
      </Modal>
    </div>
  );
}
