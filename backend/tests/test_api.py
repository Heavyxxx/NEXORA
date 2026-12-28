import uuid

import polars as pl
import pytest
from fastapi.testclient import TestClient

from nexora_api.config import get_settings
from nexora_api.main import app
from nexora_engine import export
from nexora_engine.recipe import apply_recipe


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "storage_dir", str(tmp_path))
    return TestClient(app, headers={"X-Workspace-Id": str(uuid.uuid4())})


def test_full_flow(client):
    ds = client.post("/api/sample").json()
    url = f"/api/datasets/{ds['id']}"
    before = client.post(f"{url}/view", json={"steps": []}).json()
    steps = client.post(f"{url}/auto", json={"steps": []}).json()["steps"]
    after = client.post(f"{url}/view", json={"steps": steps, "only": "changed", "limit": 5}).json()
    assert after["health"] > before["health"]
    assert after["integrity"]["emptied"] == 0 and after["integrity"]["altered"] == 0
    assert any(row["before"] for row in after["rows"])
    assert client.post(f"{url}/column", json={"steps": steps, "column": "Edad"}).json()["histogram"]
    assert client.post(f"{url}/clusters", json={"steps": [], "column": "Ciudad"}).json()["groups"]
    for fmt in ["changes", "xlsx", "csv", "parquet", "json", "report", "recipe", "script", "zip", "sqlite"]:
        response = client.post(f"{url}/export", json={"steps": steps, "format": fmt})
        assert response.status_code == 200 and response.content, fmt
    assert len(client.get("/api/datasets").json()) == 1
    assert client.delete(url).status_code == 204
    assert client.get(url).status_code == 404


def test_upload_paste_reparse_and_isolation(client):
    ds = client.post("/api/datasets", files={"file": ("a.csv", b"x;y\n1;2\n")}).json()
    assert ds["columns"] == 2
    again = client.post(f"/api/datasets/{ds['id']}/reparse", json={"header_row": 0}).json()
    assert again["rows"] == 2
    assert client.post("/api/paste", json={"text": "a\tb\n1\t2"}).json()["columns"] == 2
    other = {"X-Workspace-Id": str(uuid.uuid4())}
    assert client.get(f"/api/datasets/{ds['id']}", headers=other).status_code == 404
    assert client.post("/api/datasets", files={"file": ("a.exe", b"x")}).status_code == 422
    assert client.get("/api/datasets", headers={"X-Workspace-Id": "no"}).status_code == 400


def test_bad_step_is_reported(client):
    ds = client.post("/api/sample").json()
    body = {"steps": [{"op": "nope", "params": {}}]}
    assert client.post(f"/api/datasets/{ds['id']}/view", json=body).json()["log"][0]["error"]
    assert client.post(f"/api/datasets/{ds['id']}/export", json={**body, "format": "csv"}).status_code == 422


def test_dictionary_and_new_row_column_operations():
    frame = pl.DataFrame({"a": ["x", None], "b": [1, 2]})
    state = apply_recipe(frame, [
        {"op": "move_column", "params": {"column": "b", "direction": "left"}},
        {"op": "missing_flag", "params": {"columns": ["a"]}},
        {"op": "drop_rows", "params": {"rows": "1"}},
    ])
    assert state.data.columns == ["b", "a", "a_vacio"]
    assert state.data["a_vacio"].to_list() == ["Sí"]
    assert export.dictionary(state.data, {})["nulos"].to_list() == [0, 1, 0]
    assert export.safe_stem('ventas/2024: "final".') == "ventas 2024   final"
    assert export.data_bytes(frame, "csv", [], null_text="NULL").decode("utf-8-sig").splitlines()[2] == "NULL,2"


def test_tapestry_counts_match_the_cells_exactly(client):
    """El mapa de la pantalla debe sumar lo mismo que las cifras del motor, sin estimar."""
    ds = client.post("/api/sample").json()
    url = f"/api/datasets/{ds['id']}"
    steps = client.post(f"{url}/auto", json={"steps": []}).json()["steps"]
    for recipe in ([], steps):
        view = client.post(f"{url}/view", json={"steps": recipe}).json()
        tapestry = view["tapestry"]
        assert tapestry["rows"] == view["total"]
        assert [c["name"] for c in tapestry["columns"]] == [c["name"] for c in view["columns"]]
        assert sum(sum(c["pending"]) for c in tapestry["columns"]) == view["pending_cells"]
        assert [sum(c["empty"]) for c in tapestry["columns"]] == [c["missing"] for c in view["columns"]]
        if recipe:
            assert sum(sum(c["changed"]) for c in tapestry["columns"]) == view["integrity"]["changed"]
        # Cada tramo dice la verdad sobre sus filas.
        size = len(tapestry["starts"])
        seen = [[0] * size for _ in view["columns"]]
        for offset in range(0, view["total"], 500):
            page = client.post(f"{url}/view", json={"steps": recipe, "offset": offset, "limit": 500}).json()
            for i, row in enumerate(page["rows"]):
                segment = (offset + i) * size // view["total"]
                for j in row["bad"]:
                    seen[j][segment] += 1
        assert seen == [c["pending"] for c in tapestry["columns"]]


def test_auto_clean_respects_everything_left_as_is(client):
    """Lo que se decidió «dejar como está» no lo toca la limpieza automática, ni después de otros pasos."""
    ds = client.post("/api/sample").json()
    url = f"/api/datasets/{ds['id']}"
    issues = client.post(f"{url}/view", json={"steps": []}).json()["issues"]
    recommended = [i for i in issues if i["recommended"] and i["kind"] in ("problem", "suggestion")]
    assert recommended

    def targets(steps):
        out = set()
        for s in steps:
            params = s["params"]
            names = params.get("columns") or ([params["column"]] if params.get("column") else [""])
            out |= {(s["op"], n) for n in names}
        return out

    touched = []
    for issue in recommended:
        keep = {"op": "accept", "params": {"issue": issue["id"], "count": issue["affected"], "title": issue["title"]}}
        auto = client.post(f"{url}/auto", json={"steps": [keep]}).json()["steps"]
        if targets(issue["steps"]) & targets(auto):
            touched.append(issue["id"])
    assert not touched
    # Si se dejan los textos como «N/D», tampoco se borran al convertir la columna.
    missing = next(i for i in issues if i["id"] == "missing:Edad")
    keep = {"op": "accept", "params": {"issue": missing["id"], "count": missing["affected"], "title": missing["title"]}}
    auto = client.post(f"{url}/auto", json={"steps": [keep]}).json()["steps"]
    before = client.post(f"{url}/view", json={"steps": [], "issue": "missing:Edad", "limit": 500}).json()
    after = client.post(f"{url}/view", json={"steps": [keep, *auto], "limit": 500}).json()
    column = [c["name"] for c in after["columns"]].index("Edad")
    kept_rows = {r["id"]: r["cells"][column] for r in before["rows"]}
    assert kept_rows and all(r["cells"][column] == kept_rows[r["id"]] for r in after["rows"] if r["id"] in kept_rows)
