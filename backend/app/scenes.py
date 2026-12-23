"""A scene = one satellite image plus the model's detections, stored on disk for reuse."""
import json
import re
import shutil
import time
import uuid

import cv2
import numpy as np
from pyproj import CRS
from rasterio.transform import Affine

from . import config, segment
from .imagery import Raster, ground_resolution


def folder(scene_id):
    if not re.fullmatch(r"[0-9a-f]{32}", scene_id):
        return None
    p = config.SCENES_DIR / scene_id
    return p if (p / "scene.json").exists() else None


def load(scene_id):
    p = folder(scene_id)
    return json.loads((p / "scene.json").read_text(encoding="utf8")) if p else None


def raster_stub(scene):
    """Raster without real pixels: enough for coordinate conversions."""
    empty = np.broadcast_to(np.uint8(0), (scene["height"], scene["width"], 3))
    return Raster(empty, empty[..., 0], Affine(*scene["transform"]), CRS.from_wkt(scene["crs_wkt"]), scene["tiles"])


def create(raster, lat, lon, name, source, georef):
    prob, threshold = segment.predict(raster)
    buildings = segment.extract_buildings(raster, prob, threshold)
    gx, gy = ground_resolution(raster)
    mx, my = raster.lonlat_to_pixel(lon, lat)
    selected, warnings = segment.pick_building(buildings, mx, my, (gx * gy) ** 0.5)
    h, w = raster.rgb.shape[:2]
    corners = [raster.pixel_to_lonlat(x, y) for x, y in ((0, 0), (w, 0), (w, h), (0, h))]
    lons, lats = zip(*corners)
    sid = uuid.uuid4().hex
    out = config.SCENES_DIR / sid
    out.mkdir(parents=True)
    cv2.imwrite(str(out / "image.png"), cv2.cvtColor(raster.rgb, cv2.COLOR_RGB2BGR))
    # Probability map as a transparent overlay: the raw model output, before any polygon clean-up.
    rgba = np.zeros((h, w, 4), np.uint8)
    on = prob >= threshold
    rgba[on] = (36, 164, 255, 150)  # BGRA amber
    cv2.imwrite(str(out / "mask.png"), rgba)
    scene = {
        "id": sid, "name": name, "source": source, "georef": georef, "lat": lat, "lon": lon,
        "width": w, "height": h, "marker": [round(mx, 1), round(my, 1)], "gsd_m": [round(gx, 4), round(gy, 4)],
        "crs": raster.crs.to_string() if raster.crs.to_epsg() else raster.crs.name or "local metric",
        "crs_wkt": raster.crs.to_wkt(), "transform": list(raster.transform)[:6], "tiles": raster.sources,
        "bounds": [[min(lats), min(lons)], [max(lats), max(lons)]], "threshold": threshold,
        "buildings": buildings, "selected_id": selected, "warnings": warnings}
    (out / "scene.json").write_text(json.dumps(scene), encoding="utf8")
    return scene


def cleanup(keep, max_age_days=7):
    """Remove old scenes that no saved analysis refers to."""
    if not config.SCENES_DIR.exists():
        return
    limit = time.time() - max_age_days * 86400
    for p in config.SCENES_DIR.iterdir():
        if folder(p.name) and p.name not in keep and p.stat().st_mtime < limit:
            shutil.rmtree(p, ignore_errors=True)
