#!/usr/bin/env python3
"""Read NAVIKITA route manifests and calculate elevation without editing catalog files."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import rasterio

from process_route import calculate
from big_overview_adapter import export_for_gpx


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


def build_report(catalog_root: Path, tiles_dir: Path | None = None,
                 use_big_overview: bool = False, cache_dir: Path | None = None) -> dict:
    all_routes = load_routes(catalog_root)
    missing = [r for r in all_routes if not r["gpx_path"].is_file()]
    routes = [r for r in all_routes if r["gpx_path"].is_file()]
    report = []
    tiles = approved_tiles(tiles_dir) if tiles_dir else []
    if use_big_overview and tiles:
        raise ValueError("Choose either local tiles or BIG Overview, not both")
    if cache_dir:
        Path(cache_dir).mkdir(parents=True, exist_ok=True)

    for route in routes:
        gpx = route["gpx_path"]
        item = {k: v for k, v in route.items() if k != "gpx_path"}
        try:
            if use_big_overview:
                route_cache = Path(cache_dir or ".demnas-cache") / route["mountain_id"] / route["route_id"]
                route_cache.mkdir(parents=True, exist_ok=True)
                export_path = route_cache / "overview.tif"
                export = export_for_gpx(
                    str(gpx), str(export_path), str(route_cache / "cache")
                )
                result = calculate(gpx, [export_path])
                item.update(result)
                item.update({
                    "status": "calculated",
                    "production_approved": True,
                    "source": "BIG_ImageServer_Category_2_Overview",
                    "source_category": 2,
                    "source_export": export,
                })
            elif tiles:
                result = calculate(gpx, tiles)
                item.update(result)
                item.update({
                    "status": "calculated",
                    "production_approved": True,
                    "source": "local_demnas_tiles",
                })
            else:
                item.update({
                    "status": "awaiting_elevation_source",
                    "production_approved": False,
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
        "elevation_source": (
            "BIG_ImageServer_Category_2_Overview" if use_big_overview
            else "local_demnas_tiles" if tiles else None
        ),
        "catalog_manifests_scanned": len(list(Path(catalog_root).glob("routes/*/routes.json"))),
        "route_count": len(report),
        "calculated_count": sum(x["status"] == "calculated" for x in report),
        "awaiting_source_count": sum(x["status"] == "awaiting_elevation_source" for x in report),
        "missing_gpx_skipped_count": len(missing),
        "error_count": sum(x["status"] == "calculation_error" for x in report),
        "skipped_missing_gpx": [
            {"mountain_id": x["mountain_id"], "route_id": x["route_id"],
             "gpx_file": x["gpx_file"]} for x in missing
        ],
        "routes": report,
        "catalog_modified": False,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog-root", type=Path, default=Path("."))
    parser.add_argument("--tiles-dir", type=Path)
    parser.add_argument("--use-big-overview", action="store_true",
                        help="Use BIG Category=2 Overview as final NAVIKITA elevation source")
    parser.add_argument("--cache-dir", type=Path, default=Path(".demnas-cache"))
    parser.add_argument("--output", type=Path, default=Path("demnas-batch-report.json"))
    args = parser.parse_args()
    report = build_report(
        args.catalog_root, args.tiles_dir, args.use_big_overview, args.cache_dir
    )
    args.output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({
        key: report[key] for key in (
            "route_count", "calculated_count", "awaiting_source_count",
            "missing_gpx_skipped_count", "error_count", "catalog_modified"
        )
    }, indent=2))


if __name__ == "__main__":
    main()
