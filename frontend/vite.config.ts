import { createHash } from "node:crypto";
import { readdirSync, readFileSync } from "node:fs";

import react from "@vitejs/plugin-react";
import type { Plugin } from "vite";
import { defineConfig } from "vitest/config";

/** Publica sw.js con la lista de archivos de esta versión, para que la interfaz abra sin esperar al servidor. */
function offlineShell(): Plugin {
  return {
    name: "nexora-offline-shell",
    apply: "build",
    enforce: "post",
    generateBundle(_, bundle) {
      const built = Object.keys(bundle).filter((f) => /\.(js|css|woff2|webp|svg|png)$/.test(f));
      // De las letras solo hacen falta las latinas; las demás se guardan si algún día se usan.
      const files = built.filter((f) => !f.endsWith(".woff2") || /latin-(wght|ext)/.test(f)).filter((f) => !/(cyrillic|greek|vietnamese)/.test(f));
      const extra = readdirSync("public", { recursive: true, encoding: "utf8" }).map((f) => f.replaceAll("\\", "/")).filter((f) => /\.(webp|svg|png|ico|json)$/.test(f));
      const hash = createHash("sha1").update(readFileSync("index.html")).update(readFileSync("src/sw.js"));
      for (const f of [...built].sort()) hash.update(f);
      for (const f of [...extra].sort()) hash.update(readFileSync(`public/${f}`));
      const source = readFileSync("src/sw.js", "utf8")
        .replace("__VERSION__", hash.digest("hex").slice(0, 10))
        .replace("[/* ARCHIVOS */]", JSON.stringify([...files, ...extra]));
      this.emitFile({ type: "asset", fileName: "sw.js", source });
      // GitHub Pages muestra 404.html en las direcciones internas (/d/…): así abre la app y no un error.
      const page = bundle["index.html"];
      if (page?.type === "asset") this.emitFile({ type: "asset", fileName: "404.html", source: page.source });
    },
  };
}

// En desarrollo, las peticiones a /api se redirigen al backend local (puerto 8000).
// En producción, el frontend usa VITE_API_BASE_URL (ver .env.example).
export default defineConfig({
  // En GitHub Pages la app vive en una carpeta (/NEXORA/); en Render, en la raíz.
  base: process.env.BASE_PATH || "/",
  plugins: [react(), offlineShell()],
  server: {
    port: 5173,
    proxy: { "/api": { target: "http://127.0.0.1:8000", changeOrigin: true } },
  },
  build: {
    target: "es2022",
    chunkSizeWarningLimit: 1500, // Plotly se carga aparte y solo cuando hay una gráfica
  },
  test: { environment: "node", include: ["src/**/*.test.ts"] },
});
