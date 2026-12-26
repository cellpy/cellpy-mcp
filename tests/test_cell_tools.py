"""Loading, collecting, rendering and exporting — over the protocol."""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.essential


def test_find_cells_returns_hits(drive, root, monkeypatch):
    target = root / "20240922_SAL12.cellpy"
    target.write_text("x")

    def fake(project, number_min, number_max, *, kind="cellpy", root=None):
        return [
            {
                "path": str(target),
                "name": target.name,
                "number": 12,
                "kind": kind,
            }
        ]

    monkeypatch.setattr("cellpy.filefinder.find_by_project", fake, raising=False)

    async def steps(call):
        return await call(
            "find_cells", project="SAL", number_min=10, number_max=15
        )

    out = drive(steps)
    assert out["found"] == 1
    assert out["offer_raw"] is False
    assert out["remote"] is False
    assert out["cells"][0]["number"] == 12
    assert out["cells"][0]["name"] == "20240922_SAL12.cellpy"


def test_find_cells_empty_offers_raw_and_does_not_list_raw(drive, monkeypatch):
    kinds = []

    def fake(project, number_min, number_max, *, kind="cellpy", root=None):
        kinds.append(kind)
        return []

    monkeypatch.setattr("cellpy.filefinder.find_by_project", fake, raising=False)

    async def steps(call):
        return await call(
            "find_cells", project="SAL", number_min=10, number_max=15
        )

    out = drive(steps)
    assert kinds == ["cellpy"]
    assert out["found"] == 0
    assert out["cells"] == []
    assert out["offer_raw"] is True


def test_find_cells_remote_cellpy_dir_is_honest(drive, monkeypatch):
    from cellpy import config

    monkeypatch.setattr(config.paths, "cellpydatadir", "scp://host/data")

    async def steps(call):
        return await call(
            "find_cells", project="SAL", number_min=10, number_max=15
        )

    out = drive(steps)
    assert out["found"] == 0
    assert out["remote"] is True
    assert "remote" in out["reason"]
    assert out["offer_raw"] is True


def test_find_cells_raw_lists_hits_and_needs_metadata(drive, root, monkeypatch):
    target = root / "20240922_SAL12.res"
    target.write_text("x")

    def fake(project, number_min, number_max, *, kind="cellpy", root=None):
        return [
            {
                "path": str(target),
                "name": target.name,
                "number": 12,
                "kind": kind,
            }
        ]

    monkeypatch.setattr("cellpy.filefinder.find_by_project", fake, raising=False)

    async def steps(call):
        return await call(
            "find_cells",
            project="SAL",
            number_min=10,
            number_max=15,
            kind="raw",
        )

    out = drive(steps)
    assert out["found"] == 1
    assert out["offer_raw"] is False
    assert out["needs_metadata"] == ["mass", "nominal_capacity"]
    assert out["cells"][0]["number"] == 12


def test_find_cells_raw_remote_returns_uris(drive, monkeypatch):
    from cellpy import config

    uri = "scp://host/raw/20240922_SAL12.res"
    monkeypatch.setattr(config.paths, "rawdatadir", "scp://host/raw")

    def fake(project, number_min, number_max, *, kind="cellpy", root=None):
        return [{"path": uri, "name": "20240922_SAL12.res", "number": 12, "kind": kind}]

    monkeypatch.setattr("cellpy.filefinder.find_by_project", fake, raising=False)

    async def steps(call):
        return await call(
            "find_cells",
            project="SAL",
            number_min=10,
            number_max=15,
            kind="raw",
        )

    out = drive(steps)
    assert out["found"] == 1
    assert out["remote"] is True
    assert out["cells"][0]["path"] == uri
    assert out["needs_metadata"] == ["mass", "nominal_capacity"]


