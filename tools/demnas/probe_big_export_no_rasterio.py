#!/usr/bin/env python3
"""Download a GPX-sized DEMNAS export from BIG without third-party packages.

This diagnostic checks the service response and TIFF signature only. It does
not calculate elevations or validate raster pixel values.
"""
from __future__ import print_function

import argparse
import json
import math
import ssl

import certifi
import os
import struct
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

SERVICE = (
    "https://geoservices.big.go.id/raster/rest/services/"
    "DEMNAS/DEM_Indonesia/ImageServer"
)
# Approximate DEMNAS grid spacing in degrees, used only to size the request.
PIXEL_SIZE_DEG = 7.498500299940011e-5
USER_AGENT = "NAVIKITA-DEMNAS-diagnostic/1.0"


def track_bounds(gpx_path):
    root = ET.parse(gpx_path).getroot()
    coords = []
    for node in root.iter():
        if node.tag.rsplit("}", 1)[-1] == "trkpt":
            coords.append((float(node.attrib["lon"]), float(node.attrib["lat"])))
    if len(coords) < 2:
        raise ValueError("GPX must contain at least two track points")
    xs = [p[0] for p in coords]
    ys = [p[1] for p in coords]
    margin = PIXEL_SIZE_DEG * 3
    return (min(xs) - margin, min(ys) - margin,
            max(xs) + margin, max(ys) + margin)


def request_json(url, params):
    query = urllib.parse.urlencode(params)
    req = urllib.request.Request(
        url + "?" + query, headers={"User-Agent": USER_AGENT}
    )
    context = ssl.create_default_context(cafile=certifi.where())
    with urllib.request.urlopen(req, timeout=90, context=context) as response:
        return json.loads(response.read().decode("utf-8"))


def download(url, output_path):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    context = ssl.create_default_context(cafile=certifi.where())
    with urllib.request.urlopen(req, timeout=180, context=context) as response:
        data = response.read()
    with open(output_path, "wb") as target:
        target.write(data)
    return len(data)


def check_tiff(path):
    with open(path, "rb") as source:
        header = source.read(8)
    if len(header) < 8:
        raise RuntimeError("Downloaded file is too small to be a TIFF")
    byte_order = header[:2]
    if byte_order == b"II":
        endian = "<"
    elif byte_order == b"MM":
        endian = ">"
    else:
        raise RuntimeError(
            "Download is not a TIFF (header starts with %r)" % header[:4]
        )
    magic = struct.unpack(endian + "H", header[2:4])[0]
    if magic not in (42, 43):
        raise RuntimeError("TIFF signature is invalid (magic=%s)" % magic)
    return {"byte_order": "little" if endian == "<" else "big",
            "tiff_magic": magic}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--gpx", required=True)
    parser.add_argument("--output", default="demnas-gpx-overview-export.tif")
    parser.add_argument("--category", type=int, choices=(1, 2), default=2,
                        help="BIG raster category: 1=Primary, 2=Overview (default: 2)")
    args = parser.parse_args()

    xmin, ymin, xmax, ymax = track_bounds(args.gpx)
    geometry = {
        "xmin": xmin, "ymin": ymin, "xmax": xmax, "ymax": ymax,
        "spatialReference": {"wkid": 4326},
    }

    category_name = "Primary" if args.category == 1 else "Overview"
    print("1/3 Mencari raster DEMNAS %s di katalog BIG..." % category_name)
    catalog = request_json(SERVICE + "/query", {
        "where": "Category=%s" % args.category,
        "geometry": json.dumps(geometry, separators=(",", ":")),
        "geometryType": "esriGeometryEnvelope",
        "spatialRel": "esriSpatialRelIntersects",
        "inSR": "4326",
        "outFields": "OBJECTID,Name,Category",
        "returnGeometry": "false",
        "f": "json",
    })
    if "error" in catalog:
        raise RuntimeError("BIG catalog query gagal: %s" % catalog["error"])
    features = catalog.get("features", [])
    if not features:
        raise RuntimeError(
            "Katalog BIG tidak mengembalikan raster Category=%s untuk area GPX." % args.category
        )

    ids = []
    items = []
    for feature in features:
        attrs = feature.get("attributes", {})
        if "OBJECTID" not in attrs:
            raise RuntimeError("Hasil katalog tidak memiliki OBJECTID: %s" % attrs)
        ids.append(attrs["OBJECTID"])
        items.append(attrs)

    width = max(1, int(math.ceil((xmax - xmin) / PIXEL_SIZE_DEG)))
    height = max(1, int(math.ceil((ymax - ymin) / PIXEL_SIZE_DEG)))
    if width > 15000 or height > 4100:
        raise RuntimeError("Ukuran ekspor melewati batas BIG: %sx%s" %
                           (width, height))

    print("Raster ditemukan: %s" % len(ids))
    print("2/3 Meminta ekspor GeoTIFF %sx%s..." % (width, height))
    mosaic_rule = {
        "mosaicMethod": "esriMosaicLockRaster",
        "lockRasterIds": ids,
    }
    exported = request_json(SERVICE + "/exportImage", {
        "mosaicRule": json.dumps(mosaic_rule, separators=(",", ":")),
        "bbox": "%s,%s,%s,%s" % (xmin, ymin, xmax, ymax),
        "bboxSR": "4326",
        "imageSR": "4326",
        "size": "%s,%s" % (width, height),
        "format": "tiff",
        "pixelType": "F32",
        "interpolation": "RSP_NearestNeighbor",
        "f": "json",
    })
    if "error" in exported:
        raise RuntimeError("BIG exportImage gagal: %s" % exported["error"])
    href = exported.get("href")
    if not href:
        raise RuntimeError("BIG tidak mengembalikan tautan unduhan: %s" % exported)

    print("3/3 Mengunduh dan memeriksa header TIFF...")
    byte_count = download(href, args.output)
    tiff_info = check_tiff(args.output)

    report = {
        "result": "downloaded_tiff_header_valid",
        "requested_category": args.category,
        "requested_category_name": category_name,
        "note": (
            "Header TIFF valid. Pixel elevation, NoData, CRS, dan hasil gain "
            "belum divalidasi karena script ini sengaja tanpa Rasterio/GDAL."
        ),
        "gpx": args.gpx,
        "bbox_wgs84": [xmin, ymin, xmax, ymax],
        "catalog_primary_items": items,
        "export_file": os.path.abspath(args.output),
        "file_size_bytes": byte_count,
        "tiff": tiff_info,
    }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("ERROR: %s" % exc, file=sys.stderr)
        sys.exit(1)
