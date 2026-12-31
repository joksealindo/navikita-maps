#!/usr/bin/env python3
"""NAVIKITA route elevation pipeline using BIG DEMNAS Overview exports.

The Overview source is accepted as NAVIKITA's operational elevation source by
project decision. Results retain source/resolution caveats for traceability.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from process_route import calculate
from tile_selector import discover_tiles
from big_overview_adapter import export_for_gpx


def main():
    parser = argparse.ArgumentParser(
        description="Process route elevation using DEMNAS tiles or BIG Overview."
    )
    parser.add_argument("--gpx", required=True, type=Path)
    parser.add_argument("--tiles-dir", type=Path,
                        help="Folder containing local DEMNAS GeoTIFF tiles")
    parser.add_argument("--try-big-overview", action="store_true",
                        help="Use BIG Category=2 Overview as the final NAVIKITA source")
    parser.add_argument("--cache-dir", type=Path, default=Path(".demnas-cache"))
    args = parser.parse_args()

    tiles = discover_tiles(args.tiles_dir) if args.tiles_dir else []
    if tiles:
        result = calculate(args.gpx, tiles)
        result.update({
            "source": "local_demnas_geotiff",
            "production_approved": True,
        })
        print(json.dumps(result, indent=2))
        return

    if args.try_big_overview:
        output = args.cache_dir / "overview-route-export.tif"
        args.cache_dir.mkdir(parents=True, exist_ok=True)
        export = export_for_gpx(
            args.gpx, str(output), str(args.cache_dir / "cache")
        )
        result = calculate(args.gpx, [output])
        result.update({
            "source": "BIG_ImageServer_Category_2_Overview",
            "source_category": 2,
            "production_approved": True,
            "source_decision": "Accepted as final NAVIKITA elevation source",
            "source_resolution_caveat": (
                "Overview is coarser than the detailed local raster; route "
                "elevation may differ from local reference values."
            ),
            "source_export": export,
        })
        print(json.dumps(result, indent=2))
        return

    raise SystemExit(
        "No DEMNAS tiles found. Supply --tiles-dir or --try-big-overview."
    )


if __name__ == "__main__":
    main()
