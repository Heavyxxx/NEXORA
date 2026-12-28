"""Diagnóstico: perfil de columnas, problemas detectados y grupos de valores parecidos."""

from __future__ import annotations

import re

import polars as pl
from rapidfuzz import fuzz, process

from nexora_engine import checks, safety
from nexora_engine import values as v
from nexora_engine.recipe import apply_step, initial_state
from nexora_engine.solutions import solutions
from nexora_engine.steps import map_unique, run_step, snake_case
from nexora_engine.values import ROW_ID

SAMPLE = 4000

KINDS = {
    "integer": "Entero", "number": "Decimal", "date": "Fecha", "boolean": "Sí/No",
    "category": "Categoría", "text": "Texto", "empty": "Vacía",
}


def column_kind(s: pl.Series) -> str:
    if s.null_count() == s.len():
        return "empty"
    if s.dtype == pl.Boolean:
        return "boolean"
    if s.dtype.is_integer():
        return "integer"
    if s.dtype.is_numeric():
        return "number"
    if s.dtype.is_temporal():
        return "date"
    unique = s.n_unique()
    return "category" if unique <= max(20, min(200, s.len() * 0.05)) else "text"


def column_summary(s: pl.Series) -> dict:
    return {
        "name": s.name,
        "kind": column_kind(s),
        "missing": s.null_count(),
        "unique": s.drop_nulls().n_unique(),
    }


def _plain(x):
    if x is None or isinstance(x, int | str | bool):
        return x
    if isinstance(x, float):
        return x if x == x and abs(x) != float("inf") else None
    return str(x)


def profile_column(s: pl.Series) -> dict:
    out = column_summary(s)
    filled = s.drop_nulls()
    top = filled.cast(pl.String).value_counts(sort=True, name="n").head(12)
    out["top"] = [{"value": a, "count": b} for a, b in top.iter_rows()]
    out["stats"] = []
    out["histogram"] = []
    if s.dtype.is_numeric() and filled.len():
        x = filled.cast(pl.Float64).fill_nan(None).drop_nulls()
        if x.len():
            out["stats"] = [
                {"label": k, "value": _plain(val)}
                for k, val in [
                    ("Mínimo", x.min()), ("Q1", x.quantile(0.25)), ("Mediana", x.median()), ("Media", x.mean()),
                    ("Q3", x.quantile(0.75)), ("Máximo", x.max()), ("Desv. estándar", x.std()), ("Suma", x.sum()),
                ]
            ]
            lo, hi = x.min(), x.max()
            if hi > lo:
                bins = 24
                idx = ((x - lo) / (hi - lo) * bins).cast(pl.Int32).clip(0, bins - 1)
                counts = dict(idx.value_counts().iter_rows())
                width = (hi - lo) / bins
                out["histogram"] = [{"from": lo + i * width, "to": lo + (i + 1) * width, "count": counts.get(i, 0)} for i in range(bins)]
    elif s.dtype.is_temporal() and filled.len():
        out["stats"] = [{"label": "Primera", "value": str(filled.min())}, {"label": "Última", "value": str(filled.max())}]
    elif s.dtype == pl.String and filled.len():
        lengths = filled.str.len_chars()
        out["stats"] = [
            {"label": "Longitud mínima", "value": lengths.min()},
            {"label": "Longitud media", "value": round(lengths.mean(), 1)},
            {"label": "Longitud máxima", "value": lengths.max()},
        ]
    return out


# ───────────────────────── valores parecidos ─────────────────────────


