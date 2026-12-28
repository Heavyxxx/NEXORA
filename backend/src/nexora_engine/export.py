"""Escribir el resultado: datos limpios, reporte, receta y script reproducible."""

from __future__ import annotations

import html
import io
import json
import os
import re
import sqlite3
import tempfile
import zipfile
from datetime import datetime

import polars as pl

from nexora_engine import __version__

FORMATS: dict[str, tuple[str, str]] = {
    # formato: (extensión, tipo MIME)
    "xlsx": ("xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    "csv": ("csv", "text/csv; charset=utf-8"),
    "tsv": ("tsv", "text/tab-separated-values; charset=utf-8"),
    "parquet": ("parquet", "application/vnd.apache.parquet"),
    "json": ("json", "application/json"),
    "jsonl": ("jsonl", "application/x-ndjson"),
    "feather": ("feather", "application/vnd.apache.arrow.file"),
    "sqlite": ("db", "application/vnd.sqlite3"),
    "dictionary": ("csv", "text/csv; charset=utf-8"),
    "report": ("html", "text/html; charset=utf-8"),
    "changes": ("csv", "text/csv; charset=utf-8"),
    "recipe": ("json", "application/json"),
    "script": ("py", "text/x-python; charset=utf-8"),
    "zip": ("zip", "application/zip"),
}


class ExportError(ValueError):
    pass


def _csv(frame: pl.DataFrame, separator: str = ",", safe: bool = False, null_text: str = "") -> bytes:
    if safe:
        # Evita que una hoja de cálculo ejecute como fórmula un texto que venga del archivo.
        frame = frame.with_columns(
            pl.when(pl.col(c).str.contains(r"^[=@\t\r]|^[+\-][^\d\s.]"))
            .then(pl.lit("'") + pl.col(c))
            .otherwise(pl.col(c))
            .alias(c)
            for c, t in frame.schema.items()
            if t == pl.String
        )
    # La marca BOM hace que Excel reconozca los acentos.
    return b"\xef\xbb\xbf" + frame.write_csv(separator=separator, null_value=null_text).encode("utf-8")


def _xlsx(frame: pl.DataFrame, log: list[dict], null_text: str = "") -> bytes:
    import xlsxwriter

    if frame.height >= 1_048_576 or frame.width > 16_384:
        raise ExportError("Excel no admite tantas filas o columnas. Descargue en CSV o Parquet.")
    buffer = io.BytesIO()
    book = xlsxwriter.Workbook(buffer, {"in_memory": True, "strings_to_formulas": False, "strings_to_urls": False, "nan_inf_to_errors": True})
    head = book.add_format({"bold": True, "font_color": "#FFFFFF", "bg_color": "#5B3474", "valign": "vcenter"})
    sheet = book.add_worksheet("Datos limpios")
    formats = {"date": book.add_format({"num_format": "yyyy-mm-dd"}), "datetime": book.add_format({"num_format": "yyyy-mm-dd hh:mm:ss"})}
    for j, name in enumerate(frame.columns):
        series = frame[name]
        sheet.write_string(0, j, name, head)
        sample = series.head(500).drop_nulls().cast(pl.String)
        width = max(len(name), int(sample.str.len_chars().max() or 0)) + 3
        fmt = formats["date"] if series.dtype == pl.Date else formats["datetime"] if series.dtype.is_temporal() else None
        sheet.set_column(j, j, min(max(width, 9), 48), fmt)
        for i, value in enumerate(series.to_list(), 1):
            if value is None:
                if null_text:
                    sheet.write_string(i, j, null_text)
                continue
            if isinstance(value, str):
                sheet.write_string(i, j, value[:32767])
            else:
                sheet.write(i, j, value)
    sheet.freeze_panes(1, 0)
    sheet.autofilter(0, 0, max(frame.height, 1), frame.width - 1)
    if log:
        notes = book.add_worksheet("Cambios aplicados")
        notes.set_column(0, 0, 70)
        notes.set_column(1, 2, 18)
        notes.write_row(0, 0, ["Paso", "Celdas cambiadas", "Filas eliminadas"], head)
        for i, entry in enumerate(log, 1):
            notes.write_string(i, 0, entry["description"])
            notes.write_number(i, 1, entry["cells_changed"])
            notes.write_number(i, 2, max(entry["rows_removed"], 0))
    book.close()
    return buffer.getvalue()


def _sqlite(frame: pl.DataFrame) -> bytes:
    def quote(name: str) -> str:
        return '"' + name.replace('"', '""') + '"'

    if len({c.lower() for c in frame.columns}) != frame.width:
        raise ExportError("SQLite no distingue mayúsculas en los nombres: renombre las columnas repetidas.")
    types = ["INTEGER" if t.is_integer() or t == pl.Boolean else "REAL" if t.is_numeric() else "TEXT" for t in frame.dtypes]
    handle, path = tempfile.mkstemp(suffix=".db")
    os.close(handle)
    try:
        con = sqlite3.connect(path)
        columns = ", ".join(f"{quote(c)} {t}" for c, t in zip(frame.columns, types, strict=True))
        con.execute(f"CREATE TABLE datos ({columns})")
        rows = frame.with_columns(pl.col(c).cast(pl.String) for c, t in frame.schema.items() if t.is_temporal()).iter_rows()
        con.executemany(f"INSERT INTO datos VALUES ({', '.join('?' * frame.width)})", rows)
        con.commit()
        con.close()
        with open(path, "rb") as f:
            return f.read()
    finally:
        os.unlink(path)


def dictionary(frame: pl.DataFrame, labels: dict[str, str]) -> pl.DataFrame:
    """Diccionario de datos: una fila por columna."""
    rows = []
    for name in frame.columns:
        s = frame[name]
        filled = s.drop_nulls()
        ordered = filled.len() and (s.dtype.is_numeric() or s.dtype.is_temporal())
        rows.append({
            "columna": name,
            "tipo": labels.get(name, str(s.dtype)),
            "filas": s.len(),
            "nulos": s.null_count(),
            "porcentaje_nulos": round(100 * s.null_count() / s.len(), 2) if s.len() else 0.0,
            "distintos": filled.n_unique(),
            "minimo": str(filled.min()) if ordered else None,
            "maximo": str(filled.max()) if ordered else None,
            "ejemplos": " | ".join(filled.unique(maintain_order=True).head(3).cast(pl.String).to_list()),
        })
    return pl.DataFrame(rows, infer_schema_length=None)


def safe_stem(name: str) -> str:
    """Nombre de archivo sin caracteres que Windows o macOS no admiten."""
    return re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", name).strip(" .")[:120]


def recipe_json(steps: list[dict]) -> bytes:
    return json.dumps({"nexora_recipe": 1, "version": __version__, "steps": steps}, ensure_ascii=False, indent=2).encode("utf-8")


def script(steps: list[dict], source: str) -> bytes:
    steps_text = json.dumps(steps, ensure_ascii=False, indent=2)
    return f'''"""Limpieza reproducible generada por NEXORA {__version__}.

Requiere el motor de NEXORA:  pip install -e ruta/a/Nexora/backend
Uso:  python limpiar.py archivo_de_entrada [salida.csv|.xlsx|.parquet]
"""

import json
import sys

from nexora_engine.__main__ import clean_file

STEPS = json.loads(r"""
{steps_text.replace('"""', chr(92) + '"' + chr(92) + '"' + chr(92) + '"')}
""")

source = sys.argv[1] if len(sys.argv) > 1 else {source!r}
target = sys.argv[2] if len(sys.argv) > 2 else "datos_limpios.csv"
clean_file(source, target, STEPS)
'''.encode()


def report(name: str, before: dict, after: dict, log: list[dict], health_before: float, health_after: float, columns: list[dict],
           checks: dict | None = None, pending: list[dict] | None = None) -> bytes:
    esc = html.escape

    def card(label: str, a, b) -> str:
        return f"<div class='card'><span>{label}</span><strong>{b}</strong><small>antes: {a}</small></div>"

    steps = "".join(
        f"<tr><td>{esc(e['description'])}{''.join(f'<small>{esc(n)}</small>' for n in e['notes'])}</td>"
        f"<td>{e['cells_changed']:,}</td><td>{max(e['rows_removed'], 0):,}</td></tr>"
        for e in log
    ) or "<tr><td colspan='3'>No se aplicaron cambios.</td></tr>"
    cols = "".join(
        f"<tr><td>{esc(c['name'])}</td><td>{esc(c['label'])}</td><td>{c['missing']:,}</td><td>{c['unique']:,}</td></tr>" for c in columns
    )
    integrity = ""
    if checks:
        integrity = (
            "<h2>Certificado de integridad</h2><div class='cards'>"
            f"<div class='card'><span>Celdas modificadas</span><strong>{checks['changed']:,}</strong></div>"
            f"<div class='card'><span>Valores con contenido que se vaciaron</span><strong>{checks['emptied']:,}</strong></div>"
            f"<div class='card'><span>Cifras o fechas que no coinciden</span><strong>{checks['altered']:,}</strong></div>"
            f"<div class='card'><span>Conversiones comprobadas</span><strong>{checks['verified']:,}</strong></div></div>"
            "<p>La comprobación compara cada número y fecha convertidos contra el texto original. "
            "No puede saber si el dato original era correcto.</p>"
        )
    if pending:
        integrity += "<h2>Pendiente de decisión (no se modificó)</h2><ul>" + "".join(
            f"<li><b>{esc(i['title'])}.</b> {esc(i['detail'])}</li>" for i in pending) + "</ul>"
    document = f"""<!doctype html><html lang="es"><head><meta charset="utf-8"><title>Reporte de limpieza · {esc(name)}</title>
<style>body{{font:15px/1.55 system-ui,sans-serif;color:#23122F;max-width:900px;margin:40px auto;padding:0 20px}}
h1{{font-size:2rem;margin-bottom:0}}h2{{margin-top:36px}}.cards{{display:flex;gap:12px;flex-wrap:wrap}}
.card{{flex:1;min-width:150px;border:1px solid #E6D9F0;border-radius:14px;padding:14px}}.card strong{{display:block;font-size:1.7rem;color:#5B3474}}
.card span,.card small,td small{{color:#6B5878;display:block;font-size:.8rem}}table{{border-collapse:collapse;width:100%}}
td,th{{border-bottom:1px solid #EFE7F6;padding:8px;text-align:left;vertical-align:top}}</style></head><body>
<h1>Reporte de limpieza</h1><p>{esc(name)} · {datetime.now():%Y-%m-%d %H:%M} · NEXORA {__version__}</p>
<div class="cards">{card("Celdas sin pendientes", f"{health_before:g}%", f"{health_after:g}%")}{card("Filas", f"{before['rows']:,}", f"{after['rows']:,}")}
{card("Columnas", before["columns"], after["columns"])}{card("Celdas vacías", f"{before['missing']:,}", f"{after['missing']:,}")}
{card("Filas repetidas", f"{before['duplicates']:,}", f"{after['duplicates']:,}")}</div>
{integrity}
<h2>Cambios aplicados</h2><table><tr><th>Paso</th><th>Celdas cambiadas</th><th>Filas eliminadas</th></tr>{steps}</table>
<h2>Columnas resultantes</h2><table><tr><th>Columna</th><th>Tipo</th><th>Vacíos</th><th>Distintos</th></tr>{cols}</table>
</body></html>"""
    return document.encode("utf-8")


def data_bytes(frame: pl.DataFrame, fmt: str, log: list[dict], safe: bool = False, null_text: str = "") -> bytes:
    if fmt == "csv":
        return _csv(frame, ",", safe, null_text)
    if fmt == "tsv":
        return _csv(frame, "\t", safe, null_text)
    if fmt == "xlsx":
        return _xlsx(frame, log, null_text)
    if fmt == "sqlite":
        return _sqlite(frame)
    if fmt == "json":
        return frame.write_json().encode("utf-8")
    if fmt == "jsonl":
        return frame.write_ndjson().encode("utf-8")
    buffer = io.BytesIO()
    if fmt == "parquet":
        frame.write_parquet(buffer, compression="zstd")
    elif fmt == "feather":
        frame.write_ipc(buffer)
    else:
        raise ExportError(f"Formato de salida desconocido: {fmt}")
    return buffer.getvalue()


def bundle(files: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, content in files.items():
            zf.writestr(name, content)
    return buffer.getvalue()
