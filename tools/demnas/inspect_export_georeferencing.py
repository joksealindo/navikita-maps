#!/usr/bin/env python3
"""Inspect GeoTIFF georeferencing and sample GPX points without GDAL/Rasterio."""
from __future__ import print_function

import argparse
import json
import math
import xml.etree.ElementTree as ET

import numpy as np
import tifffile


def read_gpx(path):
    root = ET.parse(path).getroot()
    points = []
    for node in root.iter():
        if node.tag.rsplit("}", 1)[-1] == "trkpt":
            points.append((float(node.attrib["lon"]), float(node.attrib["lat"])))
    if len(points) < 2:
        raise ValueError("GPX harus memiliki minimal dua track point")
    return points


def tag_value(page, name, default=None):
    tag = page.tags.get(name)
    return tag.value if tag is not None else default


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--gpx", required=True)
    parser.add_argument("--tif", default="demnas-gpx-overview-export.tif")
    args = parser.parse_args()

    points = read_gpx(args.gpx)
    with tifffile.TiffFile(args.tif) as tif:
        page = tif.pages[0]
        scale = tag_value(page, "ModelPixelScaleTag")
        tie = tag_value(page, "ModelTiepointTag")
        keys = tag_value(page, "GeoKeyDirectoryTag")
        orientation = tag_value(page, "Orientation", 1)
        if not scale or not tie or len(tie) < 6:
            raise RuntimeError("GeoTIFF tidak memiliki PixelScale/TiePoint lengkap")

        sx, sy = float(scale[0]), float(scale[1])
        raster_i, raster_j, _, x0, y0, _ = [float(v) for v in tie[:6]]
        arr = page.asarray().astype("float64")
        finite = np.isfinite(arr)
        valid = finite & (arr >= -500) & (arr <= 9000)

        # Evaluate both common Y-axis conventions. This is diagnostic only:
        # the script does not choose a convention or calculate elevation gain.
        samples = []
        for lon, lat in points[::max(1, len(points)//10)]:
            col = int(round(raster_i + (lon - x0) / sx))
            row_north_up = int(round(raster_j + (y0 - lat) / sy))
            row_south_up = int(round(raster_j + (lat - y0) / sy))
            def value_at(row):
                if 0 <= row < arr.shape[0] and 0 <= col < arr.shape[1]:
                    v = float(arr[row, col])
                    return round(v, 3) if math.isfinite(v) and -500 <= v <= 9000 else None
                return None
            samples.append({
                "lon": round(lon, 7), "lat": round(lat, 7),
                "column": col,
                "row_if_north_up": row_north_up,
                "north_up_value_m": value_at(row_north_up),
                "row_if_south_up": row_south_up,
                "south_up_value_m": value_at(row_south_up),
            })

        report = {
            "file": args.tif,
            "shape_rows_cols": list(arr.shape),
            "dtype": str(page.dtype),
            "pixel_scale_degrees": [sx, sy],
            "tiepoint": list(tie[:6]),
            "orientation_tag": orientation,
            "geokey_directory": list(keys) if keys is not None else None,
            "valid_pixel_count": int(valid.sum()),
            "invalid_pixel_count": int(arr.size - valid.sum()),
            "valid_min_m": round(float(arr[valid].min()), 3) if valid.any() else None,
            "valid_max_m": round(float(arr[valid].max()), 3) if valid.any() else None,
            "sample_diagnostic": samples,
            "note": "Hanya diagnosis orientasi dan sampel; belum menghitung elevation gain."
        }
        print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
