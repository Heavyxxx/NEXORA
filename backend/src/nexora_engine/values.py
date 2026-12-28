"""Interpretación de valores escritos como texto: números, fechas, booleanos y vacíos.

Todo se expresa como expresiones de Polars para que sea rápido en tablas grandes.
"""

from __future__ import annotations

import re
import unicodedata

import polars as pl

ROW_ID = "__row__"

TEXT_SENTINELS = [
    "na", "n/a", "n.a.", "nan", "null", "nil", "none", "-", "--", "---", "?", "??", "nd", "n.d.", "s/d", "s/n/d",
    "sin dato", "sin datos", "sin información", "sin informacion", "desconocido", "no disponible", "no aplica",
    "unknown", "missing", "not available", "#n/a", "#na", "#null!", "#div/0!", "#ref!", "#value!", "#¡valor!",
    "#¡div/0!", "#¡ref!", "#nombre?", "#name?", "#num!", "(null)", "<na>", "nat",
]
NUMERIC_SENTINELS = [-999.0, -9999.0, -99999.0, 999999.0]

TRUE_WORDS = ["si", "sí", "s", "yes", "y", "true", "verdadero", "v", "1", "x", "activo"]
FALSE_WORDS = ["no", "n", "false", "falso", "f", "0", "inactivo"]

INVISIBLE = r"[\x00-\x08\x0B\x0C\x0E-\x1F\x7F\x{AD}\x{200B}\x{200E}\x{200F}\x{2028}\x{2029}\x{2060}\x{FEFF}]"
ODD_SPACES = r"[\x{A0}\x{2000}-\x{200A}\x{202F}\x{3000}\t]"
MOJIBAKE = r"Ã[\x{80}-\x{BF}¡©­³º±‰“]|Â[\x{A0}-\x{BF}]|â€|ï»¿|\x{FFFD}"
EMAIL = r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}$"

_CURRENCY = r"(?i)(MXN|USD|EUR|COP|ARS|CLP|PEN|GBP|US\$|R\$|S/\.?|[$€£¥₡₲₱₹%])"
_UNITS = r"^([+\-]?[\d.,]*\d)\s*[\p{L}µ°][\p{L}µ°/²³.]{0,11}$"
_SCIENTIFIC = r"^[+\-]?\d+(\.\d+)?[eE][+\-]?\d+$"


def strip_accents(text: str) -> str:
    # La ñ es una letra, no una n con acento: se conserva.
    protected = text.replace("ñ", "\0").replace("Ñ", "\1")
    plain = "".join(c for c in unicodedata.normalize("NFKD", protected) if not unicodedata.combining(c))
    return plain.replace("\0", "ñ").replace("\1", "Ñ")


def normalize_key(text: str) -> str:
    """Clave para comparar textos ignorando mayúsculas, acentos, puntuación y espacios."""
    plain = strip_accents(str(text)).lower()
    plain = re.sub(r"[.,;:'\"()_]|(?<=[^\W\d])-(?=[^\W\d])", " ", plain)
    return " ".join(plain.split()) or str(text).strip().lower()


def text(column: str) -> pl.Expr:
    return pl.col(column).cast(pl.String)


# ───────────────────────── números ─────────────────────────


def _prepared_number(column: str, units: bool) -> pl.Expr:
    s = text(column).str.replace_all(r"[\x{A0}\x{202F}]", " ").str.strip_chars()
    s = s.str.replace_all(_CURRENCY, "").str.strip_chars()
    s = s.str.replace(r"^\((.*)\)$", "-${1}")  # formato contable: (100) = -100
    s = s.str.replace(r"^([\d.,]+)-$", "-${1}")  # signo al final: 100-
    for _ in range(2):  # 1 234 567: cada pasada quita separadores alternos
        s = s.str.replace_all(r"(\d)[ '](\d{3})\b", "${1}${2}")
    s = s.str.replace(r"^([+\-])\s+", "${1}")
    if units:
        magnitude = s.str.contains(r"(?i)\d\s*(k|m|mm|mil|millon|millón|millones|mdp|b|bn)\.?$")
        s = pl.when(magnitude).then(s).otherwise(s.str.replace(_UNITS, "${1}"))
    return s


