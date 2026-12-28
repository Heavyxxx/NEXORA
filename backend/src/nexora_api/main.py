"""API de NEXORA.

Arranque:  uvicorn nexora_api.main:app --reload
Documentación interactiva: http://localhost:8000/api/docs
"""

from __future__ import annotations

import io
import json
import uuid
from pathlib import Path, PurePath
from typing import Annotated, Any
from urllib.parse import quote

import polars as pl
from fastapi import Depends, FastAPI, File, Header, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask
from starlette.middleware.gzip import GZipMiddleware

from nexora_api import store
from nexora_api.config import get_settings
from nexora_engine import __version__, analyze, audit, bigfile, export
from nexora_engine.readers import EXTENSIONS, ReadError, ReadOptions
from nexora_engine.recipe import State, apply_step, changed_mask, compare
from nexora_engine.samples import messy_csv
from nexora_engine.steps import catalog
from nexora_engine.values import ROW_ID

app = FastAPI(title="NEXORA API", version=__version__, docs_url="/api/docs", redoc_url=None, openapi_url="/api/openapi.json")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip().rstrip("/") for o in get_settings().cors_origins.split(",") if o.strip()],
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["Content-Type", "X-Workspace-Id"],
    expose_headers=["Content-Disposition", "X-Nexora-Summary"],
)
app.add_middleware(GZipMiddleware, minimum_size=2048)


@app.exception_handler(store.NotFound)
async def not_found(_: Request, __: Exception):
    return JSONResponse({"detail": "Este archivo ya no está disponible (son temporales). Vuelva a subirlo."}, 404)


@app.exception_handler(ReadError)
@app.exception_handler(export.ExportError)
@app.exception_handler(bigfile.BigFileError)
async def bad_input(_: Request, exc: Exception):
    return JSONResponse({"detail": str(exc)}, 422)


def workspace(x_workspace_id: Annotated[str | None, Header()] = None) -> str:
    """Identificador anónimo del navegador: separa los archivos de cada visitante."""
    try:
        return str(uuid.UUID(x_workspace_id or ""))
    except ValueError as exc:
        raise HTTPException(400, "Falta un identificador de espacio válido.") from exc


Workspace = Annotated[str, Depends(workspace)]


class Step(BaseModel):
    op: str = Field(max_length=40)
    params: dict[str, Any] = Field(default_factory=dict)
    auto: bool = False  # lo propuso la limpieza automática


class Recipe(BaseModel):
    steps: list[Step] = Field(default_factory=list, max_length=200)

    def plain(self) -> list[dict]:
        return [s.model_dump() for s in self.steps]


class ViewRequest(Recipe):
    offset: int = Field(0, ge=0)
    limit: int = Field(100, ge=1, le=500)
    search: str = Field("", max_length=200)
    only: str = Field("all", pattern="^(all|changed|missing|pending)$")
    issue: str = Field("", max_length=300)  # solo las filas de un hallazgo
    sort: str = Field("", max_length=300)  # orden de la vista; no cambia los datos
    desc: bool = False


class PreviewRequest(Recipe):
    add: list[Step] = Field(min_length=1, max_length=10)


class ColumnRequest(Recipe):
    column: str


class ClusterRequest(ColumnRequest):
    threshold: int = Field(85, ge=60, le=100)


class ExportRequest(Recipe):
    format: str
    safe: bool = False
    name: str = Field("", max_length=200)
    null_text: str = Field("", max_length=20)


class PasteRequest(BaseModel):
    text: str = Field(min_length=1, max_length=20_000_000)


def public(meta: dict) -> dict:
    return {k: v for k, v in meta.items() if k != "workspace"}


# ───────────────────────── datos ─────────────────────────


@app.get("/api/health")
def health() -> dict:
    s = get_settings()
    return {
        "status": "ok", "version": __version__, "max_upload_mb": s.max_upload_mb, "max_rows": s.max_rows,
        "ttl_hours": s.dataset_ttl_hours, "extensions": sorted(EXTENSIONS),
    }


