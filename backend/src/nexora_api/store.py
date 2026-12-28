"""Archivos temporales en disco y cachés en memoria. No hay base de datos.

Cada dataset es una carpeta con el archivo subido, la tabla leída (Parquet) y sus
metadatos. Se borra solo al caducar.
"""

from __future__ import annotations

import json
import shutil
import threading
import time
import uuid
from collections import OrderedDict
from pathlib import Path

import polars as pl

from nexora_api.config import get_settings
from nexora_engine import bigfile
from nexora_engine.readers import ReadError, ReadOptions, ReadResult, read_table
from nexora_engine.recipe import State, apply_step, initial_state


class NotFound(Exception):
    pass


class LRU:
    def __init__(self, size: int):
        self.size = size
        self.data: OrderedDict = OrderedDict()
        self.lock = threading.Lock()

    def get(self, key):
        with self.lock:
            if key in self.data:
                self.data.move_to_end(key)
                return self.data[key]
        return None

    def put(self, key, value):
        with self.lock:
            self.data[key] = value
            self.data.move_to_end(key)
            while len(self.data) > self.size:
                self.data.popitem(last=False)
        return value

    def drop(self, predicate):
        with self.lock:
            for key in [k for k in self.data if predicate(k)]:
                del self.data[key]


_frames = LRU(3)
# Estados intermedios: añadir un paso no obliga a repetir los anteriores.
_states = LRU(16)


def _root() -> Path:
    path = Path(get_settings().storage_dir)
    path.mkdir(parents=True, exist_ok=True)
    return path


def purge_expired() -> None:
    limit = time.time() - get_settings().dataset_ttl_hours * 3600
    for folder in _root().iterdir():
        meta = folder / "meta.json"
        if folder.is_dir() and (not meta.exists() or meta.stat().st_mtime < limit):
            shutil.rmtree(folder, ignore_errors=True)


def _folder(dataset_id: str, workspace: str) -> tuple[Path, dict]:
    try:
        dataset_id = str(uuid.UUID(dataset_id))
    except ValueError as exc:
        raise NotFound from exc
    folder = _root() / dataset_id
    try:
        meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise NotFound from exc
    if meta["workspace"] != workspace:
        raise NotFound
    return folder, meta


def _parse(data: bytes, filename: str, options: ReadOptions | None) -> ReadResult:
    s = get_settings()
    return read_table(
        data, filename, options, max_rows=s.max_rows, max_columns=s.max_columns,
        max_uncompressed=max(s.max_upload_mb * 20, 400) * 1024 * 1024,
    )


def _save(folder: Path, meta: dict, result: ReadResult) -> dict:
    result.frame.write_parquet(folder / "data.parquet", compression="lz4")
    meta.update(
        format=result.format, options=result.options.model_dump(), sheets=result.sheets, notes=result.notes,
        rows=result.frame.height, columns=result.frame.width, version=uuid.uuid4().hex,
    )
    (folder / "meta.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    _frames.put((meta["id"], meta["version"]), result.frame)
    return meta


def is_big(filename: str, size: int) -> bool:
    ext = filename.lower().rsplit(".", 1)[-1]
    return ext in bigfile.EXTENSIONS and size > get_settings().big_file_mb * 1024 * 1024


def _load(folder: Path, meta: dict, options: ReadOptions | None) -> dict:
    source = folder / "original.bin"
    if not meta.get("big"):
        try:
            return _save(folder, meta, _parse(source.read_bytes(), meta["filename"], options))
        except ReadError as exc:
            # Un archivo liviano pero con muchísimas filas también va por bloques.
            if "supera el máximo de" not in str(exc) or meta["filename"].lower().rsplit(".", 1)[-1] not in bigfile.EXTENSIONS:
                raise
            meta["big"] = True
    effective, notes, rows = bigfile.ingest(source, meta["filename"], folder / "full.parquet", options)
    frame = bigfile.sample(folder / "full.parquet", rows)
    notes = [f"Archivo grande: en pantalla ve {frame.height:,} filas repartidas de un total de {rows:,}. "
             "Al exportar se limpia y verifica el archivo completo.", *notes]
    result = ReadResult(frame=frame, format="big", options=effective, notes=notes)
    return _save(folder, {**meta, "total_rows": rows}, result)


def create(workspace: str, filename: str, source) -> dict:
    """``source`` es un flujo binario: se copia a disco sin cargarlo en memoria."""
    purge_expired()
    s = get_settings()
    dataset_id = str(uuid.uuid4())
    folder = _root() / dataset_id
    folder.mkdir(parents=True)
    try:
        with (folder / "original.bin").open("wb") as out:
            shutil.copyfileobj(source, out, 4 * 1024 * 1024)
        size = (folder / "original.bin").stat().st_size
        if size > s.max_upload_mb * 1024 * 1024:
            raise ReadError(f"El archivo supera el máximo de {s.max_upload_mb} MB.")
        big = is_big(filename, size)
        if not big and size > s.big_file_mb * 1024 * 1024:
            raise ReadError(f"Los archivos de más de {s.big_file_mb} MB deben ser CSV, TSV o Parquet.")
        meta = {"id": dataset_id, "workspace": workspace, "filename": filename, "size": size, "created": time.time(), "big": big}
        return _load(folder, meta, None)
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)
        raise


def full_path(meta: dict) -> Path:
    return _root() / meta["id"] / "full.parquet"


def folder_of(meta: dict) -> Path:
    return _root() / meta["id"]


def get(dataset_id: str, workspace: str) -> dict:
    return _folder(dataset_id, workspace)[1]


def listing(workspace: str) -> list[dict]:
    purge_expired()
    found = []
    for folder in _root().iterdir():
        try:
            found.append(_folder(folder.name, workspace)[1])
        except NotFound:
            continue
    return sorted(found, key=lambda m: -m["created"])


def reparse(dataset_id: str, workspace: str, options: ReadOptions) -> dict:
    folder, meta = _folder(dataset_id, workspace)
    _states.drop(lambda k: k[0] == meta["id"])
    return _load(folder, meta, options)


def delete(dataset_id: str, workspace: str) -> None:
    folder, meta = _folder(dataset_id, workspace)
    _frames.drop(lambda k: k[0] == meta["id"])
    _states.drop(lambda k: k[0] == meta["id"])
    shutil.rmtree(folder, ignore_errors=True)


def original(meta: dict) -> pl.DataFrame:
    key = (meta["id"], meta["version"])
    frame = _frames.get(key)
    if frame is None:
        frame = _frames.put(key, pl.read_parquet(_root() / meta["id"] / "data.parquet"))
    return frame


def state_for(meta: dict, steps: list[dict]) -> State:
    """Resultado de la receta, reutilizando el prefijo más largo que ya esté calculado."""
    keys = [(meta["id"], meta["version"], json.dumps(steps[: i + 1], sort_keys=True)) for i in range(len(steps))]
    state, start = None, 0
    for i in range(len(steps) - 1, -1, -1):
        state = _states.get(keys[i])
        if state is not None:
            start = i + 1
            break
    if state is None:
        state = initial_state(original(meta))
    for i in range(start, len(steps)):
        if state.failed:
            break
        state = _states.put(keys[i], apply_step(state, steps[i]))
    return state
