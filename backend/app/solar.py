"""Deterministic solar yield, panel layout and finance calculations (no AI)."""
import math

import numpy as np
import shapely
from pydantic import BaseModel, Field, model_validator
from shapely import affinity
from shapely.geometry import LineString, Polygon

MONTHS = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]
DAYS = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
MID_DAY = [17, 47, 75, 105, 135, 162, 198, 228, 258, 288, 318, 344]  # Klein's mean days
ALBEDO = 0.2


class Assumptions(BaseModel):
    """Every value here is an editable assumption, not a measurement."""
    panel_watt: float = Field(540, ge=50, le=1000)
    panel_length_m: float = Field(2.278, ge=0.5, le=3)
    panel_width_m: float = Field(1.134, ge=0.3, le=2)
    tilt_deg: float = Field(15, ge=0, le=45)
    orientation: str = Field("roof", pattern="^(roof|south)$")
    setback_m: float = Field(0.6, ge=0, le=5)
    panel_gap_m: float = Field(0.02, ge=0, le=1)
    row_gap_m: float | None = Field(None, ge=0, le=5)  # None = computed from winter shadow length
    usable_fraction: float = Field(0.70, gt=0, le=1)
    performance_ratio: float = Field(0.77, ge=0.3, le=0.95)
    cost_per_kwp_inr: float = Field(55000, ge=1000, le=500000)
    subsidy_inr: float = Field(0, ge=0)
    tariff_inr_per_kwh: float = Field(9.0, gt=0, le=100)
    tariff_escalation_pct: float = Field(3.0, ge=-5, le=15)
    self_use_pct: float = Field(100, ge=0, le=100)
    export_rate_inr_per_kwh: float = Field(3.0, ge=0, le=100)
    om_pct_of_cost: float = Field(1.0, ge=0, le=10)
    degradation_pct: float = Field(0.6, ge=0, le=5)
    lifetime_years: int = Field(25, ge=1, le=40)
    co2_kg_per_kwh: float = Field(0.727, ge=0, le=2)

    @model_validator(mode="after")
    def _shape(self):
        if self.panel_watt / (self.panel_length_m * self.panel_width_m) > 300:
            raise ValueError("Panel wattage is too high for its dimensions (over 30% efficiency).")
        return self


# ---------------------------------------------------------------- irradiance on tilted panels
def poa_factor(lat_deg, day, ghi, tilt_deg, azimuth_deg):
    """Ratio of monthly-mean plane-of-array to horizontal irradiation.

    Isotropic-sky model with the Erbs monthly diffuse correlation and Collares-Pereira/Rabl
    hourly profile. azimuth: degrees clockwise from north (180 = south).
    """
    if tilt_deg == 0 or ghi <= 0:
        return 1.0
    phi, beta, az = map(math.radians, (lat_deg, tilt_deg, azimuth_deg))
    delta = math.radians(23.45 * math.sin(math.radians(360 * (284 + day) / 365)))
    ws = math.acos(max(-1, min(1, -math.tan(phi) * math.tan(delta))))
    h0 = 24 / math.pi * 1.367 * (1 + 0.033 * math.cos(math.radians(360 * day / 365))) * (
        math.cos(phi) * math.cos(delta) * math.sin(ws) + ws * math.sin(phi) * math.sin(delta))
    kt = max(0.3, min(0.8, ghi / h0))
    c = (1.391, 3.560, 4.189, 2.137) if math.degrees(ws) <= 81.4 else (1.311, 3.022, 3.427, 1.821)
    fd = min(1.0, max(0.0, c[0] - c[1] * kt + c[2] * kt ** 2 - c[3] * kt ** 3))
    w = np.linspace(-ws, ws, 401)
    shape = np.clip(np.cos(w) - math.cos(ws), 0, None)
    a = 0.409 + 0.5016 * math.sin(ws - math.pi / 3)
    b = 0.6609 - 0.4767 * math.sin(ws - math.pi / 3)
    total = (a + b * np.cos(w)) * shape
    total, diffuse = total / total.sum(), fd * shape / shape.sum()
    beam = np.clip(total - diffuse, 0, None)
    beam *= (1 - fd) / max(beam.sum(), 1e-9)
    cosz = np.cos(phi) * np.cos(delta) * np.cos(w) + np.sin(phi) * np.sin(delta)
    # East-north-up sun vector and panel normal
    east = -np.cos(delta) * np.sin(w)
    north = np.cos(phi) * np.sin(delta) - np.sin(phi) * np.cos(delta) * np.cos(w)
    cosi = (east * math.sin(beta) * math.sin(az) + north * math.sin(beta) * math.cos(az) + cosz * math.cos(beta))
    rb = np.clip(cosi, 0, None) / np.clip(cosz, 0.05, None)
    return float((beam * rb).sum() + fd * (1 + math.cos(beta)) / 2 + ALBEDO * (1 - math.cos(beta)) / 2)


