# NEXORA · Limpiador de datos

**Datos sucios entran, datos limpios salen.**

NEXORA lee casi cualquier archivo tabular, detecta lo que está mal, lo corrige (solo o paso a paso) y entrega el
resultado junto con la receta para repetirlo. El archivo original nunca se modifica.

## Qué hace

| | |
|---|---|
| **Lee** | CSV, TSV, TXT, Excel (xlsx, xlsm, xlsb, xls), ODS, JSON, JSON Lines, Parquet, Feather, SQLite, HTML, PDF con tablas, SPSS, Stata, SAS y datos pegados. Detecta codificación, separador y la fila real del encabezado. |
| **Detecta** | Números y fechas guardados como texto, acentos rotos, espacios invisibles, vacíos disfrazados, correos y teléfonos mal escritos, Sí/No inconsistentes, variantes de un mismo valor, errores de tecleo, duplicados y valores extremos. |
| **Corrige** | Limpieza automática al subir y más de 30 operaciones: convertir tipos, rellenar vacíos, unificar valores parecidos, dividir y unir columnas, filtrar, validar rangos, tratar atípicos, normalizar escalas y anonimizar. |
| **Muestra** | Puntuación de salud, celdas cambiadas resaltadas con su valor anterior, perfil de cada columna, deshacer y rehacer. |
| **Entrega** | Excel, CSV, TSV, Parquet, Feather, JSON, JSON Lines, SQLite, reporte HTML, receta y script de Python. |

### El porcentaje «sin pendientes»

Celdas que no tienen nada por resolver, entre el total de celdas. Cada celda cuenta una sola vez, el número se
redondea hacia abajo y **solo marca 100 cuando no queda ningún hallazgo**: cada uno se corrige o se acepta con
«Dejar como está», que queda anotado en la receta, el historial y el reporte. Si después aparecen más celdas con el
mismo problema, vuelve a preguntar. Los vacíos y los valores extremos también cuentan hasta que usted decide.
Aparte se muestra la completitud (celdas con dato), que no cambia al aceptar un vacío.

Un 100 significa «todo revisado», no «todo dato es verdadero».

### Contenido sin sentido, también lo que usted escriba

Cada cambio, manual o automático, vuelve a revisar toda la tabla. Se señalan, sin corregirlos solos:

- texto que son solo puntos, símbolos o teclas al azar;
- nombres con cifras o símbolos, de una sola letra o con mayúsculas distintas al resto;
- matrículas, boletas, folios o claves con un formato distinto al de la mayoría;
- calificaciones fuera de la escala (0–10 o 0–100), edades, porcentajes y cantidades imposibles, fechas imposibles.

Varias de estas reglas se activan por el **nombre de la columna** (Nombre, Matrícula, Calificación, Edad…). Ningún
programa detecta un dato falso pero posible, como un 8 escrito donde iba un 7.

## Limpieza al subir, sin adivinar

Al subir un archivo, la limpieza automática se aplica sola. Su regla es **no adivinar y no destruir**:

- Solo elimina filas y columnas completamente vacías. Las filas repetidas se señalan y usted decide.
- Lo que no se puede interpretar con certeza se deja como está. Ejemplos: `1.500` (¿mil quinientos o uno y medio?),
  `03/04/2024` sin más pistas en la columna, monedas o unidades mezcladas, `NA` junto a códigos de país.
- Esos casos aparecen en **Revisar**, con todas las formas de resolverlos.
- Los correos y teléfonos no válidos se conservan y se cuentan.

### Dónde modificar

Una sola cabecera con todo a la vista: las cuatro vistas, deshacer, **Herramientas** (Ctrl+K), **Historial**, el menú
«…» (cómo se leyó, claro u oscuro, volver al inicio) y **Descargar**.

- **Revisar:** arriba, el porcentaje y el **tapiz**: un hilo por columna, de la primera fila a la última, con lo que
  falta, lo corregido y lo vacío (cuentas exactas del motor). Un toque lleva a esas filas. Abajo, los hallazgos, las
  opciones para resolver cada uno, la vista previa antes de aplicar y las filas afectadas.
- **Datos:** la tabla. Lo pendiente se marca en ámbar; se puede ordenar la vista, filtrar, renombrar columnas, corregir
  una celda con doble clic y quitar filas. En archivos grandes no se editan celdas ni filas.
- **Explorar:** completitud por columna, distribuciones, fechas en el tiempo y correlación entre columnas numéricas.
- **Columnas:** renombrar, reordenar, quitar y descargar el diccionario de datos.

