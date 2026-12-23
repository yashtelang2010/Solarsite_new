import asyncio
import re
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from pyproj import Transformer
from rasterio.errors import RasterioError
from shapely.geometry import Polygon

from . import config, db, report, scenes, segment, services, solar
from .imagery import ImageryIndex, OutsideCoverage, ground_resolution, raster_from_upload

index = ImageryIndex(config.IMAGERY_DIR, config.DATA_DIR / "imagery_index.json")


@asynccontextmanager
async def lifespan(_):
    db.init()
    with db.connect() as c:
        scenes.cleanup({r["scene_id"] for r in c.execute("SELECT scene_id FROM analyses")})
    await asyncio.to_thread(index.refresh)
    if config.CHECKPOINT.exists():
        await asyncio.to_thread(segment.get_model)
    yield


app = FastAPI(title="SolarSite AI", lifespan=lifespan)


@app.exception_handler(services.ServiceError)
async def service_error(_: Request, exc):
    return JSONResponse({"detail": str(exc)}, status_code=502)


class FindRequest(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    name: str = Field("", max_length=300)


class AnalyzeRequest(BaseModel):
    scene_id: str
    building_id: int | None = None
    polygon: list[tuple[float, float]] | None = Field(None, min_length=3, max_length=2000)
    name: str = Field("", max_length=300)
    assumptions: solar.Assumptions = solar.Assumptions()
    analysis_id: int | None = None


def coordinate_name(lat, lon):
    return f"{lat:.5f}, {lon:.5f}"


@app.get("/api/health")
def health():
    index.refresh()
    ready = segment._model is not None
    return {"model_ready": ready, "device": str(next(segment._model[0].parameters()).device) if ready else None,
            "imagery_tiles": len(index.usable()), "geocoding": bool(config.geoapify_key()),
            "defaults": solar.Assumptions().model_dump()}


@app.get("/api/coverage")
def coverage():
    index.refresh()
    return {"type": "Feature", "properties": {"tiles": len(index.usable())}, "geometry": index.coverage()}


@app.get("/api/geocode")
async def geocode(q: str = Query(min_length=1, max_length=200)):
    m = re.fullmatch(r"\s*(-?\d{1,3}(?:\.\d+)?)\s*[, ]\s*(-?\d{1,3}(?:\.\d+)?)\s*", q)
    if m and abs(float(m[1])) <= 90 and abs(float(m[2])) <= 180:
        lat, lon = float(m[1]), float(m[2])
        return [{"label": coordinate_name(lat, lon), "name": coordinate_name(lat, lon), "detail": "Coordinates",
                 "lat": lat, "lon": lon, "type": "coordinates"}]
    if len(q.strip()) < 3:
        return []
    tiles = index.usable()
    bias = None
    if tiles:
        bias = [sum((t["wgs84"][i] + t["wgs84"][i + 2]) / 2 for t in tiles) / len(tiles) for i in (1, 0)]
    return await services.autocomplete(q.strip(), bias)


@app.get("/api/reverse")
async def reverse(lat: float = Query(ge=-90, le=90), lon: float = Query(ge=-180, le=180)):
    return await services.reverse(lat, lon)


@app.post("/api/find-building")
def find_building(req: FindRequest):
    index.refresh()
    if not index.usable():
        raise HTTPException(503, "No satellite imagery is installed yet. Run setup.bat, or upload an image instead.")

    def build(size):
        raster = index.read_window(req.lon, req.lat, size)
        return scenes.create(raster, req.lat, req.lon, req.name or coordinate_name(req.lat, req.lon),
                             "mumbai", "embedded")
    try:
        scene = build(config.WINDOW_M)
        hit = next((b for b in scene["buildings"] if b["id"] == scene["selected_id"]), None)
        if hit and hit["touches_edge"]:  # large building: look at a wider area once
            scene = build(config.WINDOW_M * 1.8)
        return scene
    except OutsideCoverage:
        near = index.distance_km(req.lon, req.lat)
        raise HTTPException(404, {
            "code": "outside_coverage", "distance_km": round(near[0], 1), "nearest": near[1],
            "message": "There is no satellite imagery for this spot. The installed dataset covers part of Mumbai only"
                       + (f"; the nearest covered area is about {near[0]:.1f} km away." if near[0] >= 0.1 else ".")
                       + " Move the marker inside the outlined area, or upload your own satellite image."}) from None


@app.post("/api/upload")
def upload(file: UploadFile = File(), lat: float | None = Form(None, ge=-90, le=90),
           lon: float | None = Form(None, ge=-180, le=180), gsd: float | None = Form(None, ge=0.05, le=2),
           name: str = Form("", max_length=300)):
    ext = Path(file.filename or "").suffix.lower()
    if ext not in {".tif", ".tiff", ".png", ".jpg", ".jpeg"}:
        raise HTTPException(415, "Use a GeoTIFF, PNG or JPEG image.")
    data = file.file.read(config.MAX_UPLOAD_MB * 1024 * 1024 + 1)
    if len(data) > config.MAX_UPLOAD_MB * 1024 * 1024:
        raise HTTPException(413, f"The image is larger than {config.MAX_UPLOAD_MB} MB.")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / ("upload" + ext)
        path.write_bytes(data)
        try:
            raster = raster_from_upload(path, 2600, lat, lon, gsd)
        except RasterioError:
            raise HTTPException(422, "This file could not be read as an image.") from None
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
    raster.sources = [Path(file.filename).name[:120]]
    h, w = raster.rgb.shape[:2]
    embedded = "Azimuthal" not in raster.crs.to_wkt() or gsd is None
    res = ground_resolution(raster)
    if not 0.05 <= max(res) <= 2:
        raise HTTPException(422, f"The image resolution is {max(res):.2f} m per pixel. "
                                 "Rooftop detection needs between 0.05 and 2 m.")
    x, y = raster.lonlat_to_pixel(lon, lat) if lat is not None and lon is not None else (-1, -1)
    if not (0 <= x < w and 0 <= y < h):
        lon, lat = raster.pixel_to_lonlat(w / 2, h / 2)
    return scenes.create(raster, lat, lon, name or file.filename, "upload", "embedded" if embedded else "user")


@app.get("/api/scenes/{scene_id}")
def get_scene(scene_id: str):
    scene = scenes.load(scene_id)
    if not scene:
        raise HTTPException(404, "This image is no longer available. Run Find Building again.")
    return scene


@app.get("/api/scenes/{scene_id}/{kind}.png")
def scene_file(scene_id: str, kind: str):
    p = scenes.folder(scene_id)
    if not p or kind not in ("image", "mask"):
        raise HTTPException(404, "Not found")
    return FileResponse(p / f"{kind}.png", headers={"Cache-Control": "private, max-age=86400"})


@app.post("/api/analyses")
async def analyze(req: AnalyzeRequest):
    scene = scenes.load(req.scene_id)
    if not scene:
        raise HTTPException(404, "This image is no longer available. Run Find Building again.")
    if req.analysis_id and not db.get(req.analysis_id):
        raise HTTPException(404, "That saved analysis no longer exists.")
    building = next((b for b in scene["buildings"] if b["id"] == req.building_id), None)
    if req.polygon:
        poly, method = Polygon(req.polygon), "manual"
        if not poly.is_valid:
            raise HTTPException(422, "The boundary crosses itself. Move the points so that its edges do not overlap.")
        x0, y0, x1, y1 = poly.bounds
        if x0 < -1 or y0 < -1 or x1 > scene["width"] + 1 or y1 > scene["height"] + 1:
            raise HTTPException(422, "The boundary extends outside the image.")
        # A corrected outline keeps the courtyards the model found inside it.
        for hole in (building or {}).get("holes", []):
            h = Polygon(hole)
            if poly.contains(h):
                poly = poly.difference(h)
    elif building:
        poly, method = Polygon(building["polygon"], building["holes"]), "ai"
    else:
        raise HTTPException(422, "Select a rooftop or draw its boundary first.")

    fwd, inv = segment.to_metric(scenes.raster_stub(scene))
    roof = fwd(poly)
    if not segment.MIN_ROOF_M2 <= roof.area <= 60000:
        raise HTTPException(422, f"The selected roof is {roof.area:,.0f} m2. It must be between "
                                 f"{segment.MIN_ROOF_M2} and 60,000 m2.")
    c = poly.centroid
    lon, lat = scenes.raster_stub(scene).pixel_to_lonlat(c.x, c.y)
    sun = await services.irradiation(lat, lon)
    a = req.assumptions
    lay = await asyncio.to_thread(solar.layout_panels, roof, a, lat)
    results = solar.energy_and_finance(len(lay["boxes"]), lat, sun["ghi"], lay["azimuth"], a)

    def px(geom):
        return [[round(x, 2), round(y, 2)] for x, y in inv(geom).exterior.coords[:-1]]

    to_ll = Transformer.from_crs(scenes.raster_stub(scene).crs, 4326, always_xy=True)
    T = scenes.raster_stub(scene).transform
    inner = lay["inner"]
    inner_parts = [] if inner.is_empty else list(getattr(inner, "geoms", [inner]))
    warnings = []
    if building and method == "ai":
        warnings = segment.pick_building([building], *poly.representative_point().coords[0], 1)[1]
    if not lay["boxes"]:
        warnings.append("No panel fits on this roof with the current setback, panel size and spacing.")
    if scene["georef"] == "user":
        warnings.append("Area depends on the ground resolution you entered for the uploaded image.")
    data = {
        "name": req.name.strip() or scene["name"], "lat": round(lat, 6), "lon": round(lon, 6),
        "scene_id": scene["id"], "assumptions": a.model_dump(),
        "imagery": {k: scene[k] for k in ("source", "georef", "crs", "gsd_m", "tiles", "width", "height")},
        "roof": {"area_m2": round(roof.area, 1), "perimeter_m": round(roof.exterior.length, 1), "method": method,
                 "building_id": building["id"] if building else None,
                 "confidence": building["confidence"] if building and method == "ai" else None,
                 "polygon": [[round(x, 2), round(y, 2)] for x, y in poly.exterior.coords[:-1]],
                 "holes": [[[round(x, 2), round(y, 2)] for x, y in r.coords[:-1]] for r in poly.interiors],
                 "lonlat": [list(to_ll.transform(*(T * p))) for p in poly.exterior.coords]},
        "layout": {"count": len(lay["boxes"]), "geometric_fit": lay["fit"], "limited_by": lay["limited_by"],
                   "azimuth_deg": round(lay["azimuth"], 1), "row_gap_m": round(lay["row_gap"], 2),
                   "portrait": lay["portrait"], "usable_area_m2": round(lay["usable_area"], 1),
                   "panel_area_m2": round(len(lay["boxes"]) * a.panel_length_m * a.panel_width_m, 1),
                   "panels": [px(b) for b in lay["boxes"]], "setback_outline": [px(g) for g in inner_parts]},
        "irradiation": sun, "results": results, "warnings": warnings}
    analysis_id = db.save(data, req.analysis_id)
    return db.get(analysis_id)


@app.get("/api/analyses")
def history(q: str = Query("", max_length=200)):
    return db.listing(q)


@app.get("/api/analyses/{analysis_id}")
def get_analysis(analysis_id: int):
    d = db.get(analysis_id)
    if not d:
        raise HTTPException(404, "That saved analysis no longer exists.")
    return d


@app.delete("/api/analyses/{analysis_id}", status_code=204)
def delete_analysis(analysis_id: int):
    if not db.delete(analysis_id):
        raise HTTPException(404, "That saved analysis no longer exists.")


@app.get("/api/analyses/{analysis_id}/report.pdf")
def pdf(analysis_id: int):
    d = get_analysis(analysis_id)
    folder = scenes.folder(d["scene_id"])
    if not folder:
        raise HTTPException(404, "The image for this analysis is missing, so the report cannot be made.")
    safe = re.sub(r"[^A-Za-z0-9]+", "-", d["name"]).strip("-")[:50] or "site"
    return Response(report.build(d, folder), media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="SolarSite-{safe}-{analysis_id}.pdf"'})


@app.api_route("/api/{path:path}", methods=["GET", "POST"], include_in_schema=False)
def unknown(path: str):
    raise HTTPException(404, "Not found")


if config.FRONTEND_DIST.exists():
    app.mount("/", StaticFiles(directory=config.FRONTEND_DIST, html=True), name="ui")
