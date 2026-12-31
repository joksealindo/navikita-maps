#!/usr/bin/env python3
"""Compute a diagnostic elevation gain from BIG's exported GeoTIFF.

Uses only Python standard library, NumPy, and tifffile. Sampling: 10 m;
distance-window median: 50 m; change threshold: 1 m. This is a diagnostic
comparison, not yet the production NAVIKITA processor.
"""
from __future__ import print_function

import argparse
import json
import math
import xml.etree.ElementTree as ET

import numpy as np
import tifffile

EARTH_RADIUS_M = 6371008.8
INTERVAL_M = 10.0
MEDIAN_WINDOW_M = 50.0
THRESHOLD_M = 1.0


def read_track(path):
    root = ET.parse(path).getroot()
    points = []
    for node in root.iter():
        if node.tag.rsplit("}", 1)[-1] == "trkpt":
            points.append((float(node.attrib["lat"]), float(node.attrib["lon"])))
    if len(points) < 2:
        raise ValueError("GPX harus memiliki minimal dua track point")
    return points


def haversine(a, b):
    lat1, lon1 = map(math.radians, a)
    lat2, lon2 = map(math.radians, b)
    dlat, dlon = lat2 - lat1, lon2 - lon1
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(min(1.0, math.sqrt(h)))


def resample(points):
    segments = []
    cumulative = [0.0]
    for a, b in zip(points, points[1:]):
        length = haversine(a, b)
        segments.append((a, b, length))
        cumulative.append(cumulative[-1] + length)
    total = cumulative[-1]
    distances = list(np.arange(0.0, total, INTERVAL_M))
    if not distances or total - distances[-1] > 1e-6:
        distances.append(total)

    coords = []
    idx = 0
    for distance in distances:
        while idx < len(segments) - 1 and distance > cumulative[idx + 1]:
            idx += 1
        a, b, length = segments[idx]
        fraction = 0.0 if length == 0 else (distance - cumulative[idx]) / length
        lat = a[0] + (b[0] - a[0]) * fraction
        lon = a[1] + (b[1] - a[1]) * fraction
        coords.append((lon, lat))
    return np.asarray(distances, dtype=float), coords, total


def get_tag(page, name):
    tag = page.tags.get(name)
    return tag.value if tag is not None else None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--gpx", required=True)
    parser.add_argument("--tif", default="demnas-gpx-overview-export.tif")
    args = parser.parse_args()

    points = read_track(args.gpx)
    distances, coords, total = resample(points)

    with tifffile.TiffFile(args.tif) as tif:
        page = tif.pages[0]
        scale = get_tag(page, "ModelPixelScaleTag")
        tie = get_tag(page, "ModelTiepointTag")
        if not scale or not tie or len(tie) < 6:
            raise RuntimeError("GeoTIFF tidak memiliki georeferensi lengkap")
        sx, sy = float(scale[0]), float(scale[1])
        raster_i, raster_j, _, x0, y0, _ = [float(v) for v in tie[:6]]
        arr = page.asarray().astype("float64")

    raw = np.full(len(coords), np.nan, dtype=float)
    for i, (lon, lat) in enumerate(coords):
        col = int(round(raster_i + (lon - x0) / sx))
        row = int(round(raster_j + (y0 - lat) / sy))
        if 0 <= row < arr.shape[0] and 0 <= col < arr.shape[1]:
            value = float(arr[row, col])
            if math.isfinite(value) and -500 <= value <= 9000:
                raw[i] = value

    filtered = np.full(raw.shape, np.nan, dtype=float)
    half = MEDIAN_WINDOW_M / 2.0
    for i, center in enumerate(distances):
        if not math.isfinite(raw[i]):
            continue
        mask = (np.abs(distances - center) <= half + 1e-9) & np.isfinite(raw)
        if mask.any():
            filtered[i] = float(np.median(raw[mask]))

    gain = loss = 0.0
    valid_pairs = 0
    for i in range(1, len(filtered)):
        if not (math.isfinite(filtered[i - 1]) and math.isfinite(filtered[i])):
            continue
        delta = filtered[i] - filtered[i - 1]
        if delta >= THRESHOLD_M:
            gain += delta
        elif delta <= -THRESHOLD_M:
            loss -= delta
        valid_pairs += 1

    report = {
        "source_tif": args.tif,
        "distance_km": round(total / 1000.0, 3),
        "sample_interval_m": INTERVAL_M,
        "median_window_m": MEDIAN_WINDOW_M,
        "threshold_m": THRESHOLD_M,
        "sample_count": int(len(raw)),
        "valid_samples": int(np.isfinite(raw).sum()),
        "coverage_percent": round(100.0 * np.isfinite(raw).sum() / len(raw), 2),
        "valid_adjacent_pairs": valid_pairs,
        "elevation_gain_m": round(gain, 2),
        "elevation_loss_m": round(loss, 2),
        "elevation_min_m": round(float(np.nanmin(filtered)), 2) if np.isfinite(filtered).any() else None,
        "elevation_max_m": round(float(np.nanmax(filtered)), 2) if np.isfinite(filtered).any() else None,
        "reference_local_gain_m": 1433.56,
        "difference_from_local_reference_m": round(gain - 1433.56, 2),
        "warning": "Diagnostic only: route interpolation uses spherical linear interpolation, not the production geodesic resampler. Do not use as production result."
    }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
