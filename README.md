# Buffalo fire map

A live fire occurrence, history and recurrence-risk map for every Project Buffalo block. It's a static site on GitHub Pages, refreshed every hour by a GitHub Action.

## What's on the map
| Group | Layer | Source | Refresh |
|---|---|---|---|
| Live fires | Detections in the last 24 h / 7 days, sized by intensity (FRP, MW), tagged with the block they fall in or near | NASA FIRMS NRT: MODIS Aqua/Terra, VIIRS S-NPP, NOAA-20, NOAA-21 | hourly |
| Planning | Fire recurrence probability for the coming dry season (~250 m cells) | Model in `scripts/build_model.py` | daily 02:00 UTC |
| Planning | Firebreak priority on block edges (each ~100 m piece scored by fire pressure nearby) | Same model | daily |
| History | Last burned, how often burned, max intensity | FIRMS archive: MODIS 2000–, VIIRS 2012– | daily |
| Project | Blocks, subcompartments, firebreaks, roads, unplantable areas, with labels | rb-core (full vertex precision, 1e-6°) | on request |
| Basemap | Satellite hybrid, OpenTopoMap, Esri topo, off | Esri, OpenTopoMap | live tiles |

## One-time setup (about 10 minutes)
1. Create a GitHub repository, e.g. `buffalo-fire-map`. Free accounts can only use Pages on a **public** repo, which makes the block geometry public. To keep it private you need GitHub Pro, Team or Enterprise.
2. Upload everything in this folder, including the hidden `.github` folder. Use GitHub Desktop, or `git push`, or drag the files in through "Add file → Upload files".
3. **Settings → Pages → Build and deployment → Source: GitHub Actions.**
4. **Settings → Actions → General → Workflow permissions: Read and write.**
5. Optional but recommended: get a free FIRMS MAP_KEY at https://firms.modaps.eosdis.nasa.gov/api/map_key/. Add it under **Settings → Secrets and variables → Actions** as `FIRMS_MAP_KEY`. NASA publishes its yearly archives about a year late, so without the key the Jan–Jun 2026 fires stay missing from the model. With the key, the next run backfills them.
6. **Actions → "Update fire data and deploy map" → Run workflow.** The map goes live at `https://<account>.github.io/<repo>/`.

After that the job runs hourly at :17 UTC. GitHub can delay scheduled runs by 5–30 minutes when it is busy. Open pages re-fetch live fires every 5 minutes and reload fully every hour.

## How the prediction works
* Each fire season runs July–June. For every ~250 m cell the model predicts P(at least one VIIRS fire detection next season).
* Logistic regression on: local burn frequency (VIIRS era), fire-proneness within ~2 km, MODIS 2001–2012 frequency, burned last season, seasons since the last fire, and the 3-season trend.
* The latest back-test (trained without the 2024–25 season, then asked to predict it) scored AUC 0.72. Of the riskiest fifth of cells, 63% burned, against 11% of the safest fifth. About 42% of cells burn in a typical season, so this landscape is very fire-prone.
* Block advice: **Priority firebreak** means mean risk ≥ 50% or ≥ 50% of the area at high risk. **Check edges** means mean risk ≥ 35% or ≥ 20% high. Anything lower is **Low: maintain**.
* Limits: satellites miss small, cool or cloud-covered fires. VIIRS pixels are 375 m, so the map shows fire pressure zones, not exact fire lines. Use the edge layer together with field knowledge.

## Updating project geometry
`data/blocks.geojson`, `subcompartments`, `firebreaks`, `roads` and `unplantable` are an rb-core export from 2026-12-04. To refresh them, ask Claude to re-export Project Buffalo from rb-core with `scripts/build_geometry.py`, then commit the new files.

## Files
`index.html` is the map (Leaflet). `scripts/update_nrt.py` runs hourly. `scripts/backfill_api.py` and `scripts/build_model.py` run daily. `scripts/fetch_history.py` is a one-off archive download. `.github/workflows/update.yml` is the schedule.
