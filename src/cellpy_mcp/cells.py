"""Loading cells, collecting them into frames, and writing figures and data.

One rule shapes all of it: **tools return handles and facts, never data.** A
tool result goes into a model's context window; one collected summary is ~29 kB
of CSV and a raw figure can be several MB, so frames stay here behind an id and
only `preview_collection` returns rows — capped, whatever it is asked for.

The second rule is that results carry the traps. `render` returns `trace_types`
beside `points_plotted` and `rows_collected`, so an agent that asked for a
density film can see it got `histogram2d` rather than lines, and one that forgot
`direction="both"` can see it plotted 891 of 2328 rows. Those failures produce
*plausible output*, which is exactly what prose warnings are bad at preventing
and what a structured result is good at.
"""

from __future__ import annotations

import json
import zipfile
from pathlib import Path
from typing import Any, Literal

from .sandbox import Refused, _is_local_dir, _is_remote_uri, configured_remote_root

__all__ = ["register", "render_cfz", "MAX_PREVIEW_ROWS"]

#: Hard cap on rows a tool will put in front of a model, whatever it asks for.
MAX_PREVIEW_ROWS = 20

_CFZ_MISSING = (
    "A .cfz file needs cellpy.plotting.bundle.save_bundle. "
    'Install it with pip install "cellpy[plotting-mpl]".'
)


def _missing(needs, have) -> list[str]:
    """The names in ``needs`` that ``have`` lacks, in order."""
    return [name for name in needs if name not in have]


def _save_bundle(cell, **kwargs):
    try:
        from cellpy.plotting.bundle import save_bundle
    except ImportError as exc:
        raise Refused(_CFZ_MISSING) from exc
    return save_bundle(cell, **kwargs)


def render_cfz(state, handle: str, target: Path, plot_kind: str | None) -> dict:
    """Write one cell's collection as a ``.cfz`` bundle via cellpy's translator."""
    if plot_kind == "film":
        raise Refused(
            "A density film cannot be written as .cfz. "
            "Films are out of the bundle format. Use .json or .html."
        )
    meta = state.collection_meta.get(handle)
    if not meta:
        state.collection(handle)
        raise Refused(
            "This collection has no plot kind. Collect it again before writing a .cfz."
        )
    cells = list(meta.get("cells") or [])
    if len(cells) != 1:
        raise Refused(
            "A .cfz file is one cell. Collect a single cell, then render that collection."
        )
    kind = meta.get("kind")
    if kind not in ("summary", "cycles", "ica", "dva"):
        raise Refused(f"A .cfz file cannot store kind {kind!r}.")
    kwargs: dict[str, Any] = {}
    if kind == "summary":
        family = meta.get("family")
        if not family:
            raise Refused(
                "A .cfz summary needs collect(..., family=...). "
                "Columns alone do not name the plot family."
            )
        kwargs["y"] = family
    elif meta.get("cycles"):
        kwargs["cycles"] = list(meta["cycles"])

    target.parent.mkdir(parents=True, exist_ok=True)
    _save_bundle(state.cell(cells[0]), kind=kind, path=str(target), **kwargs)
    with zipfile.ZipFile(target) as archive:
        manifest = json.loads(archive.read("manifest.json"))
    collection = state.collection(handle)
    return {
        "path": str(target),
        "bytes": target.stat().st_size,
        "format_version": manifest["format_version"],
        "rows": collection.data.height,
    }