def clusters(s: pl.Series, threshold: int = 85, max_unique: int = 4000) -> list[dict]:
    """Agrupa variantes de un mismo valor. ``threshold`` 100 = solo mayúsculas/acentos/puntuación."""
    if s.dtype != pl.String:
        return []
    counts = s.drop_nulls().value_counts(sort=True, name="n")
    if counts.height > max_unique:
        counts = counts.head(max_unique)
    # Orden estable: primero lo más frecuente; en empate, la forma mejor escrita.
    pairs = sorted(counts.iter_rows(), key=lambda r: (-r[1], r[0] != r[0].strip(), r[0].isupper() or r[0].islower(), r[0]))
    groups: dict[str, list[tuple[str, int]]] = {}
    keys: list[str] = []
    digits: dict[str, list[str]] = {}
    for value, n in pairs:
        key = v.normalize_key(value)
        target = key if key in groups else None
        if target is None and threshold < 100 and len(key) > 3:
            # Nunca se unen textos con números distintos («Grupo 1» y «Grupo 2»).
            mine = re.findall(r"\d+", key)
            for match, _, _ in process.extract(key, keys, scorer=fuzz.token_sort_ratio, score_cutoff=threshold, limit=5):
                if len(match) > 3 and digits[match] == mine:
                    target = match
                    break
        if target is None:
            groups[key] = []
            keys.append(key)
            digits[key] = re.findall(r"\d+", key)
            target = key
        groups[target].append((value, int(n)))
    out = []
    for members in groups.values():
        if len(members) > 1:
            out.append({
                "canonical": " ".join(members[0][0].split()),
                "values": [{"value": a, "count": b} for a, b in members],
                "rows": sum(b for _, b in members[1:]),
            })
    return sorted(out, key=lambda g: -g["rows"])


# ───────────────────────── problemas ─────────────────────────


def _step(op: str, **params) -> dict:
    return {"op": op, "params": params}


def _issue(out: list, **kw) -> None:
    kw.setdefault("severity", "medium")
    kw.setdefault("recommended", True)
    kw.setdefault("columns", [])
    kw.setdefault("steps", [])
    kw.setdefault("examples", [])
    kw.setdefault("action", None)
    kw.setdefault("choices", [])
    kw.setdefault("kind", "problem")  # "suggestion" = mejora opcional: no resta
    kw.setdefault("mask", None)  # filas afectadas (en sus columnas, o en toda la fila)
    out.append(kw)


def _examples(s: pl.Series, mask: pl.Series, n: int = 4) -> list[str]:
    return [str(x) for x in s.filter(mask.fill_null(False)).unique(maintain_order=True).head(n).to_list()]


def _share(converted: pl.Series) -> float:
    """Proporción de valores de la muestra que se consiguió convertir."""
    return 1 - converted.null_count() / converted.len() if converted.len() else 0.0


def _contact_issues(out: list, frame: pl.DataFrame, c: str, op: str, noun: str) -> None:
    """Separa lo que se puede normalizar sin dudas de lo que sigue siendo inválido."""
    s = frame[c]
    result = run_step(frame.select(c), op, {"column": c, "invalid": "flag"}).frame
    changed = s.ne_missing(result[c])
    invalid = ~result[f"{c}_valido"]
    n = int(changed.sum())
    if n:
        how = "minúsculas y sin espacios" if op == "email" else "solo cifras"
        _issue(out, id=f"{op}:{c}", category="Validación", title=f"{noun} con formatos distintos en «{c}»", mask=changed,
               detail=f"Se dejan en {how}. Lo que no es válido no se toca.", affected=n, columns=[c],
               steps=[_step(op, column=c, invalid="keep")], examples=_examples(s, changed))
    n = int(invalid.sum())
    if n:
        _issue(out, id=f"{op}-invalid:{c}", category="Necesita su decisión", title=f"{noun} no válidos en «{c}»", mask=invalid,
               detail=f"{n} valores no tienen un formato válido. Se conservan tal cual.", affected=n, columns=[c],
               recommended=False, steps=[_step(op, column=c, invalid="null")], examples=_examples(s, invalid),
               choices=[{"label": "Dejarlos vacíos", "steps": [_step(op, column=c, invalid="null")]},
                        {"label": "Marcarlos", "steps": [_step(op, column=c, invalid="flag")]}])


