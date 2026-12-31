#!/usr/bin/env python3
"""Compute NAVIKITA route elevation gain from a local DEMNAS GeoTIFF.

The raster must cover the complete GPX route. Coordinates are interpreted as
WGS84 longitude/latitude because DEMNAS GeoTIFFs may lack embedded CRS metadata.
NoData samples remain gaps and are never bridged when calculating gain.
"""
from __future__ import annotations

import argparse
import json
import math
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import rasterio
from pyproj import Geod

GEOD = Geod(ellps="WGS84")


def read_track(path: Path) -> list[tuple[float, float]]:
    root = ET.parse(path).getroot()
    points = []
    for node in root.iter():
        if node.tag.rsplit("}", 1)[-1] == "trkpt":
            points.append((float(node.attrib["lat"]), float(node.attrib["lon"])))
    if len(points) < 2:
        raise ValueError("GPX must contain at least two track points")
    return points


def resample_track(points: list[tuple[float, float]], interval_m: float):
    segments, cumulative = [], [0.0]
    for a, b in zip(points, points[1:]):
        azimuth, _, length = GEOD.inv(a[1], a[0], b[1], b[0])
        segments.append((a, azimuth, length))
        cumulative.append(cumulative[-1] + length)
    total = cumulative[-1]
    distances = np.arange(0.0, total, interval_m)
    if not len(distances) or total - distances[-1] > 1e-6:
        distances = np.append(distances, total)
    coords, idx = [], 0
    for distance in distances:
        while idx < len(segments) - 1 and distance > cumulative[idx + 1]:
            idx += 1
        start, azimuth, _ = segments[idx]
        lon, lat, _ = GEOD.fwd(start[1], start[0], azimuth,
                               distance - cumulative[idx])
        coords.append((lon, lat))
    return distances, coords, total


def distance_median(values: np.ndarray, distances: np.ndarray,
                    window_m: float) -> np.ndarray:
    half = window_m / 2.0
    result = np.full(values.shape, np.nan, dtype=float)
    for i, center in enumerate(distances):
        # Keep the center invalid if the DEM sample itself is NoData.
        if not np.isfinite(values[i]):
            continue
        mask = (np.abs(distances - center) <= half + 1e-9) & np.isfinite(values)
        if mask.any():
            result[i] = float(np.median(values[mask]))
    return result


def calculate(gpx: Path, raster: Path, interval_m=10.0,
              median_window_m=50.0, threshold_m=1.0):
    points = read_track(gpx)
    distances, coords, total = resample_track(points, interval_m)
    with rasterio.open(raster) as ds:
        if ds.crs is not None:
            # This implementation samples WGS84 lon/lat coordinates.
            if ds.crs.to_epsg() != 4326:
                raise ValueError(f"Raster CRS is {ds.crs}; expected EPSG:4326")
        bounds = ds.bounds
        outside = [(x, y) for x, y in coords
                   if not (bounds.left <= x <= bounds.right and
                           bounds.bottom <= y <= bounds.top)]
        if outside:
            raise ValueError(f"{len(outside)} route samples fall outside raster coverage")
        raw = np.array([sample[0] for sample in ds.sample(coords)], dtype=float)
        if ds.nodata is not None:
            raw[np.isclose(raw, ds.nodata, equal_nan=True)] = np.nan
    raw[~np.isfinite(raw)] = np.nan
    filtered = distance_median(raw, distances, median_window_m)

    gain = loss = 0.0
    valid_pairs = 0
    for i in range(1, len(filtered)):
        # Adjacent resampled points only: a NoData gap is never bridged.
        if not (np.isfinite(filtered[i - 1]) and np.isfinite(filtered[i])):
            continue
        change = filtered[i] - filtered[i - 1]
        if change >= threshold_m:
            gain += change
        elif change <= -threshold_m:
            loss -= change
        valid_pairs += 1

    return {
        "elevation_gain_m": round(gain, 2),
        "elevation_loss_m": round(loss, 2),
        "distance_km": round(total / 1000.0, 3),
        "sample_interval_m": interval_m,
        "median_window_m": median_window_m,
        "change_threshold_m": threshold_m,
        "sample_count": int(len(distances)),
        "valid_sample_count": int(np.isfinite(raw).sum()),
        "valid_adjacent_pairs": valid_pairs,
        "elevation_min_m": round(float(np.nanmin(filtered)), 2)
            if np.isfinite(filtered).any() else None,
        "elevation_max_m": round(float(np.nanmax(filtered)), 2)
            if np.isfinite(filtered).any() else None,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--gpx", required=True, type=Path)
    parser.add_argument("--raster", required=True, type=Path)
    parser.add_argument("--interval", type=float, default=10.0)
    parser.add_argument("--median-window", type=float, default=50.0)
    parser.add_argument("--threshold", type=float, default=1.0)
    args = parser.parse_args()
    print(json.dumps(calculate(args.gpx, args.raster, args.interval,
                               args.median_window, args.threshold), indent=2))


if __name__ == "__main__":
    main()
