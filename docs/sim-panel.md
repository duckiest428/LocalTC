# The sim's toolbar panel (VR)

A LocalTC button on the sim's toolbar opens a window inside the sim with the radio log (ATC, you, the copilot, the
other traffic, the cabin and the ramp) and the radios, so a pilot in VR can read what was said without taking the
headset off. It's how SayIntentions does it: a small Community package whose toolbar window shows the app's own page.

- **The page:** `src/localtc/ui/static/panel.html` and `panel.js`, plain script for the sim's own browser. It asks the
  app for `/api/panel` each second.
- **The port:** the app serves it on `127.0.0.1:47810` as well as its own window's port (`[ui] panel_port`; 0 turns it
  off). Nothing listens on the network.
- **The package:** `tools/sim_panel` is the SDK project (the panel definition, the wrapper page with its iframe, the
  toolbar icon). The definition has to be compiled to the sim's `.spb`, which only the sim's own package builder does.
  MSFS 2024's `fspackagetool` hands the build to the running sim and comes back with nothing, so it's built from the
  sim: in Developer Mode, File, Open project, `tools\sim_panel\localtc-panel.xml`, then "Build All in project" (the
  console says "2 done and 0 failed"). The package needs its order hint (`<PackageOrderHint>UI_PATCH`), or the sim
  stops to ask for one. Then:

  ```
  .venv\Scripts\python tools\build_sim_panel.py
  ```

  That copies the build (`tools/sim_panel/Packages`, not committed) to `src/localtc/simpkg/localtc-panel`; commit it. From then on the app copies it into
  each sim's Community folder when it starts (MSFS 2024's and 2020's), and the button shows from the sim's next start.

## The in-game charts

The EFB's Charts tab can use MSFS 2024's own LIDO and FAA charts instead of ChartFox's ([ui] chart_source). The sim gives
them through its documented charts API (the SDK's `ChartsClient`: `JS_LISTENER_CHARTS`, `GET_CHARTS_INDEX`,
`GET_CHART_PAGES`, a chart view per display) to pages inside it only, and draws a chart's picture itself as a live view; its
file isn't to be had outside the sim (the storage refuses public access). So the panel does the sim's half
(`LocalTCCharts.js`): while it's open it asks the app what the EFB wants (`GET /api/panel/charts`), posts the lists the sim
gives it (`POST`), and shows the chart picked in the EFB over the radio log, "Back" to it. `ui/sim_charts.py` keeps the
two sides together. Only pages of the sim's (`coui://html_ui`) may read those answers or post to it. MSFS 2020 has no such
API: the EFB says so.

Tried 2026-12-12: the API's calls in MSFS 2024 (KSAN: 39 LIDO charts, one drawn); the panel's code and the EFB only
outside the sim, with the sim's answers. After changing the panel's files, copy them to `tools/sim_panel/PackageSources`
too (`tests/test_cyyz_ksan_fixes.py` checks) and raise the version in `manifest.json` and the package definition. The app
puts a new version in with the sim closed.
