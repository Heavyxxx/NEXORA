"""Precisión: cuándo una conversión exige interpretar, y verificación de lo que cambió.

Regla del proyecto: la limpieza automática nunca adivina ni destruye. Si un texto admite
dos lecturas, se pregunta. Las *evidencias* son conjuntos de marcas que se pueden unir
entre bloques, de modo que un archivo enorme se evalúa completo y no por una muestra.
"""

from __future__ import annotations

import polars as pl

from nexora_engine import values as v

MULTIPLIERS = {"k", "m", "mm", "mil", "millon", "millón", "millones", "mdp", "b", "bn", "millions", "thousand"}
_CURRENCIES = r"(?i)(MXN|USD|EUR|COP|ARS|CLP|PEN|GBP|US\$|R\$|€|£|¥|₡|₲|₱|₹)"


def _distinct(series: pl.Series) -> pl.Series:
    """Valores distintos con contenido real (sin vacíos ni marcadores de «sin dato»)."""
    s = series.cast(pl.String).drop_nulls().unique().str.strip_chars()
    return s.filter((s != "") & ~s.str.to_lowercase().is_in(v.TEXT_SENTINELS))


# ───────────────────────── números ─────────────────────────


def number_evidence(series: pl.Series) -> set[str]:
    s = _distinct(series)
    if not s.len():
        return set()
    marks: set[str] = set()
    currencies = s.str.extract(_CURRENCIES, 1).drop_nulls().str.to_uppercase().str.replace("US$", "USD", literal=True)
    marks.update(f"cur:{c}" for c in currencies.unique().to_list())
    if s.str.contains("$", literal=True).any():
        marks.add("dollar")
    bare = s.str.replace_all(_CURRENCIES, "").str.replace_all("$", "", literal=True).str.strip_chars()
    units = bare.str.extract(r"\d\s*([\p{L}µ°][\p{L}µ°/²³.]*)$", 1).drop_nulls().str.strip_chars(".")
    marks.update(f"unit:{u}" for u in units.unique().head(20).to_list() if u.lower() != "e")
    percent = bare.str.contains("%", literal=True)
    if percent.any():
        marks.add("percent")
    if (~percent).any():
        marks.add("plain")
    digits = bare.str.replace_all(r"[^\d.,]", "")
    if digits.str.contains(r"^0\d").any():
        marks.add("leading-zero")
    if (digits.str.replace_all(r"\D", "").str.strip_chars_start("0").str.len_chars() > 15).any():
        marks.add("precision")
    for sep, other, name in ((r"\.", ",", "point"), (",", r"\.", "comma")):
        other_name = "comma" if name == "point" else "point"
        if digits.str.contains(rf"^[1-9]\d{{0,2}}{sep}\d{{3}}$").any():
            marks.add(f"maybe:{name}")
        # Pruebas de que ese signo es el decimal…
        if digits.str.contains(rf"^\d*{sep}(\d{{1,2}}|\d{{4,}})$|^(0|\d{{4,}}){sep}\d{{3}}$|{other}\d*{sep}\d*$").any():
            marks.add(f"decimal:{name}")
            marks.add(f"thousands:{other_name}")
        # …o de que agrupa miles.
        if digits.str.contains(rf"{sep}\d{{3}}{sep}|{sep}\d{{3}}{other}").any():
            marks.add(f"thousands:{name}")
    return marks


def number_risk(marks: set[str]) -> str | None:
    units = {m[5:] for m in marks if m.startswith("unit:")}
    currencies = {m[4:] for m in marks if m.startswith("cur:")}
    if "leading-zero" in marks:
        return "Tiene ceros a la izquierda: parece un código, no una cantidad."
    if "precision" in marks:
        return "Hay cifras de más de 15 dígitos: convertirlas las redondearía."
    if any(u.lower() in MULTIPLIERS for u in units):
        return "Usa abreviaturas de magnitud (K, M, mil, millones): hay que decidir cuánto valen."
    if len(units) > 1:
        return f"Mezcla unidades distintas ({', '.join(sorted(units)[:5])}): no son comparables."
    if len(currencies) > 1 or ("dollar" in marks and currencies & {"EUR", "GBP", "¥", "₹"}):
        return "Mezcla monedas distintas: quitar el símbolo mezclaría cantidades no comparables."
    if "percent" in marks and "plain" in marks:
        return "Mezcla porcentajes y números sin %: 25 % y 0.25 podrían ser lo mismo."
    for name, sign in (("point", "punto"), ("comma", "coma")):
        if f"maybe:{name}" in marks and (f"decimal:{name}" in marks) == (f"thousands:{name}" in marks):
            return f"No se puede saber si en «1{'.' if name == 'point' else ','}500» el signo ({sign}) separa miles o decimales."
    return None


