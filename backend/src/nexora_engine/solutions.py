"""Todas las formas de resolver cada hallazgo, explicadas en lenguaje llano.

La primera de la lista es la que NEXORA recomienda. Ninguna se aplica sola desde aquí.
Cada opción: ``label``, ``hint`` (qué pasa si la elige), ``steps`` y, si pide un dato,
``input`` = el nombre del parámetro del último paso que se llena con lo que escriba la persona.
"""

from __future__ import annotations

import re

import polars as pl


def _s(op: str, **params) -> dict:
    return {"op": op, "params": params}


def _o(label: str, hint: str, *steps: dict, input: str | None = None, placeholder: str = "") -> dict:
    out = {"label": label, "hint": hint, "steps": list(steps)}
    if input:
        out |= {"input": input, "placeholder": placeholder}
    return out


def _missing(c: str, numeric: bool, temporal: bool, *first: dict) -> list[dict]:
    """Formas de tratar celdas vacías. ``first`` son los pasos previos (p. ej. convertir «N/A» en vacío)."""
    def fill(method, **extra):
        return _s("fill_missing", columns=[c], method=method, **extra)

    out = []
    contact = bool(re.search(r"(?i)mail|correo|tel|phone|celular|m[oó]vil|whatsapp", c))
    if numeric:
        out += [
            _o("Llenar con la mediana", "El valor de en medio. No lo arrastran las cifras muy grandes.", *first, fill("median")),
            _o("Llenar con el promedio", "La media de la columna.", *first, fill("mean")),
            _o("Llenar con cero", "Úselo solo si «sin dato» significa de verdad cero.", *first, fill("constant", value="0")),
            _o("Estimar entre vecinos", "Punto intermedio entre el anterior y el siguiente. Para series ordenadas.", *first, fill("interpolate")),
        ]
    elif not temporal and not contact:
        out += [
            _o("Escribir «No registrado»", "Queda claro que faltaba, sin inventar nada.", *first, fill("constant", value="No registrado")),
            _o("Llenar con el más repetido", "Copia el valor más frecuente de la columna.", *first, fill("mode")),
        ]
    if not contact:
        out.append(_o("Llenar con un valor que yo escriba", "Se escribe en todas las vacías.", *first, fill("constant"), input="value",
                      placeholder="Ej. 0" if numeric else "Ej. 2024-01-01" if temporal else "Ej. No aplica"))
    out += [
        _o("Copiar el de arriba", "Útil si la tabla viene agrupada.", *first, fill("forward")),
        _o("Copiar el de abajo", "Toma el dato de la fila siguiente.", *first, fill("backward")),
        _o("Solo marcar dónde faltaba", "No llena nada: agrega una columna Sí / No.", *first, _s("missing_flag", columns=[c])),
        _o("Eliminar esas filas", "Se pierden las filas completas, con sus demás datos.", *first, _s("drop_missing", columns=[c])),
        _o("Eliminar la columna", "Si no la necesita para su análisis.", _s("drop_columns", columns=[c])),
    ]
    return out


