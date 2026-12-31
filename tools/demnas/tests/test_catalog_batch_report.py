import json
import tempfile
import unittest
from pathlib import Path

from catalog_batch_report import build_report, load_routes


class CatalogBatchReportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / "routes" / "sample").mkdir(parents=True)
        (self.root / "routes" / "sample" / "track.gpx").write_text(
            "<gpx><trk><trkseg><trkpt lat='-7.0' lon='110.0'/>"
            "<trkpt lat='-7.01' lon='110.01'/></trkseg></trk></gpx>",
            encoding="utf-8",
        )
        manifest = {
            "schema_version": 1,
            "mountain_id": "sample",
            "routes": [{
                "id": "track",
                "name": "Track",
                "gpx_file": "routes/sample/track.gpx",
            }],
        }
        (self.root / "routes" / "sample" / "routes.json").write_text(
            json.dumps(manifest), encoding="utf-8"
        )

    def test_load_routes_resolves_manifest_gpx(self):
        routes = load_routes(self.root)
        self.assertEqual(len(routes), 1)
        self.assertEqual(routes[0]["route_id"], "track")
        self.assertTrue(routes[0]["gpx_path"].is_file())

    def test_report_without_tiles_does_not_claim_calculation(self):
        report = build_report(self.root)
        self.assertEqual(report["route_count"], 1)
        self.assertEqual(report["calculated_count"], 0)
        self.assertEqual(report["awaiting_source_count"], 1)
        self.assertFalse(report["routes"][0]["production_approved"])
        self.assertFalse(report["catalog_modified"])

    def test_rejects_gpx_path_escape(self):
        manifest_path = self.root / "routes" / "sample" / "routes.json"
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        data["routes"][0]["gpx_file"] = "../outside.gpx"
        manifest_path.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaises(ValueError):
            load_routes(self.root)


if __name__ == "__main__":
    unittest.main()
