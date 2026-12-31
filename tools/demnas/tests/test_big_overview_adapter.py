import json
import os
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import tifffile

import big_overview_adapter as adapter


class BigOverviewAdapterTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.gpx = os.path.join(self.temp.name, "route.gpx")
        with open(self.gpx, "w") as stream:
            stream.write(
                '<?xml version="1.0"?><gpx><trk><trkseg>'
                '<trkpt lat="-7.40" lon="110.40"/>'
                '<trkpt lat="-7.41" lon="110.42"/>'
                '</trkseg></trk></gpx>'
            )

    def test_gpx_bounds_include_margin_and_count_points(self):
        bounds, count = adapter.read_gpx_bounds(self.gpx)
        self.assertEqual(count, 2)
        self.assertLess(bounds[0], 110.40)
        self.assertGreater(bounds[2], 110.42)
        self.assertLess(bounds[1], -7.41)
        self.assertGreater(bounds[3], -7.40)

    @patch.object(adapter, "_json_request")
    def test_catalog_query_uses_overview_category(self, request):
        request.return_value = {
            "features": [
                {"attributes": {"OBJECTID": 5068, "Name": "overview.tif", "Category": 2}}
            ]
        }
        items = adapter.query_overview_items((110.3, -7.5, 110.5, -7.3))
        self.assertEqual(items[0]["OBJECTID"], 5068)
        args = request.call_args
        self.assertEqual(args.args[0], adapter.SERVICE + "/query")
        self.assertEqual(args.args[1]["where"], "Category=2")

    @patch.object(adapter, "_json_request")
    def test_catalog_query_rejects_empty_result(self, request):
        request.return_value = {"features": []}
        with self.assertRaisesRegex(RuntimeError, "no Category=2"):
            adapter.query_overview_items((110.3, -7.5, 110.5, -7.3))

    def test_inspector_rejects_sentinel_only_raster(self):
        path = os.path.join(self.temp.name, "sentinel.tif")
        data = np.full((4, 5), 1.1342744887950926e38, dtype=np.float32)
        tifffile.imwrite(
            path,
            data,
            extratags=[
                (33550, "d", 3, (0.0001, 0.0001, 0.0), False),
                (33922, "d", 6, (0.0, 0.0, 0.0, 110.0, -7.0, 0.0), False),
                (34735, "H", 8, (1, 1, 0, 1, 1024, 0, 1, 2), False),
            ],
        )
        with self.assertRaisesRegex(RuntimeError, "no plausible elevation"):
            adapter.inspect_export(path)


if __name__ == "__main__":
    unittest.main()
