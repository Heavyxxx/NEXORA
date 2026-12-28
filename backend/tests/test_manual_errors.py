"""Lo que alguien escriba mal a mano, en cualquier celda, se señala de inmediato y nunca se corrige solo."""

import polars as pl
import pytest

from nexora_engine.analyze import auto_clean, detect_issues, split_accepted
from nexora_engine.readers import read_table
from nexora_engine.recipe import apply_recipe, apply_step

NAMES = ["Ana Pérez", "Luis Gómez", "María López", "Jorge Núñez", "Sofía Díaz", "Diego Vega", "Lucía Torres", "Carlos Ruiz",
         "Elena Cruz", "Pablo de la O", "Raúl Ortiz", "Irma Solís"]


def _list() -> bytes:
    rows = [f"{i + 1},2023630{100 + i},{name},{6 + i % 5},{18 + i % 7},Puebla" for i, name in enumerate(NAMES)]
    return ("No.,Matrícula,Nombre,Calificación,Edad,Ciudad\n" + "\n".join(rows) + "\n").encode()


def _clean():
    frame = read_table(_list(), "lista.csv").frame
    return apply_recipe(frame, auto_clean(frame))


def _pending(state):
    return {i["id"]: i for i in split_accepted(state.frame, detect_issues(state.data), state.accepted)[0] if i["kind"] == "problem"}


def _edit(state, column, value, row=3):
    state = apply_step(state, {"op": "set_cell", "params": {"column": column, "row": row, "value": value}})
    assert not state.failed, state.log[-1]["error"]
    return state


def test_a_correct_list_has_nothing_pending():
    assert _pending(_clean()) == {}


@pytest.mark.parametrize(("column", "value", "found"), [
    ("Nombre", "...", "junk"), ("Nombre", "…", "junk"), ("Nombre", "////", "junk"), ("Nombre", "xxx", "junk"),
    ("Nombre", "-", "missing"), ("Nombre", "N/A", "missing"), ("Nombre", "M4ria López", "name"), ("Nombre", "M", "name"),
    ("Nombre", "Mariaaa López", "name"), ("Nombre", "Ana@ Pérez", "name"), ("Nombre", "maría lópez", "case"),
    ("Nombre", "  María López ", "trim"), ("Nombre", "MarÃ­a LÃ³pez", "encoding"), ("Nombre", "", "nulls"),
    ("Matrícula", "20236", "format"), ("Matrícula", "20236A0102", "format"), ("Matrícula", "2023630101", "key"),
    ("Calificación", "85", "range"), ("Calificación", "-2", "range"), ("Calificación", "", "nulls"),
    ("Edad", "430", "range"), ("Ciudad", "Puebl4", "digits"), ("Ciudad", "?", "missing"), ("Ciudad", "puebla", "variants"),
])
def test_a_manual_mistake_is_flagged_in_that_cell(column, value, found):
    issues = _pending(_edit(_clean(), column, value))
    hits = [i for key, i in issues.items() if key.split(":")[0].startswith(found) and column in i["cells"]]
    assert hits and any(i["cells"][column][2] for i in hits), (value, list(issues))


def test_every_fix_leaves_the_cell_clean():
    for column, value in [("Nombre", "..."), ("Matrícula", "20236"), ("Calificación", "85"), ("Nombre", "maría lópez")]:
        state = _edit(_clean(), column, value)
        issue = next(i for i in _pending(state).values() if column in i["columns"])
        for choice in issue["choices"]:
            out = state
            for step in choice["steps"]:
                params = {**step["params"], **({choice["input"]: "María López"} if choice.get("input") else {})}
                out = apply_step(out, {"op": step["op"], "params": params})
                assert not out.failed, (choice["label"], out.log[-1]["error"])
            assert issue["id"] not in _pending(out), choice["label"]


def test_nothing_suspicious_is_changed_automatically():
    text = _list().decode().replace("María López", "...").replace(",8,20,", ",85,20,").encode()
    frame = read_table(text, "lista.csv").frame
    out = apply_recipe(frame, auto_clean(frame)).data
    assert "..." in out["Nombre"].to_list() and 85 in out["Calificación"].to_list()


def test_a_decision_reopens_when_the_cell_changes():
    state = _edit(_clean(), "Calificación", "85")
    issue = _pending(state)["range:Calificación"]
    state = apply_step(state, {"op": "accept", "params": {"issue": issue["id"], "count": 1}})
    assert "range:Calificación" not in _pending(state)
    assert "range:Calificación" in _pending(_edit(state, "Calificación", "99"))  # mismo lugar, otro dato
    moved = _edit(_edit(state, "Calificación", "8"), "Calificación", "85", row=5)
    assert "range:Calificación" in _pending(moved)  # mismo conteo, otra persona


def test_nonsense_is_flagged_even_in_a_single_row_table():
    found = detect_issues(pl.DataFrame({"nombre": ["..."], "nota": ["bien"]}))
    assert any(i["id"] == "junk:nombre" for i in found)
