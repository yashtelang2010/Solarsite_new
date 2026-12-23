import { Download, TriangleAlert } from 'lucide-react'
import { useEffect, useState } from 'react'
import { inr, num } from './api'

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

function Chart({ values }) {
  const [hover, setHover] = useState(null)
  const peak = Math.max(...values) || 1, W = 360, H = 130
  return (
    <div className="relative">
      <svg viewBox={`0 0 ${W} ${H + 18}`} className="w-full" role="img" aria-label="Estimated electricity generation by month in kWh">
        {[0.5, 1].map(f => <line key={f} x1="0" x2={W} y1={H - (H - 14) * f} y2={H - (H - 14) * f} stroke="#d9dfdc" />)}
        <text x="0" y="9" fontSize="9" fill="#5d6b66">{num(peak)} kWh</text>
        {values.map((v, i) => {
          const x = i * 30 + 5, h = (H - 14) * v / peak, r = Math.min(4, h)
          return <g key={i} tabIndex={0} aria-label={`${MONTHS[i]}: ${num(v)} kWh`} onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)} onFocus={() => setHover(i)} onBlur={() => setHover(null)}>
            <rect x={i * 30} y="0" width="30" height={H + 18} fill="transparent" />
            <path d={`M${x} ${H}V${H - h + r}q0 ${-r} ${r} ${-r}h${20 - 2 * r}q${r} 0 ${r} ${r}V${H}z`} fill="#b45f06" opacity={hover === null || hover === i ? 1 : 0.5} />
            <text x={x + 10} y={H + 13} fontSize="9.5" textAnchor="middle" fill="#5d6b66">{MONTHS[i]}</text>
          </g>
        })}
        <line x1="0" x2={W} y1={H} y2={H} stroke="#9aa8a2" />
      </svg>
      {hover !== null && <div className="pointer-events-none absolute -top-2 -translate-x-1/2 rounded bg-ink px-2 py-1 text-xs whitespace-nowrap text-white" style={{ left: `${Math.min(88, Math.max(12, (hover * 30 + 15) / W * 100))}%` }}>{MONTHS[hover]}: {num(values[hover])} kWh</div>}
      <details className="text-xs text-muted"><summary className="cursor-pointer py-1">Show as table</summary>
        <table className="w-full tabular-nums"><tbody>{values.map((v, i) => <tr key={i} className="border-b border-line"><th className="py-1 text-left font-normal">{MONTHS[i]}</th><td className="text-right text-ink">{num(v)} kWh</td></tr>)}</tbody></table>
      </details>
    </div>
  )
}

const Rows = ({ rows }) => <dl>{rows.map(([k, v, note]) => (
  <div key={k} className="flex items-baseline justify-between gap-4 border-b border-line py-1.5">
    <dt>{k}{note && <span className="block text-xs text-muted">{note}</span>}</dt><dd className="text-right font-semibold tabular-nums">{v}</dd>
  </div>))}</dl>

const Section = ({ title, tag, children }) => <section className="px-4 pt-4">
  <h3 className="mb-1 flex items-baseline justify-between font-bold">{title}<span className="text-xs font-normal text-muted">{tag}</span></h3>{children}</section>

const GROUPS = [
  ['Panels and layout', [['panel_watt', 'Panel wattage', 'W'], ['panel_length_m', 'Panel length', 'm'], ['panel_width_m', 'Panel width', 'm'], ['tilt_deg', 'Tilt', '°'],
    ['setback_m', 'Edge setback', 'm'], ['panel_gap_m', 'Gap between panels', 'm'], ['row_gap_m', 'Row gap (blank = automatic)', 'm'], ['usable_fraction', 'Usable roof share', '0–1'], ['performance_ratio', 'Performance ratio', '0–1']]],
  ['Costs and savings', [['cost_per_kwp_inr', 'Installation cost', '₹/kWp'], ['subsidy_inr', 'Subsidy', '₹'], ['tariff_inr_per_kwh', 'Electricity tariff', '₹/kWh'], ['tariff_escalation_pct', 'Tariff increase', '%/yr'],
    ['self_use_pct', 'Used on site', '%'], ['export_rate_inr_per_kwh', 'Export rate', '₹/kWh'], ['om_pct_of_cost', 'Maintenance', '% of cost/yr'], ['degradation_pct', 'Panel degradation', '%/yr'], ['lifetime_years', 'Lifetime', 'years'], ['co2_kg_per_kwh', 'Grid emissions', 'kg CO₂/kWh']]],
]

function Assumptions({ value, defaults, onApply, busy }) {
  const [f, setF] = useState(value)
  useEffect(() => setF(value), [value])
  const efficiency = f.panel_watt / (f.panel_length_m * f.panel_width_m) / 10
  const submit = e => {
    e.preventDefault()
    onApply(Object.fromEntries(Object.entries(f).map(([k, v]) => [k, k === 'orientation' ? v : v === '' || v === null ? (k === 'row_gap_m' ? null : defaults[k]) : Number(v)])))
  }
  return (
    <form onSubmit={submit} className="space-y-3">
      <label className="block text-xs">Panel direction
        <select className="field mt-1 text-sm" value={f.orientation} onChange={e => setF({ ...f, orientation: e.target.value })}>
          <option value="roof">Follow the roof edges, facing nearest to south</option><option value="south">Exactly south</option>
        </select></label>
      {GROUPS.map(([title, fields]) => <fieldset key={title}><legend className="mb-1 font-semibold">{title}</legend>
        <div className="grid grid-cols-2 gap-x-3 gap-y-2">{fields.map(([k, label, unit]) => <label key={k} className="flex flex-col justify-end text-xs">{label} <span className="text-muted">{unit}</span>
          <input type="number" step="any" className="field mt-0.5 text-sm" value={f[k] ?? ''} placeholder={k === 'row_gap_m' ? 'automatic' : ''} onChange={e => setF({ ...f, [k]: e.target.value })} /></label>)}</div></fieldset>)}
      <p className="text-xs text-muted">Panel efficiency from these values: {Number.isFinite(efficiency) ? efficiency.toFixed(1) : '–'}%</p>
      <div className="flex gap-2"><button className="btn btn-main flex-1" disabled={busy}>Recalculate</button><button type="button" className="btn" onClick={() => setF(defaults)}>Reset values</button></div>
    </form>
  )
}

