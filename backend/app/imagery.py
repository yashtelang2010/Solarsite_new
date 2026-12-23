"""Geographic index of the Mumbai GeoTIFF tiles, and windowed retrieval from it.

A `Raster` keeps pixels together with their affine transform and CRS, so nothing
downstream ever needs to assume a metres-per-pixel value.
"""
import json
import math
import os
import threading
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import rasterio
from pyproj import CRS, Transformer
from rasterio.errors import RasterioIOError
from rasterio.merge import merge
from rasterio.transform import Affine
from rasterio.warp import transform_bounds
from shapely.geometry import Point, box, mapping
from shapely.ops import unary_union

INDEX_VERSION = 1


class OutsideCoverage(Exception):
    pass


@dataclass
class Raster:
    rgb: np.ndarray  # HxWx3 uint8
    valid: np.ndarray  # HxW bool, False where the source has no data
    transform: Affine
    crs: CRS
    sources: list

    def pixel_to_lonlat(self, x, y):
        X, Y = self.transform * (x, y)
        return Transformer.from_crs(self.crs, 4326, always_xy=True).transform(X, Y)

    def lonlat_to_pixel(self, lon, lat):
        X, Y = Transformer.from_crs(4326, self.crs, always_xy=True).transform(lon, lat)
        return ~self.transform * (X, Y)


