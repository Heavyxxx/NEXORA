"""El porcentaje es exacto, toda opción ofrecida funciona y nada se aplica sin poder verlo antes."""

import io

import polars as pl
from fastapi.testclient import TestClient

from nexora_api.config import get_settings
from nexora_api.main import app
from nexora_engine.analyze import detect_issues, health, insights, split_accepted
from nexora_engine.bigfile import ROW_WISE
from nexora_engine.readers import read_table
from nexora_engine.recipe import apply_recipe, apply_step, initial_state
from nexora_engine.samples import messy_csv

HEADERS = {"X-Workspace-Id": "22222222-2222-4222-8222-222222222222"}


def _sample(tmp_path):
    path = tmp_path / "datos.csv"
    path.write_bytes(messy_csv())
    return read_table(path.read_bytes(), path.name).frame


def _pending(state):
    return split_accepted(state.frame, detect_issues(state.data), state.accepted)[0]


def _accept(issue):
    return {"op": "accept", "params": {"issue": issue["id"], "count": issue["affected"], "title": issue["title"]}}


def test_every_offered_solution_runs(tmp_path):
    frame = _sample(tmp_path)
    issues = detect_issues(frame)
    assert all(i["choices"] for i in issues if i["kind"] == "problem")
    for issue in issues:
        for choice in issue["choices"]:
            steps = [{"op": s["op"], "params": dict(s["params"])} for s in choice["steps"]]
            if choice.get("input"):
                steps[-1]["params"][choice["input"]] = "0"
            state = apply_recipe(frame, steps)
            assert not state.failed, (issue["id"], choice["label"], state.log[-1]["error"])


def test_accepting_everything_reaches_exactly_100(tmp_path):
    state = initial_state(_sample(tmp_path))
    assert health(state.data, _pending(state)) < 100
    for issue in _pending(state):
        state = apply_step(state, _accept(issue))
    assert health(state.data, _pending(state)) == 100.0


def test_resolving_everything_reaches_exactly_100(tmp_path):
    state = initial_state(_sample(tmp_path))
    for _ in range(80):
        pending = [i for i in _pending(state) if i["kind"] == "problem"]
        if not pending:
            break
        issue = pending[0]
        choice = issue["choices"][0]
        before = issue["affected"]
        for step in choice["steps"]:
            state = apply_step(state, step)
            assert not state.failed, state.log[-1]["error"]
        left = next((i for i in _pending(state) if i["id"] == issue["id"]), None)
        if left and left["affected"] >= before:  # la opción no aplica a lo que queda: se revisa y se deja
            state = apply_step(state, _accept(left))
    assert health(state.data, _pending(state)) == 100.0


def test_one_bad_cell_never_shows_100():
    values = ["a"] * 30_000
    values[5] = " a "
    frame = pl.DataFrame({"id": range(30_000), "t": values})
    assert health(frame, detect_issues(frame)) == 99.9


def test_a_decision_reopens_if_new_cells_appear():
    frame = pl.DataFrame({"n": [1, None, 3, None], "m": [1, 2, 3, 4]})
    state = apply_step(initial_state(frame), {"op": "accept", "params": {"issue": "nulls:n", "count": 2}})
    assert not [i for i in _pending(state) if i["id"] == "nulls:n"]
    state = apply_step(state, {"op": "set_cell", "params": {"column": "n", "row": 1, "value": ""}})
    assert [i for i in _pending(state) if i["id"] == "nulls:n"]


def test_a_decision_follows_a_renamed_column():
    frame = pl.DataFrame({"n": [1, None, 3], "m": [1, 2, 3]})
    state = apply_recipe(frame, [{"op": "accept", "params": {"issue": "nulls:n", "count": 1}},
                                 {"op": "rename", "params": {"column": "n", "new_name": "cifra"}}])
    assert not [i for i in _pending(state) if i["id"] == "nulls:cifra"]


def test_insights_counts_match_the_data(tmp_path):
    frame = pl.DataFrame({"a": [1.0, 2.0, 3.0, 4.0], "b": [2.0, 4.0, 6.0, 8.0], "t": ["x", "x", "y", None]})
    out = insights(frame)
    assert out["correlation"] == {"names": ["a", "b"], "values": [[1.0, 1.0], [1.0, 1.0]]}
    text = out["columns"][2]
    assert text["missing"] == 1 and text["top"][0] == {"value": "x", "count": 2}


def test_preview_issue_rows_and_quality_over_the_api():
    client = TestClient(app)
    ds = client.post("/api/datasets", headers=HEADERS, files={"file": ("d.csv", io.BytesIO(messy_csv()))}).json()
    base = f"/api/datasets/{ds['id']}"
    view = client.post(f"{base}/view", headers=HEADERS, json={"steps": []}).json()
    issue = next(i for i in view["issues"] if i["id"] == "duplicates")

    rows = client.post(f"{base}/view", headers=HEADERS, json={"steps": [], "issue": issue["id"]}).json()
    assert rows["total"] == issue["affected"]

    add = issue["choices"][0]["steps"]
    preview = client.post(f"{base}/preview", headers=HEADERS, json={"steps": [], "add": add}).json()
    after = client.post(f"{base}/view", headers=HEADERS, json={"steps": add}).json()
    assert preview["rows_removed"] == view["stats"]["rows"] - after["stats"]["rows"] == issue["affected"]
    assert preview["health_after"] == after["health"]

    accepted = client.post(f"{base}/view", headers=HEADERS, json={"steps": [_accept(issue)]}).json()
    assert [i["id"] for i in accepted["accepted"]] == ["duplicates"] and accepted["health"] > view["health"]
    assert client.post(f"{base}/insights", headers=HEADERS, json={"steps": []}).status_code == 200


def test_decisions_work_with_report_and_big_files(monkeypatch):
    client = TestClient(app)
    csv = messy_csv()

    def upload():
        return client.post("/api/datasets", headers=HEADERS, files={"file": ("g.csv", io.BytesIO(csv))}).json()

    base = f"/api/datasets/{upload()['id']}"
    issue = client.post(f"{base}/view", headers=HEADERS, json={"steps": []}).json()["issues"][0]
    report = client.post(f"{base}/export", headers=HEADERS, json={"steps": [_accept(issue)], "format": "report"})
    assert report.status_code == 200 and "Se dejó como está" in report.text

    monkeypatch.setattr(get_settings(), "big_file_mb", 0)
    meta = upload()
    assert meta["big"]
    base = f"/api/datasets/{meta['id']}"
    view = client.post(f"{base}/view", headers=HEADERS, json={"steps": []}).json()
    offered = [s for i in view["issues"] for c in i["choices"] for s in c["steps"]]
    assert offered and all(s["op"] in {*ROW_WISE, "drop_duplicates"} for s in offered)
    for issue in view["issues"]:
        for choice in issue["choices"]:
            steps = [{"op": s["op"], "params": {**s["params"], **({choice["input"]: "0"} if choice.get("input") else {})}} for s in choice["steps"]]
            out = client.post(f"{base}/export", headers=HEADERS, json={"steps": [*steps, _accept(issue)], "format": "csv"})
            assert out.status_code == 200, (issue["id"], choice["label"], out.text)
