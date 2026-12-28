import datetime as dt
import io
import json
import sqlite3
import zipfile

import polars as pl
import pytest

from nexora_engine import export
from nexora_engine import values as v
from nexora_engine.analyze import auto_clean, clusters, detect_issues, health
from nexora_engine.readers import ReadError, ReadOptions, read_table
from nexora_engine.recipe import apply_recipe
from nexora_engine.samples import messy_csv
from nexora_engine.steps import OPS


def one(op, data, **params):
    state = apply_recipe(pl.DataFrame(data), [{"op": op, "params": params}])
    assert not state.failed, state.log[-1]["error"]
    return state.data


@pytest.mark.parametrize(
    ("text", "decimal", "expected"),
    [
        ("$1,234.50", "point", 1234.5), ("1.234,50", "comma", 1234.5), ("(100)", "point", -100),
        ("25 %", "point", 25), ("72 kg", "point", 72), ("61 años", "point", 61), ("MXN 1,200", "point", 1200),
        ("1 234 567", "point", 1234567), ("1,5", "comma", 1.5), ("3.5", "comma", 3.5), ("1e3", "point", 1000),
        ("hola", "point", None), ("12-05", "point", None), ("", "point", None),
    ],
)
def test_numbers(text, decimal, expected):
    assert v.number_series(pl.Series("a", [text], dtype=pl.String), decimal)[0] == expected


@pytest.mark.parametrize(
    "text",
    ["2024-03-05", "05/03/2024", "5-3-2024", "05.03.24", "5 de marzo de 2024", "5 mar 2024", "March 5, 2024",
     "martes, 5 de marzo de 2024", "2024/03/05", "2024-03-05T00:00:00Z", "45356"],
)
def test_dates(text):
    assert v.date_series(pl.Series("a", [text]), True)[0].date() == dt.date(2024, 3, 5)


def test_dates_month_first_is_detected():
    s = pl.Series("a", ["03/25/2024", "04/02/2024"])
    assert v.day_first(s) is False
    assert one("to_date", {"a": s}, columns=["a"])["a"].to_list() == [dt.date(2024, 3, 25), dt.date(2024, 4, 2)]


def test_reader_skips_titles_and_keeps_leading_zeros():
    result = read_table("Reporte;;\n;;\ncódigo;nombre;monto\n00012;Ana;1,5\n".encode("cp1252"), "a.csv")
    assert result.frame.columns == ["código", "nombre", "monto"]
    assert result.frame.row(0) == ("00012", "Ana", "1,5")
    assert result.options.header_row == 3
    again = read_table(b"a,b\n1,2\n", "a.csv", ReadOptions(header_row=0))
    assert again.frame.height == 2


def test_reader_formats():
    assert read_table(b'[{"a":1,"b":{"c":2}}]', "x.json").frame.columns == ["a", "b.c"]
    assert read_table(b'{"a":1}\n{"a":2}\n', "x.jsonl").frame.height == 2
    html = b"<table><tr><th>a</th><th>b</th></tr><tr><td>x</td><td>y</td></tr></table>"
    assert read_table(html, "export.xls").frame.row(0) == ("x", "y")
    buffer = io.BytesIO()
    pl.DataFrame({"n": [1, 2]}).write_parquet(buffer)
    assert read_table(buffer.getvalue(), "x.parquet").frame.schema["n"] == pl.Int64


def test_reader_rejects_bad_files():
    for data, name in [(b"", "a.csv"), (b"\x00\x01\x02", "a.csv"), (b"hola", "a.exe"), (b"PK\x03\x04nope", "a.xlsx")]:
        with pytest.raises(ReadError):
            read_table(data, name)


def test_reader_rejects_zip_bomb():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("x", b"0" * 3_000_000)
    with pytest.raises(ReadError, match="grande"):
        read_table(buffer.getvalue(), "a.xlsx", max_uncompressed=1_000_000)


def test_text_operations():
    assert one("trim", {"a": ["  a   b\u200b ", "\u00a0"]}, columns=[])["a"].to_list() == ["a b", None]
    assert one("fix_encoding", {"a": ["BogotÃ¡"]})["a"][0] == "Bogotá"
    assert one("change_case", {"a": ["JUAN DE LA CRUZ"]}, columns=["a"])["a"][0] == "Juan de la Cruz"
    assert one("remove_accents", {"a": ["Peña Ávila"]}, columns=["a"])["a"][0] == "Peña Avila"
    assert one("split_column", {"a": ["x,y"]}, column="a", separator=",").columns == ["a", "a_1", "a_2"]
    assert one("merge_columns", {"a": ["x"], "b": [None]}, columns=["a", "b"], new_name="c")["c"][0] == "x"
    assert one("extract", {"a": ["ana@x.com"]}, column="a", what="domain", new_name="d")["d"][0] == "x.com"


