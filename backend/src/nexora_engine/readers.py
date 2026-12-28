"""Lectura de cualquier fuente tabular a una tabla de texto de Polars.

CSV, Excel, ODS, HTML, PDF y JSON se leen *como texto*: así no se pierden ceros a la
izquierda ni se descartan valores en silencio. La limpieza decide después los tipos.
Parquet, Arrow y los formatos estadísticos ya traen tipos y se respetan.
"""

from __future__ import annotations

import csv
import io
import json
import os
import re
import sqlite3
import tempfile
import zipfile
from bisect import bisect_right
from collections import Counter
from contextlib import contextmanager
from html.parser import HTMLParser

import polars as pl
from pydantic import BaseModel, Field

from nexora_engine.sniffing import SAMPLE_BYTES, sniff_csv


class ReadOptions(BaseModel):
    sheet: str | None = None
    header_row: int | None = Field(None, ge=0, le=1000, description="0 = sin encabezado. Vacío = detectar.")
    delimiter: str | None = None
    encoding: str | None = None


class ReadResult(BaseModel):
    model_config = {"arbitrary_types_allowed": True}

    frame: pl.DataFrame
    format: str
    options: ReadOptions
    sheets: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class ReadError(ValueError):
    pass


EXTENSIONS = {
    "csv": "csv", "tsv": "csv", "txt": "csv", "dat": "csv",
    "xlsx": "excel", "xlsm": "excel", "xlsb": "excel", "xls": "excel", "ods": "excel",
    "json": "json", "jsonl": "jsonl", "ndjson": "jsonl",
    "parquet": "parquet", "feather": "arrow", "arrow": "arrow", "ipc": "arrow",
    "db": "sqlite", "sqlite": "sqlite", "sqlite3": "sqlite",
    "html": "html", "htm": "html",
    "pdf": "pdf",
    "sav": "stat", "zsav": "stat", "dta": "stat", "sas7bdat": "stat", "xpt": "stat",
}


def detect_format(filename: str, head: bytes) -> str:
    ext = filename.lower().rsplit(".", 1)[-1] if "." in filename else ""
    kind = EXTENSIONS.get(ext)
    if kind is None:
        raise ReadError(f"No sé leer archivos «.{ext}». Formatos: {', '.join(sorted(EXTENSIONS))}.")
    # Muchos sistemas exportan «.xls» que en realidad son HTML o texto.
    if kind == "excel" and not head.startswith((b"PK", b"\xd0\xcf\x11\xe0")):
        return "html" if head.lstrip()[:1] == b"<" else "csv"
    return kind


# ───────────────────────── encabezados ─────────────────────────


def _looks_numeric(value: str) -> bool:
    return bool(re.fullmatch(r"\s*[$€]?\s*-?[\d.,]+\s*%?\s*", value))


def guess_header_row(rows: list[list[str | None]]) -> int:
    """Devuelve la fila (desde 1) del encabezado; 0 si parece que no hay.

    Salta los títulos y notas que muchas hojas de cálculo ponen encima de la tabla.
    """
    filled = [sum(1 for v in r if v not in (None, "")) for r in rows]
    if not filled:
        return 0
    typical = sorted(filled)[int(len(filled) * 0.8)]
    for i, row in enumerate(rows[:25]):
        cells = [v for v in row if v not in (None, "")]
        if len(cells) >= max(1, typical * 0.6):
            numeric = sum(1 for v in cells if _looks_numeric(v))
            return 0 if numeric > len(cells) * 0.5 else i + 1
    return 1


def unique_names(names: list) -> list[str]:
    seen: set[str] = set()
    out = []
    for i, raw in enumerate(names):
        base = re.sub(r"\s+", " ", str(raw if raw is not None else "")).strip() or f"columna_{i + 1}"
        if base == "__row__":
            base = "fila"
        name, n = base, 1
        while name in seen:
            n += 1
            name = f"{base}_{n}"
        seen.add(name)
        out.append(name)
    return out


