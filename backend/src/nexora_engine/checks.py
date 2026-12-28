"""Contenido que no tiene sentido, aunque el formato esté «bien».

Nombres que son solo puntos, cifras dentro de un nombre, calificaciones fuera de escala, matrículas
incompletas, fechas imposibles. Nada de esto se corrige solo: corregirlo exigiría adivinar, y adivinar
mete sesgo. Se señala la celda exacta y la persona decide.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import date

import polars as pl

from nexora_engine import values as v

_SYMBOLS = r"^[^\p{L}\p{N}]+$"
_KEYBOARD = r"(?i)^(x{2,}|z{3,}|a{3,}|asd[a-z]*|qwe[a-z]*|sdf[a-z]*)$"
_PERSON = r"^\p{L}[\p{L}\p{M}'’´.\-, ]*$"
_PLACEHOLDERS = ["nombre", "sin nombre", "alumno", "estudiante", "apellido", "n n", "nn", "prueba", "test", "fulano", "xx"]
_SMALL = {"de", "del", "la", "las", "los", "y", "e", "da", "do", "dos", "van", "von"}


def _words(name: str) -> set[str]:
    return set(re.sub(r"[^a-z0-9]+", " ", v.strip_accents(name).lower()).split())


def _title(text: str) -> str:
    parts = text.lower().split(" ")
    return " ".join(p if i and p in _SMALL else p[:1].upper() + p[1:] for i, p in enumerate(parts))


def _shown(values: list[str]) -> str:
    return ", ".join(f"«{x}»" for x in values[:3]) + ("…" if len(values) > 3 else "")


def run(frame: pl.DataFrame, live: list[str], add: Callable[..., None]) -> None:
    """``add(**issue)`` registra un hallazgo. ``mask`` marca las filas; ``values`` son los textos señalados."""
    for c in live:
        words = _words(c)
        s = frame[c]
        if words & {"mail", "email", "correo", "tel", "telefono", "phone", "celular", "movil", "whatsapp"}:
            continue  # correos y teléfonos tienen su propia validación
        if s.dtype == pl.String:
            junk = _junk(c, s, add)
            _names(c, words, s, junk, add)
            _digits(c, words, s, junk, add)
        _identifiers(c, words, s, add)
        _ranges(c, words, s, add)
        _dates(c, words, s, add)


def _report(add, kind: str, c: str, s: pl.Series, mask: pl.Series, title: str, detail: str, **extra) -> None:
    mask = mask.fill_null(False)
    if not mask.any():
        return
    values = s.filter(mask).cast(pl.String).unique(maintain_order=True).to_list()
    add(id=f"{kind}:{c}", category="Necesita su decisión", title=title, detail=f"{detail} Encontrado: {_shown(values)}.",
        affected=int(mask.sum()), mask=mask, columns=[c], recommended=False, values=values,
        examples=values[:4], **extra)


def _junk(c: str, s: pl.Series, add) -> pl.Series:
    text = s.str.strip_chars()
    listed = text.str.to_lowercase().is_in(v.TEXT_SENTINELS)  # «N/A», «-»: se tratan como vacíos disfrazados
    mask = ((text.str.contains(_SYMBOLS) | text.str.contains(_KEYBOARD)) & ~listed).fill_null(False)
    filled = s.len() - s.null_count()
    # Si casi todo son símbolos, son el dato. Con uno o dos casos no hay base para suponerlo: se avisa.
    if not filled or (mask.sum() >= 3 and mask.sum() > filled * 0.5):
        return pl.Series([False] * s.len())
    _report(add, "junk", c, s, mask, f"Texto sin contenido en «{c}»",
            "Son puntos, símbolos o teclas al azar donde debería haber un dato.", severity="high")
    return mask


def _names(c: str, words: set[str], s: pl.Series, junk: pl.Series, add) -> None:
    if not words & {"nombre", "nombres", "apellido", "apellidos", "alumno", "estudiante", "name", "paterno", "materno", "profesor"}:
        return
    if words & {"producto", "archivo", "empresa", "usuario", "columna", "user", "file", "materia", "grupo", "curso"}:
        return
    text = s.str.strip_chars()
    filled = text.drop_nulls()
    if not filled.len() or filled.str.contains(_PERSON).mean() < 0.7:
        return
    repeated = pl.Series([bool(x) and bool(re.search(r"([^\W\d_])\1\1", x, re.IGNORECASE)) for x in text.to_list()])
    odd = (
        ~text.str.contains(_PERSON)
        | (text.str.count_matches(r"\p{L}") < 2)
        | repeated
        | text.str.to_lowercase().is_in(_PLACEHOLDERS)
    ).fill_null(False) & ~junk & ~text.str.to_lowercase().is_in(v.TEXT_SENTINELS).fill_null(False)
    _report(add, "name", c, s, odd, f"Nombres que no parecen nombres en «{c}»",
            "Tienen números o símbolos, son de una sola letra o parecen texto de relleno.", severity="high")

    valid = text.filter(~odd & ~junk).drop_nulls()
    valid = valid.filter(valid.str.contains(_PERSON))
    if valid.len() < 5:
        return
    lower = text == text.str.to_lowercase()
    upper = text == text.str.to_uppercase()
    share_upper = (valid == valid.str.to_uppercase()).mean()
    share_mixed = ((valid != valid.str.to_uppercase()) & (valid != valid.str.to_lowercase())).mean()
    if share_mixed >= 0.8:
        off, style, fix = (lower | upper), "Juan Pérez", _title
    elif share_upper >= 0.8:
        off, style, fix = ~upper, "JUAN PÉREZ", str.upper
    else:
        return
    off = off.fill_null(False) & ~odd & ~junk & text.str.contains(r"\p{L}").fill_null(False)
    if off.any():
        mapping = {x: fix(x) for x in s.filter(off).unique().to_list()}
        _report(add, "case", c, s, off, f"Mayúsculas distintas al resto en «{c}»",
                f"La mayoría se escribe como «{style}».", severity="medium", mapping=mapping)


def _digits(c: str, words: set[str], s: pl.Series, junk: pl.Series, add) -> None:
    if words & {"nombre", "nombres", "apellido", "apellidos", "alumno", "estudiante", "name"}:
        return
    text = s.str.strip_chars()
    filled = text.drop_nulls()
    if filled.len() < 10:
        return
    has_digit = text.str.contains(r"\d").fill_null(False)
    if filled.str.contains(r"\d").mean() > 0.1 or filled.str.contains(r"\p{L}").mean() < 0.9:
        return
    _report(add, "digits", c, s, has_digit & ~junk, f"Números donde van letras en «{c}»",
            "Casi toda la columna es solo texto; estos valores traen cifras.", severity="medium")


def _identifiers(c: str, words: set[str], s: pl.Series, add) -> None:
    if not words & {"matricula", "boleta", "folio", "curp", "rfc", "nss", "cuenta", "id", "clave", "codigo"}:
        return
    if s.dtype != pl.String and not s.dtype.is_integer():
        return
    text = s.cast(pl.String).str.strip_chars()
    filled = text.drop_nulls()
    if filled.len() < 5:
        return
    if words & {"curp", "rfc"}:  # la estructura varía; la longitud no
        shape = text.str.len_chars().cast(pl.String)
    else:
        shape = text.str.replace_all(r"\p{L}", "A").str.replace_all(r"\d", "9")
    common = shape.drop_nulls().value_counts(sort=True)
    usual, count = common.row(0)
    example = text.filter((shape == usual).fill_null(False))[0]
    if count / filled.len() < 0.8 or len(example) < 5:
        return
    _report(add, "format", c, s, shape != usual, f"Identificadores con otro formato en «{c}»",
            f"Lo normal es como «{example}» ({len(example)} caracteres). Estos pueden estar incompletos o mal escritos.",
            severity="high")


def _numbers(s: pl.Series) -> pl.Series | None:
    if s.dtype.is_numeric():
        return s.cast(pl.Float64)
    if s.dtype != pl.String:
        return None
    parsed = v.number_series(s, v.number_convention(s))
    filled = s.len() - s.null_count()
    return parsed.cast(pl.Float64) if filled and (parsed.len() - parsed.null_count()) >= filled * 0.8 else None


def _ranges(c: str, words: set[str], s: pl.Series, add) -> None:
    grade = words & {"calificacion", "calificaciones", "calif", "nota", "promedio", "grade"}
    age = words & {"edad", "age"}
    percent = words & {"porcentaje", "asistencia", "pct", "percent"}
    positive = words & {"precio", "cantidad", "stock", "unidades", "sueldo", "salario", "peso", "altura", "estatura"}
    if not (grade or age or percent or positive):
        return
    x = _numbers(s)
    if x is None or x.null_count() == x.len():
        return
    known = x.drop_nulls()
    low, high = 0.0, None
    if grade:
        if ((known >= 0) & (known <= 10)).mean() >= 0.8:
            high = 10.0
        elif ((known >= 0) & (known <= 100)).mean() >= 0.8:
            high = 100.0
        else:
            return
        rule = f"La columna usa una escala de 0 a {high:g}."
    elif age:
        high, rule = 120.0, "Una edad va de 0 a 120."
    elif percent:
        if ((known >= 0) & (known <= 100)).mean() < 0.9:
            return
        high, rule = 100.0, "Un porcentaje va de 0 a 100."
    else:
        if (known >= 0).mean() < 0.95:
            return
        rule = "No debería ser negativo."
    bad = x < low
    if high is not None:
        bad = bad | (x > high)
    _report(add, "range", c, s, bad, f"Valores imposibles en «{c}»", rule, severity="high",
            bounds=(low, high) if s.dtype.is_numeric() else None)


def _dates(c: str, words: set[str], s: pl.Series, add) -> None:
    if not s.dtype.is_temporal():
        return
    today = date.today()
    d = s.cast(pl.Date, strict=False)
    if words & {"nacimiento", "nac", "birth", "cumpleanos"}:
        bad, rule = (d > today) | (d < date(1900, 1, 1)), "Nadie nace en el futuro ni antes de 1900."
    else:
        bad, rule = (d < date(1900, 1, 1)) | (d > date(today.year + 20, 12, 31)), "Están muy lejos de la época de los demás datos."
    _report(add, "daterange", c, s, bad, f"Fechas imposibles en «{c}»", rule, severity="high")
