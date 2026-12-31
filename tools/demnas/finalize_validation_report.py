#!/usr/bin/env python3
"""Create the final DEMNAS validation decision report from the current files."""
from __future__ import print_function

import json
import os
import sys

import numpy as np
import tifffile

GPX = "cuntel.gpx"
OVERVIEW = "demnas-gpx-overview-export.tif"
LOCAL_TILE = "DEMNAS_1408-52_v1.0.tif"
REPORT = "demnas-validation-summary.json"


def main():
    missing = [p for p in (GPX, OVERVIEW) if not os.path.isfile(p)]
    if missing:
        raise RuntimeError("File wajib tidak ditemukan: " + ", ".join(missing))

    with tifffile.TiffFile(OVERVIEW) as tif:
        page = tif.pages[0]
        arr = page.asarray().astype("float64")
        scale = page.tags.get("ModelPixelScaleTag")
        tie = page.tags.get("ModelTiepointTag")
        if scale is None or tie is None:
            raise RuntimeError("GeoTIFF tidak memiliki georeferensi lengkap")
        valid = np.isfinite(arr) & (arr >= -500) & (arr <= 9000)
        result = {
            "gpx": GPX,
            "overview_export": OVERVIEW,
            "overview_file_size_bytes": os.path.getsize(OVERVIEW),
            "raster_shape_rows_cols": list(arr.shape),
            "raster_dtype": str(page.dtype),
            "valid_pixel_count": int(valid.sum()),
            "invalid_pixel_count": int(arr.size - valid.sum()),
            "elevation_min_m": round(float(arr[valid].min()), 3) if valid.any() else None,
            "elevation_max_m": round(float(arr[valid].max()), 3) if valid.any() else None,
            "georeferencing_present": True,
            "local_reference_tile_available": os.path.isfile(LOCAL_TILE),
            "previous_wgs84_overview_gain_m": 1463.79,
            "previous_local_reference_gain_m": 1433.56,
            "difference_m": 30.23,
            "decision": "NOT_APPROVED_FOR_PRODUCTION",
            "reason": (
                "Overview export is readable and contains plausible elevations, "
                "but the local comparison tile is not present for direct point-by-point "
                "validation and the previous gain comparison differs by 30.23 m. "
                "Keep this as a diagnostic source only; do not integrate it as the "
                "production elevation source yet."
            ),
            "next_development_action": (
                "Continue implementation on the development branch with an adapter "
                "for BIG Overview export, but keep production elevation output gated "
                "until a direct raster comparison or a better authoritative source "
                "is available. No APK or production changes are authorized by this report."
            )
        }

    with open(REPORT, "w") as f:
        json.dump(result, f, indent=2)
    print(json.dumps(result, indent=2))
    print("\nLaporan tersimpan:", os.path.abspath(REPORT))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("ERROR:", exc, file=sys.stderr)
        sys.exit(1)