def register(server, state, sandbox) -> None:
    @server.tool()
    def list_instruments() -> dict:
        """Which cellpy loaders exist, and which can actually run on this machine."""
        import shutil
        import sys

        import cellpy

        def arbin_res_readable() -> bool:
            try:
                if sys.platform != "win32":
                    return shutil.which("mdb-export") is not None
                import pyodbc

                return any("microsoft access driver" in d.lower() for d in pyodbc.drivers())
            except Exception:  # noqa: BLE001 - no opinion means "assume it works"
                return True

        usable = arbin_res_readable()
        out = []
        for entry in cellpy.list_instruments():
            item = {"id": entry["id"], "suffixes": entry.get("suffixes", []), "usable": True}
            if entry["id"] == "arbin_res" and not usable:
                item["usable"] = False
                item["reason"] = (
                    "needs mdbtools (posix) or the Access Database Engine (Windows)"
                )
            out.append(item)
        return {"instruments": out, **sandbox.describe()}

    @server.tool()
    def find_cells(
        project: str,
        number_min: int,
        number_max: int,
        kind: str = "cellpy",
    ) -> dict:
        """List cellpy or raw files for a project token and number range.

        Paths come from cellpy config. `kind="cellpy"` never searches raw
        files. An empty cellpy result sets `offer_raw` so you can ask the
        user before calling again with `kind="raw"`. Raw results include
        `needs_metadata` so you ask for mass and nominal capacity instead
        of guessing. A remote `rawdatadir` is listed (URIs); load those
        only when they sit under the configured root.
        """
        from cellpy import config, filefinder

        if kind not in ("cellpy", "raw"):
            raise Refused("kind must be 'cellpy' or 'raw'.")

        setting = "cellpydatadir" if kind == "cellpy" else "rawdatadir"
        configured = getattr(config.paths, setting, None)
        remote = configured is not None and not _is_local_dir(configured)
        if kind == "cellpy" and remote:
            return {
                "found": 0,
                "cells": [],
                "offer_raw": True,
                "remote": True,
                "reason": (
                    f"{setting} is a remote URI; this server only walks "
                    "local directories."
                ),
                **sandbox.describe(),
            }

        finder = getattr(filefinder, "find_by_project", None)
        if finder is None:
            raise Refused(
                "This cellpy has no filefinder.find_by_project "
                "(needs jepegit/cellpy#1076)."
            )

        hits = finder(project, number_min, number_max, kind=kind)
        cells_out = []
        for hit in hits:
            raw_path = str(hit["path"])
            if remote or _is_remote_uri(raw_path):
                cells_out.append(
                    {
                        "name": hit["name"],
                        "number": hit["number"],
                        "path": raw_path,
                    }
                )
                continue
            try:
                path = sandbox.resolve(raw_path)
            except Refused:
                continue
            cells_out.append(
                {
                    "name": hit["name"],
                    "number": hit["number"],
                    "path": str(path),
                }
            )
        empty = not cells_out
        result = {
            "found": len(cells_out),
            "cells": cells_out,
            "offer_raw": kind == "cellpy" and empty,
            "remote": remote,
            **sandbox.describe(),
        }
        if kind == "raw":
            result["needs_metadata"] = ["mass", "nominal_capacity"]
        return result

    @server.tool()
    def load_cell(
        path: str,
        instrument: str | None = None,
        mass_mg: float | None = None,
        nominal_capacity: float | str | None = None,
        nom_cap_specifics: Literal["gravimetric", "areal", "absolute"] | None = None,
        cycle_mode: Literal["anode", "cathode", "full_cell"] | None = None,
    ) -> dict:
        """Load one cell file and return a handle plus what the data can support.

        `mass_mg` is the active-material mass. Without it every `*_gravimetric`
        column is computed against a default of 1.0 mg — the numbers still
        appear, they are simply wrong, so supply it when you know it.

        `nominal_capacity` is passed to `cellpy.get` as-is, as a number or a
        string with a unit. `nom_cap_specifics` says what a number means:
        gravimetric (mAh/g), areal (mAh/cm²) or absolute (mAh). Always give
        both together. When it is left out cellpy decides, and from cellpy 2.4
        the answer depends on the instrument: mAh for Neware, PEC and Maccor,
        mAh/g for the rest. The wrong one gives C-rates that are wrong without
        any error.

        `cycle_mode` is anode (a half-cell), cathode or full_cell, and decides
        how coulombic efficiency is calculated. cellpy 2.4 also picks this by
        instrument when it is left out. The result says which values were used.
        There is no lab default: omit what you do not know.
        """
        import cellpy
        from pint import DimensionalityError

        if _is_remote_uri(path):
            root = configured_remote_root(path)
            if root is None:
                raise Refused(
                    f"{path!r} is not under a configured remote data "
                    "directory (rawdatadir / cellpydatadir)."
                )
            filename = path.strip()
        else:
            filename = str(sandbox.resolve(path))
        kwargs: dict[str, Any] = {"filename": filename}
        if instrument:
            kwargs["instrument"] = instrument
        if mass_mg is not None:
            kwargs["mass"] = mass_mg
        if nominal_capacity is not None:
            kwargs["nominal_capacity"] = nominal_capacity
        if nom_cap_specifics is not None:
            kwargs["nom_cap_specifics"] = nom_cap_specifics
        if cycle_mode is not None:
            kwargs["cycle_mode"] = cycle_mode

        try:
            cell = cellpy.get(**kwargs)
        except DimensionalityError as exc:
            raise Refused(
                f"The units do not fit together: {exc}. If nominal_capacity="
                f"{nominal_capacity!r} has a unit, pass the matching "
                "nom_cap_specifics: gravimetric (mAh/g), areal (mAh/cm²) or "
                "absolute (mAh)."
            ) from exc
        handle = state.handle("cell")
        state.cells[handle] = cell

        cycles = list(cell.get_cycle_numbers())
        return {
            "handle": handle,
            "name": cell.cell_name,
            "cycles": len(cycles),
            # numpy integers would reach the client as text.
            "first_cycle": int(cycles[0]) if cycles else None,
            "last_cycle": int(cycles[-1]) if cycles else None,
            "mass_mg": cell.mass,
            "mass_was_supplied": mass_mg is not None,
            "nominal_capacity": cell.nominal_capacity,
            "nominal_capacity_was_supplied": nominal_capacity is not None,
            "nom_cap_specifics": cell.nom_cap_specifics,
            "cycle_mode": cell.cycle_mode,
            # Names only. The frame itself stays here.
            "summary_columns": sorted(cell.data.summary.columns),
        }

    @server.tool()
    def list_cells() -> dict:
        """The cells loaded in this session."""
        return {
            "cells": [
                {"handle": h, "name": c.cell_name, "cycles": len(c.get_cycle_numbers())}
                for h, c in state.cells.items()
            ]
        }

    @server.tool()
    def describe_plot_families() -> dict:
        """Summary plot families cellpy offers, and whether the loaded cells support them.

        Availability is judged on what a family *asks the summary for*
        (`summary_options().columns`), not on the columns it draws — the drawn
        list includes columns the collector manufactures, and checking those
        reports "missing columns" for families that work perfectly well.

        A family is available when every loaded cell supports it. If only some
        do, `cells_missing_columns` names the others; leave those out of
        `collect`.
        """
        from cellpy.plotting import registry

        if not state.cells:
            raise Refused("Load a cell first — availability depends on the data.")

        columns = {h: set(cell.data.summary.columns) for h, cell in state.cells.items()}
        hdr = next(iter(state.cells.values())).schema.summary

        families = []
        for name, description in registry.families(entry_point="summary_plot"):
            try:
                needs = registry.get(name).summary_options(hdr).columns
            except Exception as exc:  # noqa: BLE001 - a broken family is data, not a crash
                families.append({"name": name, "available": False, "reason": str(exc)})
                continue
            lacking = {h: _missing(needs, have) for h, have in columns.items()}
            lacking = {h: missing for h, missing in lacking.items() if missing}
            entry = {"name": name, "description": description, "available": not lacking}
            if lacking:
                entry["missing_columns"] = sorted(set().union(*lacking.values()))
                if len(lacking) < len(columns):
                    entry["cells_missing_columns"] = sorted(lacking)
            families.append(entry)
        return {"families": families}

    @server.tool()
    def collect(
        kind: str,
        cells: list[str] | None = None,
        columns: list[str] | None = None,
        family: str | None = None,
        cycles: list[int] | None = None,
        group_it: bool = False,
        max_cycle: int | None = None,
    ) -> dict:
        """Build a collection. `kind` is one of: summary, cycles, ica, dva.

        Returns a handle and the frame's shape — never the frame. Use
        preview_collection for rows, export_collection for the numbers.

        For `summary`, give either `columns` or `family` (a name from
        describe_plot_families; the family supplies its own collect options).
        For `cycles` / `ica` / `dva`, give `cycles`.
        """
        from cellpy.collect import (
            collect_cycles,
            collect_dva,
            collect_ica,
            collect_summaries,
            from_cells,
        )
        from cellpy.collect.options import CurveOptions
        from cellpy.plotting import registry

        # Check the argument before the state: telling an agent "no cells
        # loaded" when it also misspelled `kind` costs it a round trip to find
        # that out.
        if kind not in ("summary", "cycles", "ica", "dva"):
            raise Refused(f"Unknown kind {kind!r}. Use summary, cycles, ica or dva.")

        handles = cells or list(state.cells)
        if not handles:
            raise Refused("No cells loaded.")

        # from_cells accepts anything and silently drops what is not a cell, so
        # the mapping is built from checked lookups only (cellpy#939).
        chosen = {h: state.cell(h) for h in handles}
        batch = from_cells({state.cells[h].cell_name or h: c for h, c in chosen.items()})

        if kind == "summary":
            if family:
                hdr = next(iter(chosen.values())).schema.summary
                options = (
                    registry.get(family)
                    .summary_options(hdr)
                    .replace(only_selected=False, group_it=group_it, max_cycle=max_cycle)
                )
                for h, cell in chosen.items():
                    missing = _missing(options.columns, cell.data.summary.columns)
                    if missing:
                        # cellpy leaves these out, and the figure comes out
                        # empty or without that cell.
                        raise Refused(
                            f"{h} has no {', '.join(missing)}, needed for {family}. "
                            "Leave that cell out or choose another family."
                        )
                collection = collect_summaries(batch, options=options)
            else:
                if not columns:
                    raise Refused("Give either `columns` or `family` for kind='summary'.")
                missing = [
                    column
                    for column in columns
                    if not any(column in cell.data.summary.columns for cell in chosen.values())
                ]
                if missing:
                    # Collecting these would draw an empty chart rather than fail.
                    raise Refused("These cells have no " + ", ".join(missing) + ".")
                collection = collect_summaries(
                    batch,
                    columns=tuple(columns),
                    only_selected=False,
                    group_it=group_it,
                    max_cycle=max_cycle,
                )
        elif kind == "cycles":
            collection = collect_cycles(batch, options=CurveOptions(cycles=tuple(cycles or ())))
        else:
            collector = collect_ica if kind == "ica" else collect_dva
            # `cycles` as an override rather than inside an options object:
            # `cellpy.collect.IcaOptions` took a `cycles` field, is deprecated
            # in 2.2, and is removed in 2.3. The replacement
            # (`cellpy.ica.IcaOptions`) has no such field and exists as far back
            # as this package's cellpy floor, so passing cycles alongside works
            # on every supported version and warns on none.
            collection = collector(batch, cycles=tuple(cycles or ()))

        handle = state.handle("collection")
        state.collections[handle] = collection
        state.collection_meta[handle] = {
            "kind": kind,
            "cells": list(chosen),
            "family": family,
            "cycles": list(cycles or []),
        }
        data = collection.data
        result = {
            "handle": handle,
            "kind": kind,
            "rows": data.height,
            "columns": data.columns,
            "is_grouped": bool(collection.is_grouped),
        }
        if "direction" in data.columns:
            # Plotting defaults to charge; say so here rather than let it surprise.
            result["directions"] = dict(
                data.group_by("direction").len().sort("direction").iter_rows()
            )
            result["note"] = (
                "Plots draw direction='charge' by default; "
                "pass direction='both' to render."
            )
        return result

    @server.tool()
    def preview_collection(handle: str, rows: int = 5) -> dict:
        """A few rows, capped. This is the only tool that returns data, on purpose."""
        collection = state.collection(handle)
        count = max(1, min(int(rows), MAX_PREVIEW_ROWS))
        return {
            "rows_shown": count,
            "rows_total": collection.data.height,
            "records": collection.data.head(count).to_dicts(),
        }

    @server.tool()
    def render(
        handle: str,
        path: str,
        kind: str | None = None,
        layout: str = "per_cell",
        direction: str | None = None,
        spread: bool = False,
    ) -> dict:
        """Draw a collection and write the figure to `path` (.json, .html, or .cfz).

        `kind="film"` gives a 2-D density rendering. Note it is a **kind**, not
        a layout: on cellpy 2.1.2 `layout="film"` silently drew lines instead
        (fixed in 2.1.3). The returned `trace_types` is how you check what you
        actually got. A density film cannot be a `.cfz` file.
        """
        import plotly.io as pio

        target = sandbox.resolve(path, must_exist=False)
        suffix = target.suffix.lower()
        if suffix == ".cfz":
            return render_cfz(state, handle, target, kind)
        if suffix not in (".json", ".html"):
            raise Refused("Write a .json, .html, or .cfz figure.")
        collection = state.collection(handle)

        kwargs: dict[str, Any] = {"layout": layout}
        if kind:
            kwargs["kind"] = kind
        if direction:
            kwargs["direction"] = direction
        if spread and collection.is_grouped:
            kwargs["spread"] = True

        figure = collection.plot(**kwargs)
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.suffix.lower() == ".json":
            target.write_text(pio.to_json(figure), encoding="utf-8")
        else:
            target.write_text(pio.to_html(figure, include_plotlyjs="cdn"), encoding="utf-8")

        points = sum(len(t.x) for t in figure.data if getattr(t, "x", None) is not None)
        return {
            "path": str(target),
            "bytes": target.stat().st_size,
            "traces": len(figure.data),
            "trace_types": sorted({t.type for t in figure.data}),
            "points_plotted": points,
            "rows_collected": collection.data.height,
        }

    @server.tool()
    def export_collection(handle: str, path: str) -> dict:
        """Write the collected frame to `path` (.csv, .parquet or .json)."""
        collection = state.collection(handle)
        target = sandbox.resolve(path, must_exist=False)
        suffix = target.suffix.lower()
        target.parent.mkdir(parents=True, exist_ok=True)

        if suffix == ".csv":
            target.write_text(collection.data.write_csv(), encoding="utf-8")
        elif suffix == ".parquet":
            collection.data.write_parquet(target)
        elif suffix == ".json":
            target.write_text(collection.data.write_json(), encoding="utf-8")
        else:
            raise Refused("Write a .csv, .parquet or .json file.")

        return {
            "path": str(target),
            "bytes": target.stat().st_size,
            "rows": collection.data.height,
        }