def _type_issue(out: list, frame: pl.DataFrame, c: str, filled: int) -> str | None:
    """¿La columna de texto es en realidad otra cosa? Devuelve el tipo detectado."""
    s = frame[c]
    sample = s.drop_nulls().head(SAMPLE).str.strip_chars()
    lower = sample.str.to_lowercase()
    sentinel = lower.is_in(v.TEXT_SENTINELS)
    sample = sample.filter(~sentinel)
    if sample.len() == 0:
        return None
    name = snake_case(c)
    parts = set(name.split("_"))

    if re.search(r"mail|correo", name) or float(sample.str.contains("@").mean()) > 0.7:
        _contact_issues(out, frame, c, "email", "Correos")
        return "email"
    if parts & {"tel", "telefono", "phone", "celular", "movil", "whatsapp"}:
        _contact_issues(out, frame, c, "phone", "Teléfonos")
        return "phone"

    lowered = set(sample.str.to_lowercase().unique().to_list())
    # Exige un «sí» y un «no» escritos: N/S pueden ser norte y sur, V/F cualquier cosa.
    affirmative = lowered & {"si", "sí", "yes", "true", "verdadero"}
    if affirmative and lowered & {"no", "false", "falso"} and lowered <= set(v.TRUE_WORDS + v.FALSE_WORDS):
        if not set(s.drop_nulls().unique().to_list()) <= {"Sí", "No"}:
            _issue(out, id=f"bool:{c}", category="Tipos", mask=s.is_not_null() & ~s.is_in(["Sí", "No"]), title=f"«{c}» escribe Sí/No de varias formas",
                   detail="Se unifica a «Sí» y «No».", affected=filled, columns=[c],
                   steps=[_step("to_boolean", columns=[c])], examples=sorted(lowered)[:6])
        return "boolean"

    code_name = bool(parts & {"matricula", "boleta", "telefono", "clave", "id", "codigo", "code", "cp", "zip", "dni", "rfc", "curp", "folio", "sku", "cuenta", "nss"})
    valid = frame.select(c).filter(pl.col(c).is_not_null() & ~v.is_sentinel(c))[c]
    head = valid.head(SAMPLE)
    convention = v.number_convention(s)
    looks_numeric = float(head.str.contains(r"^[^\p{L}]*\d[^\p{L}]*([\p{L}µ°/²³.]{1,12})?$|^\s*(MXN|USD|EUR|COP)").mean()) >= 0.9
    date_like = float(head.str.contains(r"^\d{1,4}[/.\-]\d{1,2}[/.\-]\d{1,4}([ t].*)?$").mean()) >= 0.5
    if not code_name and looks_numeric and not date_like:
        marks = safety.number_evidence(s)
        if "leading-zero" in marks:
            return "code"
        parsed = v.number_series(s, convention)
        bad = safety.lost_mask(s, parsed)
        lost = int(bad.sum())
        risk = safety.number_risk(marks)
        if risk is None and _share(v.number_series(head, convention)) < 0.9:
            return None
        dirty = s.is_not_null() & ~s.str.contains(r"^-?\d+(\.\d+)?$")
        n_dirty = int(dirty.fill_null(False).sum())
        step = _step("to_number", columns=[c], decimal=convention)
        messy = dirty.fill_null(False)
        if risk:
            choices = []
            if "No se puede saber" in risk:
                choices = [{"label": "El punto es decimal", "steps": [_step("to_number", columns=[c], decimal="point")]},
                           {"label": "La coma es decimal", "steps": [_step("to_number", columns=[c], decimal="comma")]}]
            _issue(out, id=f"number:{c}", category="Necesita su decisión", title=f"«{c}» parece numérica, pero no la convertí",
                   mask=messy if messy.any() else s.is_not_null(),
                   detail=risk, affected=filled, columns=[c], recommended=False, severity="high", choices=choices,
                   examples=_examples(s, dirty))
        else:
            _issue(out, id=f"number:{c}", category="Necesita su decisión" if lost else "Tipos",
                   mask=messy | bad, kind="problem" if n_dirty or lost else "suggestion",
                   title=f"«{c}» contiene números guardados como texto",
                   detail="Se convierten quitando símbolos, separadores de miles y unidades."
                   + (f" Ojo: {lost} valores no son números y quedarían vacíos." if lost else " Ningún valor se pierde."),
                   affected=filled, columns=[c], steps=[step], recommended=not lost,
                   examples=_examples(s, bad if lost else dirty), severity="high" if n_dirty else "low")
        return "number"

    first = v.day_first(s)
    if float(head.str.contains(r"\d").mean()) > 0.8 and _share(v.date_series(head, first)) >= 0.85:
        parsed = v.date_series(s, first)
        messy = s.is_not_null() & ~s.str.contains(r"^\d{4}-\d{2}-\d{2}$")
        n = int(messy.sum())
        lost = int(safety.lost_mask(s, parsed).sum())
        risk = safety.date_risk(safety.date_evidence(s))
        step = _step("to_date", columns=[c], order="dmy" if first else "mdy")
        unclear = messy.fill_null(False) | safety.lost_mask(s, parsed)
        if risk:
            choices = [{"label": "Es día/mes/año", "steps": [_step("to_date", columns=[c], order="dmy")]},
                       {"label": "Es mes/día/año", "steps": [_step("to_date", columns=[c], order="mdy")]}]
            _issue(out, id=f"date:{c}", category="Necesita su decisión", title=f"Fechas en «{c}»: confirme antes de convertir",
                   mask=unclear if unclear.any() else s.is_not_null(),
                   detail=risk + (f" Además, {lost} valores no se reconocen y quedarían vacíos." if lost else ""),
                   affected=filled, columns=[c], recommended=False, choices=choices, examples=_examples(s, messy), severity="high")
        else:
            _issue(out, id=f"date:{c}", category="Necesita su decisión" if lost else "Tipos",
                   mask=unclear, kind="problem" if n or lost else "suggestion",
                   title=f"Fechas en «{c}» guardadas como texto",
                   detail="Se convierten a fecha estándar (AAAA-MM-DD)."
                   + (f" Ojo: {lost} no se reconocen y quedarían vacías." if lost else " Ningún valor se pierde."),
                   affected=filled, columns=[c], steps=[step], recommended=not lost,
                   examples=_examples(s, messy), severity="high" if n else "low")
        return "date"
    return None