def _with_header(matrix: pl.DataFrame, header_row: int | None) -> tuple[pl.DataFrame, int, list[str]]:
    notes: list[str] = []
    if header_row is None:
        header_row = guess_header_row([list(r) for r in matrix.head(200).iter_rows()])
        if header_row > 1:
            notes.append(f"El encabezado está en la fila {header_row}; se omitieron los títulos de arriba.")
        elif header_row == 0:
            notes.append("No se detectó encabezado: las columnas se nombraron automáticamente.")
    if header_row:
        if header_row > matrix.height:
            raise ReadError("La fila de encabezado indicada no existe.")
        names = unique_names(list(matrix.row(header_row - 1)))
        body = matrix.slice(header_row)
    else:
        names = unique_names([None] * matrix.width)
        body = matrix
    return body.rename(dict(zip(body.columns, names, strict=True))), header_row, notes


def _matrix(rows: list[list]) -> pl.DataFrame:
    """Lista de filas (posiblemente desiguales) → tabla de texto sin encabezado."""
    width = max((len(r) for r in rows), default=0)
    if not width:
        raise ReadError("No se encontraron datos.")
    data = [
        pl.Series(f"c{i}", [None if i >= len(r) or r[i] is None else str(r[i]) for r in rows], dtype=pl.String)
        for i in range(width)
    ]
    return pl.DataFrame(data)


@contextmanager
def _temp_file(data: bytes, suffix: str):
    handle, path = tempfile.mkstemp(suffix=suffix)
    try:
        with os.fdopen(handle, "wb") as f:
            f.write(data)
        yield path
    finally:
        os.unlink(path)


def _check_zip(data: bytes, limit: int) -> None:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            total = sum(i.file_size for i in zf.infolist())
    except zipfile.BadZipFile as exc:
        raise ReadError("El archivo está dañado.") from exc
    if total > limit:
        raise ReadError("El contenido descomprimido del archivo es demasiado grande.")


# ───────────────────────── formatos ─────────────────────────


def _read_csv(data: bytes, opts: ReadOptions):
    sniffed = sniff_csv(data)
    encoding = opts.encoding or sniffed.encoding
    delimiter = opts.delimiter or sniffed.delimiter
    if len(delimiter) != 1:
        raise ReadError("El separador debe ser un solo carácter.")
    try:
        content = data.decode(encoding).lstrip("\ufeff")
    except (UnicodeDecodeError, LookupError) as exc:
        if opts.encoding:
            raise ReadError(f"No se pudo decodificar el archivo como {encoding}.") from exc
        # La muestra engañó: hay bytes de otra codificación más adelante.
        encoding = "cp1252"
        content = data.decode(encoding, errors="replace")
    if "\x00" in content[:8192]:
        raise ReadError("El archivo contiene datos binarios: no parece texto.")
    try:
        sample = list(csv.reader(io.StringIO(content[:SAMPLE_BYTES]), delimiter=delimiter))
        width = max((len(r) for r in sample), default=0)
        if not width:
            raise ReadError("El archivo no contiene datos.")
        matrix = pl.read_csv(
            io.BytesIO(content.encode("utf-8")),
            separator=delimiter,
            has_header=False,
            schema={f"c{i}": pl.String for i in range(width)},
        )
    except (pl.exceptions.PolarsError, csv.Error):
        # CSV mal formado (comillas sueltas…): lector tolerante de Python.
        matrix = _matrix(list(csv.reader(io.StringIO(content), delimiter=delimiter)))
    names = {",": "coma", ";": "punto y coma", "\t": "tabulador", "|": "barra vertical"}
    notes = [f"Separador: {names.get(delimiter, delimiter)} · codificación: {encoding}."]
    frame, header, more = _with_header(matrix, opts.header_row)
    return frame, ReadOptions(delimiter=delimiter, encoding=encoding, header_row=header), [], notes + more


def _read_excel(data: bytes, opts: ReadOptions):
    import fastexcel

    try:
        reader = fastexcel.read_excel(data)
        sheets = list(reader.sheet_names)
    except Exception as exc:  # fastexcel lanza varios tipos de error
        raise ReadError("No se pudo abrir el libro. ¿Está protegido con contraseña o dañado?") from exc
    sheet = opts.sheet or (sheets[0] if sheets else None)
    if sheet not in sheets:
        raise ReadError(f"La hoja «{sheet}» no existe.")
    try:
        matrix = reader.load_sheet(sheet, header_row=None, dtypes="string").to_polars()
    except Exception as exc:
        raise ReadError(f"No se pudo leer la hoja «{sheet}».") from exc
    if matrix.width == 0:
        raise ReadError(f"La hoja «{sheet}» está vacía.")
    frame, header, notes = _with_header(matrix.select(pl.all().cast(pl.String)), opts.header_row)
    if len(sheets) > 1:
        notes.insert(0, f"Hoja «{sheet}» ({len(sheets)} disponibles).")
    return frame, ReadOptions(sheet=sheet, header_row=header), sheets, notes


