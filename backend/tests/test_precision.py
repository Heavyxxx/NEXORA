"""Datos tramposos: la limpieza automática no puede adivinar ni destruir."""

import datetime as dt

import polars as pl
import pytest

from nexora_engine.analyze import auto_clean, detect_issues, health
from nexora_engine.audit import certificate, change_log
from nexora_engine.readers import read_table
from nexora_engine.recipe import apply_recipe


def clean(header, rows):
    frame = read_table(("\n".join([header, *rows]) + "\n").encode(), "a.txt").frame
    steps = auto_clean(frame)
    return frame, apply_recipe(frame, steps), steps


@pytest.mark.parametrize(
    "values",
    [
        ["1.500", "2.300", "3.100"],  # ¿miles o decimales?
        ["1.5M", "2M", "300K"],
        ["5 días", "3 semanas", "2 meses"],
        ["USD 100", "MXN 100", "EUR 100"],
        ["123456789012345678", "987654321098765432", "222222222222222223"],
        ["C++", "C#", "C"],
        ["MX", "US", "NA"],
        ["5512345678 ext 12", "5587654321", "5599999999"],
        ["ana@x.com", "no tiene", "luis@x"],
        ["03/04/2024", "05/06/2024", "01/02/2024"],
        ["25/04/2024", "04/25/2024", "26/04/2024"],
        ["2024-01-01T23:00:00.123-06:00", "2024-01-01T23:00:00.456+02:00"],
        ["N", "S", "N"],
        ["25 %", "0.25", "30 %"],
        ["00123", "00456", "00789"],
        ["10", "20", "no sé"],
    ],
)
def test_ambiguous_data_is_never_touched(values):
    frame, state, _ = clean("columna;n", [f"{v};{i}" for i, v in enumerate(values * 4)])
    assert state.data["columna"].cast(pl.String).to_list() == frame["columna"].to_list()


def test_rows_with_data_are_never_deleted_automatically():
    frame, state, _ = clean("producto;precio", ["pan;10", "pan;10", "leche;20"] * 4)
    assert state.data.height == frame.height
    assert health(state.data, detect_issues(state.data)) < 100


def test_clear_evidence_is_converted_and_verified():
    frame, state, steps = clean("monto;fecha", ["$1,234.50;25/04/2024", "$99.00;03/04/2024", "1,000;13/01/2024"] * 3)
    assert state.data["monto"].to_list()[:3] == [1234.5, 99.0, 1000.0]
    assert state.data["fecha"][1] == dt.date(2024, 4, 3)
    checks = certificate(frame, state, steps)
    assert (checks["emptied"], checks["altered"], checks["rows_removed"]) == (0, 0, 0)
    assert checks["verified"] > 0


def test_certificate_reports_what_a_manual_step_destroys():
    frame = pl.DataFrame({"a": ["1", "dos", "3"]})
    steps = [{"op": "to_number", "params": {"columns": ["a"]}}]
    state = apply_recipe(frame, steps)
    assert certificate(frame, state, steps)["emptied"] == 1
    log = change_log(frame, state)
    assert log.filter(pl.col("tipo") == "VALOR VACIADO")["antes"].to_list() == ["dos"]


def test_extra_fields_far_into_the_file_are_not_truncated():
    data = "a,b\n" + "1,2\n" * 200_000 + "3,4,NOSEPIERDE\n"
    frame = read_table(data.encode(), "a.csv").frame
    assert "NOSEPIERDE" in frame.row(-1)


def test_late_latin1_bytes_are_read():
    data = b"a,b\n" + b"x,y\n" * 100_000 + "Peña,1\n".encode("cp1252")
    assert read_table(data, "a.csv").frame["a"][-1] == "Peña"


def test_big_file_mode_checks_every_row_before_converting(tmp_path, monkeypatch):
    from nexora_engine import bigfile

    monkeypatch.setattr(bigfile, "BATCH_ROWS", 100)
    rows = [f"{i};$1,{i % 900 + 100}.50;25/04/2024;  hola  " for i in range(1000)]
    # Un valor problemático fuera de la muestra, al final del archivo.
    rows[777] = "777;consultar;25/04/2024;x"
    rows += rows[:5]
    source = tmp_path / "g.csv"
    source.write_text("id;monto;fecha;nota\n" + "\n".join(rows) + "\n", encoding="utf-8")
    data = tmp_path / "full.parquet"
    _, _, total = bigfile.ingest(source, "g.csv", data)
    assert total == 1005
    steps = auto_clean(bigfile.sample(data, total, size=100))
    assert any(s["op"] == "to_number" and "monto" in s["params"]["columns"] for s in steps)
    out = tmp_path / "out.parquet"
    summary = bigfile.process(data, [*steps, {"op": "drop_duplicates", "params": {}}], out, "parquet")
    result = pl.read_parquet(out)
    assert result["monto"].dtype == pl.String and result["monto"][777] == "consultar"
    assert any("monto" in w for w in summary["warnings"])
    assert result["fecha"].dtype == pl.Date
    assert (summary["emptied"], summary["duplicates_removed"], result.height) == (0, 5, 1000)
    assert result["id"].to_list() == [str(i) for i in range(1000)] or result["id"].to_list() == list(range(1000))


def test_big_file_refuses_rows_it_would_truncate(tmp_path):
    from nexora_engine import bigfile
    from nexora_engine.readers import ReadError

    source = tmp_path / "g.csv"
    source.write_text("a,b\n" + "1,2\n" * 100_000 + "3,4,EXTRA\n", encoding="utf-8")
    with pytest.raises(ReadError, match="sin perder datos"):
        bigfile.ingest(source, "g.csv", tmp_path / "f.parquet")


def test_manual_edit_is_logged_and_does_not_break_integrity():
    original = pl.DataFrame({"edad": ["20", "30", "x"]})
    steps = [
        {"op": "to_number", "params": {"columns": ["edad"]}},
        {"op": "set_cell", "params": {"column": "edad", "row": 1, "value": "25.5"}},
        {"op": "set_cell", "params": {"column": "edad", "row": 2, "value": ""}},
    ]
    state = apply_recipe(original, steps)
    assert not state.failed
    assert state.data["edad"].to_list() == [25.5, None, None]
    checks = certificate(original, state, steps)
    assert checks["altered"] == 0
    log = change_log(original, state, steps)
    assert log.filter(pl.col("fila_original") == 1)["tipo"].to_list() == ["corrección manual"]


def test_manual_edit_rejects_bad_values():
    original = pl.DataFrame({"n": [1, 2]})
    state = apply_recipe(original, [{"op": "set_cell", "params": {"column": "n", "row": 1, "value": "abc"}}])
    assert state.failed
