import { Download, House } from "lucide-react";

import { Modal } from "./ui";

export function LeaveDialog({ open, hours, changes, onStay, onLeave, onDownload }: {
  open: boolean; hours?: number; changes: number; onStay: () => void; onLeave: () => void; onDownload: () => void;
}) {
  return (
    <Modal open={open} onClose={onStay} title="Va a volver al inicio">
      <div className="leave">
        <p>
          Su archivo {changes ? "y sus cambios se conservan" : "se conserva"} por un tiempo{hours ? ` (hasta ${hours} horas)` : ""}. Mientras
          tanto lo encontrará en «Seguir donde lo dejó».
        </p>
        <p className="muted">{changes ? "Para no depender de eso, descargue su archivo limpio antes de salir." : "Aún no ha hecho cambios."}</p>
        <div className="leave-actions">
          <button className="btn primary" onClick={onLeave}>
            <House size={16} /> Ir al inicio
          </button>
          <button className="btn" onClick={onDownload}>
            <Download size={16} /> Descargar antes
          </button>
          <button className="link" onClick={onStay}>
            Seguir aquí
          </button>
        </div>
      </div>
    </Modal>
  );
}