def _split_variants(groups: list[dict]) -> tuple[list[dict], list[dict]]:
    """Separa lo que solo difiere en mayúsculas o espacios de lo que requiere criterio."""
    safe, doubtful = [], []
    for group in groups:
        by_case: dict[str, list[dict]] = {}
        for item in group["values"]:
            by_case.setdefault(" ".join(item["value"].split()).casefold(), []).append(item)
        for key, items in by_case.items():
            if len(items) < 2:
                continue
            target = safe if len(key) >= 4 and not re.search(r"\d", key) else doubtful
            target.append({**group, "canonical": " ".join(items[0]["value"].split()), "values": items})
        if len(by_case) > 1:
            # Entre formas que aún difieren (acentos, puntuación) se unifica hacia la más frecuente.
            doubtful.append({**group, "values": [items[0] for items in by_case.values()]})
    return safe, doubtful


def detect_issues(frame: pl.DataFrame) -> list[dict]:
    """``frame`` no incluye columnas internas. Cada problema trae los pasos que lo resuelven."""
    out: list[dict] = []
    rows, cols = frame.height, frame.columns
    if not rows:
        return out

    empty_cols = [c for c in cols if frame[c].null_count() == rows]
    live = [c for c in cols if c not in empty_cols]
    empty_rows = int(frame.select(pl.all_horizontal([pl.col(c).is_null() for c in live]).alias("x"))["x"].sum()) if live else rows
    if empty_cols or (empty_rows and live):
        blank = frame.select(pl.all_horizontal([pl.col(c).is_null() for c in live]).alias("x"))["x"] if live else pl.Series([True] * rows)
        _issue(out, id="empty", category="Estructura", mask=blank, cells={c: pl.Series([True] * rows) if c in empty_cols else blank for c in cols}, title="Filas o columnas completamente vacías",
               detail=f"{empty_rows} filas y {len(empty_cols)} columnas sin ningún dato.",
               affected=empty_rows * len(cols) + len(empty_cols) * rows, columns=empty_cols, steps=[_step("drop_empty")], severity="high")

    strings = [c for c in live if frame.schema[c] == pl.String]

    # Los valores de texto se examinan ya sin espacios sobrantes.
    for c in strings:
        s = frame[c]
        mojibake = s.str.contains(v.MOJIBAKE)
        n = int(mojibake.sum())
        if n:
            _issue(out, id=f"encoding:{c}", category="Texto", mask=mojibake, title=f"Acentos rotos en «{c}»",
                   detail="El texto se leyó con la codificación equivocada en algún momento.", affected=n, columns=[c],
                   steps=[_step("fix_encoding", columns=[c])], examples=_examples(s, mojibake), severity="high")
        dirty = s.ne_missing(s.str.replace_all(v.INVISIBLE, "").str.replace_all(v.ODD_SPACES, " ").str.replace_all(r" {2,}", " ").str.strip_chars())
        n = int(dirty.sum())
        if n:
            _issue(out, id=f"trim:{c}", category="Texto", mask=dirty, title=f"Espacios sobrantes en «{c}»",
                   detail="Espacios al inicio, al final, dobles o caracteres invisibles.", affected=n, columns=[c],
                   steps=[_step("trim", columns=[c])], examples=[repr(x) for x in _examples(s, dirty)], severity="low")

        sentinel = frame.select(v.is_sentinel(c).alias("x"))["x"]
        n = int(sentinel.sum())
        if n:
            # «NA» entre códigos cortos (MX, US, NA) puede ser un dato: Namibia, sodio…
            others = s.filter(~sentinel.fill_null(False)).drop_nulls()
            codes = others.len() > 0 and float(others.str.contains(r"^[A-Z]{1,3}$").mean()) > 0.6
            _issue(out, id=f"missing:{c}", recommended=not codes, mask=sentinel,
                   category="Necesita su decisión" if codes else "Vacíos", title=f"Vacíos disfrazados en «{c}»",
                   detail="Textos como NA, «-» o «sin dato» se convertirán en celdas vacías.", affected=n, columns=[c],
                   steps=[_step("standardize_missing", columns=[c])], examples=_examples(s, sentinel))

        filled = rows - s.null_count() - n
        if filled <= 0:
            continue
        kind = _type_issue(out, frame, c, filled)
        if kind is None:
            unique = s.n_unique()
            if unique <= 4000 and unique < rows * 0.9:
                safe, doubtful = _split_variants(clusters(s, 100))
                for groups, sure in ((safe, True), (doubtful, False)):
                    if not groups:
                        continue
                    mapping = {m["value"]: g["canonical"] for g in groups for m in g["values"] if m["value"] != g["canonical"]}
                    changed = sum(x["count"] for g in groups for x in g["values"] if x["value"] != g["canonical"])
                    _issue(out, mask=s.is_in(list(mapping)), id=f"variants{'' if sure else '-check'}:{c}",
                           category="Consistencia" if sure else "Necesita su decisión",
                           title=f"Mismo valor escrito distinto en «{c}»",
                           detail="Solo cambian mayúsculas o espacios." if sure else
                           "Cambian acentos o puntuación, o son códigos cortos: a veces significan cosas distintas.",
                           affected=changed, columns=[c], recommended=sure, steps=[_step("map_values", column=c, mapping=mapping)],
                           examples=[" = ".join(x["value"] for x in g["values"][:3]) for g in groups[:3]])
                if not safe and not doubtful and unique <= 1500:
                    near = clusters(s, 86)
                    if near:
                        mapping = {m["value"]: g["canonical"] for g in near for m in g["values"] if m["value"] != g["canonical"]}
                        _issue(out, id=f"fuzzy:{c}", category="Necesita su decisión", mask=s.is_in(list(mapping)), mapping=mapping, title=f"Posibles errores de escritura en «{c}»",
                               detail="Hay valores muy parecidos. Revíselos antes de unirlos.",
                               affected=sum(g["rows"] for g in near), columns=[c], recommended=False, action="clusters",
                               examples=[" ≈ ".join(x["value"] for x in g["values"][:3]) for g in near[:3]], severity="low")

    for c in live:
        s = frame[c]
        if s.dtype.is_numeric():
            x = s.drop_nulls().cast(pl.Float64)
            codes = int(x.is_in(v.NUMERIC_SENTINELS).sum())
            if codes:
                # -999 es código solo si lo demás nunca es negativo; 999999 puede ser un precio real.
                real = x.filter(~x.is_in(v.NUMERIC_SENTINELS))
                obvious = real.len() > 0 and real.min() >= 0 and not x.filter(x.is_in(v.NUMERIC_SENTINELS) & (x > 0)).len()
                _issue(out, id=f"sentinel:{c}", mask=s.cast(pl.Float64).is_in(v.NUMERIC_SENTINELS), recommended=obvious, category="Vacíos", title=f"Códigos de «sin dato» en «{c}»",
                       detail="Valores como -999 distorsionan promedios y modelos.", affected=codes, columns=[c],
                       steps=[_step("standardize_missing", columns=[c])])
            elif x.len() >= 20:
                q1, q3 = x.quantile(0.25, "linear"), x.quantile(0.75, "linear")
                iqr = q3 - q1
                if iqr:
                    far = int(((x < q1 - 3 * iqr) | (x > q3 + 3 * iqr)).sum())
                    if far:
                        _issue(out, id=f"outliers:{c}", mask=(s.cast(pl.Float64) < q1 - 3 * iqr) | (s.cast(pl.Float64) > q3 + 3 * iqr), category="Valores extremos", title=f"Valores muy extremos en «{c}»",
                               detail="Pueden ser errores o casos reales. Si los recorta, se reemplazan por el límite razonable.", affected=far, columns=[c],
                               recommended=False, steps=[_step("outliers", columns=[c], factor=3, action="clip")], severity="low",
                               examples=[f"{a:g}" for a in x.filter((x < q1 - 3 * iqr) | (x > q3 + 3 * iqr)).head(4).to_list()])
        missing = s.null_count()
        if missing:
            share = missing / rows
            fill = _step("fill_missing", columns=[c], method="median" if s.dtype.is_numeric() else "mode")
            _issue(out, id=f"nulls:{c}", mask=s.is_null(), category="Vacíos", title=f"Faltan datos en «{c}»",
                   detail=f"{share:.0%} de las filas. Rellenar estima valores; también puede dejarlos vacíos.",
                   affected=missing, columns=[c], recommended=False, severity="low",
                   steps=[_step("drop_columns", columns=[c])] if share > 0.7 else [fill])

    checks.run(frame, live, lambda **issue: _issue(out, **issue))

    distinct = frame.n_unique()
    dup = rows - distinct
    if dup:
        repeats = ~frame.select(pl.struct(pl.all()).is_first_distinct()).to_series()
        _issue(out, id="duplicates", mask=repeats, category="Necesita su decisión", title="Filas repetidas",
               detail=f"{dup} filas son idénticas a otra. Pueden ser errores de captura o registros reales "
               "que coinciden (dos ventas iguales). Al eliminarlas se conserva la primera.",
               affected=dup * len(cols), recommended=False, steps=[_step("drop_duplicates")], severity="high",
               choices=[{"label": "Son errores: eliminar", "steps": [_step("drop_duplicates")]}])
    if strings and rows <= 300_000:
        keys = frame.with_columns([map_unique(frame[c], v.normalize_key) for c in strings])
        near = rows - keys.n_unique() - dup
        if near > 0:
            similar = ~keys.select(pl.struct(pl.all()).is_first_distinct()).to_series()
            exact = ~frame.select(pl.struct(pl.all()).is_first_distinct()).to_series()
            _issue(out, id="near-duplicates", mask=similar & ~exact, category="Necesita su decisión", title="Registros casi repetidos",
                   detail=f"{near} filas solo difieren de otra en mayúsculas, acentos o puntuación.", affected=near * len(cols),
                   steps=[_step("drop_duplicates", flexible=True)], recommended=False)

    # Un identificador repetido en registros distintos es un error grave que no se corrige solo.
    for c in live:
        if not re.match(r"(?i)^(id|folio|clave|matr[ií]cula|curp|rfc|sku|c[oó]digo)(\b|_)", c):
            continue
        filled = frame.filter(pl.col(c).is_not_null()).unique(maintain_order=True)
        repeated = filled.filter(pl.col(c).is_duplicated())
        if repeated.height and filled[c].n_unique() > filled.height * 0.5:
            ids = repeated[c].unique()
            _issue(out, id=f"key:{c}", mask=frame[c].is_in(ids.implode()), category="Necesita su decisión", title=f"Identificadores repetidos en «{c}»",
                   detail=f"{repeated[c].n_unique()} identificadores aparecen en registros con datos distintos. Revise cuál es el correcto.",
                   affected=repeated.height, recommended=False, columns=[c], severity="high",
                   examples=[str(x) for x in repeated[c].unique(maintain_order=True).head(3).to_list()])

    constant = [c for c in live if rows > 1 and frame[c].null_count() == 0 and frame[c].n_unique() == 1]
    if constant:
        _issue(out, id="constant", kind="suggestion", mask=pl.Series([False] * rows), category="Estructura", title="Columnas con un único valor",
               detail=f"No aportan información: {', '.join(constant[:5])}.", affected=len(constant) * rows,
               columns=constant, recommended=False, steps=[_step("drop_columns", columns=constant)], severity="low")

    ugly = [c for c in cols if c != snake_case(c)]
    if ugly:
        _issue(out, id="names", kind="suggestion", mask=pl.Series([False] * rows), category="Estructura", title="Nombres de columna poco prácticos para programar",
               detail="Se pasan a snake_case (sin espacios ni acentos).", affected=len(ugly), recommended=False,
               steps=[_step("clean_names")], examples=[f"{c} → {snake_case(c)}" for c in ugly[:3]], severity="low")

    for issue in out:
        mask = issue["mask"].fill_null(False)
        issue["mask"] = mask
        if "cells" not in issue:
            names = issue["columns"] or cols
            issue["cells"] = {c: mask for c in names}
        issue["affected"] = int(mask.sum()) if mask.any() else issue["affected"]
        issue["choices"] = solutions(frame, issue)
        for internal in ("mapping", "values", "bounds"):
            issue.pop(internal, None)

    rank = {"high": 0, "medium": 1, "low": 2}
    out.sort(key=lambda i: (i["kind"] != "problem", rank[i["severity"]], -i["affected"]))
    return out