@app.get("/api/catalog")
def operations() -> list[dict]:
    return catalog()


@app.post("/api/datasets", status_code=201)
def upload(ws: Workspace, file: Annotated[UploadFile, File()]) -> dict:
    name = PurePath((file.filename or "datos.csv").replace("\\", "/")).name[:200]
    return public(store.create(ws, name, file.file))


@app.post("/api/paste", status_code=201)
def paste(ws: Workspace, body: PasteRequest) -> dict:
    name = "datos_pegados.json" if body.text.lstrip()[:1] in "[{" else "datos_pegados.txt"
    return public(store.create(ws, name, io.BytesIO(body.text.encode("utf-8"))))


@app.post("/api/sample", status_code=201)
def sample(ws: Workspace) -> dict:
    return public(store.create(ws, "clientes_desordenados.csv", io.BytesIO(messy_csv())))


@app.get("/api/datasets")
def datasets(ws: Workspace) -> list[dict]:
    return [public(m) for m in store.listing(ws)]


@app.get("/api/datasets/{dataset_id}")
def dataset(dataset_id: str, ws: Workspace) -> dict:
    return public(store.get(dataset_id, ws))


@app.delete("/api/datasets/{dataset_id}", status_code=204)
def remove(dataset_id: str, ws: Workspace) -> Response:
    store.delete(dataset_id, ws)
    return Response(status_code=204)


@app.post("/api/datasets/{dataset_id}/reparse")
def reparse(dataset_id: str, body: ReadOptions, ws: Workspace) -> dict:
    return public(store.reparse(dataset_id, ws, body))


# ───────────────────────── limpieza ─────────────────────────


_diagnoses = store.LRU(24)


def diagnose(meta: dict, steps: list[dict], state: State):
    key = (meta["id"], meta["version"], json.dumps(steps, sort_keys=True))
    found = _diagnoses.get(key)
    if found is None:
        data = state.data
        issues = state.found if state.found is not None else analyze.detect_issues(data)
        columns = [analyze.column_summary(s) for s in data]
        for c in columns:
            c["label"] = analyze.KINDS[c["kind"]]
        pending, kept = analyze.split_accepted(state.frame, issues, state.accepted)
        found = _diagnoses.put(key, (pending, columns, analyze.health(data, pending), analyze.stats(data), kept))
    return found


def _plain_issues(issues: list[dict]) -> list[dict]:
    return [analyze.public_issue(i) for i in issues]


def _for_big(issue: dict) -> dict:
    """En archivos grandes solo se ofrece lo que puede aplicarse al archivo completo."""
    def fits(step: dict) -> bool:
        params = step["params"]
        if step["op"] == "drop_duplicates":
            return not params.get("flexible") and params.get("keep", "first") == "first"
        return step["op"] in bigfile.ROW_WISE

    choices = [c for c in issue["choices"] if all(map(fits, c["steps"]))]
    for c in choices:
        if any(s["op"] == "drop_duplicates" for s in c["steps"]):
            c["hint"] += " En archivos grandes hágalo al final: después solo podrá dejar cosas como están."
    return {**issue, "choices": choices}


def _initial(meta: dict):
    state = store.state_for(meta, [])
    return diagnose(meta, [], state)


def _cell(x):
    if x is None or isinstance(x, bool | str):
        return x
    if isinstance(x, int):
        return x if abs(x) < 2**53 else str(x)
    if isinstance(x, float):
        return x if x == x and abs(x) != float("inf") else str(x)
    return str(x).removesuffix(" 00:00:00")


