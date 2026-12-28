"""Archivos grandes: se procesan por bloques, sin cargarlos enteros en memoria.

El diagnóstico usa una muestra repartida por todo el archivo, pero antes de aplicar una
corrección automática se comprueba contra **todas** las filas. Lo que en algún bloque
perdería o alteraría un valor, o resulta ambiguo, se deja como estaba y se informa.
"""

from __future__ import annotations

import codecs
import shutil
import tempfile
from collections.abc import Iterator
from pathlib import Path

import polars as pl

from nexora_engine import safety
from nexora_engine.readers import SAMPLE_BYTES, ReadError, ReadOptions, _read_csv, unique_names
from nexora_engine.recipe import State, apply_step, differs
from nexora_engine.values import ROW_ID

BATCH_ROWS = 100_000
SAMPLE_ROWS = 100_000
EXTENSIONS = {"csv", "tsv", "txt", "dat", "parquet"}

# Operaciones cuyo resultado en una fila no depende de las demás.
ROW_WISE = {
    "trim", "fix_encoding", "change_case", "remove_accents", "remove_chars", "replace", "map_values", "split_column",
    "merge_columns", "extract", "pad", "to_number", "to_date", "to_boolean", "to_text", "date_parts", "standardize_missing",
    "drop_missing", "filter_rows", "email", "phone", "round", "valid_range", "rename", "drop_columns", "clean_names",
    "anonymize", "drop_empty", "move_column", "missing_flag", "accept", "fix_values",
}


class BigFileError(ValueError):
    pass


def _to_utf8(source: Path, target: Path, encoding: str) -> None:
    decoder = codecs.getincrementaldecoder(encoding)()
    with source.open("rb") as raw, target.open("wb") as out:
        first = True
        while True:
            chunk = raw.read(8 * 1024 * 1024)
            text = decoder.decode(chunk, final=not chunk)
            if first:
                text, first = text.lstrip("\ufeff"), False
            out.write(text.encode("utf-8"))
            if not chunk:
                return


def ingest(source: Path, filename: str, target: Path, options: ReadOptions | None = None) -> tuple[ReadOptions, list[str], int]:
    """Convierte el archivo a Parquet de texto. Devuelve (opciones, notas, filas)."""
    ext = filename.lower().rsplit(".", 1)[-1]
    if ext == "parquet":
        shutil.copyfile(source, target)
        notes = ["Parquet: se respetan sus tipos de columna."]
        effective = ReadOptions()
    else:
        with source.open("rb") as f:
            head = f.read(SAMPLE_BYTES)
        head = head[: head.rfind(b"\n") + 1] or head
        preview, effective, _, notes = _read_csv(head, options or ReadOptions())
        utf8 = target.with_suffix(".utf8")
        try:
            try:
                _to_utf8(source, utf8, effective.encoding)
            except UnicodeDecodeError:
                effective.encoding = "cp1252"
                _to_utf8(source, utf8, "cp1252")
            names = preview.columns
            pl.scan_csv(
                utf8, separator=effective.delimiter, has_header=False, skip_rows=effective.header_row or 0,
                schema={name: pl.String for name in names},
            ).with_columns(
                pl.when(pl.col(n) == "").then(None).otherwise(pl.col(n)).alias(n) for n in names
            ).sink_parquet(target, row_group_size=BATCH_ROWS)
        except pl.exceptions.PolarsError as exc:
            raise ReadError(
                "No se pudo leer el archivo completo sin perder datos (hay filas con más campos que el encabezado "
                f"o comillas mal cerradas): {str(exc).splitlines()[0][:200]}"
            ) from exc
        finally:
            utf8.unlink(missing_ok=True)
    rows = pl.scan_parquet(target).select(pl.len()).collect().item()
    if not rows:
        raise ReadError("No se encontraron filas de datos.")
    return effective, notes, rows


