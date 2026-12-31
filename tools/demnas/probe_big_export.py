#!/usr/bin/env python3
"""Diagnostic probe for BIG DEMNAS ImageServer export on a GPX bounding box.

This is an opt-in diagnostic. It does not upload data or modify Supabase.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

import numpy as np
import rasterio

SERVICE = (
    "https://geoservices.big.go.id/raster/rest/services/"
    "DEMNAS/DEM_Indonesia/ImageServer"
)
PIXEL_SIZE_DEG = 7.498500299940011e-5


def track_bounds(gpx: Path):
    root = ET.parse(gpx).getroot()
    coords = []
    for node in root.iter():
        if node.tag.rsplit("}", 1)[-1] == "trkpt":
            coords.append((float(node.attrib["lon"]), float(node.attrib["lat"])))
    if len(coords) < 2:
        raise ValueError("GPX must contain at least two track points")
    xs, ys = zip(*coords)
    # A small margin protects samples near the route boundary.
    margin = PIXEL_SIZE_DEG * 3
    return (
        min(xs) - margin, min(ys) - margin,
        max(xs) + margin, max(ys) + margin,
    )


def request_json(url: str, params: dict):
    query = urllib.parse.urlencode(params)
    req = urllib.request.Request(
        f"{url}?{query}",
        headers={"User-Agent": "NAVIKITA-DEMNAS-diagnostic/1.0"},
    )
    with urllib.request.urlopen(req, timeout=90) as response:
        return json.loads(response.read().decode("utf-8"))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--gpx", required=True, type=Path)
    parser.add_argument("--output", type=Path, default=Path("demnas-gpx-export.tif"))
    args = parser.parse_args()

    xmin, ymin, xmax, ymax = track_bounds(args.gpx)
    geometry = {
        "xmin": xmin, "ymin": ymin, "xmax": xmax, "ymax": ymax,
        "spatialReference": {"wkid": 4326},
    }

    # First ask the ImageServer catalog which Primary rasters intersect the route.
    catalog = request_json(
        f"{SERVICE}/query",
        {
            "where": "Category=1",
            "geometry": json.dumps(geometry, separators=(",", ":")),
            "geometryType": "esriGeometryEnvelope",
            "spatialRel": "esriSpatialRelIntersects",
            "inSR": "4326",
            "outFields": "OBJECTID,Name,Category",
            "returnGeometry": "false",
            "f": "json",
        },
    )
    if "error" in catalog:
        raise RuntimeError(f"BIG catalog query failed: {catalog['error']}")
    features = catalog.get("features", [])
    if not features:
        raise RuntimeError(
            "BIG catalog query returned no Category=1 rasters for this GPX bbox"
        )

    width = max(1, math.ceil((xmax - xmin) / PIXEL_SIZE_DEG))
    height = max(1, math.ceil((ymax - ymin) / PIXEL_SIZE_DEG))
    if width > 15000 or height > 4100:
        raise RuntimeError(f"Requested image exceeds BIG limits: {width}x{height}")

    mosaic_rule = {
        "mosaicMethod": "esriMosaicLockRaster",
        "lockRasterIds": [
            feature["attributes"]["OBJECTID"] for feature in features
        ],
    }
    exported = request_json(
        f"{SERVICE}/exportImage",
        {
            "mosaicRule": json.dumps(mosaic_rule, separators=(",", ":")),
            "bbox": f"{xmin},{ymin},{xmax},{ymax}",
            "bboxSR": "4326",
            "imageSR": "4326",
            "size": f"{width},{height}",
            "format": "tiff",
            "pixelType": "F32",
            "interpolation": "RSP_NearestNeighbor",
            "f": "json",
        },
    )
    if "error" in exported:
        raise RuntimeError(f"BIG exportImage failed: {exported['error']}")
    href = exported.get("href")
    if not href:
        raise RuntimeError(f"BIG exportImage returned no href: {exported}")

    req = urllib.request.Request(
        href, headers={"User-Agent": "NAVIKITA-DEMNAS-diagnostic/1.0"}
    )
    with urllib.request.urlopen(req, timeout=180) as response:
        args.output.write_bytes(response.read())

    with rasterio.open(args.output) as ds:
        if ds.count != 1:
            raise RuntimeError(f"Expected one raster band, got {ds.count}")
        data = ds.read(1, masked=True).astype("float64")
        values = data.compressed()
        plausible = values[
            np.isfinite(values) & (values >= -500) & (values <= 9000)
        ]
        if not len(plausible):
            raise RuntimeError(
                "Export contains no plausible elevation values; reject this result"
            )
        report = {
            "gpx": str(args.gpx),
            "bbox_wgs84": [xmin, ymin, xmax, ymax],
            "catalog_primary_items": [
                feature.get("attributes", {}) for feature in features
            ],
            "export_file": str(args.output),
            "raster_crs": str(ds.crs),
            "raster_size": [ds.width, ds.height],
            "pixel_type": str(ds.dtypes[0]),
            "nodata": ds.nodata,
            "valid_elevation_pixels": int(len(plausible)),
            "elevation_min_m": round(float(plausible.min()), 3),
            "elevation_max_m": round(float(plausible.max()), 3),
        }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