def test_load_cell_allows_configured_remote_uri(drive, monkeypatch):
    from cellpy import config

    monkeypatch.setattr(config.paths, "rawdatadir", "scp://host/raw")
    seen = {}

    class Fake:
        cell_name = "demo"
        mass = 2.1
        nominal_capacity = 320
        nom_cap_specifics = "gravimetric"
        cycle_mode = "anode"

        class data:
            class summary:
                columns = []

        def get_cycle_numbers(self):
            return [1]

    def fake_get(**kwargs):
        seen.update(kwargs)
        return Fake()

    monkeypatch.setattr("cellpy.get", fake_get)

    async def steps(call):
        return await call(
            "load_cell",
            path="scp://host/raw/20240922_SAL12.res",
            mass_mg=2.1,
            nominal_capacity=320,
        )

    out = drive(steps)
    assert seen["filename"] == "scp://host/raw/20240922_SAL12.res"
    assert seen["mass"] == 2.1
    assert seen["nominal_capacity"] == 320
    assert out["nominal_capacity_was_supplied"] is True


def test_load_cell_refuses_unconfigured_remote_uri(drive, monkeypatch):
    from cellpy import config

    monkeypatch.setattr(config.paths, "rawdatadir", "scp://host/raw")

    async def steps(call):
        return await call("load_cell", path="scp://evil/loot.res")

    assert "configured remote" in drive(steps)["refused"]


def test_load_cell_refuses_remote_parent_escape(drive, monkeypatch):
    from cellpy import config

    monkeypatch.setattr(config.paths, "rawdatadir", "scp://host/raw")

    async def steps(call):
        return await call("load_cell", path="scp://host/raw/../secret.res")

    assert "configured remote" in drive(steps)["refused"]


def test_find_cells_rejects_unknown_kind(drive):
    async def steps(call):
        return await call(
            "find_cells",
            project="SAL",
            number_min=10,
            number_max=15,
            kind="journal",
        )

    assert "cellpy" in drive(steps)["refused"]


class _FakeLoadedCell:
    cell_name = "demo"
    mass = 2.1
    nominal_capacity = 320
    nom_cap_specifics = "gravimetric"
    cycle_mode = "anode"

    class data:
        class summary:
            columns = []

    def get_cycle_numbers(self):
        return [1]


def test_load_cell_forwards_nominal_capacity(drive, root, monkeypatch):
    (root / "demo.cellpy").write_text("x")
    seen = {}

    def fake_get(**kwargs):
        seen.update(kwargs)
        return _FakeLoadedCell()

    monkeypatch.setattr("cellpy.get", fake_get)

    async def steps(call):
        return await call(
            "load_cell", path="demo.cellpy", mass_mg=2.1, nominal_capacity=320
        )

    out = drive(steps)
    assert seen["mass"] == 2.1
    assert seen["nominal_capacity"] == 320
    assert out["nominal_capacity"] == 320
    assert out["nominal_capacity_was_supplied"] is True


def test_load_cell_omits_nominal_capacity_when_not_given(drive, root, monkeypatch):
    (root / "demo.cellpy").write_text("x")
    seen = {}

    def fake_get(**kwargs):
        seen.update(kwargs)
        return _FakeLoadedCell()

    monkeypatch.setattr("cellpy.get", fake_get)

    async def steps(call):
        return await call("load_cell", path="demo.cellpy", mass_mg=2.1)

    out = drive(steps)
    assert "nominal_capacity" not in seen
    assert out["nominal_capacity_was_supplied"] is False


def test_load_cell_forwards_nominal_capacity_string_with_unit(drive, root, monkeypatch):
    (root / "demo.cellpy").write_text("x")
    seen = {}

    def fake_get(**kwargs):
        seen.update(kwargs)
        return _FakeLoadedCell()

    monkeypatch.setattr("cellpy.get", fake_get)

    async def steps(call):
        return await call(
            "load_cell",
            path="demo.cellpy",
            mass_mg=2.1,
            nominal_capacity="320 mAh/g",
        )

    out = drive(steps)
    assert seen["nominal_capacity"] == "320 mAh/g"
    assert out["nominal_capacity_was_supplied"] is True


