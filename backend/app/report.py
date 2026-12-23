"""PDF feasibility report."""
import io
from xml.sax.saxutils import escape

import cv2
import numpy as np
from reportlab.graphics.shapes import Drawing, Line, Rect, String
from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (CondPageBreak, Image, KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer,
                                Table, TableStyle)

INK, MUTED, LINE, BAR = (colors.HexColor(c) for c in ("#14231f", "#5d6b66", "#d9dfdc", "#b45f06"))
W = A4[0] - 36 * mm
_base = getSampleStyleSheet()["Normal"]
BODY = ParagraphStyle("b", _base, fontName="Helvetica", fontSize=9, leading=12.5, textColor=INK)
SMALL = ParagraphStyle("s", BODY, fontSize=7.8, leading=10.5, textColor=MUTED)
RIGHT = ParagraphStyle("r", BODY, alignment=TA_RIGHT)
H1 = ParagraphStyle("h1", BODY, fontName="Helvetica-Bold", fontSize=19, leading=23)
H2 = ParagraphStyle("h2", BODY, fontName="Helvetica-Bold", fontSize=12, leading=15, spaceBefore=10, spaceAfter=5)
MONTH = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def group_in(n):
    """Indian digit grouping: 1234567 -> 12,34,567."""
    s, sign = str(abs(round(n))), "-" if round(n) < 0 else ""
    head, tail = s[:-3], s[-3:]
    parts = []
    while head:
        parts.insert(0, head[-2:])
        head = head[:-2]
    return sign + ",".join(parts + [tail])


def inr(n):
    return "Rs " + group_in(n)


def text(s):  # built-in PDF fonts are Latin-1 only
    return escape(str(s).encode("latin-1", "replace").decode("latin-1"))


def crop_images(d, folder):
    """Original, detection and layout views, cropped to the roof with some context."""
    img = cv2.imread(str(folder / "image.png"))
    if img is None:
        raise FileNotFoundError("scene image")
    roof = np.array(d["roof"]["polygon"])
    (x0, y0), (x1, y1) = roof.min(0), roof.max(0)
    pad = max(x1 - x0, y1 - y0) * 0.35 + 15
    cx, cy, half = (x0 + x1) / 2, (y0 + y1) / 2, max(x1 - x0, y1 - y0) / 2 + pad
    h, w = img.shape[:2]
    a, b, c, e = (int(v) for v in (max(0, cx - half), max(0, cy - half), min(w, cx + half), min(h, cy + half)))
    k = max(1, min(8, round(900 / max(c - a, e - b))))
    base = cv2.resize(img[b:e, a:c], None, fx=k, fy=k, interpolation=cv2.INTER_CUBIC)

    def pts(p):
        return np.round((np.array(p) - [a, b]) * k).astype(np.int32)

    rings = [pts(d["roof"]["polygon"])] + [pts(r) for r in d["roof"]["holes"]]
    detected = base.copy()
    tint = base.copy()
    cv2.fillPoly(tint, rings, (36, 164, 255))
    detected = cv2.addWeighted(tint, 0.4, detected, 0.6, 0)
    cv2.polylines(detected, rings, True, (255, 255, 255), 3, cv2.LINE_AA)
    panels = base.copy()
    polys = [pts(p) for p in d["layout"]["panels"]]
    for p in polys:
        cv2.fillConvexPoly(panels, p, (110, 52, 20), cv2.LINE_AA)
        cv2.polylines(panels, [p], True, (245, 225, 200), 1, cv2.LINE_AA)
    cv2.polylines(panels, rings, True, (36, 164, 255), 3, cv2.LINE_AA)
    out = []
    for im in (base, detected, panels):
        out.append((io.BytesIO(cv2.imencode(".jpg", im, [cv2.IMWRITE_JPEG_QUALITY, 88])[1].tobytes()),
                    im.shape[1] / im.shape[0]))
    return out


def picture(item, width, max_h):
    buf, ratio = item
    w = min(width, max_h * ratio)
    return Image(buf, w, w / ratio)


def chart(monthly):
    h, base, top = 52 * mm, 14, 16
    d = Drawing(W, h)
    peak = max(monthly) or 1
    step, plot = W / 12, h - base - top
    d.add(Line(0, base, W, base, strokeColor=LINE, strokeWidth=0.7))
    for i, v in enumerate(monthly):
        x, bh = i * step, plot * v / peak
        d.add(Rect(x + step * 0.19, base, step * 0.62, bh, fillColor=BAR, strokeColor=None))
        d.add(String(x + step / 2, base + bh + 3, group_in(v), fontSize=7, fillColor=INK, textAnchor="middle"))
        d.add(String(x + step / 2, 3, MONTH[i], fontSize=7.5, fillColor=MUTED, textAnchor="middle"))
    return d