def number_convention(series: pl.Series) -> str:
    """Decide si la columna usa coma o punto como separador decimal."""
    sample = series.drop_nulls().head(5000).cast(pl.String).to_list()
    comma = point = 0
    for raw in sample:
        v = re.sub(r"[^\d.,]", "", raw)
        if "," in v and "." in v:
            if v.rfind(",") > v.rfind("."):
                comma += 3
            else:
                point += 3
        elif v.count(",") == 1 and not re.search(r",\d{3}$", v):
            comma += 1
        elif v.count(".") == 1 and not re.search(r"\.\d{3}$", v) or v.count(",") > 1:
            point += 1
        elif v.count(".") > 1:
            comma += 1
    return "comma" if comma > point else "point"


def parse_number(column: str, decimal: str = "point", units: bool = True) -> pl.Expr:
    s = _prepared_number(column, units)
    dec, thou = (",", ".") if decimal == "comma" else (".", ",")
    has_comma, has_point = s.str.contains(",", literal=True), s.str.contains(".", literal=True)
    as_comma = s.str.replace_all(".", "", literal=True).str.replace(",", ".", literal=True)
    as_point = s.str.replace_all(",", "", literal=True)
    decimal_style = as_comma if dec == "," else as_point
    other_style = as_point if dec == "," else as_comma
    # Un solo separador distinto al de la columna: es de miles solo si le siguen grupos de 3 cifras.
    thousands_only = s.str.contains(rf"^[+\-]?\d{{1,3}}(\{thou}\d{{3}})+$")
    cleaned = (
        pl.when(has_comma & has_point)
        .then(pl.when(s.str.contains(r",[^.]*$")).then(as_comma).otherwise(as_point))
        .when(thousands_only)
        .then(decimal_style)
        .when(s.str.contains(thou, literal=True))
        .then(other_style)
        .otherwise(decimal_style)
    )
    valid = cleaned.str.contains(r"^[+\-]?(\d+(\.\d*)?|\.\d+)$")
    return (
        pl.when(s.str.contains(_SCIENTIFIC))
        .then(s.cast(pl.Float64, strict=False))
        .when(valid)
        .then(cleaned.cast(pl.Float64, strict=False))
        .otherwise(None)
    )


# ───────────────────────── fechas ─────────────────────────

_MONTHS = [
    "enero|ene|january|jan", "febrero|feb|february", "marzo|mar|march", "abril|abr|april|apr", "mayo|may",
    "junio|jun|june", "julio|jul|july", "agosto|ago|august|aug", "septiembre|setiembre|sept|sep|set|september",
    "octubre|oct|october", "noviembre|nov|november", "diciembre|dic|december|dec",
]
_TIME = r"( \d{1,2}:\d{2}(:\d{2}(\.\d+)?)?)?"


def day_first(series: pl.Series) -> bool:
    """True si la columna escribe día/mes; se asume así cuando es ambiguo."""
    parts = series.drop_nulls().cast(pl.String).str.extract_groups(r"^\s*(\d{1,2})[/.\-](\d{1,2})[/.\-]\d{2,4}")
    if parts.dtype != pl.Struct:
        return True
    first = parts.struct.field("1").cast(pl.Int32, strict=False)
    second = parts.struct.field("2").cast(pl.Int32, strict=False)
    return not (int((second > 12).sum()) > int((first > 12).sum()))