En el teléfono hay una barra inferior (Revisar, Datos, Explorar, Columnas, Más): cada hallazgo se abre en pantalla
completa y las filas se ven como fichas editables (o como tabla). Al volver al inicio siempre se avisa antes.

El nombre del archivo limpio se escribe arriba, y al descargar se elige cómo escribir los nulos. El botón de sol o
luna cambia entre modo claro (Lila) y oscuro (Berenjena).

### Cómo comprobar el resultado

- **Integridad comprobada:** celdas modificadas, valores vaciados, cifras o fechas que no coinciden y filas eliminadas.
- **Bitácora:** cada celda cambiada, con su valor anterior y el nuevo.
- **Reporte:** resumen del antes y después, con las decisiones pendientes.

Ninguna herramienta puede saber si un dato original es verdadero (una edad de 430 bien escrita sigue siendo 430).
Revise los avisos antes de entregar un trabajo.

## Archivos grandes

CSV, TSV, TXT, DAT y Parquet de más de 60 MB (hasta 4 GB) se procesan por lotes:

- La pantalla trabaja con una muestra de 100,000 filas; el porcentaje, los hallazgos y las gráficas son de la muestra.
- «Eliminar repetidas» debe ser el último cambio (después solo se puede dejar cosas como están).
- Los pasos automáticos se comprueban contra **todas** las filas y la descarga procesa el archivo completo.
- Las correcciones de valores señalados solo alcanzan los que aparecen en la muestra.
- Se descarga como CSV, TSV o Parquet. No hay bitácora ni reporte.
- No están disponibles las operaciones que necesitan toda la columna a la vez (ordenar, rellenar con la mediana,
  atípicos, escalas).

Como referencia, 3.5 millones de filas (194 MB) tardaron unos 3 minutos y medio en exportarse, con menos de
0.5 GB de memoria, en una computadora de 8 GB.

## PDF

Las tablas con bordes se leen celda por celda. Si el PDF no tiene bordes, las columnas se deducen por la posición del
texto y la app lo avisa para que compare con el original. Los PDF escaneados (imágenes) no se admiten.

## Cómo ejecutarlo

Doble clic en `iniciar.bat` (Windows). Detalles en [COMO_EJECUTAR.md](COMO_EJECUTAR.md).

## Cómo está hecho

```
backend/src/nexora_engine/   Motor en Python (Polars): lectura, diagnóstico, operaciones, exportación
backend/src/nexora_api/      API FastAPI; archivos temporales en disco, sin base de datos
frontend/                    React + TypeScript
```

Para añadir una operación basta registrarla en `steps.py`: el formulario aparece solo en la interfaz.

## Abre sin esperar al servidor

El plan gratuito de Render duerme el servidor a los 15 minutos sin visitas y tarda cerca de un minuto en despertarlo.
Para que eso no detenga a nadie:

- la interfaz se guarda en el dispositivo (`frontend/src/sw.js`) y desde la segunda visita abre de inmediato, incluso con
  el servidor dormido; los datos nunca se guardan ahí;
- al abrir se despierta el servidor por detrás (`frontend/src/server.ts`), y un archivo subido mientras tanto espera su turno;
- mientras la app está a la vista no se deja dormir, porque los archivos son temporales.

La interfaz también se publica en GitHub Pages: **https://heavyxxx.github.io/NEXORA/**. Ahí abre de inmediato desde la
primera visita y usa el motor de Render. `.github/workflows/pages.yml` la compila sola en la rama `gh-pages` con cada
cambio (Settings → Pages → *Deploy from a branch* → `gh-pages`, `/ (root)`). No sirve publicar `main` directamente:
el código necesita compilarse. La API acepta esa dirección en `cors_origins` (`config.py`).

## Publicarlo gratis en Render

No sirve un **Static Site**: el motor es Python y necesita un servidor. Es un **Web Service** con Docker, descrito en
[`render.yaml`](render.yaml) y [`Dockerfile`](Dockerfile).

1. En <https://dashboard.render.com> elija **New → Blueprint**.
2. Conecte este repositorio y confirme con **Deploy Blueprint**. No hay que escribir comandos.
3. Espere a que termine la construcción y abra la dirección `onrender.com` que le muestra.

En el plan gratuito el servicio se duerme tras 15 minutos sin visitas (la primera carga tarda alrededor de un minuto),
**los archivos subidos se pierden al dormirse o reiniciarse**, y tiene poca memoria y procesador: por eso los límites
son 20 MB y 150 000 filas. No hay cuentas de usuario: no suba datos personales ni confidenciales.

## Licencia

[MIT](LICENSE)