def test_missing_outliers_and_rows():
    data = {"g": ["a", "a", "b", "b"], "n": [1, None, 10, None]}
    assert one("fill_missing", data, columns=["n"], method="group_median", group_by="g")["n"].to_list() == [1, 1, 10, 10]
    assert one("standardize_missing", {"a": ["N/A", "-999", "ok"]})["a"].to_list() == [None, None, "ok"]
    assert one("outliers", {"n": [1, 2, 3, 4, 500]}, columns=["n"], action="remove").height == 4
    assert one("drop_duplicates", {"a": ["José", "jose", "Ana"]}, flexible=True).height == 2
    assert one("filter_rows", {"n": [1, 5, 9]}, column="n", operator="gt", value="4", action="keep").height == 2
    assert one("valid_range", {"n": [-1, 30, 200]}, columns=["n"], min="0", max="120")["n"].to_list() == [None, 30, None]


def test_every_operation_runs_on_messy_data():
    frame = read_table(messy_csv(80), "a.csv").frame
    for name, op in OPS.items():
        params = {}
        for p in op.params:
            if p["type"] == "column":
                params[p["name"]] = "Ciudad"
            elif p["type"] == "columns":
                params[p["name"]] = ["Ciudad"]
        params |= {"mapping": {"puebla": "Puebla"}, "find": "a", "new_name": "nueva", "group_by": "Activo", "row": 1, "rows": "1,2", "issue": "trim:Ciudad", "values": ["x"]}
        if name in {"outliers", "round", "scale", "valid_range"}:
            steps = [{"op": "to_number", "params": {"columns": ["Edad"]}}, {"op": name, "params": {**params, "columns": ["Edad"], "min": "0"}}]
        elif name == "date_parts":
            steps = [{"op": "to_date", "params": {"columns": ["Fecha de Alta"]}}, {"op": name, "params": {"column": "Fecha de Alta"}}]
        elif name == "fill_missing":
            steps = [{"op": name, "params": {**params, "method": "mode"}}]
        else:
            steps = [{"op": name, "params": params}]
        state = apply_recipe(frame, steps)
        assert not state.failed, (name, state.log[-1]["error"])


def test_failed_step_keeps_the_table():
    state = apply_recipe(pl.DataFrame({"a": ["x"]}), [{"op": "drop_columns", "params": {"columns": ["zz"]}}])
    assert state.failed and state.data.columns == ["a"]


def test_auto_clean_end_to_end():
    frame = read_table(messy_csv(), "a.csv").frame
    before = health(frame, detect_issues(frame))
    state = apply_recipe(frame, auto_clean(frame))
    assert not state.failed
    pending = detect_issues(state.data)
    assert before < 60 < health(state.data, pending) < 100
    assert not [i for i in pending if i["recommended"]]
    assert {"duplicates", "email-invalid:Correo"} <= {i["id"] for i in pending}
    data = state.data
    assert data.schema["Edad"] == pl.Int64 and data.schema["Fecha de Alta"] == pl.Date
    assert data.schema["Ingreso Mensual"] == pl.Float64
    assert data["ID Cliente"][0] == "00001"
    assert set(data["Activo"].drop_nulls().unique()) == {"Sí", "No"}
    assert frame.height - data.height == 3  # solo las filas completamente vacías


def test_fuzzy_clusters_do_not_merge_numbers():
    s = pl.Series("a", ["Guadalajara"] * 3 + ["Guadalajra", "Grupo 1", "Grupo 2"])
    groups = clusters(s, 85)
    assert len(groups) == 1 and groups[0]["canonical"] == "Guadalajara"


def test_exports_are_safe_and_readable(tmp_path):
    frame = pl.DataFrame({"a": ["=1+1", "-5", "<b>x</b>"]})
    assert b"'=1+1" in export.data_bytes(frame, "csv", [], safe=True)
    assert b"-5" in export.data_bytes(frame, "csv", [], safe=True)
    with zipfile.ZipFile(io.BytesIO(export.data_bytes(frame, "xlsx", []))) as zf:
        assert b"<f>" not in zf.read("xl/worksheets/sheet1.xml")
    path = tmp_path / "d.db"
    path.write_bytes(export.data_bytes(frame, "sqlite", []))
    assert sqlite3.connect(path).execute("SELECT count(*) FROM datos").fetchone() == (3,)
    column = {"name": "<img>", "label": "Texto", "missing": 0, "unique": 3}
    stats = {"rows": 3, "columns": 1, "missing": 0, "duplicates": 0}
    assert b"<img>" not in export.report("<x>", stats, stats, [], 50, 100, [column])


def test_script_reproduces_the_result(tmp_path, monkeypatch):
    source = tmp_path / "in.csv"
    source.write_bytes(messy_csv(60))
    frame = read_table(source.read_bytes(), "in.csv").frame
    steps = auto_clean(frame) + [{"op": "replace", "params": {"find": '"""', "replacement": "'"}}]
    monkeypatch.setattr("sys.argv", ["x", str(source), str(tmp_path / "out.csv")])
    exec(compile(export.script(steps, "in.csv").decode(), "limpiar.py", "exec"), {"__name__": "__main__"})
    assert (tmp_path / "out.csv").read_bytes() == export.data_bytes(apply_recipe(frame, steps).data, "csv", [])
    assert json.loads(export.recipe_json(steps))["steps"] == steps
