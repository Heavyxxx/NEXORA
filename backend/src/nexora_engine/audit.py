"""Certificado de integridad y bitácora: qué cambió, celda por celda, y si algo se perdió."""

from __future__ import annotations

import polars as pl

from nexora_engine import safety
from nexora_engine import values as v
from nexora_engine.recipe import State, differs

# Operaciones que cambian valores a propósito: ahí no se exige que las cifras sigan iguales.
_VALUE_OPS = {"round", "scale", "outliers", "fill_missing", "replace", "map_values", "valid_range", "anonymize", "pad",
              "remove_chars", "extract", "merge_columns", "split_column"}


def _rewritten(state: State, steps: list[dict]) -> set[str]:
    """Columnas (con su nombre actual) cuyos valores el usuario pidió cambiar."""
    names: set[str] = set()
    for step in steps:
        params = step.get("params") or {}
        if step.get("op") == "rename" and params.get("column") in names:
            names.add(params.get("new_name"))
        if step.get("op") in _VALUE_OPS:
            chosen = params.get("columns") or ([params["column"]] if params.get("column") else list(state.origin))
            names.update(chosen)
    return names


def _edited(steps: list[dict]) -> dict[str, list[int]]:
    """Celdas escritas a mano (nombre actual de la columna → filas, desde 0)."""
    cells: dict[str, list[int]] = {}
    for step in steps:
        params = step.get("params") or {}
        if step.get("op") == "set_cell":
            cells.setdefault(params.get("column"), []).append(int(params.get("row") or 0) - 1)
        elif step.get("op") == "rename" and params.get("column") in cells:
            cells[str(params.get("new_name")).strip()[:200]] = cells.pop(params["column"])
    return cells


def certificate(original: pl.DataFrame, state: State, steps: list[dict]) -> dict:
    ids = state.frame["__row__"]
    rewritten = _rewritten(state, steps)
    edited = _edited(steps)
    changed = emptied = altered = verified = 0
    emptied_columns, altered_columns = [], []
    for name, source in state.origin.items():
        if name not in state.frame.columns:
            continue
        before, after = original[source].gather(ids), state.frame[name]
        mask = differs(before, after)
        changed += int(mask.sum())
        manual = ids.is_in(edited.get(name, []))
        lost = int((safety.lost_mask(before, after) & ~manual).sum())
        if lost:
            emptied += lost
            emptied_columns.append(name)
        if name not in rewritten and before.dtype == pl.String and (after.dtype.is_numeric() or after.dtype.is_temporal()):
            wrong = safety.mismatch_mask(before, after)
            scientific = before.str.contains(r"\d[eE][+\-]?\d").fill_null(False)
            count = int((wrong & ~scientific & ~manual).sum())
            verified += int((mask & after.is_not_null()).sum()) - count
            if count:
                altered += count
                altered_columns.append(name)
    return {
        "changed": changed, "emptied": emptied, "altered": altered, "verified": max(verified, 0),
        "emptied_columns": emptied_columns, "altered_columns": altered_columns,
        "rows_removed": original.height - state.frame.height,
    }


def change_log(original: pl.DataFrame, state: State, steps: list[dict] | None = None) -> pl.DataFrame:
    """Una línea por celda cambiada y por fila eliminada."""
    ids = state.frame["__row__"]
    edited = _edited(steps or [])
    parts = []
    for name, source in state.origin.items():
        if name not in state.frame.columns:
            continue
        frame = pl.DataFrame({
            "fila_original": ids + 1,
            "before": original[source].gather(ids).cast(pl.String),
            "after": state.frame[name].cast(pl.String),
        }).filter(differs(original[source].gather(ids), state.frame[name]))
        before, after = pl.col("before"), pl.col("after")
        squeeze = [e.str.replace_all(r"\s+", " ").str.strip_chars() for e in (before, after)]
        marker = before.str.strip_chars().str.to_lowercase().is_in(v.TEXT_SENTINELS + ["-999", "-9999", "-99999", ""])
        converted = state.frame[name].dtype != pl.String
        kind = (
            pl.when(after.is_null() & marker).then(pl.lit("vacío disfrazado"))
            .when(after.is_null()).then(pl.lit("VALOR VACIADO"))
            .when(before.is_null()).then(pl.lit("vacío rellenado"))
            .when(squeeze[0] == squeeze[1]).then(pl.lit("espacios"))
            .when(squeeze[0].str.to_lowercase() == squeeze[1].str.to_lowercase()).then(pl.lit("mayúsculas"))
            .when(pl.lit(converted)).then(pl.lit("cambio de formato"))
            .otherwise(pl.lit("valor reemplazado"))
        )
        kind = pl.when((pl.col("fila_original") - 1).is_in(edited.get(name, []))).then(pl.lit("corrección manual")).otherwise(kind)
        parts.append(frame.select(
            "fila_original", pl.lit(name).alias("columna"), before.alias("antes"), after.alias("despues"), kind.alias("tipo")
        ))
    for removed_ids, reason in state.removed:
        parts.append(pl.DataFrame({"fila_original": removed_ids + 1}).select(
            "fila_original", pl.lit("(fila completa)").alias("columna"), pl.lit(None, pl.String).alias("antes"),
            pl.lit(None, pl.String).alias("despues"), pl.lit(f"fila eliminada: {reason}").alias("tipo"),
        ))
    schema = {"fila_original": pl.UInt32, "columna": pl.String, "antes": pl.String, "despues": pl.String, "tipo": pl.String}
    if not parts:
        return pl.DataFrame(schema=schema)
    return pl.concat([p.cast(schema) for p in parts]).sort("fila_original", "columna")
