#!/usr/bin/env python3
"""Development-only adapter for requesting a BIG DEMNAS Overview export.

This module automates GPX bounds -> BIG Category=2 catalog query -> locked
mosaic export -> GeoTIFF validation. It deliberately marks every result as
diagnostic_only: Overview has not passed point-by-point accuracy validation
against an authoritative local DEMNAS raster.
"""
from __future__ import print_function

import argparse
import hashlib
import shutil
import json
import math
import os
import ssl
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

import certifi
import numpy as np
import tifffile

SERVICE = (
    "https://geoservices.big.go.id/raster/rest/services/"
    "DEMNAS/DEM_Indonesia/ImageServer"
)
PIXEL_SIZE_DEG = 7.498500299940011e-5
USER_AGENT = "NAVIKITA-DEMNAS-Overview-Adapter/0.1"
MIN_ELEVATION_M = -500.0
MAX_ELEVATION_M = 9000.0


def _context():
    return ssl.create_default_context(cafile=certifi.where())


def _json_request(url, params, timeout=90):
    query = urllib.parse.urlencode(params)
    request = urllib.request.Request(
        url + "?" + query, headers={"User-Agent": USER_AGENT}
    )
    with urllib.request.urlopen(request, timeout=timeout, context=_context()) as response:
        payload = json.loads(response.read().decode("utf-8"))
    if "error" in payload:
        raise RuntimeError("BIG REST error: %s" % payload["error"])
    return payload


def _download(url, path, timeout=180):
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout, context=_context()) as response:
        data = response.read()
    if len(data) < 8:
        raise RuntimeError("BIG export returned an empty/short file")
    with open(path, "wb") as output:
        output.write(data)
    return len(data)


def read_gpx_bounds(path, margin_pixels=3):
    root = ET.parse(path).getroot()
    coords = []
    for node in root.iter():
        if node.tag.rsplit("}", 1)[-1] == "trkpt":
            coords.append((float(node.attrib["lon"]), float(node.attrib["lat"])))
    if len(coords) < 2:
        raise ValueError("GPX must contain at least two track points")
    margin = PIXEL_SIZE_DEG * margin_pixels
    return (
        min(x for x, _ in coords) - margin,
        min(y for _, y in coords) - margin,
        max(x for x, _ in coords) + margin,
        max(y for _, y in coords) + margin,
    ), len(coords)


def query_overview_items(bbox):
    xmin, ymin, xmax, ymax = bbox
    geometry = {
        "xmin": xmin, "ymin": ymin, "xmax": xmax, "ymax": ymax,
        "spatialReference": {"wkid": 4326},
    }
    result = _json_request(SERVICE + "/query", {
        "where": "Category=2",
        "geometry": json.dumps(geometry, separators=(",", ":")),
        "geometryType": "esriGeometryEnvelope",
        "spatialRel": "esriSpatialRelIntersects",
        "inSR": "4326",
        "outFields": "OBJECTID,Name,Category",
        "returnGeometry": "false",
        "returnIdsOnly": "false",
        "f": "json",
    })
    items = [f.get("attributes", {}) for f in result.get("features", [])]
    if not items:
        raise RuntimeError("BIG returned no Category=2 Overview raster for GPX bounds")
    if any("OBJECTID" not in item for item in items):
        raise RuntimeError("BIG catalog result is missing OBJECTID")
    return items


def export_locked_overview(bbox, items, output_path):
    xmin, ymin, xmax, ymax = bbox
    ids = [item["OBJECTID"] for item in items]
    width = max(1, int(math.ceil((xmax - xmin) / PIXEL_SIZE_DEG)))
    height = max(1, int(math.ceil((ymax - ymin) / PIXEL_SIZE_DEG)))
    if width > 15000 or height > 4100:
        raise RuntimeError("Requested export exceeds the configured safety dimensions")
    mosaic = {"mosaicMethod": "esriMosaicLockRaster", "lockRasterIds": ids}
    result = _json_request(SERVICE + "/exportImage", {
        "mosaicRule": json.dumps(mosaic, separators=(",", ":")),
        "bbox": "%s,%s,%s,%s" % (xmin, ymin, xmax, ymax),
        "bboxSR": "4326",
        "imageSR": "4326",
        "size": "%s,%s" % (width, height),
        "format": "tiff",
        "pixelType": "F32",
        "interpolation": "RSP_NearestNeighbor",
        "f": "json",
    })
    href = result.get("href")
    if not href:
        raise RuntimeError("BIG exportImage did not return href: %s" % result)
    size = _download(href, output_path)
    return size, width, height