# ───────────────────────── fechas ─────────────────────────


def date_evidence(series: pl.Series) -> set[str]:
    s = _distinct(series).str.to_lowercase()
    if not s.len():
        return set()
    marks: set[str] = set()
    parts = s.str.extract_groups(r"^(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{2}|\d{4})(?:\D|$)")
    if parts.dtype == pl.Struct:
        first = parts.struct.field("1").cast(pl.Int32, strict=False)
        second = parts.struct.field("2").cast(pl.Int32, strict=False)
        if (first > 12).any():
            marks.add("day-first")
        if (second > 12).any():
            marks.add("month-first")
        if (first != second).any():
            marks.add("swappable")
        if (parts.struct.field("3").str.len_chars() == 2).any():
            marks.add("short-year")
    if s.str.contains(r"\d{1,2}[t ]\d{1,2}:\d{2}(:\d{2}(\.\d+)?)?\s*(z|[+\-]\d{2}:?\d{2})$|:\d{2}(\.\d+)?(z|[+\-]\d{2}:?\d{2})$").any():
        marks.add("timezone")
    serial = s.str.contains(r"^\d{5}(\.\d+)?$")
    if serial.any():
        marks.add("serial")
    if (~serial).any():
        marks.add("written")
    return marks


def date_risk(marks: set[str]) -> str | None:
    if "day-first" in marks and "month-first" in marks:
        return "Mezcla fechas día/mes y mes/día: no se pueden unificar sin saber de dónde viene cada una."
    if "swappable" in marks and not marks & {"day-first", "month-first"}:
        return "Fechas como 03/04 pueden ser 3 de abril o 4 de marzo, y la columna no da ninguna pista."
    if "short-year" in marks:
        return "Los años vienen con 2 cifras: no es seguro de qué siglo son."
    if "timezone" in marks:
        return "Las fechas traen zona horaria: al convertirlas se expresan en UTC."
    if "serial" in marks:
        return "Hay números sueltos entre las fechas (¿números de serie de Excel?)."
    return None


# ───────────────────────── verificación de cambios ─────────────────────────


def lost_mask(before: pl.Series, after: pl.Series) -> pl.Series:
    """Celdas con contenido real que quedaron vacías."""
    text = before.cast(pl.String).str.strip_chars().str.to_lowercase()
    empty_marker = text.is_in(v.TEXT_SENTINELS) | text.is_in(["", "-999", "-9999", "-99999", "-999.0", "-9999.0"])
    invisible = text.str.replace_all(v.INVISIBLE, "").str.replace_all(v.ODD_SPACES, "").str.strip_chars() == ""
    return before.is_not_null() & after.is_null() & ~(empty_marker | invisible).fill_null(False)


def mismatch_mask(before: pl.Series, after: pl.Series) -> pl.Series:
    """Comprobación independiente de conversiones: los dígitos y la fecha deben seguir ahí."""
    nothing = pl.Series([False] * before.len(), dtype=pl.Boolean)
    if before.dtype != pl.String or not before.len():
        return nothing
    present = before.is_not_null() & after.is_not_null()
    if after.dtype.is_numeric():
        def digits(s: pl.Series) -> pl.Series:
            t = s.str.replace(r"[eE][+\-]?\d+$", "").str.replace_all(r"\D", "")
            return t.str.strip_chars("0")

        shown = after.cast(pl.String).str.replace(r"\.0$", "")
        sign_before = before.str.contains(r"^[^\d]*-|\(.*\d.*\)|\d\s*-$").fill_null(False)
        wrong = (digits(before) != digits(shown)) | (sign_before != (after < 0))
        return (present & wrong & (after.abs() >= 1e-4)).fill_null(False)
    if after.dtype.is_temporal():
        frame = pl.DataFrame({"b": before.str.to_lowercase(), "a": after})
        year, day = pl.col("a").dt.year(), pl.col("a").dt.day()
        ok = (
            pl.col("b").str.contains(year.cast(pl.String), literal=True)
            | pl.col("b").str.contains(r"\D\d{2}$|\d{2}$")
        ) & pl.col("b").str.contains(day.cast(pl.String), literal=True)
        serial = pl.col("b").str.contains(r"^\s*\d{5}(\.\d+)?\s*$")
        return frame.select((pl.col("a").is_not_null() & pl.col("b").is_not_null() & ~(ok | serial)).fill_null(False)).to_series()
    return nothing