def shadow_gap(lat_deg, length_m, tilt_deg, azimuth_deg):
    """Gap that avoids row-to-row shading from 9:00 to 15:00 solar time at the winter solstice."""
    rise = length_m * math.sin(math.radians(tilt_deg))
    if rise == 0:
        return 0.0
    phi, delta = math.radians(lat_deg), math.radians(-23.45 if lat_deg >= 0 else 23.45)
    worst = 0
    for hour_angle in (-45, 0, 45):
        w = math.radians(hour_angle)
        up = math.cos(phi) * math.cos(delta) * math.cos(w) + math.sin(phi) * math.sin(delta)
        e = -math.cos(delta) * math.sin(w)
        n = math.cos(phi) * math.sin(delta) - math.sin(phi) * math.cos(delta) * math.cos(w)
        a = math.radians(azimuth_deg)
        toward = e * math.sin(a) + n * math.cos(a)  # sun direction along the panel azimuth
        if up > 0.05:
            worst = max(worst, rise * toward / up)
    return worst


# ---------------------------------------------------------------- layout
def panel_azimuth(roof, orientation, lat=19):
    """Equator-facing azimuth, optionally turned to the nearest roof edge direction."""
    base = 180.0 if lat >= 0 else 0.0
    if orientation == "south":
        return base
    c = list(roof.minimum_rotated_rectangle.exterior.coords)
    (x0, y0), (x1, y1) = max(zip(c, c[1:]), key=lambda s: math.dist(*s))
    edge = math.degrees(math.atan2(x1 - x0, y1 - y0))  # compass bearing
    off = (edge - base + 45) % 90 - 45
    return (base + off) % 360


def layout_panels(roof: Polygon, a: Assumptions, lat):
    """Regular rows on the setback area. `roof` is in projected metres."""
    azimuth = panel_azimuth(roof, a.orientation, lat)
    inner = roof.buffer(-a.setback_m, join_style="mitre") if a.setback_m else roof
    usable_area = roof.area * a.usable_fraction
    best = {"boxes": np.array([]), "portrait": True, "row_gap": 0.0, "fit": 0}
    if not inner.is_empty:
        origin = roof.centroid
        # After rotating by the azimuth, +y points opposite to where the panels face.
        turned = affinity.rotate(inner, azimuth - 180, origin=origin)
        shapely.prepare(turned)
        x0, y0, x1, y1 = turned.bounds
        steps = 6 if turned.area < 8000 else 3
        for portrait in (True, False):
            slope, width = ((a.panel_length_m, a.panel_width_m) if portrait
                            else (a.panel_width_m, a.panel_length_m))
            depth = slope * math.cos(math.radians(a.tilt_deg))
            gap = a.row_gap_m if a.row_gap_m is not None else max(
                a.panel_gap_m, shadow_gap(lat, slope, a.tilt_deg, azimuth))
            px, py = width + a.panel_gap_m, depth + gap
            for i in range(steps):
                for j in range(steps):
                    gx, gy = np.meshgrid(np.arange(x0 + px * i / steps, x1 - width, px),
                                         np.arange(y0 + py * j / steps, y1 - depth, py))
                    if gx.size == 0:
                        continue
                    boxes = shapely.box(gx.ravel(), gy.ravel(), gx.ravel() + width, gy.ravel() + depth)
                    boxes = boxes[shapely.contains(turned, boxes)]
                    # The usable share caps how much roof (panels plus their row spacing) is taken.
                    cap = int(usable_area / (px * py) + 1e-9)
                    n = min(len(boxes), cap)
                    if n > len(best["boxes"]):
                        cy = shapely.get_y(shapely.centroid(boxes))
                        order = np.lexsort((shapely.get_x(shapely.centroid(boxes)), cy))
                        best = {"boxes": boxes[order][:n], "portrait": portrait, "row_gap": gap,
                                "fit": len(boxes)}
        best["boxes"] = [affinity.rotate(b, 180 - azimuth, origin=origin) for b in best["boxes"]]
    return {**best, "azimuth": azimuth, "usable_area": usable_area, "inner": inner,
            "limited_by": "usable_fraction" if best["fit"] > len(best["boxes"]) else "geometry"}


