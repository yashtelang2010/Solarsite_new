"""Outside data: Geoapify geocoding and NASA POWER irradiation. Failures are reported, never faked."""
import httpx

from . import config, db
from .solar import MONTHS

NASA_URL = "https://power.larc.nasa.gov/api/temporal/climatology/point"
GEOAPIFY = "https://api.geoapify.com/v1/geocode/"


class ServiceError(Exception):
    pass


async def _geoapify(kind, **params):
    key = config.geoapify_key()
    if not key:
        raise ServiceError("Place search needs a Geoapify key. Add GEOAPIFY_API_KEY to the .env file and restart, "
                           "or enter coordinates such as 19.0760, 72.8777.")
    try:
        async with httpx.AsyncClient(timeout=10) as c:
            r = await c.get(GEOAPIFY + kind, params={**params, "format": "json", "apiKey": key})
    except httpx.HTTPError as exc:  # never include the request URL: it contains the key
        raise ServiceError(f"Could not reach Geoapify ({type(exc).__name__}).") from None
    if r.status_code in (401, 403):
        raise ServiceError("Geoapify rejected the API key. Check GEOAPIFY_API_KEY in .env.")
    if r.status_code == 429:
        raise ServiceError("The Geoapify request limit was reached. Try again shortly.")
    if r.status_code != 200:
        raise ServiceError(f"Geoapify returned an error (HTTP {r.status_code}).")
    return [{"label": x.get("formatted", ""), "name": x.get("name") or x.get("address_line1", ""),
             "detail": x.get("address_line2", ""), "lat": x["lat"], "lon": x["lon"],
             "type": x.get("result_type")} for x in r.json().get("results", [])]


async def autocomplete(text, bias):
    params = {"text": text, "limit": 7, "filter": "countrycode:in"}
    if bias:
        params["bias"] = f"proximity:{bias[1]:.4f},{bias[0]:.4f}"
    return await _geoapify("autocomplete", **params)


async def reverse(lat, lon):
    hits = await _geoapify("reverse", lat=lat, lon=lon, limit=1)
    return hits[0] if hits else None


async def irradiation(lat, lon):
    """25-year monthly mean GHI (kWh/m2/day). Cached at 0.01 degree; NASA's own grid is far coarser."""
    key = f"{lat:.2f},{lon:.2f}"
    hit = db.cache_get(key)
    if hit:
        return hit
    try:
        async with httpx.AsyncClient(timeout=40) as c:
            r = await c.get(NASA_URL, params={"parameters": "ALLSKY_SFC_SW_DWN,T2M", "community": "RE",
                                              "latitude": f"{lat:.2f}", "longitude": f"{lon:.2f}", "format": "JSON"})
        r.raise_for_status()
        body = r.json()
        p = body["properties"]["parameter"]
        ghi = [float(p["ALLSKY_SFC_SW_DWN"][m]) for m in MONTHS]
        temp = [float(p["T2M"][m]) for m in MONTHS]
    except (httpx.HTTPError, KeyError, ValueError) as exc:
        raise ServiceError(f"NASA POWER did not return solar data ({type(exc).__name__}). "
                           "Nothing was calculated; please try again.") from None
    if min(ghi) < 0:
        raise ServiceError("NASA POWER has no solar data for this location.")
    out = {"ghi": ghi, "temperature": temp, "source": "NASA POWER climatology",
           "period": body.get("header", {}).get("range", "")}
    db.cache_put(key, out)
    return out