def table(rows, widths, header=False):
    data = [[c if not isinstance(c, str) else Paragraph(text(c), RIGHT if j == 1 and len(r) == 3 else BODY)
             for j, c in enumerate(r)] for r in rows]
    t = Table(data, widths, repeatRows=1 if header else 0)
    t.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, -1), 0.4, LINE), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                           ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
                           ("LEFTPADDING", (0, 0), (-1, -1), 2), ("RIGHTPADDING", (0, 0), (-1, -1), 6)]
                          + ([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eef2f0"))] if header else [])))
    return t


def footer(canvas, doc):
    canvas.saveState()
    canvas.setFont("Helvetica", 7.5)
    canvas.setFillColor(MUTED)
    canvas.drawString(18 * mm, 10 * mm, "SolarSite AI - preliminary desktop estimate, not an engineering survey")
    canvas.drawRightString(A4[0] - 18 * mm, 10 * mm, f"Page {doc.page}")
    canvas.restoreState()


def build(d, folder):
    r, roof, lay, a, im = d["results"], d["roof"], d["layout"], d["assumptions"], d["imagery"]
    original, detected, panels = crop_images(d, folder)
    payback = (f"{r['payback_years']} years" if r["payback_years"] is not None
               else f"Not within {a['lifetime_years']} years")
    ai = roof["method"] == "ai"
    outline = ("AI detection" + (f", {roof['confidence']:.0%} mean model probability" if roof["confidence"] else "")
               if ai else "Boundary drawn or corrected by the user")
    s = [Paragraph("Rooftop solar feasibility report", H1),
         Paragraph(f"<b>{text(d['name'])}</b>", BODY),
         Paragraph(f"{d['lat']:.6f}, {d['lon']:.6f} &nbsp;|&nbsp; Analysis #{d['id']} &nbsp;|&nbsp; "
                   f"{d['updated'][:10]}", SMALL), Spacer(1, 8)]
    kpis = [("Rooftop area", f"{roof['area_m2']:,.0f} m\u00b2"), ("Solar capacity", f"{r['capacity_kwp']:,.1f} kWp"),
            ("Annual generation", f"{group_in(r['annual_kwh'])} kWh"), ("Payback", payback)]
    cell = Table([[Paragraph(k, SMALL) for k, _ in kpis],
                  [Paragraph(f"<font size=13><b>{v}</b></font>", ParagraphStyle("k", BODY, leading=16)) for _, v in kpis]],
                 [W / 4] * 4)
    cell.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#eef2f0")),
                              ("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 6),
                              ("BOTTOMPADDING", (0, 1), (-1, 1), 8)]))
    s += [cell, Spacer(1, 10), picture(panels, W, 105 * mm),
          Paragraph("Proposed panel layout (blue) inside the rooftop boundary (orange), drawn on the source imagery.",
                    SMALL), Spacer(1, 6)]
    if d["warnings"]:
        s += [Paragraph("Check before relying on this report", H2)] + [Paragraph("- " + text(w), BODY) for w in d["warnings"]]
    s.append(PageBreak())
    half = W / 2 - 3 * mm
    pair = Table([[picture(original, half, 75 * mm), picture(detected, half, 75 * mm)],
                  [Paragraph("Original satellite image", SMALL), Paragraph("Rooftop boundary used", SMALL)]],
                 [W / 2] * 2)
    pair.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    widths = [W * 0.38, W * 0.24, W * 0.38]
    s += [Paragraph("Rooftop", H2), pair, table([
        ("Quantity", "Value", "Basis"),
        ("Rooftop area", f"{roof['area_m2']:,.1f} m\u00b2", "Measured from imagery. " + outline),
        ("Perimeter", f"{roof['perimeter_m']:,.1f} m", "Measured from imagery"),
        ("Usable area", f"{lay['usable_area_m2']:,.1f} m\u00b2", f"Estimate: assumed {a['usable_fraction']:.0%} usable share"),
        ("Image resolution", f"{im['gsd_m'][0]:.2f} x {im['gsd_m'][1]:.2f} m/px",
         "From image georeferencing" if im["georef"] == "embedded" else "Entered by the user")], widths, True),
        Paragraph("Panel layout and energy", H2), table([
            ("Quantity", "Value", "Basis"),
            ("Solar panels", f"{lay['count']:,}", "Estimate: geometric layout"
             + (", capped by usable share" if lay["limited_by"] == "usable_fraction" else "")),
            ("Panel facing / tilt", f"{lay['azimuth_deg']:.0f}\u00b0 / {a['tilt_deg']:.0f}\u00b0", "Compass bearing the panels face"),
            ("Row gap / edge setback", f"{lay['row_gap_m']:.2f} / {a['setback_m']:.2f} m", "Computed or set by the user"),
            ("Installed capacity", f"{r['capacity_kwp']:,.2f} kWp", f"{a['panel_watt']:.0f} W panels"),
            ("Daily generation", f"{r['daily_kwh']:,.1f} kWh", "Estimate, yearly average"),
            ("Monthly generation", f"{group_in(r['average_monthly_kwh'])} kWh", "Estimate, yearly average"),
            ("Annual generation", f"{group_in(r['annual_kwh'])} kWh", "Estimate, first year"),
            ("Carbon reduction", f"{r['co2_tonnes_year']:,.1f} t CO2/year", f"Estimate at {a['co2_kg_per_kwh']} kg/kWh")],
            widths, True), PageBreak(),
        Paragraph("Estimated monthly generation (kWh)", H2), chart(r["monthly_kwh"]),
        Paragraph(f"Horizontal irradiation from {text(d['irradiation']['source'])}: "
                  f"{sum(d['irradiation']['ghi']) / 12:.2f} kWh/m\u00b2/day on average. {text(d['irradiation']['period'])}", SMALL),
        Paragraph("Financial estimate", H2), table([
            ("Quantity", "Value", "Basis"),
            ("Installation cost", inr(r["cost_inr"]), f"{inr(a['cost_per_kwp_inr'])} per kWp"),
            ("Cost after subsidy", inr(r["net_cost_inr"]), f"Subsidy entered: {inr(a['subsidy_inr'])}"),
            ("Monthly savings", inr(r["monthly_savings_inr"]), "First year, before maintenance"),
            ("Annual savings", inr(r["annual_savings_inr"]), "First year, before maintenance"),
            ("Annual maintenance", inr(r["annual_om_inr"]), f"{a['om_pct_of_cost']}% of installation cost"),
            ("Payback period", payback, "Undiscounted, after maintenance"),
            (f"Net savings, {a['lifetime_years']} years", inr(r["lifetime_net_savings_inr"]), "After cost and maintenance"),
            ("Return on investment", f"{r['roi_pct']:,.0f}%" if r["roi_pct"] is not None else "n/a", "Lifetime net savings / cost")],
            widths, True)]
    labels = [("panel_watt", "Panel wattage", "W"), ("panel_length_m", "Panel length", "m"),
              ("panel_width_m", "Panel width", "m"), ("performance_ratio", "Performance ratio", ""),
              ("tariff_inr_per_kwh", "Electricity tariff", "Rs/kWh"), ("tariff_escalation_pct", "Tariff increase", "%/year"),
              ("self_use_pct", "Energy used on site", "%"), ("export_rate_inr_per_kwh", "Export rate", "Rs/kWh"),
              ("degradation_pct", "Panel degradation", "%/year"), ("lifetime_years", "System lifetime", "years")]
    cells = [f"{n}: {a[k]:g} {u}".strip() for k, n, u in labels]
    s += [KeepTogether([Paragraph("Other assumptions", H2),
                        table([(cells[i], cells[i + 1]) for i in range(0, len(cells), 2)], [W / 2] * 2)]),
          CondPageBreak(60 * mm), Paragraph("Method and limitations", H2)]
    notes = [
        f"Imagery: {text(', '.join(im['tiles'][:4]))}{' and others' if len(im['tiles']) > 4 else ''} ({text(im['crs'])}). "
        "The image may not show the building as it is today.",
        "Rooftops are outlined by a U-Net with a ResNet34 encoder. On its held-out test set it scored 66.2% IoU and 79.7% "
        "Dice. That data was not from Mumbai, so accuracy here has not been measured.",
        "Area is computed in a projected coordinate system (UTM). It is the plan-view area: a sloping roof has more surface.",
        "Shading, roof pitch, tanks, stairwells, parapets, building height and structural strength were not assessed. "
        "The usable share is an assumption that stands in for them.",
        "Costs, tariffs and incentives are editable assumptions, not quotes. A site survey and an installer's quotation "
        "are needed before any decision."]
    s += [Paragraph("- " + n, BODY) for n in notes]
    out = io.BytesIO()
    SimpleDocTemplate(out, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm, bottomMargin=18 * mm,
                      title=f"Solar feasibility - {d['name']}", author="SolarSite AI").build(s, onFirstPage=footer, onLaterPages=footer)
    return out.getvalue()