def _tapestry(frame: pl.DataFrame, names: list[str], bad: dict, changed: dict, segments: int = 120) -> dict:
    """Mapa de todo el archivo: cuántas celdas pendientes, cambiadas y vacías hay en cada tramo de filas."""
    height = frame.height
    size = min(segments, height)
    # El tramo k reúne las posiciones p con p * size // height == k.
    starts = [-(-k * height // size) for k in range(size)] if size else []
    ids = frame[ROW_ID]

    def count(mask: pl.Series | None) -> list[int]:
        out = [0] * size
        if mask is not None and size:
            at = mask.arg_true().cast(pl.Int64) * size // height
            for k, n in at.value_counts().iter_rows():
                out[k] = n
        return out

    return {
        "rows": height,
        "starts": starts,
        "labels": [[ids[a] + 1, ids[b - 1] + 1] for a, b in zip(starts, [*starts[1:], height], strict=True)] if size else [],
        "columns": [
            {"name": n, "pending": count(bad.get(n)), "changed": count(changed.get(n)), "empty": count(frame[n].is_null())}
            for n in names
        ],
    }


@app.post("/api/datasets/{dataset_id}/view")
def view(dataset_id: str, body: ViewRequest, ws: Workspace) -> dict:
    meta = store.get(dataset_id, ws)
    steps = body.plain()
    state = store.state_for(meta, steps)
    original = store.original(meta)
    issues, columns, score, summary, accepted = diagnose(meta, steps, state)
    first_issues, _, first_score, first_summary, _ = _initial(meta)

    frame = state.frame
    names = [c["name"] for c in columns]
    mask = changed_mask(original, state)
    bad = analyze.pending_cells(state.data, issues)
    keep = None
    if body.only == "pending":
        keep = pl.Series([False] * frame.height, dtype=pl.Boolean)
        for m in bad.values():
            keep = keep | m
    elif body.only == "changed":
        keep = pl.Series([False] * frame.height, dtype=pl.Boolean)
        for m in mask.values():
            keep = keep | m
    elif body.only == "missing" and names:
        keep = frame.select(pl.any_horizontal([pl.col(c).is_null() for c in names]).alias("x"))["x"]
    if body.search and names:
        needle = body.search.lower()
        found = frame.select(
            pl.any_horizontal(
                [pl.col(c).cast(pl.String).str.to_lowercase().str.contains(needle, literal=True).fill_null(False) for c in names]
            ).alias("x")
        )["x"]
        keep = found if keep is None else keep & found

    if body.issue:
        chosen = next((i for i in [*issues, *accepted] if i["id"] == body.issue), None)
        rows_of = chosen["mask"] if chosen else pl.Series([False] * frame.height, dtype=pl.Boolean)
        keep = rows_of if keep is None else keep & rows_of

    indices = (keep.arg_true() if keep is not None else pl.int_range(0, frame.height, eager=True))
    if body.sort in names:
        ordered = frame[indices].with_columns(indices.alias("__at__")).sort(body.sort, descending=body.desc, nulls_last=True, maintain_order=True)
        indices = ordered["__at__"]
    total = len(indices)
    page_index = indices.slice(body.offset, body.limit)
    page = frame[page_index]
    ids = page["__row__"]
    before = {name: original[state.origin[name]].gather(ids).to_list() for name in mask}
    flags = {name: m.gather(page_index).to_list() for name, m in mask.items()}
    values = {name: page[name].to_list() for name in names}
    wrong = {name: m.gather(page_index).to_list() for name, m in bad.items()}
    reasons: dict[tuple[int, int], str] = {}
    for issue in issues:
        if issue["kind"] != "problem":
            continue
        for column, m in issue["cells"].items():
            if column in names:
                j = names.index(column)
                for i, flagged in enumerate(m.gather(page_index).to_list()):
                    if flagged:
                        reasons.setdefault((i, j), issue["title"])
    # Si lo último fue escribir en una celda, se avisa al instante cuando quedó mal.
    notice = None
    if steps and steps[-1]["op"] == "set_cell" and not state.failed:
        column, row = steps[-1]["params"].get("column"), int(steps[-1]["params"].get("row") or 0) - 1
        at = (frame[ROW_ID] == row).arg_true()
        if len(at) and column in names:
            notice = next((x["title"] for x in issues if x["kind"] == "problem" and column in x["cells"] and x["cells"][column][at[0]]), None)

    rows = []
    for i, row_id in enumerate(ids.to_list()):
        changed = {j: _cell(before[n][i]) for j, n in enumerate(names) if n in flags and flags[n][i]}
        rows.append({"id": row_id + 1, "cells": [_cell(values[n][i]) for n in names], "before": changed,
                     "bad": [j for j, n in enumerate(names) if n in wrong and wrong[n][i]],
                     "why": {j: reasons[(i, j)] for j in range(len(names)) if (i, j) in reasons}})

    return {
        "columns": [{**c, "is_new": c["name"] not in state.origin} for c in columns],
        "rows": rows,
        "notice": notice,
        "total": total,
        "stats": summary,
        "initial_stats": first_summary,
        "health": score,
        "initial_health": first_score,
        "initial_issues": sum(i["kind"] == "problem" for i in first_issues),
        "cells": frame.height * len(names),
        "pending_cells": sum(int(m.sum()) for m in bad.values()),
        "issues": [_for_big(i) for i in _plain_issues(issues)] if meta.get("big") else _plain_issues(issues),
        "accepted": _plain_issues(accepted),
        "log": state.log,
        "integrity": audit.certificate(original, state, steps),
        "tapestry": _tapestry(frame, names, bad, mask),
    }


@app.post("/api/datasets/{dataset_id}/auto")
def auto(dataset_id: str, body: Recipe, ws: Workspace) -> dict:
    meta = store.get(dataset_id, ws)
    state = store.state_for(meta, body.plain())
    return {"steps": analyze.auto_clean(state.data, state.accepted, state.frame[ROW_ID])}


@app.post("/api/datasets/{dataset_id}/preview")
def preview(dataset_id: str, body: PreviewRequest, ws: Workspace) -> dict:
    """Aplica en borrador: muestra lo que pasaría sin guardar nada."""
    meta = store.get(dataset_id, ws)
    steps = body.plain()
    state = store.state_for(meta, steps)
    extra = [s.model_dump() for s in body.add]
    after = state
    for step in extra:
        after = apply_step(after, step)
        if after.failed:
            return {"error": after.log[-1]["error"]}
    out = compare(state, after)
    for example in out["examples"]:
        example["before"], example["after"] = _cell(example["before"]), _cell(example["after"])
    for row in out["removed"]:
        row["cells"] = [_cell(x) for x in row["cells"]]
    before_score = diagnose(meta, steps, state)[2]
    after_score = diagnose(meta, steps + extra, after)[2]
    return {**out, "error": None, "health_before": before_score, "health_after": after_score}


@app.post("/api/datasets/{dataset_id}/insights")
def insights(dataset_id: str, body: Recipe, ws: Workspace) -> dict:
    meta = store.get(dataset_id, ws)
    return analyze.insights(store.state_for(meta, body.plain()).data)


def _column(meta: dict, steps: list[dict], name: str) -> pl.Series:
    data = store.state_for(meta, steps).data
    if name not in data.columns:
        raise HTTPException(404, "Esa columna ya no existe.")
    return data[name]


@app.post("/api/datasets/{dataset_id}/column")
def column(dataset_id: str, body: ColumnRequest, ws: Workspace) -> dict:
    meta = store.get(dataset_id, ws)
    out = analyze.profile_column(_column(meta, body.plain(), body.column))
    out["label"] = analyze.KINDS[out["kind"]]
    return out


@app.post("/api/datasets/{dataset_id}/clusters")
def clusters(dataset_id: str, body: ClusterRequest, ws: Workspace) -> dict:
    meta = store.get(dataset_id, ws)
    return {"groups": analyze.clusters(_column(meta, body.plain(), body.column), body.threshold)[:200]}


@app.post("/api/datasets/{dataset_id}/export")
def download(dataset_id: str, body: ExportRequest, ws: Workspace) -> Response:
    meta = store.get(dataset_id, ws)
    steps = body.plain()
    state = store.state_for(meta, steps)
    if state.failed:
        raise HTTPException(422, f"Quite o corrija el paso con error: {state.log[-1]['description']}")
    fmt = body.format
    if fmt not in export.FORMATS:
        raise HTTPException(422, "Formato desconocido.")
    chosen = export.safe_stem(body.name)
    stem = chosen or f"{PurePath(meta['filename']).stem}_limpio"
    if meta.get("big") and fmt not in ("recipe", "script"):
        return _download_big(meta, steps, fmt, body.safe, stem, body.null_text)

    def build_report() -> bytes:
        issues, columns, score, summary, _ = diagnose(meta, steps, state)
        _, _, first_score, first_summary, _ = _initial(meta)
        checks = audit.certificate(store.original(meta), state, steps)
        pending = [i for i in issues if i["kind"] == "problem"]
        return export.report(meta["filename"], first_summary, summary, state.log, first_score, score, columns, checks, pending)

    def build_changes() -> bytes:
        return export.data_bytes(audit.change_log(store.original(meta), state, steps), "csv", [], body.safe)

    if fmt == "recipe":
        content = export.recipe_json(steps)
    elif fmt == "changes":
        content = build_changes()
    elif fmt == "dictionary":
        _, columns, _, _, _ = diagnose(meta, steps, state)
        content = export.data_bytes(export.dictionary(state.data, {c["name"]: c["label"] for c in columns}), "csv", [], body.safe)
    elif fmt == "script":
        content = export.script(steps, meta["filename"])
    elif fmt == "report":
        content = build_report()
    elif fmt == "zip":
        files = {
            f"{stem}.csv": export.data_bytes(state.data, "csv", state.log, body.safe, body.null_text),
            f"{stem}.parquet": export.data_bytes(state.data, "parquet", state.log),
            "reporte.html": build_report(),
            "bitacora_de_cambios.csv": build_changes(),
            "receta.json": export.recipe_json(steps),
            "limpiar.py": export.script(steps, meta["filename"]),
        }
        if state.data.height < 200_000:
            files[f"{stem}.xlsx"] = export.data_bytes(state.data, "xlsx", state.log, null_text=body.null_text)
        content = export.bundle(files)
    else:
        content = export.data_bytes(state.data, fmt, state.log, body.safe, body.null_text)

    extension, media = export.FORMATS[fmt]
    fixed = {"report": "reporte", "changes": "bitacora_de_cambios", "dictionary": "diccionario_de_datos", "recipe": "receta", "script": "limpiar"}
    label = fixed.get(fmt)
    name = (f"{chosen}_{label}" if chosen and label else label or stem) + f".{extension}"
    ascii_name = name.encode("ascii", "replace").decode().replace("?", "_").replace('"', "")
    disposition = f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name)}"
    return Response(content, media_type=media, headers={"Content-Disposition": disposition})


def _download_big(meta: dict, steps: list[dict], fmt: str, safe: bool, stem: str, null_text: str) -> FileResponse:
    target = store.folder_of(meta) / f"salida_{uuid.uuid4().hex}.{fmt}"
    summary = bigfile.process(store.full_path(meta), steps, target, fmt, safe, null_text)
    summary["warnings"] = summary["warnings"][:10]
    return FileResponse(
        target, media_type=export.FORMATS[fmt][1], filename=f"{stem}.{fmt}",
        headers={"X-Nexora-Summary": quote(json.dumps(summary, ensure_ascii=False))},
        background=BackgroundTask(target.unlink, missing_ok=True),
    )


# ───────────────────────── interfaz web ─────────────────────────


@app.get("/{path:path}", include_in_schema=False)
def web(path: str):
    root = Path(get_settings().web_dir).resolve()
    if path.startswith("api/") or not (root / "index.html").is_file():
        raise HTTPException(404, "No encontrado.")
    target = (root / path).resolve()
    if root in target.parents and target.is_file():
        return FileResponse(target)
    return FileResponse(root / "index.html")