def test_load_cell_forwards_basis_and_cycle_mode(drive, root, monkeypatch):
    (root / "demo.cellpy").write_text("x")
    seen = {}

    def fake_get(**kwargs):
        seen.update(kwargs)
        return _FakeLoadedCell()

    monkeypatch.setattr("cellpy.get", fake_get)

    async def steps(call):
        given = await call(
            "load_cell",
            path="demo.cellpy",
            nominal_capacity=320,
            nom_cap_specifics="gravimetric",
            cycle_mode="anode",
        )
        forwarded = dict(seen)
        seen.clear()
        await call("load_cell", path="demo.cellpy")
        return given, forwarded

    out, forwarded = drive(steps)
    assert forwarded["nom_cap_specifics"] == "gravimetric"
    assert forwarded["cycle_mode"] == "anode"
    assert out["nom_cap_specifics"] == "gravimetric"
    assert out["cycle_mode"] == "anode"
    # Left out means cellpy decides, so neither may be passed on as None.
    assert "nom_cap_specifics" not in seen
    assert "cycle_mode" not in seen


def test_load_cell_explains_a_unit_that_does_not_fit_the_basis(drive, root):
    """A real Neware file: mAh/g cannot be read as an absolute capacity.

    cellpy raises a bare pint error here. The model must see what to change.
    """
    import shutil

    from cellpy.utils import example_data

    shutil.copy(example_data.neware_file_path(), root / "neware.csv")
    cell = {
        "path": "neware.csv",
        "instrument": "neware_txt",
        "mass_mg": 0.47,
        "nominal_capacity": "372 mAh/g",
    }

    async def steps(call):
        wrong = await call("load_cell", **cell, nom_cap_specifics="absolute")
        right = await call("load_cell", **cell, nom_cap_specifics="gravimetric")
        return wrong, right

    wrong, right = drive(steps)
    assert "nom_cap_specifics" in wrong["refused"]
    assert right["nom_cap_specifics"] == "gravimetric"


def test_the_whole_arc(drive, demo_cell, root):
    """Load -> collect -> render -> export, as a client actually does it."""

    async def steps(call):
        cell = await call("load_cell", path="demo.cellpy", mass_mg=0.29)
        ica = await call("collect", kind="ica", cycles=[1, 5, 10])
        figure = await call(
            "render",
            handle=ica["handle"],
            path="out/film.json",
            kind="film",
            direction="both",
        )
        data = await call("export_collection", handle=ica["handle"], path="out/ica.csv")
        return cell, ica, figure, data

    cell, ica, figure, data = drive(steps)

    assert cell["cycles"] == 304
    assert cell["mass_was_supplied"] is True
    # Names only — the frame must not travel.
    assert "summary_columns" in cell and "rows" not in cell

    # The direction counts are reported so an agent can notice a partial plot.
    assert set(ica["directions"]) == {"charge", "discharge"}

    # A film is a *kind*; the result says which it got rather than hoping.
    assert figure["trace_types"] == ["histogram2d"]
    assert figure["points_plotted"] == ica["rows"], "direction='both' draws everything"
    assert (root / "out" / "film.json").is_file()
    assert data["rows"] == ica["rows"]


def test_a_default_direction_plot_says_it_drew_less(drive, demo_cell):
    """The trap made visible: fewer points than rows, reported rather than hidden."""

    async def steps(call):
        await call("load_cell", path="demo.cellpy")
        ica = await call("collect", kind="ica", cycles=[1, 5, 10])
        return ica, await call("render", handle=ica["handle"], path="out/f.json", kind="film")

    ica, figure = drive(steps)
    assert figure["points_plotted"] < figure["rows_collected"] == ica["rows"]