def sample(path: Path, rows: int, size: int = SAMPLE_ROWS) -> pl.DataFrame:
    """Una fila de cada k, repartidas por todo el archivo."""
    every = max(1, rows // size)
    frame = pl.scan_parquet(path).gather_every(every).head(size).collect()
    return frame.rename(dict(zip(frame.columns, unique_names(frame.columns), strict=True)))


def _batches(path: Path, rows: int) -> Iterator[tuple[int, pl.DataFrame]]:
    for start in range(0, rows, BATCH_ROWS):
        frame = pl.scan_parquet(path).slice(start, BATCH_ROWS).collect()
        frame = frame.rename(dict(zip(frame.columns, unique_names(frame.columns), strict=True)))
        yield start, frame


def _columns(step: dict) -> list[str]:
    params = step.get("params") or {}
    return params.get("columns") or ([params["column"]] if params.get("column") else [])


def _state(start: int, frame: pl.DataFrame) -> State:
    return State(frame.with_row_index(ROW_ID, offset=start), {c: c for c in frame.columns})


def _apply(state: State, step: dict, position: int) -> State:
    state = apply_step(state, step)
    if state.failed:
        raise BigFileError(f"Falló el paso «{state.log[-1]['description']}» cerca de la fila {position + 1}: {state.log[-1]['error']}")
    return state


def vet(path: Path, rows: int, steps: list[dict]) -> tuple[list[dict], list[str], set[str]]:
    """Revisa contra todas las filas los pasos automáticos. Devuelve (pasos, avisos, columnas vacías)."""
    checked = [i for i, s in enumerate(steps) if s.get("auto") and s["op"] in ("to_number", "to_date", "to_boolean", "standardize_missing")]
    evidence: dict[tuple[int, str], set[str]] = {}
    unsafe: dict[tuple[int, str], str] = {}
    non_empty: set[str] = set()
    for start, frame in _batches(path, rows):
        non_empty.update(c for c in frame.columns if frame[c].null_count() < frame.height)
        state = _state(start, frame)
        for i, step in enumerate(steps):
            if step["op"] not in ROW_WISE:
                continue
            before = state.frame
            state = _apply(state, step, start)
            if i not in checked or before.height != state.frame.height:
                continue
            for column in _columns(step):
                key = (i, column)
                if column not in before.columns or column not in state.frame.columns or before[column].dtype != pl.String:
                    continue
                if step["op"] == "to_number":
                    evidence.setdefault(key, set()).update(safety.number_evidence(before[column]))
                elif step["op"] == "to_date":
                    evidence.setdefault(key, set()).update(safety.date_evidence(before[column]))
                if safety.lost_mask(before[column], state.frame[column]).any():
                    unsafe[key] = "algunos valores se habrían perdido"
                elif safety.mismatch_mask(before[column], state.frame[column]).any():
                    unsafe[key] = "algunos valores habrían cambiado"
    for (i, column), marks in evidence.items():
        risk = safety.number_risk(marks) if steps[i]["op"] == "to_number" else safety.date_risk(marks)
        if risk:
            unsafe[(i, column)] = risk
    result, warnings = [], []
    for i, step in enumerate(steps):
        bad = {column for (j, column) in unsafe if j == i}
        if bad:
            warnings += [f"«{c}» no se convirtió: {unsafe[(i, c)]}" for c in sorted(bad)]
            keep = [c for c in _columns(step) if c not in bad]
            if not keep or "columns" not in step["params"]:
                continue
            step = {**step, "params": {**step["params"], "columns": keep}}
        result.append(step)
    return result, warnings, non_empty


def _unify(types: set[pl.DataType]) -> pl.DataType:
    types = {t for t in types if t != pl.Null}
    if len(types) == 1:
        return types.pop()
    if types and all(t.is_numeric() for t in types):
        return pl.Float64
    if types and all(t.is_temporal() for t in types):
        return pl.Datetime("us")
    return pl.String


def _scan(parts: list[Path]) -> pl.LazyFrame:
    schemas = [pl.scan_parquet(p).collect_schema() for p in parts]
    target = {name: _unify({s[name] for s in schemas}) for name in schemas[0].names()}
    return pl.concat([pl.scan_parquet(p).with_columns(pl.col(n).cast(t) for n, t in target.items()) for p in parts])


def _deduplicate(parts: list[Path], step: dict) -> int:
    """Elimina repetidas entre todos los bloques comparando huellas y confirmando fila a fila."""
    params = step.get("params") or {}
    if params.get("flexible") or params.get("keep", "first") != "first":
        raise BigFileError("En archivos grandes solo se eliminan copias exactas conservando la primera.")
    frames = _scan(parts)
    names = params.get("columns") or [c for c in frames.collect_schema().names() if c != ROW_ID]
    hashes = pl.concat([frames.slice(0, 0).select(names).collect().hash_rows(seed=1)] +
                       [_scan([p]).select(names).collect().hash_rows(seed=1) for p in parts])
    repeated = hashes.filter(hashes.is_duplicated()).unique()
    if not repeated.len():
        return 0
    candidates = []
    for part in parts:
        frame = _scan([part]).select([ROW_ID, *names]).collect()
        candidates.append(frame.filter(frame.select(names).hash_rows(seed=1).is_in(repeated.implode())))
    found = pl.concat(candidates, how="vertical_relaxed")
    first = found.select(pl.struct(names).alias("k"))["k"].is_first_distinct()
    remove = found.filter(~first)[ROW_ID]
    for part in parts:
        frame = pl.read_parquet(part)
        frame.filter(~pl.col(ROW_ID).is_in(remove.implode())).write_parquet(part)
    return remove.len()


def process(path: Path, steps: list[dict], target: Path, fmt: str, safe_csv: bool = False, null_text: str = "") -> dict:
    """Aplica la receta a todo el archivo y escribe el resultado. Devuelve el resumen verificado."""
    if fmt not in ("csv", "tsv", "parquet"):
        raise BigFileError("Los archivos grandes se exportan en CSV, TSV o Parquet.")
    steps = [s for s in steps if s["op"] != "accept"]  # decisiones registradas: no cambian datos
    unsupported = [s["op"] for s in steps if s["op"] not in ROW_WISE and s["op"] != "drop_duplicates"]
    if unsupported:
        raise BigFileError(
            f"Estas operaciones necesitan todo el archivo en memoria y no están disponibles para archivos grandes: {', '.join(unsupported)}."
        )
    rows = pl.scan_parquet(path).select(pl.len()).collect().item()
    steps, warnings, non_empty = vet(path, rows, steps)
    summary = {"rows_in": rows, "changed": 0, "emptied": 0, "warnings": warnings, "steps": len(steps)}

    with tempfile.TemporaryDirectory(dir=target.parent) as folder:
        parts: list[Path] = []
        dedup = [s for s in steps if s["op"] == "drop_duplicates"]
        cut = next((i for i, s in enumerate(steps) if s["op"] == "drop_duplicates"), len(steps))
        if any(s["op"] != "drop_duplicates" for s in steps[cut:]):
            raise BigFileError("En archivos grandes, «eliminar repetidas» debe ser el último paso.")
        for start, frame in _batches(path, rows):
            state = _state(start, frame)
            for step in steps[:cut]:
                if step["op"] == "drop_empty":
                    # Una columna solo está vacía si lo está en todo el archivo.
                    keep = [c for c in state.frame.columns if c == ROW_ID or c in non_empty]
                    data = [c for c in keep if c != ROW_ID]
                    filtered = state.frame.select(keep).filter(~pl.all_horizontal([pl.col(c).is_null() for c in data]))
                    state = State(filtered, {k: s for k, s in state.origin.items() if k in filtered.columns}, state.log)
                else:
                    state = _apply(state, step, start)
            original = frame.gather(state.frame[ROW_ID] - start) if state.origin else frame.clear()
            for name, source in state.origin.items():
                before, after = original[source], state.frame[name]
                summary["changed"] += int(differs(before, after).sum())
                summary["emptied"] += int(safety.lost_mask(before, after).sum())
            part = Path(folder) / f"{len(parts):06}.parquet"
            state.frame.write_parquet(part)
            parts.append(part)
        summary["duplicates_removed"] = sum(_deduplicate(parts, s) for s in dedup)
        result = _scan(parts).drop(ROW_ID)
        summary["rows_out"] = result.select(pl.len()).collect().item()
        if fmt == "parquet":
            result.sink_parquet(target)
        else:
            if safe_csv:
                result = result.with_columns(
                    pl.when(pl.col(c).str.contains(r"^[=@\t\r]|^[+\-][^\d\s.]")).then(pl.lit("'") + pl.col(c)).otherwise(pl.col(c)).alias(c)
                    for c, t in result.collect_schema().items() if t == pl.String
                )
            body = target.with_suffix(".body")
            result.sink_csv(body, separator="," if fmt == "csv" else "\t", null_value=null_text)
            with target.open("wb") as out, body.open("rb") as data:
                out.write(b"\xef\xbb\xbf")
                shutil.copyfileobj(data, out)
            body.unlink()
    return summary