def inspect_export(path):
    with tifffile.TiffFile(path) as tif:
        page = tif.pages[0]
        scale = page.tags.get("ModelPixelScaleTag")
        tie = page.tags.get("ModelTiepointTag")
        geokeys = page.tags.get("GeoKeyDirectoryTag")
        if scale is None or tie is None or len(tie.value) < 6:
            raise RuntimeError("Export is missing required GeoTIFF georeferencing")
        arr = page.asarray().astype("float64")
        valid = np.isfinite(arr) & (arr >= MIN_ELEVATION_M) & (arr <= MAX_ELEVATION_M)
        if not valid.any():
            raise RuntimeError("Export contains no plausible elevation pixels")
        return {
            "shape_rows_cols": list(arr.shape),
            "dtype": str(page.dtype),
            "pixel_scale": list(scale.value),
            "tiepoint": list(tie.value[:6]),
            "geokey_directory_present": geokeys is not None,
            "valid_pixel_count": int(valid.sum()),
            "invalid_pixel_count": int(arr.size - valid.sum()),
            "elevation_min_m": round(float(arr[valid].min()), 3),
            "elevation_max_m": round(float(arr[valid].max()), 3),
        }


def _sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def export_for_gpx(gpx_path, output_path, cache_dir=None):
    bbox, track_points = read_gpx_bounds(gpx_path)
    items = query_overview_items(bbox)
    # Cache is scoped to exact bounds and locked BIG catalog IDs.
    fingerprint = {
        "service": SERVICE, "category": 2,
        "bbox_wgs84": [round(v, 10) for v in bbox],
        "locked_objectids": sorted(int(item["OBJECTID"]) for item in items),
    }
    cache_key = hashlib.sha256(
        json.dumps(fingerprint, sort_keys=True).encode("utf-8")
    ).hexdigest()
    cache_hit = False
    if cache_dir:
        os.makedirs(cache_dir, exist_ok=True)
        cached_path = os.path.join(cache_dir, cache_key + ".tif")
        if os.path.isfile(cached_path):
            try:
                inspect_export(cached_path)
                shutil.copyfile(cached_path, output_path)
                cache_hit = True
            except Exception:
                try:
                    os.remove(cached_path)
                except OSError:
                    pass
        if not cache_hit:
            export_locked_overview(bbox, items, output_path)
            inspect_export(output_path)
            shutil.copyfile(output_path, cached_path)
    else:
        export_locked_overview(bbox, items, output_path)
    raster = inspect_export(output_path)
    size = os.path.getsize(output_path)
    width, height = raster["shape_rows_cols"][1], raster["shape_rows_cols"][0]
    return {
        "status": "diagnostic_only",
        "production_approved": False,
        "service": SERVICE,
        "category": 2,
        "category_name": "Overview",
        "gpx": os.path.abspath(gpx_path),
        "gpx_track_point_count": track_points,
        "bbox_wgs84": list(bbox),
        "catalog_items": items,
        "export": os.path.abspath(output_path),
        "export_size_bytes": size,
        "export_dimensions": [width, height],
        "sha256": _sha256_file(output_path),
        "cache_enabled": bool(cache_dir),
        "cache_hit": cache_hit,
        "cache_key": cache_key,
        "raster_inspection": raster,
        "decision_note": (
            "BIG Overview export is automated and structurally validated. "
            "It remains diagnostic-only until elevation accuracy is directly "
            "validated against an authoritative DEMNAS reference."
        ),
    }

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--gpx", required=True)
    parser.add_argument("--output", default="demnas-overview-auto.tif")
    parser.add_argument("--cache-dir", default=".demnas-cache")
    args = parser.parse_args()
    print(json.dumps(export_for_gpx(args.gpx, args.output, args.cache_dir), indent=2))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("ERROR: %s" % exc, file=sys.stderr)
        sys.exit(1)