# ───────────────────────── calidad ─────────────────────────


def fingerprints(frame: pl.DataFrame, issue: dict) -> frozenset[int]:
    """Huella de cada celda señalada (fila y contenido). ``frame`` incluye la columna interna de fila."""
    names = [c for c in issue["columns"] if c in frame.columns] or [c for c in frame.columns if c != ROW_ID]
    return frozenset(frame.filter(issue["mask"]).select([ROW_ID, *names]).hash_rows(seed=7).to_list())


def split_accepted(frame: pl.DataFrame, issues: list[dict], accepted: dict[str, frozenset]) -> tuple[list[dict], list[dict]]:
    """Separa lo que falta de lo que la persona revisó y decidió dejar.

    Si aparece una celda que no estaba, o una revisada cambia de valor, vuelve a preguntarse.
    """
    pending, kept = [], []
    for issue in issues:
        seen = accepted.get(issue["id"])
        (kept if seen is not None and fingerprints(frame, issue) <= seen else pending).append(issue)
    return pending, kept


def pending_cells(frame: pl.DataFrame, issues: list[dict]) -> dict[str, pl.Series]:
    """Unión exacta, por columna, de las celdas con algo sin resolver (cada celda cuenta una vez)."""
    out: dict[str, pl.Series] = {}
    for issue in issues:
        if issue["kind"] != "problem":
            continue
        for column, mask in issue["cells"].items():
            out[column] = out[column] | mask if column in out else mask
    return out