def utm_crs(lon, lat):
    zone = min(60, max(1, int((lon + 180) // 6) + 1))
    return CRS.from_epsg((32600 if lat >= 0 else 32700) + zone)


def ground_resolution(raster):
    """True metres per pixel (x, y) at the raster centre."""
    h, w = raster.rgb.shape[:2]
    lon, lat = raster.pixel_to_lonlat(w / 2, h / 2)
    t = Transformer.from_crs(raster.crs, utm_crs(lon, lat), always_xy=True)
    p = [t.transform(*(raster.transform * q)) for q in
         ((w / 2, h / 2), (w / 2 + 1, h / 2), (w / 2, h / 2 + 1))]
    return math.dist(p[0], p[1]), math.dist(p[0], p[2])


class ImageryIndex:
    def __init__(self, folder: Path, cache: Path):
        self.folder, self.cache = Path(folder), Path(cache)
        self.tiles, self._names = [], set()
        self._lock = threading.Lock()

    def refresh(self):
        """Index new tiles only; unchanged ones come from the JSON cache."""
        with self._lock:
            files = {p.name: p.stat() for p in self.folder.glob("*.tif")} if self.folder.exists() else {}
            if set(files) == self._names and self.tiles:
                return len(self.tiles)
            cached = {}
            if self.cache.exists():
                try:
                    data = json.loads(self.cache.read_text())
                    if data.get("version") == INDEX_VERSION:
                        cached = {t["name"]: t for t in data["tiles"]}
                except (ValueError, KeyError):
                    pass
            tiles = []
            for name, st in sorted(files.items()):
                t = cached.get(name)
                if not t or t["size"] != st.st_size:
                    t = self._describe(name, st.st_size)
                if t:
                    tiles.append(t)
            self.tiles, self._names = tiles, set(files)
            self.cache.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.cache.with_suffix(".tmp")
            tmp.write_text(json.dumps({"version": INDEX_VERSION, "tiles": tiles}))
            os.replace(tmp, self.cache)
            return len(tiles)

    def _describe(self, name, size):
        try:
            with rasterio.open(self.folder / name) as ds:
                if ds.crs is None or ds.count < 3 or ds.dtypes[0] != "uint8":
                    return None
                # A coarse read is enough to know which tiles are mostly empty edges.
                small = ds.read([1, 2, 3], out_shape=(3, 65, 65))
                return {"name": name, "size": size, "crs": ds.crs.to_string(),
                        "bounds": list(ds.bounds), "width": ds.width, "height": ds.height,
                        "res": [abs(ds.transform.a), abs(ds.transform.e)],
                        "wgs84": list(transform_bounds(ds.crs, 4326, *ds.bounds)),
                        "valid_fraction": round(float((small.max(axis=0) > 0).mean()), 3)}
        except RasterioIOError:
            return None

    def usable(self):
        return [t for t in self.tiles if t["valid_fraction"] > 0]

    def coverage(self):
        tiles = self.usable()
        if not tiles:
            return None
        # A tiny buffer closes sub-pixel seams between neighbouring tiles.
        area = unary_union([box(*t["wgs84"]).buffer(2e-6, join_style="mitre") for t in tiles])
        return mapping(area.simplify(1e-6))

    def distance_km(self, lon, lat):
        """Distance to the nearest covered tile and that tile's centre."""
        best = None
        k = math.cos(math.radians(lat))
        for t in self.usable():
            w, s, e, n = t["wgs84"]
            dx = max(w - lon, 0, lon - e) * k
            dy = max(s - lat, 0, lat - n)
            d = math.hypot(dx, dy) * 111.2
            if best is None or d < best[0]:
                best = (d, ((s + n) / 2, (w + e) / 2))
        return best

    def read_window(self, lon, lat, size_m) -> Raster:
        """Mosaic of every tile within a size_m square centred on the point."""
        here = [t for t in self.usable() if box(*t["wgs84"]).covers(Point(lon, lat))]
        if not here:
            raise OutsideCoverage
        base = here[0]
        crs = CRS.from_string(base["crs"])
        to_utm = Transformer.from_crs(4326, utm_crs(lon, lat), always_xy=True)
        cx, cy = to_utm.transform(lon, lat)
        h = size_m / 2
        back = Transformer.from_crs(utm_crs(lon, lat), crs, always_xy=True)
        l, b, r, top = back.transform_bounds(cx - h, cy - h, cx + h, cy + h)
        want = box(l, b, r, top)
        tiles = [t for t in self.usable() if t["crs"] == base["crs"] and box(*t["bounds"]).intersects(want)]
        # Clip to what exists, then snap to the base tile's pixel grid so pixels are not resampled.
        ext, res = [t["bounds"] for t in tiles], base["res"]
        l, r = max(l, min(e[0] for e in ext)), min(r, max(e[2] for e in ext))
        b, top = max(b, min(e[1] for e in ext)), min(top, max(e[3] for e in ext))
        ox, oy = base["bounds"][0], base["bounds"][3]
        l, r = (ox + round((v - ox) / res[0]) * res[0] for v in (l, r))
        b, top = (oy + round((v - oy) / res[1]) * res[1] for v in (b, top))
        srcs = [rasterio.open(self.folder / t["name"]) for t in tiles]
        try:
            arr, transform = merge(srcs, bounds=(l, b, r, top), res=tuple(res), nodata=0, indexes=[1, 2, 3])
        finally:
            for s in srcs:
                s.close()
        rgb = np.ascontiguousarray(np.moveaxis(arr, 0, -1).astype(np.uint8))
        raster = Raster(rgb, rgb.max(axis=2) > 0, transform, crs, [t["name"] for t in tiles])
        x, y = raster.lonlat_to_pixel(lon, lat)
        yi, xi = (min(max(int(v), 0), n - 1) for v, n in zip((y, x), raster.valid.shape))
        if not raster.valid[max(0, yi - 3):yi + 4, max(0, xi - 3):xi + 4].any():
            raise OutsideCoverage
        return raster


def stretch_to_uint8(arr, valid):
    """Per-band 2-98 percentile stretch for >8-bit uploads (the model needs 8-bit RGB)."""
    out = np.zeros(arr.shape, np.uint8)
    for i in range(arr.shape[2]):
        band = arr[..., i].astype(np.float64)
        vals = band[valid]
        if vals.size:
            lo, hi = np.percentile(vals, (2, 98))
            out[..., i] = np.clip((band - lo) / max(hi - lo, 1e-9) * 255, 0, 255)
    return out


def raster_from_upload(path, max_side, lat=None, lon=None, gsd=None) -> Raster:
    """Uploaded image -> Raster. Embedded georeferencing wins; otherwise lat/lon + gsd are required."""
    # Explicit drivers: formats such as VRT could reference other files on this computer.
    with rasterio.open(path, driver=["GTiff", "PNG", "JPEG"]) as ds:
        if max(ds.width, ds.height) > max_side:
            raise ValueError(f"Image is {ds.width}x{ds.height}px. Please crop it to at most {max_side}px per side.")
        if min(ds.width, ds.height) < 32:
            raise ValueError("Image is too small to analyse (minimum 32px per side).")
        arr = np.moveaxis(ds.read([1, 2, 3] if ds.count >= 3 else [1, 1, 1]), 0, -1)
        valid = ds.dataset_mask() > 0
        has_geo = ds.crs is not None and not ds.transform.is_identity
        crs, transform, name = (CRS.from_user_input(ds.crs) if has_geo else None), ds.transform, Path(path).name
    if arr.dtype != np.uint8:
        arr = stretch_to_uint8(arr, valid)
    if not has_geo:
        if gsd is None or lat is None or lon is None:
            raise ValueError("This image has no georeferencing. Enter its ground resolution (metres per pixel) "
                             "and place the map marker at the centre of the image.")
        # Local metric CRS centred on the marker: the user's resolution becomes true ground distance.
        crs = CRS.from_proj4(f"+proj=aeqd +lat_0={lat} +lon_0={lon} +datum=WGS84 +units=m")
        h, w = arr.shape[:2]
        transform = Affine(gsd, 0, -w * gsd / 2, 0, -gsd, h * gsd / 2)
    return Raster(np.ascontiguousarray(arr), valid, transform, crs, [name])
