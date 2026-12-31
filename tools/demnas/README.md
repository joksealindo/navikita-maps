# DEMNAS elevation processor (development branch)

This folder contains development tools for investigating automatic DEMNAS data
provisioning for NAVIKITA. Nothing here is wired into the production app.

## Current validation status

- BIG ImageServer catalog query and GeoTIFF export work for the Cuntel GPX.
- Category 1 (Primary) export returned finite sentinel values and is rejected.
- Category 2 (Overview) export returned plausible elevation values and complete
  coverage for the diagnostic Cuntel request.
- The Overview-derived gain was 1,463.79 m, versus the previous local reference
  of 1,433.56 m (30.23 m difference).
- The local reference GeoTIFF was not present on the user's Windows machine for
  direct point-by-point comparison.
- Therefore Category 2 is **diagnostic-only and not approved for production**.

## BIG Overview adapter

`big_overview_adapter.py` provides reusable functions to:
1. read GPX track bounds;
2. query BIG ImageServer Category=2 catalog items intersecting those bounds;
3. lock the returned raster IDs in an exportImage request;
4. download the GeoTIFF over verified HTTPS using certifi;
5. validate GeoTIFF georeferencing and plausible pixel-value coverage.

The adapter reports `production_approved: false` by design. It must not be
used as an approved elevation source until direct accuracy validation is done.

CLI example:

```bash
python big_overview_adapter.py --gpx cuntel.gpx --output demnas-overview-auto.tif
```

Dependencies: `numpy`, `tifffile`, `certifi`. The adapter does not require
Rasterio or GDAL.

## Existing route processor

`process_route.py` remains the local GeoTIFF processor. It uses the agreed
NAVIKITA method:
- WGS84 geodesic resampling every 10 m;
- distance-based median over a 50 m window;
- elevation change threshold of 1 m;
- missing/NoData adjacent samples are not bridged.

Do not wire the BIG Overview adapter into production gain calculation until
accuracy is approved.