def parse_date(column: str, dayfirst: bool = True) -> pl.Expr:
    """Convierte fechas escritas en formatos distintos, incluso mezclados en una columna."""
    s = text(column).str.strip_chars().str.to_lowercase()
    s = s.str.replace(r"^(lunes|martes|mi[eé]rcoles|jueves|viernes|s[aá]bado|domingo)[, ]+", "")
    s = s.str.replace(r"(\d)t(\d)", "${1} ${2}")
    offset = r"(:\d{2}(\.\d+)?)\s*(z|[+\-]\d{2}:?\d{2})$"
    zoned = (
        pl.when(s.str.contains(offset))
        .then(s.str.replace(r"z$", "+00:00"))
        .str.to_datetime("%Y-%m-%d %H:%M:%S%.f%z", strict=False, time_unit="us")
        .dt.replace_time_zone(None)
    )
    s = s.str.replace(offset, "${1}")
    month_first_text = s.str.contains(r"^[a-z]{3,}")
    s = s.str.replace_all(r"\b(de|del)\b", " ")
    for number, names in enumerate(_MONTHS, 1):
        s = s.str.replace(rf"\b({names})\b\.?", f" {number} ")
    # Fechas con mes en palabras: «12 3 2024» → «12-3-2024».
    s = (
        pl.when(s.str.contains(r"^\s*\d{1,4}[ ,\-]+\d{1,2}[ ,\-]+\d{2,4}\s*$"))
        .then(s.str.strip_chars().str.replace_all(r"[ ,\-]+", "-"))
        .otherwise(s.str.strip_chars(" ,"))
    )
    s = s.str.replace(r"^(\d{1,4})[/.](\d{1,2})[/.](\d{1,4})", "${1}-${2}-${3}")
    s = s.str.replace(r"^(\d{1,2}-\d{1,2}-)([0-3]\d)($| )", "${1}20${2}${3}")  # año de 2 cifras
    s = s.str.replace(r"^(\d{1,2}-\d{1,2}-)([4-9]\d)($| )", "${1}19${2}${3}")

    def attempt(guard: str, fmt: str) -> list[pl.Expr]:
        guarded = pl.when(s.str.contains(guard)).then(s)
        return [guarded.str.to_datetime(fmt + tail, strict=False, time_unit="us") for tail in (" %H:%M:%S%.f", " %H:%M", "")]

    iso = rf"^[12]\d{{3}}-\d{{1,2}}-\d{{1,2}}{_TIME}$"
    local = rf"^\d{{1,2}}-\d{{1,2}}-[12]\d{{3}}{_TIME}$"
    dmy, mdy = "%d-%m-%Y", "%m-%d-%Y"
    first, second = (dmy, mdy) if dayfirst else (mdy, dmy)
    spoken = pl.when(month_first_text).then(s).str.to_datetime(mdy, strict=False, time_unit="us")
    # Número de serie de Excel (p. ej. 45000 = 2023-03-15).
    serial = s.cast(pl.Float64, strict=False)
    excel = pl.when((serial >= 20000) & (serial <= 80000)).then(
        pl.datetime(1899, 12, 30, time_unit="us") + pl.duration(seconds=(serial * 86400).cast(pl.Int64), time_unit="us")
    )
    return pl.coalesce([zoned, spoken, *attempt(iso, "%Y-%m-%d"), *attempt(local, first), *attempt(local, second), excel])


def _on_uniques(series: pl.Series, convert) -> pl.Series:
    """Convierte cada valor distinto una sola vez: en columnas repetitivas es mucho más rápido."""
    series = series.cast(pl.String)
    uniques = series.unique(maintain_order=True)
    result = convert(uniques)
    return series.replace_strict(uniques, result, default=None, return_dtype=result.dtype).rename(series.name)


def number_series(series: pl.Series, decimal: str = "point", units: bool = True) -> pl.Series:
    return _on_uniques(series, lambda u: u.to_frame("x").select(parse_number("x", decimal, units)).to_series())


def date_series(series: pl.Series, dayfirst: bool = True) -> pl.Series:
    def convert(uniques: pl.Series) -> pl.Series:
        frame = uniques.to_frame("x")
        x = pl.col("x")
        # Vía rápida para los dos formatos más comunes; lo demás pasa por el análisis completo.
        local = "%d/%m/%Y" if dayfirst else "%m/%d/%Y"
        fast = frame.select(
            pl.coalesce(
                pl.when(x.str.contains(r"^[12]\d{3}-\d\d-\d\d$")).then(x).str.to_datetime("%Y-%m-%d", strict=False, time_unit="us"),
                pl.when(x.str.contains(r"^\d\d/\d\d/[12]\d{3}$")).then(x).str.to_datetime(local, strict=False, time_unit="us"),
            )
        ).to_series()
        pending = (fast.is_null() & uniques.is_not_null()).arg_true()
        if pending.len():
            slow = frame[pending].select(parse_date("x", dayfirst)).to_series()
            fast = fast.scatter(pending, slow)
        return fast

    return _on_uniques(series, convert)


# ───────────────────────── booleanos y vacíos ─────────────────────────


def parse_boolean(column: str) -> pl.Expr:
    s = text(column).str.strip_chars().str.to_lowercase()
    return pl.when(s.is_in(TRUE_WORDS)).then(True).when(s.is_in(FALSE_WORDS)).then(False).otherwise(None)


def is_sentinel(column: str, extra: list[str] | None = None) -> pl.Expr:
    words = TEXT_SENTINELS + [w.strip().lower() for w in (extra or []) if w.strip()]
    return text(column).str.strip_chars().str.to_lowercase().is_in(words)
