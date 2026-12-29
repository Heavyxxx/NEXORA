import "@fontsource-variable/dm-sans";
import "@fontsource-variable/jetbrains-mono";
import "./styles.css";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MotionConfig } from "motion/react";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { createBrowserRouter, RouterProvider } from "react-router";

import { Home } from "./components/Home";
import { ToastProvider } from "./components/ui";
import { Workspace } from "./components/Workspace";
import { registerShell, wake } from "./server";
import { followScreen } from "./statusBar";

// Desde el primer instante: mientras pasa la firma, el servidor ya se está despertando.
void wake().catch(() => undefined);
registerShell();

const queryClient = new QueryClient({
  defaultOptions: { queries: { staleTime: 30_000, refetchOnWindowFocus: false, retry: 1 } },
});

const router = createBrowserRouter([
  { path: "/d/:id", element: <Workspace /> },
  { path: "*", element: <Home /> },
], { basename: import.meta.env.BASE_URL });

const start = () => {
  createRoot(document.getElementById("root")!).render(
    <StrictMode>
      <QueryClientProvider client={queryClient}>
        <MotionConfig reducedMotion="user">
          <ToastProvider>
            <RouterProvider router={router} />
          </ToastProvider>
        </MotionConfig>
      </QueryClientProvider>
    </StrictMode>,
  );
  followScreen();
};

// La firma «Yago» (index.html) va primero; la portada entra completa cuando termina.
const signature = (window as Window & { Yago?: { lista: Promise<void> } }).Yago?.lista;
if (signature) void signature.then(start);
else start();