def _records_to_frame(records: list) -> pl.DataFrame:
    def flatten(value, prefix: str, out: dict) -> None:
        if isinstance(value, dict) and value:
            for k, v in value.items():
                flatten(v, f"{prefix}.{k}" if prefix else str(k), out)
        elif isinstance(value, list | dict):
            out[prefix] = json.dumps(value, ensure_ascii=False)
        elif isinstance(value, bool):
            out[prefix] = "true" if value else "false"
        else:
            out[prefix or "valor"] = None if value is None else str(value)

    rows, columns = [], {}
    for record in records:
        row: dict = {}
        flatten(record, "", row)
        rows.append(row)
        columns.update(dict.fromkeys(row))
    if not columns:
        raise ReadError("El JSON no contiene registros.")
    names = unique_names(list(columns))
    return pl.DataFrame(
        [pl.Series(n, [r.get(c) for r in rows], dtype=pl.String) for n, c in zip(names, columns, strict=True)]
    )


def _read_json(data: bytes, opts: ReadOptions, lines: bool):
    content = data.decode("utf-8-sig", errors="replace")
    try:
        payload = [json.loads(line) for line in content.splitlines() if line.strip()] if lines else json.loads(content)
    except (json.JSONDecodeError, RecursionError) as exc:
        raise ReadError(f"El JSON no es válido: {exc}") from exc
    sheets: list[str] = []
    sheet = None
    if isinstance(payload, dict):
        lists = {k: v for k, v in payload.items() if isinstance(v, list) and v}
        if lists:
            sheets = list(lists)
            sheet = opts.sheet if opts.sheet in lists else max(lists, key=lambda k: len(lists[k]))
            payload = lists[sheet]
        elif payload and all(isinstance(v, dict) for v in payload.values()):
            payload = [{"clave": k, **v} for k, v in payload.items()]
        else:
            payload = [payload]
    if not isinstance(payload, list):
        raise ReadError("El JSON debe contener una lista de registros.")
    if payload and all(isinstance(r, list) for r in payload):
        frame, header, _ = _with_header(_matrix(payload), opts.header_row)
    else:
        frame, header = _records_to_frame(payload), None
    return frame, ReadOptions(sheet=sheet, header_row=header), sheets, ["Los objetos anidados se aplanaron en columnas."]


class _Tables(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tables: list[list[list[str]]] = []
        self.stack: list[list[list[str]]] = []
        self.cell: list[str] | None = None
        self.span = 1

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self.stack.append([])
        elif tag == "tr" and self.stack:
            self.stack[-1].append([])
        elif tag in ("td", "th") and self.stack and self.stack[-1]:
            self.cell = []
            span = dict(attrs).get("colspan") or "1"
            self.span = min(int(span), 200) if span.isdigit() else 1

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self.cell is not None:
            value = " ".join("".join(self.cell).split())
            self.stack[-1][-1].extend([value] + [""] * (self.span - 1))
            self.cell = None
        elif tag == "table" and self.stack:
            table = [r for r in self.stack.pop() if r]
            if table:
                self.tables.append(table)

    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)


def _read_html(data: bytes, opts: ReadOptions):
    try:
        content = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        content = data.decode("cp1252", errors="replace")
    parser = _Tables()
    parser.feed(content)
    if not parser.tables:
        raise ReadError("No se encontraron tablas en el HTML.")
    named = {f"Tabla {i + 1} ({len(t)} filas)": t for i, t in enumerate(parser.tables)}
    sheet = opts.sheet if opts.sheet in named else max(named, key=lambda k: len(named[k]))
    frame, header, notes = _with_header(_matrix(named[sheet]), opts.header_row)
    return frame, ReadOptions(sheet=sheet, header_row=header), list(named), notes


