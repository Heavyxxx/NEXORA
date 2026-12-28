"""Catálogo de operaciones de limpieza.

Cada operación se registra con sus parámetros. El catálogo se envía a la interfaz, que
construye los formularios a partir de él: añadir aquí una operación basta para que
aparezca en la aplicación.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable
from dataclasses import dataclass, field

import polars as pl

from nexora_engine import values as v
from nexora_engine.values import ROW_ID


class StepError(ValueError):
    pass


@dataclass
class Result:
    frame: pl.DataFrame
    notes: list[str] = field(default_factory=list)
    renames: dict[str, str] = field(default_factory=dict)  # anterior → nuevo


@dataclass
class Op:
    name: str
    category: str
    label: str
    hint: str
    params: list[dict]
    run: Callable[[pl.DataFrame, dict], Result]


OPS: dict[str, Op] = {}


def operation(name: str, category: str, label: str, hint: str, *params: dict):
    def register(fn):
        OPS[name] = Op(name, category, label, hint, list(params), fn)
        return fn

    return register


def p(name: str, kind: str, label: str, default=None, options: list[tuple[str, str]] | None = None, required=False, show_if=None) -> dict:
    spec = {"name": name, "type": kind, "label": label, "default": default, "required": required}
    if options:
        spec["options"] = [{"value": a, "label": b} for a, b in options]
    if show_if:
        spec["show_if"] = show_if
    return spec


COLUMNS = p("columns", "columns", "Columnas (vacío = todas las que apliquen)", [])
COLUMNS_REQ = p("columns", "columns", "Columnas", [], required=True)
COLUMN = p("column", "column", "Columna", required=True)


def data_columns(frame: pl.DataFrame) -> list[str]:
    return [c for c in frame.columns if c != ROW_ID]


def targets(frame: pl.DataFrame, params: dict, kind: str | None = None) -> list[str]:
    names = params.get("columns") or ([params["column"]] if params.get("column") else data_columns(frame))
    for c in names:
        if c not in frame.columns or c == ROW_ID:
            raise StepError(f"La columna «{c}» no existe (¿la quitó o renombró un paso anterior?).")
    if kind == "text":
        names = [c for c in names if frame.schema[c] == pl.String]
    elif kind == "number":
        chosen = [c for c in names if frame.schema[c].is_numeric()]
        if not chosen and (params.get("columns") or params.get("column")):
            raise StepError("Las columnas elegidas no son numéricas. Conviértalas a número primero.")
        names = chosen
    return names


def update(frame: pl.DataFrame, exprs: list[pl.Expr]) -> pl.DataFrame:
    return frame.with_columns(exprs) if exprs else frame


def map_unique(series: pl.Series, fn: Callable[[str], str | None]) -> pl.Series:
    """Aplica una función de Python una sola vez por valor distinto."""
    uniques = series.drop_nulls().unique().to_list()
    changed = {old: new for old in uniques if (new := fn(old)) != old}
    if not changed:
        return series
    return series.replace(changed)


def _per_column(frame: pl.DataFrame, params: dict, fn: Callable[[str], str | None]) -> pl.DataFrame:
    return update(frame, [map_unique(frame[c], fn) for c in targets(frame, params, "text")])


# ───────────────────────── texto ─────────────────────────


@operation("trim", "Texto", "Quitar espacios sobrantes", "Espacios al inicio, al final, dobles e invisibles.", COLUMNS)
def trim(frame, params):
    exprs = [
        pl.col(c)
        .str.replace_all(v.INVISIBLE, "")
        .str.replace_all(v.ODD_SPACES, " ")
        .str.replace_all(r" {2,}", " ")
        .str.strip_chars()
        .alias(c)
        for c in targets(frame, params, "text")
    ]
    out = update(frame, exprs)
    out = update(out, [pl.when(pl.col(c) == "").then(None).otherwise(pl.col(c)).alias(c) for c in targets(out, params, "text")])
    return Result(out)


@operation("fix_encoding", "Texto", "Reparar acentos y símbolos rotos", "Convierte «BogotÃ¡» en «Bogotá».", COLUMNS)
def fix_encoding(frame, params):
    import ftfy

    return Result(_per_column(frame, params, ftfy.fix_encoding))


@operation(
    "change_case", "Texto", "Cambiar mayúsculas y minúsculas", "Tipo Título, MAYÚSCULAS, minúsculas u oración.",
    COLUMNS_REQ,
    p("mode", "select", "Estilo", "title", [("title", "Tipo Título"), ("upper", "MAYÚSCULAS"), ("lower", "minúsculas"), ("sentence", "Tipo oración")]),
)
def change_case(frame, params):
    small = {"de", "del", "la", "las", "los", "y", "e", "o", "da", "do", "dos", "van", "von"}

    def title(s: str) -> str:
        words = s.lower().split(" ")
        return " ".join(w if i and w in small else w[:1].upper() + w[1:] for i, w in enumerate(words))

    fn = {"title": title, "upper": str.upper, "lower": str.lower, "sentence": lambda s: s[:1].upper() + s[1:].lower()}[params["mode"]]
    return Result(_per_column(frame, params, fn))


@operation("remove_accents", "Texto", "Quitar acentos", "Conserva la ñ.", COLUMNS_REQ)
def remove_accents(frame, params):
    return Result(_per_column(frame, params, v.strip_accents))


@operation(
    "remove_chars", "Texto", "Eliminar caracteres", "Quita signos, números, letras, emojis o etiquetas HTML.",
    COLUMNS_REQ,
    p("what", "select", "Qué eliminar", "punctuation", [
        ("punctuation", "Signos y símbolos"), ("digits", "Números"), ("letters", "Letras"),
        ("non_digits", "Todo menos números"), ("emoji", "Emojis"), ("html", "Etiquetas HTML"),
    ]),
)
def remove_chars(frame, params):
    pattern = {
        "punctuation": r"[^\p{L}\p{N}\s]", "digits": r"\p{N}", "letters": r"\p{L}", "non_digits": r"[^0-9]",
        "emoji": r"[\p{Extended_Pictographic}\x{FE0F}\x{200D}]", "html": r"<[^>]{0,500}>",
    }[params["what"]]
    exprs = [pl.col(c).str.replace_all(pattern, "").str.strip_chars().alias(c) for c in targets(frame, params, "text")]
    return Result(update(frame, exprs))


@operation(
    "replace", "Texto", "Buscar y reemplazar", "Texto literal o expresión regular.",
    COLUMNS,
    p("find", "text", "Buscar", "", required=True),
    p("replacement", "text", "Reemplazar por", ""),
    p("mode", "select", "Coincidencia", "contains", [("contains", "Parte del texto"), ("whole", "Celda completa"), ("regex", "Expresión regular")]),
)
def replace(frame, params):
    find, new, mode = str(params["find"]), str(params.get("replacement") or ""), params["mode"]
    exprs = []
    for c in targets(frame, params, "text"):
        col = pl.col(c)
        if mode == "whole":
            expr = pl.when(col == find).then(pl.lit(new or None, dtype=pl.String)).otherwise(col)
        elif mode == "regex":
            expr = col.str.replace_all(find, new)
        else:
            expr = col.str.replace_all(find, new, literal=True)
        exprs.append(expr.alias(c))
    return Result(update(frame, exprs))


@operation(
    "map_values", "Texto", "Unificar valores", "Reescribe variantes como un único valor.",
    COLUMN, p("mapping", "mapping", "Equivalencias", {}, required=True),
)
def map_values(frame, params):
    c = targets(frame, params)[0]
    mapping = {str(k): str(val) for k, val in params["mapping"].items() if str(k) != str(val)}
    if not mapping:
        return Result(frame)
    return Result(frame.with_columns(pl.col(c).cast(pl.String).replace(mapping)))


@operation(
    "fix_values", "Celdas", "Corregir valores señalados", "Vacía, reemplaza o quita las filas con esos valores.",
    COLUMN, p("values", "values", "Valores", [], required=True),
    p("action", "select", "Qué hacer", "clear", [("clear", "Dejar vacíos"), ("replace", "Escribir otro texto"), ("remove", "Quitar las filas")]),
    p("replacement", "text", "Texto nuevo", ""),
)
def fix_values(frame, params):
    c = targets(frame, params)[0]
    hit = pl.col(c).cast(pl.String).is_in([str(x) for x in params["values"]]).fill_null(False)
    if params["action"] == "remove":
        return Result(frame.filter(~hit))
    value = None
    if params["action"] == "replace":
        value = str(params.get("replacement") or "")
        if not value:
            raise StepError("Escriba el texto nuevo.")
        if frame.schema[c] != pl.String:
            raise StepError(f"«{c}» no es de texto: corrija las celdas una por una.")
    return Result(frame.with_columns(pl.when(hit).then(pl.lit(value, dtype=frame.schema[c])).otherwise(pl.col(c)).alias(c)))


@operation(
    "split_column", "Columnas", "Dividir una columna", "«Pérez, Ana» → dos columnas.",
    COLUMN, p("separator", "text", "Separador", " ", required=True), p("parts", "number", "Número de partes", 2),
)
def split_column(frame, params):
    c, sep = targets(frame, params)[0], str(params["separator"])
    parts = max(2, min(int(params.get("parts") or 2), 20))
    split = pl.col(c).cast(pl.String).str.splitn(sep, parts)
    exprs = []
    for i in range(parts):
        name = f"{c}_{i + 1}"
        if name in frame.columns:
            raise StepError(f"Ya existe la columna «{name}».")
        exprs.append(split.struct.field(f"field_{i}").str.strip_chars().alias(name))
    out = frame.with_columns(exprs)
    order = out.columns[: frame.width]
    at = order.index(c) + 1
    return Result(out.select(order[:at] + [f"{c}_{i + 1}" for i in range(parts)] + order[at:]))


@operation(
    "merge_columns", "Columnas", "Unir columnas", "Junta varias columnas en una.",
    COLUMNS_REQ, p("separator", "text", "Separador", " "), p("new_name", "text", "Nombre de la nueva columna", "unida", required=True),
)
def merge_columns(frame, params):
    cols, name = targets(frame, params), str(params["new_name"]).strip()
    if name in frame.columns:
        raise StepError(f"Ya existe la columna «{name}».")
    joined = pl.concat_str([pl.col(c).cast(pl.String) for c in cols], separator=str(params.get("separator") or ""), ignore_nulls=True)
    return Result(frame.with_columns(pl.when(joined == "").then(None).otherwise(joined).alias(name)))


@operation(
    "extract", "Columnas", "Extraer una parte del texto", "Saca números, correos o lo que indique a una columna nueva.",
    COLUMN,
    p("what", "select", "Qué extraer", "number", [("number", "Primer número"), ("email", "Correo"), ("domain", "Dominio del correo"), ("parentheses", "Lo que está entre paréntesis"), ("regex", "Expresión regular")]),
    p("pattern", "text", "Expresión regular (grupo 1)", "", show_if={"what": "regex"}),
    p("new_name", "text", "Nombre de la nueva columna", "extraido", required=True),
)
def extract(frame, params):
    c, what, name = targets(frame, params)[0], params["what"], str(params["new_name"]).strip()
    if name in frame.columns:
        raise StepError(f"Ya existe la columna «{name}».")
    pattern = {
        "number": r"(-?\d+(?:[.,]\d+)?)", "email": r"([A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,})",
        "domain": r"@([A-Za-z0-9.\-]+\.[A-Za-z]{2,})", "parentheses": r"\(([^)]*)\)",
    }.get(what) or str(params.get("pattern") or "")
    if not pattern:
        raise StepError("Escriba la expresión regular.")
    group = 1 if re.search(r"(?<!\\)\((?!\?)", pattern) else 0
    return Result(frame.with_columns(pl.col(c).cast(pl.String).str.extract(pattern, group).alias(name)))


@operation(
    "pad", "Texto", "Rellenar con ceros", "Recupera códigos como «00123».",
    COLUMNS_REQ, p("width", "number", "Longitud total", 5), p("fill", "text", "Carácter", "0"),
)
def pad(frame, params):
    width, fill = max(1, min(int(params.get("width") or 5), 100)), (str(params.get("fill") or "0"))[0]
    exprs = []
    for c in targets(frame, params):
        s = pl.col(c).cast(pl.String)
        if frame.schema[c].is_float():
            s = s.str.replace(r"\.0$", "")
        exprs.append(s.str.pad_start(width, fill).alias(c))
    return Result(update(frame, exprs))


# ───────────────────────── tipos ─────────────────────────


def _lost_note(before: pl.DataFrame, after: pl.DataFrame, column: str, notes: list[str]) -> None:
    lost = after[column].null_count() - before[column].null_count()
    if lost:
        bad = before[column].filter(after[column].is_null() & before[column].is_not_null()).unique(maintain_order=True).head(4)
        notes.append(f"«{column}»: {lost} valores no se pudieron convertir y quedaron vacíos (p. ej. {', '.join(map(str, bad.to_list()))}).")


@operation(
    "to_number", "Tipos", "Convertir a número", "Entiende $1,234.50, 1.234,50, 25 %, (100) y «72 kg».",
    COLUMNS_REQ,
    p("decimal", "select", "Separador decimal", "auto", [("auto", "Detectar"), ("point", "Punto"), ("comma", "Coma")]),
    p("units", "bool", "Quitar unidades (kg, cm, años…)", True),
)
def to_number(frame, params):
    out, notes = frame, []
    for c in targets(frame, params):
        if frame.schema[c].is_numeric():
            continue
        decimal = params["decimal"] if params["decimal"] != "auto" else v.number_convention(frame[c])
        source = frame[c].cast(pl.String)
        stripped = source.str.strip_chars()
        plain = stripped.is_not_null() & stripped.str.contains(r"^[+\-]?\d+$")
        if plain.sum() and plain.sum() == stripped.drop_nulls().len():
            # Enteros escritos tal cual: se convierten sin pasar por decimales, sin redondeos.
            whole = stripped.cast(pl.Int64, strict=False)
            if whole.null_count() > stripped.null_count():
                raise StepError(f"«{c}» tiene números demasiado grandes: déjela como texto.")
            out = out.with_columns(whole.alias(c))
        else:
            converted = v.number_series(source, decimal, bool(params["units"]))
            longest = source.str.replace_all(r"\D", "").str.strip_chars_start("0").str.len_chars().max()
            if (longest or 0) > 17:
                raise StepError(f"«{c}» tiene más cifras de las que un número puede guardar sin redondear.")
            out = out.with_columns(converted.alias(c))
            s = out[c].drop_nulls()
            if s.len() and bool(((s % 1 == 0) & (s.abs() < 2**53)).all()):
                out = out.with_columns(pl.col(c).cast(pl.Int64))
        _lost_note(frame, out, c, notes)
    return Result(out, notes)


@operation(
    "to_date", "Tipos", "Convertir a fecha", "Une formatos mezclados: 3/4/2024, 2024-04-03, 3 de abril…",
    COLUMNS_REQ,
    p("order", "select", "Si es ambigua (03/04)", "auto", [("auto", "Detectar"), ("dmy", "Día/mes/año"), ("mdy", "Mes/día/año")]),
)
def to_date(frame, params):
    out, notes = frame, []
    for c in targets(frame, params):
        if frame.schema[c].is_temporal():
            continue
        first = v.day_first(frame[c]) if params["order"] == "auto" else params["order"] == "dmy"
        out = out.with_columns(v.date_series(frame[c], first))
        s = out[c].drop_nulls()
        if s.len() and bool((s == s.dt.truncate("1d")).all()):
            out = out.with_columns(pl.col(c).dt.date())
        _lost_note(frame, out, c, notes)
    return Result(out, notes)


@operation(
    "to_boolean", "Tipos", "Unificar Sí / No", "si, SI, x, 1, true → un solo formato.",
    COLUMNS_REQ,
    p("style", "select", "Escribir como", "si_no", [("si_no", "Sí / No"), ("boolean", "true / false"), ("number", "1 / 0")]),
)
def to_boolean(frame, params):
    out, notes = frame, []
    for c in targets(frame, params):
        expr = v.parse_boolean(c)
        if params["style"] == "si_no":
            expr = pl.when(expr).then(pl.lit("Sí")).when(expr.not_()).then(pl.lit("No"))
        elif params["style"] == "number":
            expr = expr.cast(pl.Int8)
        out = out.with_columns(expr.alias(c))
        _lost_note(frame, out, c, notes)
    return Result(out, notes)


@operation("to_text", "Tipos", "Convertir a texto", "Para códigos que no deben sumarse.", COLUMNS_REQ)
def to_text(frame, params):
    return Result(update(frame, [pl.col(c).cast(pl.String) for c in targets(frame, params)]))


@operation(
    "date_parts", "Columnas", "Separar partes de una fecha", "Año, mes, día y día de la semana.",
    COLUMN,
)
def date_parts(frame, params):
    c = targets(frame, params)[0]
    if not frame.schema[c].is_temporal():
        raise StepError(f"Convierta «{c}» a fecha primero.")
    col = pl.col(c)
    return Result(frame.with_columns(
        col.dt.year().alias(f"{c}_año"), col.dt.month().alias(f"{c}_mes"),
        col.dt.day().alias(f"{c}_dia"), col.dt.weekday().alias(f"{c}_dia_semana"),
    ))


# ───────────────────────── vacíos ─────────────────────────


@operation(
    "standardize_missing", "Vacíos", "Reconocer vacíos disfrazados", "NA, N/A, -, «sin dato», #N/A, -999…",
    COLUMNS,
    p("extra", "text", "Otros textos que significan vacío (separados por coma)", ""),
    p("numbers", "bool", "Incluir códigos numéricos (-999, -9999)", True),
)
def standardize_missing(frame, params):
    extra = str(params.get("extra") or "").split(",")
    exprs = []
    for c in targets(frame, params):
        dtype = frame.schema[c]
        if dtype == pl.String:
            cond = v.is_sentinel(c, extra)
            if params["numbers"]:
                cond = cond | pl.col(c).str.strip_chars().is_in(["-999", "-9999", "-99999"])
        elif dtype.is_numeric() and params["numbers"]:
            cond = pl.col(c).cast(pl.Float64).is_in(v.NUMERIC_SENTINELS)
        else:
            continue
        exprs.append(pl.when(cond).then(None).otherwise(pl.col(c)).alias(c))
    return Result(update(frame, exprs))


@operation(
    "fill_missing", "Vacíos", "Rellenar vacíos", "Mediana, media, moda, valor fijo, anterior, interpolación o por grupo.",
    COLUMNS_REQ,
    p("method", "select", "Rellenar con", "median", [
        ("median", "Mediana"), ("mean", "Media"), ("mode", "Valor más frecuente"), ("constant", "Un valor fijo"),
        ("forward", "Valor anterior"), ("backward", "Valor siguiente"), ("interpolate", "Interpolación"),
        ("group_median", "Mediana de su grupo"), ("group_mode", "Más frecuente de su grupo"),
    ]),
    p("value", "text", "Valor fijo", "", show_if={"method": "constant"}),
    p("group_by", "column", "Agrupar por", None, show_if={"method": ["group_median", "group_mode"]}),
)
def fill_missing(frame, params):
    method, group = params["method"], params.get("group_by")
    if method.startswith("group_") and (not group or group not in frame.columns):
        raise StepError("Elija la columna para agrupar.")
    out, notes = frame, []
    for c in targets(frame, params):
        s = frame[c]
        missing = s.null_count()
        if not missing:
            continue
        col = pl.col(c)
        if method in ("median", "mean", "interpolate", "group_median") and not s.dtype.is_numeric():
            raise StepError(f"«{c}» no es numérica: use el valor más frecuente o un valor fijo.")
        if method == "median":
            expr = col.fill_null(col.median())
        elif method == "mean":
            expr = col.fill_null(col.mean())
        elif method == "mode":
            expr = col.fill_null(col.drop_nulls().mode().sort().first())
        elif method == "forward":
            expr = col.forward_fill()
        elif method == "backward":
            expr = col.backward_fill()
        elif method == "interpolate":
            expr = col.interpolate()
        elif method == "group_median":
            expr = col.fill_null(col.median().over(group))
        elif method == "group_mode":
            expr = col.fill_null(col.drop_nulls().mode().sort().first().over(group))
        else:
            value = str(params.get("value") or "")
            if not value:
                raise StepError("Escriba el valor con el que rellenar.")
            if s.dtype == pl.String:
                expr = col.fill_null(pl.lit(value))
            else:
                converted = pl.Series([value]).cast(s.dtype, strict=False)
                if converted.null_count():
                    raise StepError(f"«{value}» no es válido para «{c}».")
                expr = col.fill_null(pl.lit(converted[0]))
        if s.dtype.is_integer() and method in ("median", "mean", "interpolate", "group_median"):
            out = out.with_columns(pl.col(c).cast(pl.Float64))
        out = out.with_columns(expr.alias(c))
        if method != "constant":
            notes.append(f"«{c}»: se estimaron {missing - out[c].null_count()} valores. Téngalo en cuenta al analizar.")
    return Result(out, notes)


@operation(
    "drop_missing", "Vacíos", "Eliminar filas con vacíos", "Quita filas a las que les falta información.",
    COLUMNS, p("how", "select", "Eliminar si", "any", [("any", "Falta alguna de las columnas"), ("all", "Faltan todas")]),
)
def drop_missing(frame, params):
    cols = targets(frame, params)
    empty = [pl.col(c).is_null() for c in cols]
    cond = pl.any_horizontal(empty) if params["how"] == "any" else pl.all_horizontal(empty)
    return Result(frame.filter(~cond))


@operation("drop_empty", "Vacíos", "Quitar filas y columnas vacías", "Elimina lo que no tiene ningún dato.")
def drop_empty(frame, params):
    cols = [c for c in data_columns(frame) if frame[c].null_count() < frame.height]
    if not cols:
        raise StepError("La tabla está completamente vacía.")
    keep = [ROW_ID] if ROW_ID in frame.columns else []
    return Result(frame.filter(~pl.all_horizontal([pl.col(c).is_null() for c in cols])).select(keep + cols))


# ───────────────────────── filas ─────────────────────────


@operation(
    "drop_duplicates", "Filas", "Eliminar filas repetidas", "Exactas o ignorando mayúsculas, acentos y espacios.",
    p("columns", "columns", "Columnas que identifican un registro (vacío = todas)", []),
    p("keep", "select", "Conservar", "first", [("first", "La primera"), ("last", "La última"), ("none", "Ninguna de las repetidas"), ("flag", "Todas, y marcar las repetidas")]),
    p("flexible", "bool", "Ignorar mayúsculas, acentos y puntuación", False),
)
def drop_duplicates(frame, params):
    cols = targets(frame, params)
    keys = frame.select(cols)
    if params["flexible"]:
        keys = keys.with_columns([map_unique(keys[c], v.normalize_key) for c in cols if keys.schema[c] == pl.String])
    key = keys.select(pl.struct(pl.all()).alias("k"))["k"]
    if params["keep"] == "flag":
        if "es_repetida" in frame.columns:
            raise StepError("Ya existe la columna «es_repetida».")
        return Result(frame.with_columns(pl.when(~key.is_first_distinct()).then(pl.lit("Sí")).otherwise(pl.lit("No")).alias("es_repetida")))
    if params["keep"] == "first":
        mask = key.is_first_distinct()
    elif params["keep"] == "last":
        mask = key.is_last_distinct()
    else:
        mask = key.is_unique()
    return Result(frame.filter(mask))


@operation(
    "filter_rows", "Filas", "Filtrar filas", "Conservar o quitar según una condición.",
    COLUMN,
    p("operator", "select", "Condición", "equals", [
        ("equals", "es igual a"), ("contains", "contiene"), ("starts", "empieza por"), ("gt", "es mayor que"),
        ("lt", "es menor que"), ("empty", "está vacío"),
    ]),
    p("value", "text", "Valor", "", show_if={"operator": ["equals", "contains", "starts", "gt", "lt"]}),
    p("action", "select", "Acción", "remove", [("remove", "Quitar esas filas"), ("keep", "Conservar solo esas")]),
)
def filter_rows(frame, params):
    c, op, value = targets(frame, params)[0], params["operator"], str(params.get("value") or "")
    col, dtype = pl.col(c), frame.schema[c]
    if op == "empty":
        cond = col.is_null()
    elif op in ("contains", "starts"):
        s = col.cast(pl.String).str.to_lowercase()
        cond = s.str.contains(value.lower(), literal=True) if op == "contains" else s.str.starts_with(value.lower())
    else:
        if dtype == pl.String and op == "equals":
            cond = col == value
        else:
            target = pl.Series([value.replace(",", ".") if dtype.is_numeric() else value])
            cast_to = pl.Float64 if dtype.is_numeric() or dtype == pl.String else dtype
            converted = target.str.to_date(strict=False) if cast_to == pl.Date else target.cast(cast_to, strict=False)
            if converted.null_count():
                raise StepError(f"«{value}» no es un valor válido para comparar.")
            left = col.cast(pl.Float64, strict=False) if cast_to == pl.Float64 else col
            right = pl.lit(converted[0])
            cond = {"equals": left == right, "gt": left > right, "lt": left < right}[op]
    cond = cond.fill_null(False)
    return Result(frame.filter(cond if params["action"] == "keep" else ~cond))


@operation(
    "sort", "Filas", "Ordenar", "Ordena la tabla por una columna.",
    COLUMN, p("descending", "bool", "De mayor a menor", False),
)
def sort(frame, params):
    c = targets(frame, params)[0]
    return Result(frame.sort(c, descending=bool(params["descending"]), nulls_last=True, maintain_order=True))


# ───────────────────────── números y validación ─────────────────────────


@operation(
    "outliers", "Números", "Tratar valores extremos", "Regla IQR, puntuación z, z robusta o percentiles.",
    COLUMNS_REQ,
    p("method", "select", "Método", "iqr", [("iqr", "Rango intercuartílico (Tukey)"), ("zscore", "Puntuación z"), ("mad", "z robusta (MAD)"), ("percentile", "Percentiles")]),
    p("factor", "number", "Umbral (IQR: 1.5 · z: 3 · percentil: 1)", 1.5),
    p("action", "select", "Qué hacer", "clip", [("clip", "Recortar al límite"), ("null", "Dejar vacío"), ("remove", "Quitar la fila"), ("flag", "Marcar en una columna")]),
)
def outliers(frame, params):
    method, action, k = params["method"], params["action"], float(params.get("factor") or 1.5)
    out, notes = frame, []
    for c in targets(frame, params, "number"):
        s = frame[c].drop_nulls().cast(pl.Float64).fill_nan(None).drop_nulls()
        if s.len() < 4:
            continue
        if method == "iqr":
            q1, q3 = s.quantile(0.25, "linear"), s.quantile(0.75, "linear")
            lo, hi = q1 - k * (q3 - q1), q3 + k * (q3 - q1)
        elif method == "zscore":
            lo, hi = s.mean() - k * s.std(), s.mean() + k * s.std()
        elif method == "mad":
            med = s.median()
            spread = (s - med).abs().median() * 1.4826
            lo, hi = med - k * spread, med + k * spread
        else:
            q = max(0.0, min(k, 49.0)) / 100
            lo, hi = s.quantile(q, "linear"), s.quantile(1 - q, "linear")
        col = pl.col(c)
        inside = col.is_between(lo, hi)
        n = out.filter(col.is_not_null() & ~inside).height
        notes.append(f"«{c}»: {n} valores fuera de [{lo:.6g}, {hi:.6g}].")
        if action == "remove":
            out = out.filter(col.is_null() | inside)
        elif action == "null":
            out = out.with_columns(pl.when(inside).then(col).otherwise(None).alias(c))
        elif action == "flag":
            out = out.with_columns((~inside).fill_null(False).alias(f"{c}_extremo"))
        else:
            if frame.schema[c].is_integer():
                out = out.with_columns(col.cast(pl.Float64))
            out = out.with_columns(col.clip(lo, hi))
    return Result(out, notes)


@operation(
    "valid_range", "Validación", "Validar un rango", "Ej.: edad entre 0 y 120.",
    COLUMNS_REQ,
    p("min", "text", "Mínimo", ""), p("max", "text", "Máximo", ""),
    p("action", "select", "Valores fuera de rango", "null", [("null", "Dejar vacíos"), ("remove", "Quitar la fila"), ("clip", "Ajustar al límite")]),
)
def valid_range(frame, params):
    def bound(name):
        raw = str(params.get(name) if params.get(name) is not None else "").strip().replace(",", ".")
        if not raw:
            return None
        try:
            return float(raw)
        except ValueError as exc:
            raise StepError(f"«{raw}» no es un número.") from exc

    lo, hi = bound("min"), bound("max")
    if lo is None and hi is None:
        raise StepError("Indique un mínimo o un máximo.")
    out = frame
    for c in targets(frame, params, "number"):
        col = pl.col(c)
        bad = pl.lit(False)
        if lo is not None:
            bad = bad | (col < lo)
        if hi is not None:
            bad = bad | (col > hi)
        bad = bad.fill_null(False)
        if params["action"] == "remove":
            out = out.filter(~bad)
        elif params["action"] == "clip":
            out = out.with_columns(col.clip(lo, hi))
        else:
            out = out.with_columns(pl.when(bad).then(None).otherwise(col).alias(c))
    return Result(out)


_INVALID = p("invalid", "select", "Si no es válido", "null", [("null", "Dejar vacío"), ("keep", "Conservar"), ("flag", "Marcar en una columna"), ("remove", "Quitar la fila")])


def _validate(frame, column: str, cleaned: pl.Expr, valid: pl.Expr, mode: str) -> Result:
    original = pl.col(column)
    bad = frame.select((original.is_not_null() & ~valid.fill_null(False)).alias("bad"))["bad"]
    n = int(bad.sum())
    out = frame.with_columns(pl.when(valid).then(cleaned).otherwise(original.cast(pl.String)).alias(column))
    if mode == "null":
        out = out.with_columns(pl.when(bad).then(None).otherwise(pl.col(column)).alias(column))
    elif mode == "flag":
        out = out.with_columns((~bad).alias(f"{column}_valido"))
    elif mode == "remove":
        out = out.filter(~bad)
    return Result(out, [f"«{column}»: {n} valores no válidos."] if n else [])


@operation("email", "Validación", "Limpiar y validar correos", "Minúsculas, sin espacios, formato comprobado.", COLUMN, _INVALID)
def email(frame, params):
    c = targets(frame, params)[0]
    cleaned = pl.col(c).cast(pl.String).str.replace_all(r"\s", "").str.to_lowercase().str.strip_chars(".,;<>")
    return _validate(frame, c, cleaned, cleaned.str.contains(v.EMAIL), params["invalid"])


@operation(
    "phone", "Validación", "Limpiar y validar teléfonos", "Deja solo cifras (y +) y comprueba la longitud.",
    COLUMN, p("prefix", "text", "Prefijo de país a añadir (opcional, ej. +52)", ""), _INVALID,
)
def phone(frame, params):
    c = targets(frame, params)[0]
    s = pl.col(c).cast(pl.String).str.replace(r"\.0$", "")
    cleaned = s.str.replace_all(r"[^\d+]", "")
    # Con letras («ext 12») no se compactan las cifras: se mezclarían dos números.
    valid = cleaned.str.contains(r"^\+?\d{7,15}$") & s.str.contains(r"^[\d\s()+.\-]+$")
    prefix = re.sub(r"[^\d+]", "", str(params.get("prefix") or ""))
    if prefix:
        cleaned = pl.when(cleaned.str.starts_with("+")).then(cleaned).otherwise(pl.lit(prefix) + cleaned)
    return _validate(frame, c, cleaned, valid, params["invalid"])


@operation("round", "Números", "Redondear", "Limita los decimales.", COLUMNS_REQ, p("decimals", "number", "Decimales", 2))
def round_(frame, params):
    d = max(0, min(int(params.get("decimals") or 0), 12))
    exprs = [pl.col(c).round(d) for c in targets(frame, params, "number") if frame.schema[c].is_float()]
    return Result(update(frame, exprs))


@operation(
    "scale", "Números", "Normalizar escala", "Para preparar modelos: min-max, estandarizar o robusta.",
    COLUMNS_REQ, p("method", "select", "Método", "minmax", [("minmax", "Entre 0 y 1"), ("zscore", "Media 0, desviación 1"), ("robust", "Mediana e IQR")]),
)
def scale(frame, params):
    exprs = []
    for c in targets(frame, params, "number"):
        col = pl.col(c).cast(pl.Float64)
        if params["method"] == "minmax":
            center, spread = col.min(), col.max() - col.min()
        elif params["method"] == "zscore":
            center, spread = col.mean(), col.std()
        else:
            center, spread = col.median(), col.quantile(0.75) - col.quantile(0.25)
        exprs.append(pl.when(spread != 0).then((col - center) / spread).otherwise(col * 0).alias(c))
    return Result(update(frame, exprs))


# ───────────────────────── columnas ─────────────────────────


@operation("rename", "Columnas", "Renombrar columna", "Cambia el nombre.", COLUMN, p("new_name", "text", "Nombre nuevo", "", required=True))
def rename(frame, params):
    c, new = targets(frame, params)[0], str(params["new_name"]).strip()[:200]
    if not new or new == ROW_ID:
        raise StepError("Escriba un nombre válido.")
    if new == c:
        return Result(frame)
    if new in frame.columns:
        raise StepError(f"Ya existe la columna «{new}».")
    return Result(frame.rename({c: new}), renames={c: new})


def snake_case(name: str) -> str:
    plain = "".join(ch for ch in v.strip_accents(name).replace("ñ", "n").replace("Ñ", "N"))
    plain = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", plain)
    return re.sub(r"[^a-z0-9]+", "_", plain.lower()).strip("_")


@operation(
    "clean_names", "Columnas", "Estandarizar nombres de columnas", "Listos para programar: fecha_de_nacimiento.",
    p("style", "select", "Estilo", "snake", [("snake", "snake_case"), ("title", "Tipo Título"), ("upper", "MAYÚSCULAS")]),
)
def clean_names(frame, params):
    mapping: dict[str, str] = {}
    used: set[str] = set()
    for i, c in enumerate(data_columns(frame)):
        if params["style"] == "snake":
            base = snake_case(c)
        else:
            base = " ".join(c.replace("_", " ").split())
            base = base.title() if params["style"] == "title" else base.upper()
        base = base or f"columna_{i + 1}"
        name, n = base, 1
        while name in used:
            n += 1
            name = f"{base}_{n}"
        used.add(name)
        mapping[c] = name
    changed = {a: b for a, b in mapping.items() if a != b}
    return Result(frame.rename(changed), renames=changed)


@operation("drop_columns", "Columnas", "Eliminar columnas", "Quita lo que no necesita.", COLUMNS_REQ)
def drop_columns(frame, params):
    cols = targets(frame, params)
    if len(cols) >= len(data_columns(frame)):
        raise StepError("No se pueden eliminar todas las columnas.")
    return Result(frame.drop(cols))


@operation(
    "anonymize", "Privacidad", "Anonimizar datos sensibles", "Sustituye por un código o enmascara.",
    COLUMNS_REQ, p("method", "select", "Método", "hash", [("hash", "Código irreversible"), ("mask", "Enmascarar (••••1234)"), ("sequence", "Numerar (ID_1, ID_2)")]),
)
def anonymize(frame, params):
    out, method = frame, params["method"]
    notes = []
    if method == "hash":
        notes.append("Los códigos no permiten recuperar el valor, pero datos poco variados (teléfonos, DNI) pueden adivinarse por prueba.")
    for c in targets(frame, params):
        s = out[c].cast(pl.String)
        if method == "hash":
            new = map_unique(s, lambda x: hashlib.sha256(x.encode()).hexdigest()[:16])
        elif method == "mask":
            new = map_unique(s, lambda x: "•" * max(len(x) - 4, 2) + x[-4:] if len(x) > 4 else "••••")
        else:
            order = {val: f"ID_{i + 1}" for i, val in enumerate(s.drop_nulls().unique(maintain_order=True).to_list())}
            new = s.replace(order) if order else s
        out = out.with_columns(new.alias(c))
    return Result(out, notes)


# ───────────────────────── ejecución de un paso ─────────────────────────


@operation(
    "set_cell", "Celdas", "Corregir una celda", "Escribe a mano el valor de una celda.",
    COLUMN, p("row", "number", "Fila", None, required=True), p("value", "text", "Valor nuevo", ""),
)
def set_cell(frame, params):
    c = targets(frame, params)[0]
    row = int(params["row"]) - 1
    if not frame.select((pl.col(ROW_ID) == row).any()).item():
        raise StepError(f"La fila {row + 1} ya no está en la tabla.")
    raw = "" if params.get("value") is None else str(params["value"])
    dtype, value = frame.schema[c], None
    if raw != "":
        if dtype == pl.String:
            value = raw
        else:
            text = pl.Series([raw.strip()])
            if dtype == pl.Date:
                parsed = text.str.to_date("%Y-%m-%d", strict=False)
            elif dtype.is_temporal():
                parsed = text.str.to_datetime(strict=False).cast(dtype, strict=False)
            elif dtype == pl.Boolean:
                parsed = text.str.to_lowercase().replace_strict({"true": True, "false": False}, default=None, return_dtype=pl.Boolean)
            else:
                parsed = text.cast(dtype, strict=False)
                if parsed.null_count() and dtype.is_integer():
                    dtype = pl.Float64
                    parsed = text.cast(dtype, strict=False)
            if parsed.null_count():
                raise StepError(f"«{raw}» no es válido para «{c}».")
            value = parsed[0]
    expr = pl.when(pl.col(ROW_ID) == row).then(pl.lit(value, dtype=dtype)).otherwise(pl.col(c).cast(dtype))
    return Result(frame.with_columns(expr.alias(c)))


@operation(
    "drop_rows", "Celdas", "Eliminar filas elegidas", "Quita las filas que usted señale.",
    p("rows", "text", "Filas (separadas por coma)", "", required=True),
)
def drop_rows(frame, params):
    try:
        rows = [int(x) - 1 for x in str(params["rows"]).split(",") if x.strip()]
    except ValueError as exc:
        raise StepError("Escriba los números de fila separados por coma.") from exc
    return Result(frame.filter(~pl.col(ROW_ID).is_in(rows)))


@operation(
    "move_column", "Columnas", "Mover columna", "Cambia el orden de las columnas.",
    COLUMN, p("direction", "select", "Hacia", "left", [("left", "La izquierda"), ("right", "La derecha")]),
)
def move_column(frame, params):
    c = targets(frame, params)[0]
    names = data_columns(frame)
    at = names.index(c)
    to = max(0, min(len(names) - 1, at + (-1 if params["direction"] == "left" else 1)))
    names.insert(to, names.pop(at))
    return Result(frame.select([ROW_ID, *names]))


@operation(
    "missing_flag", "Vacíos", "Marcar dónde faltaba el dato", "Agrega una columna Sí / No que señala los vacíos.",
    COLUMNS_REQ,
)
def missing_flag(frame, params):
    out = frame
    for c in targets(frame, params):
        name = f"{c}_vacio"
        if name in out.columns:
            raise StepError(f"Ya existe la columna «{name}».")
        out = out.with_columns(pl.when(pl.col(c).is_null()).then(pl.lit("Sí")).otherwise(pl.lit("No")).alias(name))
    return Result(out)


@operation(
    "accept", "Revisión", "Dejar como está", "Registra que usted revisó un hallazgo y decidió no cambiar los datos.",
    p("issue", "text", "Hallazgo", "", required=True), p("count", "number", "Celdas revisadas", 0), p("title", "text", "Descripción", ""),
)
def accept(frame, params):
    return Result(frame)


def resolve_params(op: str, params: dict) -> dict:
    spec = OPS.get(op)
    if spec is None:
        raise StepError(f"Operación desconocida: {op}")
    out = {}
    for item in spec.params:
        value = params.get(item["name"], item["default"])
        if value is None:
            value = item["default"]
        if item["required"] and value in (None, "", [], {}):
            raise StepError(f"{spec.label}: falta «{item['label']}».")
        if item.get("options") and value not in [o["value"] for o in item["options"]]:
            raise StepError(f"{spec.label}: valor no admitido en «{item['label']}».")
        expected = {"columns": list, "mapping": dict}.get(item["type"])
        if expected and value is not None and not isinstance(value, expected):
            raise StepError(f"{spec.label}: «{item['label']}» tiene un formato incorrecto.")
        out[item["name"]] = value
    return out


def describe(op: str, params: dict) -> str:
    spec = OPS.get(op)
    if spec is None:
        return op
    if op == "accept":
        return f"Se dejó como está: {params.get('title') or params.get('issue')}"
    cols = params.get("columns") or ([params["column"]] if params.get("column") else [])
    if not cols:
        return spec.label
    shown = ", ".join(map(str, cols[:3])) + (f" y {len(cols) - 3} más" if len(cols) > 3 else "")
    extra = f" → {params['new_name']}" if op == "rename" else ""
    if op == "set_cell":
        extra = f", fila {int(params.get('row') or 0)}"
    return f"{spec.label}: {shown}{extra}"


def run_step(frame: pl.DataFrame, op: str, params: dict) -> Result:
    resolved = resolve_params(op, params)
    try:
        return OPS[op].run(frame, resolved)
    except StepError:
        raise
    except (pl.exceptions.PolarsError, ValueError, TypeError, re.error) as exc:
        raise StepError(str(exc).splitlines()[0][:300]) from exc


def catalog() -> list[dict]:
    return [{"op": o.name, "category": o.category, "label": o.label, "hint": o.hint, "params": o.params} for o in OPS.values()]
