"""Aplicar una receta (lista de pasos) sin modificar nunca el original."""

from __future__ import annotations

from dataclasses import dataclass, field

import polars as pl

from nexora_engine.steps import StepError, data_columns, describe, run_step
from nexora_engine.values import ROW_ID


@dataclass
class State:
    frame: pl.DataFrame  # incluye la columna interna __row__
    origin: dict[str, str]  # nombre actual → nombre en el original
    log: list[dict] = field(default_factory=list)
    removed: list[tuple] = field(default_factory=list)  # (identificadores de fila, motivo)
    accepted: dict[str, frozenset] = field(default_factory=dict)  # hallazgo dejado como está → huellas revisadas
    found: list | None = None  # diagnóstico ya calculado para esta tabla

    @property
    def failed(self) -> bool:
        return bool(self.log) and self.log[-1]["error"] is not None

    @property
    def data(self) -> pl.DataFrame:
        return self.frame.drop(ROW_ID)


def initial_state(original: pl.DataFrame) -> State:
    return State(original.with_row_index(ROW_ID), {c: c for c in original.columns})


def differs(a: pl.Series, b: pl.Series) -> pl.Series:
    """Máscara de celdas cuyo contenido cambió (un cambio de tipo sin cambio de texto no cuenta)."""
    if a.dtype != b.dtype:
        def as_text(s: pl.Series) -> pl.Series:
            t = s.cast(pl.String, strict=False)
            return t.str.replace(r"\.0$", "") if s.dtype.is_float() else t

        a, b = as_text(a), as_text(b)
    return a.ne_missing(b)


def _cells_changed(before: pl.DataFrame, after: pl.DataFrame, renames: dict[str, str]) -> int:
    old_name = {new: old for old, new in renames.items()}
    pairs = [(old_name.get(c, c), c) for c in data_columns(after) if old_name.get(c, c) in before.columns]
    if not pairs:
        return 0
    b, a = before, after
    if a.height != b.height or not a[ROW_ID].equals(b[ROW_ID]):
        a = a.sort(ROW_ID)
        b = b.join(a.select(ROW_ID), on=ROW_ID, how="semi").sort(ROW_ID)
    return sum(int(differs(b[x], a[y]).sum()) for x, y in pairs)


def _decide(state: State, params: dict) -> tuple[dict, list]:
    """Anota exactamente qué celdas se revisaron (o quita la anotación si se pide volver a revisar)."""
    from nexora_engine.analyze import detect_issues, fingerprints  # el diagnóstico usa este módulo

    name = str(params["issue"])
    accepted = dict(state.accepted)
    found = state.found if state.found is not None else detect_issues(state.data)
    if int(params.get("count") or 0) < 0:
        accepted.pop(name, None)
    else:
        issue = next((i for i in found if i["id"] == name), None)
        if issue:
            accepted[name] = fingerprints(state.frame, issue)
    return accepted, found


def apply_step(state: State, step: dict) -> State:
    """Devuelve un estado nuevo. Si el paso falla, la tabla queda como estaba y se anota el error."""
    op, params = str(step.get("op")), step.get("params") or {}
    before = state.frame
    entry = {
        "op": op, "description": describe(op, params), "rows_removed": 0, "cells_changed": 0,
        "columns_added": 0, "columns_removed": 0, "notes": [], "error": None,
    }
    try:
        result = run_step(before, op, params)
    except StepError as exc:
        entry["error"] = str(exc)
        return State(before, state.origin, [*state.log, entry], state.removed, state.accepted, state.found)
    after = result.frame
    origin = dict(state.origin)
    if result.renames:
        origin = {result.renames.get(name, name): source for name, source in origin.items()}
    origin = {name: source for name, source in origin.items() if name in after.columns}
    old_names = {result.renames.get(c, c) for c in before.columns}
    entry.update(
        rows_removed=before.height - after.height,
        cells_changed=_cells_changed(before, after, result.renames),
        columns_added=len([c for c in after.columns if c not in old_names]),
        columns_removed=len(old_names - set(after.columns)),
        notes=result.notes[:8],
    )
    removed = state.removed
    if after.height < before.height:
        gone = before.select(ROW_ID).join(after.select(ROW_ID), on=ROW_ID, how="anti")[ROW_ID]
        removed = [*removed, (gone, entry["description"])]
    accepted, found = state.accepted, None
    if op == "accept":
        accepted, found = _decide(state, params)
    for old, new in result.renames.items():
        accepted = {(f"{k[: -len(old)]}{new}" if k.endswith(f":{old}") else k): n for k, n in accepted.items()}
    return State(after, origin, [*state.log, entry], removed, accepted, found)


def compare(before: State, after: State, sample: int = 8) -> dict:
    """Qué cambiaría: celdas modificadas, filas que se van y ejemplos de antes y después."""
    old, new = before.frame, after.frame
    renames = {name: now for now, source in after.origin.items() for name, was in before.origin.items() if was == source}
    gone = old.join(new.select(ROW_ID), on=ROW_ID, how="anti")
    a = new.sort(ROW_ID)
    b = old.join(a.select(ROW_ID), on=ROW_ID, how="semi").sort(ROW_ID)
    changed, examples = 0, []
    for column in data_columns(old):
        now = renames.get(column, column)
        if now not in a.columns:
            continue
        mask = differs(b[column], a[now])
        n = int(mask.sum())
        changed += n
        if n and len(examples) < sample:
            picked = mask.arg_true()[: max(1, sample // 3)]
            for i in picked.to_list():
                examples.append({"row": b[ROW_ID][i] + 1, "column": column, "before": b[column][i], "after": a[now][i]})
    return {
        "cells_changed": changed,
        "rows_removed": gone.height,
        "columns_added": [c for c in data_columns(new) if c not in [renames.get(x, x) for x in data_columns(old)]],
        "columns_removed": [c for c in data_columns(old) if renames.get(c, c) not in new.columns],
        "examples": examples[:sample],
        "header": data_columns(old),
        "removed": [{"row": r[ROW_ID] + 1, "cells": [r[c] for c in data_columns(old)]} for r in gone.head(5).to_dicts()],
    }


def apply_recipe(original: pl.DataFrame, steps: list[dict]) -> State:
    state = initial_state(original)
    for step in steps:
        state = apply_step(state, step)
        if state.failed:
            break
    return state


def changed_mask(original: pl.DataFrame, state: State) -> dict[str, pl.Series]:
    """Para cada columna actual con equivalente en el original, qué celdas cambiaron."""
    ids = state.frame[ROW_ID]
    out = {}
    for name, source in state.origin.items():
        if name in state.frame.columns:
            out[name] = differs(original[source].gather(ids), state.frame[name])
    return out
