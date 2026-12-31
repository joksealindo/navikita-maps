"""Select and sample local DEMNAS GeoTIFF tiles for a route.

Tiles are discovered from a directory. Samples outside the plausible terrain
elevation range are treated as invalid (BIG ImageServer can return +/-1.13e38
sentinels even when GeoTIFF NoData metadata is absent). Uncovered/invalid
samples remain NaN and must never be bridged when calculating gain.
"""
from __future__ import annotations

from pathlib import Path
import numpy as np
import rasterio

# Broad safety bounds for Indonesian terrain elevations, in metres.
MIN_VALID_ELEVATION_M = -500.0
MAX_VALID_ELEVATION_M = 9000.0


def sample_tiles(coords: list[tuple[float, float]],
                 raster_paths: list[Path]) -> tuple[np.ndarray, list[str | None]]:
    """Sample (longitude, latitude) coordinates from DEMNAS GeoTIFF tiles."""
    paths = sorted((Path(p) for p in raster_paths), key=lambda p: p.name)
    if not paths:
        raise ValueError("No DEMNAS GeoTIFF tiles were supplied")

    values = np.full(len(coords), np.nan, dtype=float)
    sources: list[str | None] = [None] * len(coords)

    for path in paths:
        with rasterio.open(path) as ds:
            if ds.crs is not None and ds.crs.to_epsg() != 4326:
                raise ValueError(f"{path.name}: expected EPSG:4326, got {ds.crs}")
            left, bottom, right, top = ds.bounds
            pending = [
                i for i, (lon, lat) in enumerate(coords)
                if not np.isfinite(values[i])
                and left <= lon <= right and bottom <= lat <= top
            ]
            if not pending:
                continue

            sampled = np.asarray(
                [item[0] for item in ds.sample([coords[i] for i in pending])],
                dtype=float,
            )
            if ds.nodata is not None:
                sampled[np.isclose(sampled, ds.nodata, equal_nan=True)] = np.nan

            # Reject non-finite values and common finite NoData sentinels.
            valid = (
                np.isfinite(sampled)
                & (sampled >= MIN_VALID_ELEVATION_M)
                & (sampled <= MAX_VALID_ELEVATION_M)
            )
            for i, value, is_valid in zip(pending, sampled, valid):
                if is_valid:
                    values[i] = value
                    sources[i] = path.name

    return values, sources


def discover_tiles(directory: Path) -> list[Path]:
    """Return GeoTIFF files in one directory (non-recursive)."""
    directory = Path(directory)
    return sorted(
        p for p in directory.iterdir()
        if p.is_file() and p.suffix.lower() in {".tif", ".tiff"}
    )
