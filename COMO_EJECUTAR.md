# Cómo usar NEXORA en tu computadora

## Lo fácil

Haz **doble clic en `iniciar.bat`**. La primera vez instala lo que falte (tarda unos minutos); después abre
directo en <http://localhost:8000>. Para salir, cierra la ventana negra.

Necesitas Python 3.12 o superior y Node.js 20 o superior.

## Para modificar el código

Dos terminales, abiertas en la carpeta del proyecto:

```powershell
# Terminal 1: motor y API
cd backend
.venv\Scripts\uvicorn nexora_api.main:app

# Terminal 2: interfaz con recarga automática → http://localhost:5173
cd frontend
npm run dev
```

La interfaz se actualiza sola. Si cambias el motor o la API, detén la terminal 1 (Ctrl+C) y vuelve a ejecutarla.

Si cambias la interfaz y quieres verla con `iniciar.bat`, ejecuta antes `npm run build` en `frontend`.

## Sin abrir la aplicación (para automatizar)

```powershell
# desde la carpeta del proyecto
# Limpieza automática
backend\.venv\Scripts\nexora datos.xlsx -o limpio.csv
# Con una receta guardada desde la aplicación
backend\.venv\Scripts\nexora datos_de_marzo.csv -o limpio.parquet -r receta.json
```

## Comprobar que todo funciona

```powershell
cd backend ; .venv\Scripts\python -m pytest -q
cd ..\frontend ; npm test
```
