"""Runs the user's trained U-Net (through solarsite_infer.py) and turns masks into rooftops."""
import sys
import threading

import cv2
import numpy as np
from pyproj import Transformer
from shapely.geometry import Point, Polygon
from shapely.ops import transform as shp_transform

from . import config
from .imagery import Raster, utm_crs

sys.path.insert(0, str(config.ROOT))
import solarsite_infer as si  # noqa: E402  (the project's original inference module)

_model = None
_lock = threading.Lock()
MIN_ROOF_M2 = 12


def get_model():
    global _model
    with _lock:
        if _model is None:
            _model = si.load_model(str(config.CHECKPOINT))
    return _model


def predict(raster: Raster, scale=None, tta=True):
    model, meta = get_model()
    with _lock:  # one inference at a time keeps memory bounded
        _, prob = si.predict_mask(model, raster.rgb, threshold=meta["threshold"], tile_size=meta["img_size"],
                                  overlap=64, scale=scale or config.INFERENCE_SCALE, tta=tta, batch_size=4)
    prob = prob * raster.valid
    return prob, meta["threshold"]


def to_metric(raster: Raster):
    """Function mapping pixel-space geometry to UTM metres, and its inverse."""
    h, w = raster.rgb.shape[:2]
    utm = utm_crs(*raster.pixel_to_lonlat(w / 2, h / 2))
    fwd = Transformer.from_crs(raster.crs, utm, always_xy=True)
    inv = Transformer.from_crs(utm, raster.crs, always_xy=True)
    A, B = raster.transform, ~raster.transform

    def f(x, y):
        return fwd.transform(A.a * x + A.b * y + A.c, A.d * x + A.e * y + A.f)

    def g(X, Y):
        X, Y = inv.transform(X, Y)
        return B.a * X + B.b * Y + B.c, B.d * X + B.e * Y + B.f

    return (lambda geom: shp_transform(lambda x, y: f(np.asarray(x), np.asarray(y)), geom),
            lambda geom: shp_transform(lambda x, y: g(np.asarray(x), np.asarray(y)), geom))


def split_touching(mask, prob, px_m):
    """Separate rooftops joined by thin bridges: watershed seeded from the cores of the mask."""
    dist = cv2.distanceTransform(mask, cv2.DIST_L2, 5)
    n, labels = cv2.connectedComponents(mask, connectivity=4)
    seeds = np.zeros(mask.shape, np.int32)
    nxt = 1
    stats = cv2.connectedComponentsWithStats(mask, connectivity=4)[2]
    for i in range(1, n):
        x, y, w, h, area = stats[i]
        if area * px_m ** 2 < MIN_ROOF_M2:
            continue
        sl = np.s_[y:y + h, x:x + w]
        comp = labels[sl] == i
        core = (comp & (dist[sl] > 0.45 * dist[sl][comp].max())).astype(np.uint8)
        m, cl = cv2.connectedComponents(core, connectivity=8)
        for j in range(1, m):
            seeds[sl][cl == j] = nxt
            nxt += 1
    if nxt == 1:
        return seeds
    unknown = (mask > 0) & (seeds == 0)
    markers = seeds + 1  # 1 = background
    markers[unknown] = 0
    relief = 255 - cv2.normalize(dist * (0.5 + prob), None, 0, 255, cv2.NORM_MINMAX).astype(np.uint8)
    cv2.watershed(cv2.merge([relief] * 3), markers)
    markers[(markers <= 1) | (mask == 0)] = 0
    return np.where(markers > 1, markers - 1, 0)


def extract_buildings(raster, prob, threshold, split=True):
    """Rooftop polygons (pixel coordinates) with areas measured in projected metres."""
    fwd, _ = to_metric(raster)
    px_m = fwd(Polygon([(0, 0), (1, 0), (1, 1), (0, 1)])).area ** 0.5
    mask = (prob >= threshold).astype(np.uint8)
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, k)
    labels = split_touching(mask, prob, px_m) if split else cv2.connectedComponents(mask, connectivity=4)[1]
    H, W = mask.shape
    out = []
    for i in range(1, labels.max() + 1):
        ys, xs = np.nonzero(labels == i)
        if xs.size * px_m ** 2 < MIN_ROOF_M2:
            continue
        x0, y0 = xs.min(), ys.min()
        patch = np.zeros((ys.max() - y0 + 3, xs.max() - x0 + 3), np.uint8)
        patch[ys - y0 + 1, xs - x0 + 1] = 1
        # Tracing at 4x makes the outline follow pixel edges instead of pixel centres.
        contours, tree = cv2.findContours(cv2.resize(patch, None, fx=4, fy=4, interpolation=cv2.INTER_NEAREST),
                                          cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
        rings = [(c[:, 0, :].astype(float) + 0.5) / 4 + [x0 - 1, y0 - 1] for c in contours]
        outer = [j for j in range(len(rings)) if tree[0][j][3] < 0 and len(rings[j]) >= 4]
        if not outer:
            continue
        o = max(outer, key=lambda j: cv2.contourArea(contours[j]))
        # Courtyards count as holes; specks smaller than 6 m2 are treated as model noise.
        holes = [rings[j] for j in range(len(rings))
                 if tree[0][j][3] == o and cv2.contourArea(contours[j]) / 16 * px_m ** 2 >= 6]
        poly = Polygon(rings[o], holes).buffer(0).simplify(max(0.35 / px_m, 0.8), preserve_topology=True)
        if poly.geom_type != "Polygon":
            poly = max(poly.geoms, key=lambda g: g.area)
        if poly.is_empty or not poly.is_valid:
            continue
        area = fwd(poly).area
        if area < MIN_ROOF_M2:
            continue
        bx = poly.bounds
        out.append({
            "id": len(out), "polygon": [[round(x, 2), round(y, 2)] for x, y in poly.exterior.coords[:-1]],
            "holes": [[[round(x, 2), round(y, 2)] for x, y in r.coords[:-1]] for r in poly.interiors],
            "area_m2": round(area, 1), "confidence": round(float(prob[ys, xs].mean()), 3),
            "touches_edge": bool(bx[0] < 2 or bx[1] < 2 or bx[2] > W - 2 or bx[3] > H - 2),
            "solidity": round(poly.area / poly.convex_hull.area, 3)})
    return out


def pick_building(buildings, x, y, px_m, max_dist_m=20):
    """Building under the marker, else the nearest one within max_dist_m. Returns (id, warnings)."""
    p = Point(x, y)
    ranked = sorted(((Polygon(b["polygon"], b["holes"]).distance(p) * px_m, b) for b in buildings), key=lambda t: t[0])
    if not ranked or ranked[0][0] > max_dist_m:
        return None, [f"No rooftop was detected within {max_dist_m} m of the marker. "
                      "Click a detected rooftop, or draw the boundary yourself."]
    d, b = ranked[0]
    w = []
    if d > 0:
        w.append(f"The marker is not on a detected rooftop; the nearest one ({d:.0f} m away) was selected. "
                 "Check that it is the right building.")
    if b["touches_edge"]:
        w.append("This rooftop reaches the edge of the available image, so part of it may be missing.")
    if b["confidence"] < 0.7:
        w.append("The model is not very confident about this rooftop. Check the boundary before relying on it.")
    if b["solidity"] < 0.75 or b["area_m2"] > 4000:
        w.append("This outline is large or irregular and may join several buildings. Adjust the boundary if so.")
    return b["id"], w
