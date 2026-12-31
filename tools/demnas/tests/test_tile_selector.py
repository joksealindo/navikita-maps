from pathlib import Path

import numpy as np
import rasterio
from rasterio.transform import from_origin

from tile_selector import sample_tiles


def write_tile(path: Path, west: float, north: float, value: float):
    data = np.full((4, 4), value, dtype=np.float32)
    data[0, 0] = -9999.0
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        height=4,
        width=4,
        count=1,
        dtype="float32",
        crs="EPSG:4326",
        transform=from_origin(west, north, 0.01, 0.01),
        nodata=-9999.0,
    ) as dst:
        dst.write(data, 1)


def test_samples_from_both_adjacent_tiles(tmp_path):
    west = tmp_path / "west.tif"
    east = tmp_path / "east.tif"
    write_tile(west, 110.0, -7.0, 500.0)
    write_tile(east, 110.04, -7.0, 700.0)

    values, sources = sample_tiles(
        [(110.02, -7.02), (110.06, -7.02)],
        [east, west],
    )

    assert np.allclose(values, [500.0, 700.0])
    assert sources == ["west.tif", "east.tif"]


def test_nodata_in_first_tile_falls_through_to_second(tmp_path):
    # Both tiles cover this point. The lexically first tile has NoData there.
    a = tmp_path / "a.tif"
    b = tmp_path / "b.tif"
    write_tile(a, 110.0, -7.0, 500.0)
    write_tile(b, 110.0, -7.0, 700.0)

    values, sources = sample_tiles([(110.005, -7.005)], [a, b])

    assert values[0] == 700.0
    assert sources[0] == "b.tif"


def test_uncovered_coordinate_stays_nan(tmp_path):
    tile = tmp_path / "only.tif"
    write_tile(tile, 110.0, -7.0, 500.0)

    values, sources = sample_tiles([(111.0, -8.0)], [tile])

    assert np.isnan(values[0])
    assert sources[0] is None