def test_no_tool_returns_a_frame(drive, demo_cell):
    """Only preview returns rows, and it caps whatever it is asked for."""

    async def steps(call):
        await call("load_cell", path="demo.cellpy")
        collected = await call(
            "collect", kind="summary", columns=["discharge_capacity_gravimetric"]
        )
        return collected, await call(
            "preview_collection", handle=collected["handle"], rows=10_000
        )

    collected, preview = drive(steps)
    assert collected["rows"] == 304
    assert preview["rows_shown"] == 20  # MAX_PREVIEW_ROWS, not 10_000
    assert preview["rows_total"] == 304
    assert len(preview["records"]) == 20


def test_availability_is_answered_rather_than_discovered_by_drawing(drive, demo_cell):
    async def steps(call):
        blind = await call("describe_plot_families")
        await call("load_cell", path="demo.cellpy")
        return blind, await call("describe_plot_families")

    blind, described = drive(steps)
    assert "refused" in blind, "availability depends on data; say so"

    families = described["families"]
    assert len(families) == 20
    unavailable = [family for family in families if not family["available"]]
    assert unavailable, "the demo cell genuinely lacks the *_absolute columns"
    assert all("missing_columns" in family for family in unavailable), "name what is missing"


def test_writes_are_sandboxed_too(drive, demo_cell):
    """A write primitive outside the boundary would make the read check decor."""

    async def steps(call):
        await call("load_cell", path="demo.cellpy")
        collected = await call(
            "collect", kind="summary", columns=["discharge_capacity_gravimetric"]
        )
        return (
            await call("export_collection", handle=collected["handle"], path="../loot.csv"),
            await call("export_collection", handle=collected["handle"], path="out/x.exe"),
        )

    outside, wrong_kind = drive(steps)
    assert "outside the data directories" in outside["refused"]
    assert ".csv" in wrong_kind["refused"]


def test_unknown_handles_and_kinds_are_told_what_to_do(drive):
    """Error text is read by a model, so it has to name the next call."""

    async def steps(call):
        return (
            await call("preview_collection", handle="collection-99"),
            await call("collect", kind="nope"),
        )

    handle, kind = drive(steps)
    assert "collect" in handle["refused"]
    assert "summary" in kind["refused"] and "ica" in kind["refused"]


def test_collecting_a_column_the_cells_lack_is_refused_not_drawn(drive, demo_cell):
    """It would otherwise produce an empty chart, which looks like an answer."""

    async def steps(call):
        await call("load_cell", path="demo.cellpy")
        return await call("collect", kind="summary", columns=["not_a_column"])

    assert "not_a_column" in drive(steps)["refused"]


def test_a_family_must_fit_every_cell(server, drive, demo_cell):
    """One loaded cell with the columns must not hide that another lacks them."""

    async def steps(call):
        poor = await call("load_cell", path="demo.cellpy")
        rich = await call("load_cell", path="demo.cellpy")
        summary = server.cellpy_state.cells[rich["handle"]].data.summary
        for side in ("charge", "discharge"):
            summary[f"{side}_capacity_absolute"] = summary[f"{side}_capacity_gravimetric"]
        described = await call("describe_plot_families")
        family = "capacities_absolute"
        both = await call("collect", kind="summary", family=family)
        one = await call("collect", kind="summary", family=family, cells=[rich["handle"]])
        return poor, described["families"], both, one

    poor, families, both, one = drive(steps)
    entry = next(f for f in families if f["name"] == "capacities_absolute")
    assert not entry["available"]
    assert entry["cells_missing_columns"] == [poor["handle"]]
    assert f"{poor['handle']} has no charge_capacity_absolute" in both["refused"]
    assert one["rows"] == 304


def test_cycle_numbers_are_numbers(drive, demo_cell):
    async def steps(call):
        return await call("load_cell", path="demo.cellpy")

    loaded = drive(steps)
    assert (loaded["first_cycle"], loaded["last_cycle"]) == (1, 304)
