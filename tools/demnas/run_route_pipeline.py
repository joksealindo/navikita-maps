#!/usr/bin/env python3
"""Safe orchestration entry point for NAVIKITA DEMNAS route processing.

The BIG Overview source is currently diagnostic-only. This command can
automatically fetch and validate an Overview export, but it will not report
its elevation gain as a production result. Approved local DEMNAS GeoTIFF
tiles can still be processed using the agreed NAVIKITA calculation method.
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
        description="Process route elevation with approved local DEMNAS tiles."
    )
    parser.add_argument("--gpx", required=True, type=Path)
    parser.add_argument("--tiles-dir", type=Path,
                        help="Folder containing approved local DEMNAS GeoTIFF tiles")
    parser.add_argument("--try-big-overview", action="store_true",
                        help="Fetch a diagnostic Overview export if local tiles are absent")
    parser.add_argument("--cache-dir", type=Path, default=Path(".demnas-cache"))
    args = parser.parse_args()

    tiles = discover_tiles(args.tiles_dir) if args.tiles_dir else []
    if tiles:
        result = calculate(args.gpx, tiles)
        result.update({
            "source": "approved_local_demnas_tiles",
            "production_approved": True,
        })
        print(json.dumps(result, indent=2))
        return

    if args.try_big_overview:
        output = args.cache_dir / "overview-route-export.tif"
        args.cache_dir.mkdir(parents=True, exist_ok=True)
        diagnostic = export_for_gpx(args.gpx, str(output), str(args.cache_dir / "cache"))
        print(json.dumps({
            "status": "diagnostic_only",
            "production_approved": False,
            "message": (
                "BIG Overview export succeeded or was loaded from cache, but "
                "this source is not approved for production elevation gain. "
                "No production gain value has been emitted."
            ),
            "big_overview": diagnostic,
        }, indent=2))
        return

    raise SystemExit(
        "No approved local DEMNAS tiles found. Supply --tiles-dir or use "
        "--try-big-overview for diagnostic-only export."
    )


if __name__ == "__main__":
    main()
