"""Limpieza desde la terminal, para automatizar y procesar muchos archivos.

    python -m nexora_engine datos.xlsx -o limpio.csv                  (limpieza automática)
    python -m nexora_engine datos.csv -o limpio.parquet -r receta.json  (receta guardada)
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

from nexora_engine import bigfile
from nexora_engine.analyze import auto_clean
from nexora_engine.export import data_bytes
from nexora_engine.readers import read_table
from nexora_engine.recipe import apply_recipe

_OUTPUT = {".csv": "csv", ".tsv": "tsv", ".xlsx": "xlsx", ".parquet": "parquet", ".json": "json",
           ".jsonl": "jsonl", ".feather": "feather", ".db": "sqlite"}


def clean_file(source: str, target: str, steps: list[dict] | None = None) -> None:
    fmt = _OUTPUT.get(Path(target).suffix.lower())
    if not fmt:
        sys.exit(f"Salida no admitida. Use una de: {', '.join(_OUTPUT)}")
    path = Path(source)
    if path.suffix.lower().lstrip(".") in bigfile.EXTENSIONS and path.stat().st_size > 60 * 1024 * 1024:
        return _clean_big(path, Path(target), fmt, steps)
    original = read_table(path.read_bytes(), path.name).frame
    state = apply_recipe(original, auto_clean(original) if steps is None else steps)
    if state.failed:
        sys.exit(f"Falló «{state.log[-1]['description']}»: {state.log[-1]['error']}")
    Path(target).write_bytes(data_bytes(state.data, fmt, state.log))
    for entry in state.log:
        print(f"- {entry['description']}: {entry['cells_changed']} celdas, {max(entry['rows_removed'], 0)} filas")
    print(f"{original.height} filas -> {state.data.height} filas · guardado en {target}")


def _clean_big(source: Path, target: Path, fmt: str, steps: list[dict] | None) -> None:
    with tempfile.TemporaryDirectory() as folder:
        data = Path(folder) / "full.parquet"
        _, _, rows = bigfile.ingest(source, source.name, data)
        if steps is None:
            steps = auto_clean(bigfile.sample(data, rows))
        summary = bigfile.process(data, steps, target.resolve(), fmt)
    for warning in summary["warnings"]:
        print("AVISO:", warning)
    print(f"{summary['rows_in']:,} filas -> {summary['rows_out']:,} · {summary['changed']:,} celdas modificadas · "
          f"{summary['emptied']:,} valores vaciados · guardado en {target}")


def main() -> None:
    parser = argparse.ArgumentParser(prog="nexora", description="Limpiador de datos NEXORA")
    parser.add_argument("source")
    parser.add_argument("-o", "--output", default="datos_limpios.csv")
    parser.add_argument("-r", "--recipe", help="receta .json descargada de la aplicación")
    args = parser.parse_args()
    steps = None
    if args.recipe:
        steps = json.loads(Path(args.recipe).read_text(encoding="utf-8"))["steps"]
    clean_file(args.source, args.output, steps)


if __name__ == "__main__":
    main()
