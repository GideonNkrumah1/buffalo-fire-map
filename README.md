# Project fire maps: Buffalo, Colobus, Akwaaba

A live fire occurrence, history and recurrence-risk map for every block of Project Buffalo (Sierra Leone), Colobus and Akwaaba (Ghana). One link, with a project switcher at the top of the panel; `?p=buffalo`, `?p=colobus` or `?p=akwaaba` opens a project directly. It's a static site on GitHub Pages, refreshed every hour.

Projects are listed in `projects.json` (Chameleon project id, map extent, FIRMS archive countries). Each project's data lives in `data/<slug>/`, and every script works on the project named in the `PROJECT` environment variable.

## What's on the map
| Group | Layer | Source | Refresh |
|---|---|---|---|
| Live fires | Detections in the last 24 h / 7 days, sized by intensity (FRP, MW), tagged with the block they fall in or near | NASA FIRMS NRT: MODIS Aqua/Terra, VIIRS S-NPP, NOAA-20, NOAA-21 | hourly |
| Planning | Fire recurrence probability for the coming dry season (~250 m cells) | Model in `scripts/build_model.py` | daily 02:00 UTC |
| Planning | Firebreak priority on block edges (each ~100 m piece scored by fire pressure nearby) | Same model | daily |
| History | Last burned, how often burned, max intensity | FIRMS archive: MODIS 2000â€“, VIIRS 2012â€“ | daily |
| Project | Blocks, subcompartments, firebreaks, roads, unplantable areas, with labels | rb-core (full vertex precision, 1e-6Â°) | on request |
| Basemap | Satellite hybrid, OpenTopoMap, Esri topo, off | Esri, OpenTopoMap | live tiles |

## One-time setup (about 10 minutes)
1. Create a GitHub repository, e.g. `buffalo-fire-map`. Free accounts can only use Pages on a **public** repo, which makes the block geometry public. To keep it private you need GitHub Pro, Team or Enterprise.
2. Upload everything in this folder, including the hidden `.github` folder. Use GitHub Desktop, or `git push`, or drag the files in through "Add file â†’ Upload files".
3. **Settings â†’ Pages â†’ Build and deployment â†’ Source: GitHub Actions.**
4. **Settings â†’ Actions â†’ General â†’ Workflow permissions: Read and write.**
5. Optional but recommended: get a free FIRMS MAP_KEY at https://firms.modaps.eosdis.nasa.gov/api/map_key/. Add it under **Settings â†’ Secrets and variables â†’ Actions** as `FIRMS_MAP_KEY`. NASA publishes its yearly archives about a year late, so without the key the Janâ€“Jun 2026 fires stay missing from the model. With the key, the next run backfills them.
6. **Actions â†’ "Update fire data and deploy map" â†’ Run workflow.** The map goes live at `https://<account>.github.io/<repo>/`.

After that the job runs hourly at :17 UTC. GitHub can delay scheduled runs by 5â€“30 minutes when it is busy. Open pages re-fetch live fires every 5 minutes and reload fully every hour.

## How the prediction works
* Each fire season runs Julyâ€“June. For every ~250 m cell the model predicts P(at least one VIIRS fire detection next season).
* Logistic regression on: local burn frequency (VIIRS era), fire-proneness within ~2 km, MODIS 2001â€“2012 frequency, burned last season, seasons since the last fire, and the 3-season trend.
* The latest back-test (trained without the 2024â€“25 season, then asked to predict it) scored AUC 0.72. Of the riskiest fifth of cells, 63% burned, against 11% of the safest fifth. About 42% of cells burn in a typical season, so this landscape is very fire-prone.
* Landscape predictors: land cover from ESA WorldCover 2021 (tree, grass/shrub, cropland, water, and built-up smoothed over ~2 km as a settlement proxy), plus slope and elevation from the Copernicus 30 m DEM. `scripts/build_covariates.py` builds them once per project into `data/<slug>/covariates.bin` (needs `pip install rasterio`; rerun only if a project's bbox changes). Every rebuild back-tests the model with and without them and keeps the better one. On the 2024–25 back-test they lift AUC a little at Buffalo (0.715 → 0.717) and Colobus (0.721 → 0.726) and not at Akwaaba, which stays on fire history only.
* Season check: each rebuild also scores the forecast against the season in progress, which it never saw. The map's panel shows what share of this season's burned cells fell in the riskiest fifth of land (20% would mean no skill).
* Rank: blocks are also ranked 1…n by mean risk within their project, which still separates blocks where all are low risk (Akwaaba).
* Field check list: the map's "Download field check list (CSV)" button gives every block's advice, rank, metres of high- and medium-priority edge, and blank columns for crews to record whether a firebreak exists and whether the block burned.
* Block advice: **Priority firebreak** means mean risk â‰¥ 50% or â‰¥ 50% of the area at high risk. **Check edges** means mean risk â‰¥ 35% or â‰¥ 20% high. Anything lower is **Low: maintain**.
* Limits: satellites miss small, cool or cloud-covered fires. VIIRS pixels are 375 m, so the map shows fire pressure zones, not exact fire lines. Use the edge layer together with field knowledge.

## Updating project geometry
The project layers of all three projects follow Chameleon (rb-core) automatically. A Claude cloud scheduled task runs every hour at :05 UTC (instructions in `docs/cloud-sync-prompt.md`; manage it at https://claude.ai/code/routines). It asks Chameleon for a fingerprint of every block, subcompartment, firebreak, road and unplantable area, fetches only the features that were added, edited or removed (`scripts/geom_sync.py`), then commits them to main, or to the branch `claude/geometry-sync`, which `.github/workflows/merge-geometry.yml` copies onto main. The push redeploys the map and rebuilds the firebreak priorities. It runs in the cloud, so no computer needs to be on. The earlier task on the planning laptop (`buffalo-geometry-sync`) is paused as a fallback. `data/<slug>/geom_state.json` holds the fingerprint of each published feature.

## Files
`index.html` is the map (Leaflet). `scripts/update_nrt.py` runs hourly. `scripts/backfill_api.py` and `scripts/build_model.py` run daily. `scripts/fetch_history.py` is a one-off archive download. `.github/workflows/update.yml` is the schedule.
