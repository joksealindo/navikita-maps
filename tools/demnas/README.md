# DEMNAS elevation processor (development branch)

This folder contains the development pipeline for NAVIKITA route elevation.

## Operational source decision

BIG ImageServer Category=2 (**Overview**) is accepted as NAVIKITA's final
operational elevation source by project decision. The processor automatically:

1. reads the GPX track bounds;
2. queries BIG for intersecting Category=2 raster items;
3. locks the returned raster IDs and requests a GeoTIFF export;
4. validates the export and caches it;
5. calculates route elevation gain using the NAVIKITA calculation method.

Overview is coarser than the detailed local DEMNAS raster. In the Cuntel
comparison, Overview produced 1,463.79 m versus 1,433.56 m from the local
reference (difference +30.23 m). This difference is accepted for the
operational NAVIKITA result; it should be understood as a source-resolution
difference, not silently treated as identical to the local reference.

## Calculation method

- WGS84 geodesic resampling every 10 m;
- distance-based median over a 50 m window;
- elevation change threshold of 1 m;
- missing/NoData adjacent samples are not bridged.

## Run

Use the automatic BIG Overview source:

```bash
python catalog_batch_report.py --catalog-root ../.. --use-big-overview --cache-dir .demnas-cache --output demnas-batch-report.json
```

For the full catalog, this processes only entries whose GPX files exist and
records missing GPX entries as skipped. The current NAVIKITA catalog has 37
available GPX routes; the two unavailable Slamet routes are skipped. Each route
export is cached, and the batch report does not modify any `routes.json` file.
Local DEMNAS GeoTIFF tiles can still be supplied with `--tiles-dir`.

Dependencies: `numpy`, `tifffile`, `certifi`, `rasterio`, and `pyproj`.
