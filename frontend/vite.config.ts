import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// En desarrollo, las peticiones a /api se redirigen al backend local (puerto 8000).
// En producción, el frontend usa VITE_API_BASE_URL (ver .env.example).
export default defineConfig({
  plugins: [react()],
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