def solutions(frame: pl.DataFrame, issue: dict) -> list[dict]:
    kind, _, c = issue["id"].partition(":")
    steps = issue["steps"]
    series = frame[c] if c and c in frame.columns else None
    numeric = series is not None and series.dtype.is_numeric()
    temporal = series is not None and series.dtype.is_temporal()

    if kind == "case":
        return [_o("Escribirlos como los demás", "Solo cambian las mayúsculas de esos valores.", _s("map_values", column=c, mapping=issue["mapping"]))]
    if kind in ("junk", "name", "digits", "range", "format", "daterange"):
        def fix(action):
            return _s("fix_values", column=c, values=issue["values"], action=action)

        out = []
        if series is not None and series.dtype == pl.String and kind in ("junk", "name", "digits"):
            out.append(_o("Escribir el texto correcto", "Se escribe en todas las celdas señaladas.", fix("replace"),
                          input="replacement", placeholder="Ej. No registrado"))
        out.append(_o("Dejarlos vacíos", "No se inventa nada: quedan como dato faltante.", fix("clear")))
        if kind == "range" and issue.get("bounds"):
            low, high = issue["bounds"]
            out.append(_o("Ajustar al límite", "Cambia el dato por el tope. Puede sesgar el análisis.",
                          _s("valid_range", columns=[c], min=f"{low:g}", max="" if high is None else f"{high:g}", action="clip")))
        out.append(_o("Eliminar esas filas", "Se pierden las filas completas.", fix("remove")))
        return out
    if kind == "empty":
        return [_o("Quitar lo que está vacío", "Solo se va lo que no tiene ningún dato.", *steps)]
    if kind == "encoding":
        return [_o("Reparar los acentos", "«BogotÃ¡» vuelve a ser «Bogotá».", *steps)]
    if kind == "trim":
        return [_o("Quitar los espacios sobrantes", "El texto no cambia, solo los espacios.", *steps)]
    if kind == "missing":
        clear = _s("standardize_missing", columns=[c])
        text = series is not None and series.dtype == pl.String
        return [_o("Dejarlas vacías de verdad", "Lo más honesto: Excel, SQL y Python las reconocen como vacías.", clear),
                *_missing(c, False, False, clear)] if text else [_o("Dejarlas vacías", "Se borran los códigos.", clear)]
    if kind == "sentinel":
        clear = _s("standardize_missing", columns=[c])
        return [_o("Dejarlas vacías", "Dejan de contar en promedios y sumas.", clear), *_missing(c, True, False, clear)]
    if kind == "nulls":
        options = _missing(c, numeric, temporal)
        if issue["affected"] > 0.7 * frame.height:
            options.insert(0, options.pop())  # casi toda vacía: primero quitar la columna
        return options
    if kind in ("email", "phone"):
        noun = "correo" if kind == "email" else "teléfono"
        return [_o("Dar un mismo formato", f"Lo que no es un {noun} válido no se toca.", *steps)]
    if kind in ("email-invalid", "phone-invalid"):
        op = kind.split("-")[0]
        return [
            _o("Dejarlos vacíos", "Se borra el valor; la fila se conserva y la celda pasa a la lista de vacíos.", _s(op, column=c, invalid="null")),
            _o("Marcarlos en otra columna", "Se conservan y agrega Sí / No para identificarlos.", _s(op, column=c, invalid="flag")),
            _o("Eliminar esas filas", "Se pierden las filas completas.", _s(op, column=c, invalid="remove")),
        ]
    if kind == "bool":
        return [_o("Unificar a Sí y No", "Todas las variantes quedan iguales.", *steps)]
    if kind == "number":
        out = []
        if steps:
            out.append(_o("Convertir a número", "Se quitan símbolos, separadores y unidades.", *steps))
        for decimal, label, hint in (("point", "Convertir: el punto es decimal", "1,500.25 = mil quinientos con 25."),
                                     ("comma", "Convertir: la coma es decimal", "1.500,25 = mil quinientos con 25.")):
            out.append(_o(label, hint + " Lo que no sea número quedará vacío.", _s("to_number", columns=[c], decimal=decimal)))
        out.append(_o("Unificar a mano", "Escriba qué buscar; se quita de toda la columna antes de convertir.",
                      _s("replace", columns=[c], replacement=""), input="find", placeholder="Ej. kg"))
        return out
    if kind == "date":
        return [
            *([_o("Convertir a fecha", "Formato estándar AAAA-MM-DD.", *steps)] if steps else []),
            _o("Son día/mes/año", "03/04 es 3 de abril. Lo que no sea fecha quedará vacío.", _s("to_date", columns=[c], order="dmy")),
            _o("Son mes/día/año", "03/04 es 4 de marzo. Lo que no sea fecha quedará vacío.", _s("to_date", columns=[c], order="mdy")),
        ]
    if kind in ("variants", "variants-check"):
        return [
            _o("Unificar a la forma más frecuente", "Gana la escritura que más se repite.", *steps),
            _o("Todo en Tipo Título", "Juan Pérez.", _s("change_case", columns=[c], mode="title"), _s("trim", columns=[c])),
            _o("Todo en MAYÚSCULAS", "JUAN PÉREZ.", _s("change_case", columns=[c], mode="upper"), _s("trim", columns=[c])),
            _o("Todo en minúsculas", "juan pérez.", _s("change_case", columns=[c], mode="lower"), _s("trim", columns=[c])),
        ]
    if kind == "fuzzy":
        return [_o("Unir los parecidos", "Revise la vista previa antes de aplicar, o elíjalos uno por uno.",
                   _s("map_values", column=c, mapping=issue["mapping"]))]
    if kind == "outliers":
        def act(action):
            return _s("outliers", columns=[c], factor=3, action=action)

        return [
            _o("Recortar al límite razonable", "El valor extremo se reemplaza por el tope.", act("clip")),
            _o("Dejarlos vacíos", "Se trata como dato faltante.", act("null")),
            _o("Marcarlos en otra columna", "No cambia los valores; agrega Sí / No.", act("flag")),
            _o("Eliminar esas filas", "Se pierden las filas completas.", act("remove")),
        ]
    if kind == "duplicates":
        return [
            _o("Quitar copias, conservar la primera", "Son errores de captura.", _s("drop_duplicates", keep="first")),
            _o("Quitar copias, conservar la última", "Cuando la más reciente es la buena.", _s("drop_duplicates", keep="last")),
            _o("Quitar todas, incluida la original", "Ninguna de las repetidas es confiable.", _s("drop_duplicates", keep="none")),
            _o("Conservarlas y marcarlas", "Agrega la columna es_repetida.", _s("drop_duplicates", keep="flag")),
        ]
    if kind == "near-duplicates":
        return [
            _o("Quitar, conservar la primera", "Ignora mayúsculas, acentos y puntuación al comparar.", _s("drop_duplicates", flexible=True, keep="first")),
            _o("Quitar, conservar la última", "Cuando la más reciente es la buena.", _s("drop_duplicates", flexible=True, keep="last")),
            _o("Conservarlas y marcarlas", "Agrega la columna es_repetida.", _s("drop_duplicates", flexible=True, keep="flag")),
        ]
    if kind == "key":
        return [
            _o("Quedarme con el primero de cada identificador", "Se eliminan las demás filas de ese identificador.", _s("drop_duplicates", columns=[c], keep="first")),
            _o("Quedarme con el último", "Cuando el registro más reciente es el vigente.", _s("drop_duplicates", columns=[c], keep="last")),
            _o("Quitar todos los repetidos", "Ninguno es confiable.", _s("drop_duplicates", columns=[c], keep="none")),
            _o("Conservarlos y marcarlos", "Agrega la columna es_repetida.", _s("drop_duplicates", columns=[c], keep="flag")),
        ]
    if kind == "constant":
        return [_o("Quitar esas columnas", "Todas sus filas dicen lo mismo.", *steps)]
    if kind == "names":
        return [_o("Simplificar los nombres", "Sin espacios ni acentos: ideal para Python, R, SQL y Power BI.", *steps)]
    return [_o("Aplicar la corrección", "", *steps)] if steps else []