def _pdf_lines(page) -> list[list[tuple[float, float, str]]]:
    """Renglones de una página; cada uno como segmentos (inicio, fin, texto) separados por huecos."""
    words = page.extract_words(keep_blank_chars=False, extra_attrs=["size"])
    lines: list[list[dict]] = []
    for word in sorted(words, key=lambda w: (w["top"], w["x0"])):
        if lines and abs(word["top"] - lines[-1][0]["top"]) <= word["size"] * 0.5:
            lines[-1].append(word)
        else:
            lines.append([word])
    out = []
    for line in lines:
        segments: list[tuple[float, float, str]] = []
        for w in sorted(line, key=lambda w: w["x0"]):
            if segments and w["x0"] - segments[-1][1] <= max(w["size"] * 0.55, 3.5):
                start, _, text = segments[-1]
                segments[-1] = (start, w["x1"], f"{text} {w['text']}")
            else:
                segments.append((w["x0"], w["x1"], w["text"]))
        out.append(segments)
    return out


def _table_from_text(pages: list) -> tuple[list[list[str]], int]:
    """Reconstruye una tabla sin bordes por la posición del texto. Devuelve (filas, renglones fuera de ella)."""
    lines = [line for page in pages for line in _pdf_lines(page)]
    sizes = Counter(len(line) for line in lines if len(line) > 1)
    if not sizes:
        return [], 0
    width = max(sizes, key=lambda n: (sizes[n], n))
    full = [line for line in lines if len(line) == width]
    if len(full) < 2:
        return [], 0
    starts = [min(line[i][0] for line in full) for i in range(width)]
    ends = [max(line[i][1] for line in full) for i in range(width)]
    limits = [(ends[i] + starts[i + 1]) / 2 for i in range(width - 1)]
    first = next(i for i, line in enumerate(lines) if len(line) == width)
    table, outside = [], 0
    for index, line in enumerate(lines):
        # Los títulos quedan antes de la tabla; dentro de ella, un renglón incompleto es una fila con huecos.
        if index < first or (len(line) == 1 and line[0][1] - line[0][0] > ends[0] - starts[0] + 60):
            outside += 1
            continue
        row = [""] * width
        for start, end, text in line:
            column = bisect_right(limits, (start + end) / 2)
            row[column] = f"{row[column]} {text}".strip()
        if table and row == table[0]:
            continue  # encabezado repetido en cada página
        table.append(row)
    return table, outside


def _read_pdf(data: bytes, opts: ReadOptions):
    import pdfplumber

    tables: dict[str, list] = {}
    notes: list[str] = []
    try:
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            if len(pdf.pages) > 300:
                raise ReadError("El PDF tiene más de 300 páginas.")
            for number, page in enumerate(pdf.pages, 1):
                for table in page.extract_tables():
                    cells = [[None if x is None else " ".join(x.split()) for x in row] for row in table or []]
                    # Un recuadro de una sola columna no es una tabla de datos.
                    if cells and len(cells[0]) > 1:
                        tables[f"Tabla {len(tables) + 1} (pág. {number})"] = cells
            if not tables:
                found, outside = _table_from_text(pdf.pages)
                if found:
                    tables["Tabla leída por posición"] = found
                    notes.append(f"Este PDF no tiene bordes: las columnas se dedujeron por la posición del texto "
                                 f"({len(found) - 1} filas, {outside} renglones fuera de la tabla). Compárelas con el original.")
    except ReadError:
        raise
    except Exception as exc:
        raise ReadError("No se pudo leer el PDF.") from exc
    if not tables:
        raise ReadError("No encontré tablas con texto en el PDF. Los PDF escaneados (imágenes) no se admiten.")
    # Una tabla que continúa en varias páginas: se unen las que tienen el mismo ancho.
    widths: dict[int, list] = {}
    for table in tables.values():
        rows = widths.setdefault(len(table[0]), [])
        rows.extend(table[1:] if rows and table[0] == rows[0] else table)
    largest = max(widths.values(), key=len)
    if len(tables) > 1:
        tables = {f"Todas unidas ({len(largest) - 1} filas)": largest, **tables}
    sheet = opts.sheet if opts.sheet in tables else next(iter(tables))
    frame, header, more = _with_header(_matrix(tables[sheet]), opts.header_row)
    return frame, ReadOptions(sheet=sheet, header_row=header), list(tables), notes + more


