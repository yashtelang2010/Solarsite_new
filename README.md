# SolarSite AI

Search for a building, press **Find Building**, and get a rooftop solar feasibility estimate: roof outline and area from
satellite imagery, panel layout, energy, cost, savings and a PDF report.

## Install and run (Windows)

1. Get the model weights if you cloned the repository: `git lfs install`, then `git lfs pull`.
2. Double-click `setup.bat`. It installs Python, Node.js and all packages into `%USERPROFILE%\SolarSiteAI`, builds the
   interface, and downloads the Mumbai RGB tiles (about 5 GB). Run it again if it is interrupted; it resumes.
   `setup.bat noimagery` skips the tiles.
3. Put your [Geoapify](https://www.geoapify.com/) key in `.env`: `GEOAPIFY_API_KEY=...`
4. Double-click `start.bat`. The app opens at http://127.0.0.1:8000. Close its window to stop it.

Without a Geoapify key, place search is off. Coordinates (`19.0760, 72.8777`) and map clicks still work.

## Use

- Search or click the map, drag the marker onto the roof, press **Find Building**. The dashed outline is the imagery coverage.
- In the satellite view, click another outlined roof to switch to it. **Edit boundary** moves points; **Draw new** traces a roof.
- **Compare** slides between the original image and the raw model output.
- Change any assumption in the right-hand panel and press **Recalculate**.
- Analyses are saved automatically under **Saved**.
- Outside Mumbai, use **Upload**. GeoTIFFs carry their own scale. PNG/JPEG need metres per pixel and the marker at the image centre.

## How it works

| Step | Implementation |
|---|---|
| Place search | Geoapify, called by the server so the key never reaches the browser |
| Imagery | SpaceNet-5 Mumbai PS-RGB GeoTIFFs, about 0.30 x 0.31 m per pixel, indexed by bounds; windows are mosaicked on the original pixel grid |
| Detection | `solarsite_infer.py` with the trained U-Net/ResNet34: 256 px tiles, 64 px overlap, flip averaging, threshold 0.5 |
| Rooftops | Mask cleaned, touching roofs split by watershed, outlines traced to polygons |
| Area | Polygon projected to UTM, then measured in square metres |
| Solar data | NASA POWER 25-year monthly climatology, converted to the panel tilt and direction |
| Layout | Panels placed in rows inside the setback; row gap avoids winter shading from 9:00 to 15:00; capped by the usable roof share |
| Finance | Year-by-year cash flow with tariff growth, degradation and maintenance |

Code: `backend/app` (API and calculations), `frontend/src` (interface), `scripts` (imagery). Data, saved analyses and
packages: `%USERPROFILE%\SolarSiteAI`.

### Choosing the inference scale

The training images had an unknown ground resolution, so scales 0.5 to 2.0 were compared by eye on three Mumbai sites.
1.0 gave the most complete buildings; 1.5 and 2.0 marked more vegetation and water as roofs. This was a visual check, not
a measurement. Override it with `SOLARSITE_INFERENCE_SCALE` in `.env`.

### Imagery from the original archive

`scripts/extract_imagery.py --archive <tar.gz> --out <dir>` extracts the same RGB tiles from
`SN5_roads_train_AOI_8_Mumbai.tar.gz`. It must read the archive from the start, so keep the file on a local disk.

## Limits

- The model scored 66.2% IoU and 79.7% Dice on its own held-out test set, which was not from Mumbai. Accuracy on Mumbai is
  unmeasured. Dense informal housing is detected poorly, and dark ground is sometimes marked as a roof. Check every outline.
- Area is the plan view. Shading, roof slope, obstacles and structural strength are not assessed.
- Panel price, tariff, emission factor and other defaults are assumptions. Replace them with your own quotes and bills.
- Results are preliminary estimates and do not replace a site survey.