def health(frame: pl.DataFrame, issues: list[dict]) -> float:
    """Porcentaje de celdas sin nada pendiente, con un decimal y siempre redondeado hacia abajo.

    Solo vale 100 cuando no queda ningún hallazgo por resolver o aceptar.
    """
    cells = frame.height * frame.width
    if not cells:
        return 0.0
    bad = sum(int(m.sum()) for m in pending_cells(frame, issues).values())
    if not bad:
        return 100.0
    return min(999, int((cells - bad) * 1000 // cells)) / 10


def public_issue(issue: dict) -> dict:
    """El hallazgo sin las máscaras internas."""
    return {k: v for k, v in issue.items() if k not in ("mask", "cells")}


# ───────────────────────── panorama para las gráficas ─────────────────────────

MAX_CHARTS = 40
MAX_CORRELATION = 10


def _timeline(s: pl.Series) -> list[dict]:
    """Registros por día, mes o año según cuánto abarquen las fechas."""
    dates = s.drop_nulls().cast(pl.Date, strict=False).drop_nulls()
    if not dates.len():
        return []
    span = (dates.max() - dates.min()).days
    every, size = ("1d", 10) if span <= 62 else ("1mo", 7) if span <= 1100 else ("1y", 4)
    start, end = pl.Series([dates.min(), dates.max()]).dt.truncate(every).to_list()
    periods = pl.date_range(start, end, every, eager=True).alias("p")
    if periods.len() > 400:
        return []
    counts = dict(dates.dt.truncate(every).value_counts().iter_rows())
    return [{"label": str(p)[:size], "count": counts.get(p, 0)} for p in periods.to_list()]


def insights(frame: pl.DataFrame) -> dict:
    """Perfil de cada columna y relación entre las numéricas, sobre los datos tal como están."""
    columns = []
    for s in list(frame)[:MAX_CHARTS]:
        out = profile_column(s)
        out["label"] = KINDS[out["kind"]]
        out["timeline"] = _timeline(s) if s.dtype.is_temporal() else []
        columns.append(out)
    numeric = [c for c in frame.columns if frame.schema[c].is_numeric() and frame[c].n_unique() > 2
               and not re.match(r"(?i)^(id|folio|clave|cp|c[oó]digo)(\b|_)", c)][:MAX_CORRELATION]
    matrix: list[list[float | None]] = []
    if len(numeric) >= 2 and frame.height >= 3:
        for a in numeric:
            row = []
            for b in numeric:
                pair = frame.select(pl.col(a).cast(pl.Float64).alias("x"), pl.col(b).cast(pl.Float64).alias("y")).drop_nulls()
                value = pair.select(pl.corr("x", "y")).item() if pair.height >= 3 else None
                row.append(round(value, 2) if value is not None and value == value else None)
            matrix.append(row)
    else:
        numeric = []
    return {"rows": frame.height, "columns": columns, "correlation": {"names": numeric, "values": matrix}}


def stats(frame: pl.DataFrame) -> dict:
    cells = frame.height * frame.width
    missing = int(sum(frame.null_count().row(0))) if frame.width else 0
    return {
        "rows": frame.height,
        "columns": frame.width,
        "missing": missing,
        "duplicates": frame.height - frame.n_unique() if frame.height else 0,
        "completeness": 1 - missing / cells if cells else 0,
    }


# Fases de la limpieza automática: primero el texto, después valores y tipos, al final las filas.
# Entre fases se repite el diagnóstico, porque una corrección puede revelar otra.
_PHASES = [
    ["drop_empty", "fix_encoding", "trim", "standardize_missing"],
    ["map_values", "email", "phone", "to_boolean", "to_number", "to_date"],
    ["standardize_missing"],
]


def _converts_type(issue: dict) -> bool:
    return any(s["op"] in ("to_number", "to_date", "to_boolean") for s in issue["steps"])


def auto_clean(frame: pl.DataFrame, accepted: dict[str, frozenset] | None = None, ids: pl.Series | None = None) -> list[dict]:
    """Los pasos recomendados, en un orden seguro. No toca lo que se decidió dejar."""
    state = initial_state(frame)
    if ids is not None:
        state.frame = state.frame.with_columns(ids.alias(ROW_ID))
    steps: list[dict] = []
    # Lo que se decidió dejar se fija al empezar: que otro paso cambie los espacios o el tipo no lo reabre.
    first = detect_issues(state.data)
    kept = split_accepted(state.frame, first, accepted or {})[1]
    skip = {i["id"] for i in kept}
    # Convertir el tipo vaciaría los textos como «N/D» que se pidió conservar.
    literal = {c for i in kept if i["id"].startswith("missing:") for c in i["columns"]}
    issues: list[dict] | None = first  # se vuelve a detectar solo si algo cambió
    for phase in _PHASES:
        if issues is None:
            issues = split_accepted(state.frame, detect_issues(state.data), accepted or {})[0]
        found = [
            s
            for i in issues
            if i["recommended"] and i["id"] not in skip and not (literal & set(i["columns"]) and _converts_type(i))
            for s in i["steps"]
            if s["op"] in phase
        ]
        for op in phase:
            batch = [s for s in found if s["op"] == op]
            if not batch:
                continue
            # Las operaciones que admiten varias columnas se agrupan en un solo paso.
            if "columns" in batch[0]["params"]:
                merged = [c for s in batch for c in s["params"]["columns"]]
                batch = [{"op": op, "params": {**batch[0]["params"], "columns": merged}}]
            for step in batch:
                candidate = verified_step(state, step)
                if candidate is not None:
                    state, applied = candidate  # no pisar `accepted`: es lo que se decidió no tocar
                    steps.append({**applied, "auto": True})
                    issues = None
    return steps


def verified_step(state, step: dict):
    """Aplica el paso automático solo en las columnas donde ningún valor se pierde ni se altera."""
    candidate = apply_step(state, step)
    if candidate.failed:
        return None
    if candidate.frame.height != state.frame.height:
        return candidate, step  # solo filas completamente vacías
    names = step["params"].get("columns") or ([step["params"]["column"]] if step["params"].get("column") else [])
    unsafe = [
        c for c in names
        if c in candidate.frame.columns
        and (safety.lost_mask(state.frame[c], candidate.frame[c]).any() or safety.mismatch_mask(state.frame[c], candidate.frame[c]).any())
    ]
    if not unsafe:
        return candidate, step
    keep = [c for c in names if c not in unsafe]
    if not keep or "columns" not in step["params"]:
        return None
    return verified_step(state, {**step, "params": {**step["params"], "columns": keep}})