# ---------------------------------------------------------------- energy + finance
def energy_and_finance(panels, lat, ghi_monthly, azimuth, a: Assumptions):
    kwp = panels * a.panel_watt / 1000
    factors = [poa_factor(lat, d, g, a.tilt_deg, azimuth) for d, g in zip(MID_DAY, ghi_monthly)]
    poa = [g * f for g, f in zip(ghi_monthly, factors)]
    monthly = [kwp * p * n * a.performance_ratio for p, n in zip(poa, DAYS)]
    annual = sum(monthly)
    blended = (a.tariff_inr_per_kwh * a.self_use_pct + a.export_rate_inr_per_kwh * (100 - a.self_use_pct)) / 100
    cost = kwp * a.cost_per_kwp_inr
    net_cost = max(0.0, cost - a.subsidy_inr)
    om = cost * a.om_pct_of_cost / 100
    cum, payback, gross, total_om, total_kwh, flow = -net_cost, None, 0.0, 0.0, 0.0, []
    for y in range(1, a.lifetime_years + 1):
        kwh = annual * (1 - a.degradation_pct / 100) ** (y - 1)
        # Only the retail tariff escalates; the export rate is held flat.
        rate = (a.tariff_inr_per_kwh * (1 + a.tariff_escalation_pct / 100) ** (y - 1) * a.self_use_pct
                + a.export_rate_inr_per_kwh * (100 - a.self_use_pct)) / 100
        net = kwh * rate - om
        if payback is None and net > 0 and cum + net >= 0 and kwp > 0:
            payback = y - 1 + max(0.0, -cum) / net
        cum += net
        gross, total_om, total_kwh = gross + kwh * rate, total_om + om, total_kwh + kwh
        flow.append({"year": y, "kwh": round(kwh), "savings_inr": round(kwh * rate),
                     "cumulative_inr": round(cum)})
    return {
        "capacity_kwp": round(kwp, 2), "poa_kwh_m2_day": [round(p, 2) for p in poa],
        "monthly_kwh": [round(m, 1) for m in monthly], "annual_kwh": round(annual, 1),
        "average_monthly_kwh": round(annual / 12, 1), "daily_kwh": round(annual / 365, 2),
        "specific_yield": round(annual / kwp, 0) if kwp else 0,
        "cost_inr": round(cost), "net_cost_inr": round(net_cost), "annual_om_inr": round(om),
        "annual_savings_inr": round(annual * blended), "monthly_savings_inr": round(annual * blended / 12),
        "payback_years": round(payback, 1) if payback is not None else None,
        "lifetime_gross_savings_inr": round(gross), "lifetime_net_savings_inr": round(cum),
        "roi_pct": round(cum / net_cost * 100, 1) if net_cost else None,
        "co2_tonnes_year": round(annual * a.co2_kg_per_kwh / 1000, 2),
        "co2_tonnes_lifetime": round(total_kwh * a.co2_kg_per_kwh / 1000, 1), "cashflow": flow}