def _read_sqlite(data: bytes, opts: ReadOptions, max_rows: int):
    with _temp_file(data, ".db") as path:
        con = sqlite3.connect(path)
        try:
            con.execute("PRAGMA query_only=ON")
            con.text_factory = lambda b: b.decode("utf-8", errors="replace")
            names = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
            if not names:
                raise ReadError("La base de datos no tiene tablas.")
            sheet = opts.sheet if opts.sheet in names else names[0]
            quoted = '"' + sheet.replace('"', '""') + '"'
            cursor = con.execute(f"SELECT * FROM {quoted} LIMIT ?", (max_rows + 1,))
            header = [d[0] for d in cursor.description]
            rows = cursor.fetchall()
        except sqlite3.Error as exc:
            raise ReadError(f"No se pudo leer la base de datos: {exc}") from exc
        finally:
            con.close()
    names_clean = unique_names(header)
    frame = pl.DataFrame(
        [pl.Series(n, [None if r[i] is None else str(r[i]) for r in rows], dtype=pl.String) for i, n in enumerate(names_clean)]
    )
    return frame, ReadOptions(sheet=sheet), names, [f"Tabla «{sheet}»."]


def _read_stat(data: bytes, filename: str, opts: ReadOptions):
    import pyreadstat

    ext = filename.lower().rsplit(".", 1)[-1]
    reader = {
        "sav": pyreadstat.read_sav, "zsav": pyreadstat.read_sav, "dta": pyreadstat.read_dta,
        "sas7bdat": pyreadstat.read_sas7bdat, "xpt": pyreadstat.read_xport,
    }[ext]
    with _temp_file(data, f".{ext}") as path:
        try:
            frame, _ = reader(path, output_format="polars")
        except Exception as exc:
            raise ReadError("No se pudo leer el archivo estadístico.") from exc
    return frame, ReadOptions(), [], ["Formato estadístico: se respetan sus tipos de columna."]


def read_table(
    data: bytes,
    filename: str,
    options: ReadOptions | None = None,
    *,
    max_rows: int = 2_000_000,
    max_columns: int = 500,
    max_uncompressed: int = 2 * 1024**3,
) -> ReadResult:
    opts = options or ReadOptions()
    if not data:
        raise ReadError("El archivo está vacío.")
    kind = detect_format(filename, data[:64])
    if data.startswith(b"PK"):
        _check_zip(data, max_uncompressed)
    sheets: list[str] = []
    notes: list[str] = []
    effective = ReadOptions()
    try:
        if kind == "csv":
            frame, effective, sheets, notes = _read_csv(data, opts)
        elif kind == "excel":
            frame, effective, sheets, notes = _read_excel(data, opts)
        elif kind in ("json", "jsonl"):
            frame, effective, sheets, notes = _read_json(data, opts, kind == "jsonl")
        elif kind == "html":
            frame, effective, sheets, notes = _read_html(data, opts)
        elif kind == "pdf":
            frame, effective, sheets, notes = _read_pdf(data, opts)
        elif kind == "sqlite":
            frame, effective, sheets, notes = _read_sqlite(data, opts, max_rows)
        elif kind == "stat":
            frame, effective, sheets, notes = _read_stat(data, filename, opts)
        elif kind == "parquet":
            frame = pl.read_parquet(io.BytesIO(data))
        else:
            frame = pl.read_ipc(io.BytesIO(data))
    except pl.exceptions.PolarsError as exc:
        raise ReadError(f"No se pudo leer el archivo: {str(exc).splitlines()[0]}") from exc

    if frame.width == 0 or frame.height == 0:
        raise ReadError("No se encontraron filas de datos.")
    if frame.height > max_rows:
        raise ReadError(f"La tabla supera el máximo de {max_rows:,} filas.")
    if frame.width > max_columns:
        raise ReadError(f"La tabla tiene {frame.width} columnas; el máximo es {max_columns}.")

    frame = frame.rename(dict(zip(frame.columns, unique_names(frame.columns), strict=True)))
    # Tipos complejos a texto y celdas en blanco a vacío.
    exprs = []
    for name, dtype in frame.schema.items():
        if dtype.is_nested() or dtype in (pl.Categorical, pl.Enum, pl.Binary, pl.Object, pl.Null):
            exprs.append(pl.col(name).map_elements(str, return_dtype=pl.String) if dtype.is_nested() else pl.col(name).cast(pl.String, strict=False))
        elif dtype == pl.String:
            exprs.append(pl.when(pl.col(name) == "").then(None).otherwise(pl.col(name)).alias(name))
    if exprs:
        frame = frame.with_columns(exprs)
    return ReadResult(frame=frame, format=kind, options=effective, sheets=sheets, notes=notes)
