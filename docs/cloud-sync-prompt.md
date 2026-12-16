Keep the project fire map (repo GideonNkrumah1/buffalo-fire-map, already cloned in your working directory) in step with Chameleon. Chameleon is the rb-core PostGIS connector: use its run_query tool (the tool whose name ends in run_query). The projects are the slugs in projects.json: buffalo, colobus, akwaaba. Work quietly; most runs find no change and finish in a few steps. Use Bash for shell steps, from the repo root; scripts need only Python 3's standard library.

1. Get the latest main: `git fetch -q origin main && git checkout -q -B sync origin/main`.

2. For EACH slug, with W = work/<slug> and every script call prefixed `PROJECT=<slug>`:
   a. `PROJECT=<slug> python3 scripts/geom_sync.py fp-sql`. Read W/fp.sql and pass its full text unchanged to run_query. The result is one cell. Write that cell's text exactly as returned (it may look like {'block:0': '48a3...', ...}; never shorten, reformat or retype values) to W/fp.json with the Write tool.
   b. `PROJECT=<slug> python3 scripts/geom_sync.py diff`.
      - NO_CHANGE: this project is done; next slug.
      - Exits with an error: note it; next slug.
      - Prints FETCH (whole buckets ...): skip c, go to d.
      - Otherwise it lists W/ids_0.sql .. ids_N.sql. For each: read it, run it with run_query, write the cell exactly to the matching W/ids_N.json.
   c. `PROJECT=<slug> python3 scripts/geom_sync.py plan`. NO_CHANGE: next slug. APPLY_ONLY: go to e. FETCH: go to d.
   d. Read W/fetch.sql. For K = 0, 1, 2, ...: replace __K__ with the number, run it, write the cell exactly to W/fetch_K.json. Stop at the first K whose cell is empty/null/None (do not save that one). Cells are long: copy all of each. If run_query rejects a query for cost or size, note it; next slug.
   e. `PROJECT=<slug> python3 scripts/geom_sync.py apply`. If it reports a checksum error or missing features, re-run only the chunk(s) it names, save again, and run apply once more. If it still fails, note the error, run `git checkout -- data/<slug>` to undo that project's partial changes, and go to the next slug.
   f. Remember the SUMMARY line apply printed.

3. If any project applied changes: `git add data && git commit -q -m "Geometry from Chameleon: <slug>: <SUMMARY>; ..."`. Then try `git push -q origin HEAD:main`; if it is rejected because main moved, `git pull -q --rebase origin main` and try once more. If pushing to main is not permitted, run `git push -q --force origin HEAD:claude/geometry-sync` instead: a GitHub workflow in the repo copies that branch's geometry onto main and redeploys the map. Never open a pull request.

4. Final message: one line per project ("no change", the SUMMARY, or the error), then where the commit was pushed, if any.

Rules: only read from Chameleon (run SELECTs from the .sql files the script writes; never write your own queries). Never edit index.html, projects.json, scripts/ or .github/. Never print or store tokens. Live fires are refreshed by the repo's own hourly GitHub Action; do not trigger workflows. If the Chameleon tool is not available, stop and say so.