export default function Results({ d, defaults, onApply, busy }) {
  const r = d.results, L = d.layout, a = d.assumptions
  return (
    <div className="pb-6">
      <header className="border-b border-line px-4 py-3">
        <h2 className="text-lg leading-snug font-bold break-words">{d.name}</h2>
        <p className="text-xs text-muted">{d.lat.toFixed(5)}, {d.lon.toFixed(5)}</p>
      </header>
      <div className="grid grid-cols-2 gap-px border-b border-line bg-line">
        {[['Rooftop area', num(d.roof.area_m2), 'm²'], ['Solar capacity', num(r.capacity_kwp, 1), 'kWp'], ['Yearly generation', num(r.annual_kwh), 'kWh'],
          ['Payback', r.payback_years ?? '–', r.payback_years !== null ? 'years' : `over ${a.lifetime_years} years`]].map(([k, v, u]) =>
          <div key={k} className="bg-white px-4 py-3"><p className="text-xs text-muted">{k}</p><p className="text-2xl font-bold">{v} <span className="text-sm font-normal text-muted">{u}</span></p></div>)}
      </div>
      {d.warnings.length > 0 && <ul className="mx-4 mt-4 space-y-1 rounded-md border border-[#e5c07b] bg-[#fff8e8] p-3 text-[13px]">
        {d.warnings.map(w => <li key={w} className="flex gap-2"><TriangleAlert size={15} className="mt-0.5 shrink-0 text-bar" />{w}</li>)}</ul>}
      <div className="px-4 pt-4"><a className="btn btn-main w-full" href={`/api/analyses/${d.id}/report.pdf`} download><Download size={16} />Download PDF report</a></div>
      <Section title="Rooftop" tag="Measured from imagery"><Rows rows={[
        ['Rooftop area', `${num(d.roof.area_m2, 1)} m²`, d.roof.method === 'ai' ? `AI boundary, ${Math.round(d.roof.confidence * 100)}% mean model probability` : 'Boundary set by you'],
        ['Perimeter', `${num(d.roof.perimeter_m, 1)} m`]]} /></Section>
      <Section title="Panels and energy" tag="Estimated"><Rows rows={[
        ['Usable area', `${num(L.usable_area_m2, 1)} m²`, `Assumes ${Math.round(a.usable_fraction * 100)}% of the roof is usable`],
        ['Solar panels', num(L.count), L.limited_by === 'usable_fraction' ? `${num(L.geometric_fit)} would fit without the usable share limit` : 'Limited by the roof shape'],
        ['Panels face', `${Math.round(L.azimuth_deg)}°`, `Compass bearing. Tilt ${a.tilt_deg}°, row gap ${L.row_gap_m} m`],
        ['Daily generation', `${num(r.daily_kwh, 1)} kWh`], ['Monthly generation', `${num(r.average_monthly_kwh)} kWh`], ['Yearly generation', `${num(r.annual_kwh)} kWh`],
        ['Carbon reduction', `${num(r.co2_tonnes_year, 1)} t CO₂/yr`, `${num(r.co2_tonnes_lifetime)} t over ${a.lifetime_years} years`]]} /></Section>
      <Section title="Generation by month" tag="Estimated"><Chart values={r.monthly_kwh} />
        <p className="text-xs text-muted">Solar radiation: {d.irradiation.source}, {(d.irradiation.ghi.reduce((x, y) => x + y) / 12).toFixed(2)} kWh/m²/day on average.</p></Section>
      <Section title="Finances" tag="Estimated"><Rows rows={[
        ['Installation cost', inr(r.cost_inr), a.subsidy_inr ? `${inr(r.net_cost_inr)} after subsidy` : null], ['Monthly savings', inr(r.monthly_savings_inr)], ['Yearly savings', inr(r.annual_savings_inr), 'First year, before maintenance'],
        ['Yearly maintenance', inr(r.annual_om_inr)], ['Payback', r.payback_years !== null ? `${r.payback_years} years` : 'Not reached'], [`Net savings over ${a.lifetime_years} years`, inr(r.lifetime_net_savings_inr), 'After cost and maintenance'],
        ['Return on investment', r.roi_pct !== null ? `${num(r.roi_pct)}%` : '–']]} /></Section>
      <Section title="Assumptions" tag="Editable"><Assumptions value={a} defaults={defaults} onApply={onApply} busy={busy} /></Section>
      <p className="px-4 pt-4 text-xs text-muted">Shading, roof slope, obstacles and structural strength are not assessed. A site survey is needed before installation.</p>
    </div>
  )
}
