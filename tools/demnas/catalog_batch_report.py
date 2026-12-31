#!/usr/bin/env python3
"""Read NAVIKITA route manifests and create a read-only DEMNAS batch report.

This tool never edits routes.json. It only calculates routes when explicitly
given local DEMNAS tiles whose filenames and CRS pass the checks below.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import rasterio

from process_route import calculate


def load_routes(catalog_root: Path) -> list[dict]:
    root = Path(catalog_root).resolve()
    records = []
    for manifest in sorted(root.glob("routes/*/routes.json")):
        data = json.loads(manifest.read_text(encoding="utf-8"))
        mountain_id = data.get("mountain_id")
        routes = data.get("routes")
        if not isinstance(mountain_id, str) or not isinstance(routes, list):
            raise ValueError(f"Invalid catalog manifest: {manifest}")
        for route in routes:
            if not isinstance(route, dict) or not route.get("id") or not route.get("gpx_file"):
                raise ValueError(f"Invalid route record in {manifest}")
            gpx = (root / route["gpx_file"]).resolve()
            if root not in gpx.parents:
                raise ValueError(f"GPX path escapes catalog root: {route['gpx_file']}")
            records.append({
                "mountain_id": mountain_id,
                "route_id": route["id"],
                "route_name": route.get("name"),
                "manifest": str(manifest.relative_to(root)),
                "gpx_file": route["gpx_file"],
                "gpx_path": gpx,
            })
    return records


def approved_tiles(tiles_dir: Path) -> list[Path]:
    directory = Path(tiles_dir)
    if not directory.is_dir():
        raise ValueError(f"Tile directory does not exist: {directory}")
    tiles = sorted(
        p for p in directory.iterdir()
        if p.is_file() and p.name.startswith("DEMNAS_")
        and p.suffix.lower() in {".tif", ".tiff"}
    )
    if not tiles:
        raise ValueError("No DEMNAS_*.tif tiles found; unrelated TIFFs are not accepted")
    for tile in tiles:
        with rasterio.open(tile) as ds:
            if ds.crs is None or ds.crs.to_epsg() != 4326:
                raise ValueError(f"{tile.name}: explicit EPSG:4326 CRS is required")
            if ds.count < 1 or ds.width < 2 or ds.height < 2:
                raise ValueError(f"{tile.name}: invalid raster dimensions")
    return tiles


def build_report(catalog_root: Path, tiles_dir: Path | None = None) -> dict:
    routes = load_routes(catalog_root)
    report = []
    tiles = approved_tiles(tiles_dir) if tiles_dir else []
    for route in routes:
        gpx = route.pop("gpx_path")
        item = dict(route)
        if not gpx.is_file():
            item.update({"status": "missing_gpx", "production_approved": False})
        elif not tiles:
            item.update({
                "status": "awaiting_approved_demnas_tiles",
                "production_approved": False,
            })
        else:
            try:
                result = calculate(gpx, tiles)
                item.update(result)
                item.update({
                    "status": "calculated",
                    "production_approved": True,
                    "source": "local_demnas_tiles",
                })
            except Exception as exc:
                item.update({
                    "status": "calculation_error",
                    "production_approved": False,
                    "error": str(exc),
                })
        report.append(item)
    return {
        "schema_version": 1,
        "mode": "read_only_batch_report",
        "catalog_manifests_scanned": len(list(Path(catalog_root).glob("routes/*/routes.json"))),
        "route_count": len(report),
        "calculated_count": sum(x["status"] == "calculated" for x in report),
        "awaiting_tiles_count": sum(x["status"] == "awaiting_approved_demnas_tiles" for x in report),
        "missing_gpx_count": sum(x["status"] == "missing_gpx" for x in report),
        "error_count": sum(x["status"] == "calculation_error" for x in report),
        "routes": report,
        "catalog_modified": False,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog-root", type=Path, default=Path("."))
    parser.add_argument("--tiles-dir", type=Path)
    parser.add_argument("--output", type=Path, default=Path("demnas-batch-report.json"))
    args = parser.parse_args()
    report = build_report(args.catalog_root, args.tiles_dir)
    args.output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({
        key: report[key] for key in (
            "route_count", "calculated_count", "awaiting_tiles_count",
            "missing_gpx_count", "error_count", "catalog_modified"
        )
    }, indent=2))


if __name__ == "__main__":
    main()
