import { Minus, Pencil, Plus, RotateCcw, Scan } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { pts } from './api'

const MODES = [['roof', 'Rooftop'], ['panels', 'Panels'], ['compare', 'Compare']]

export default function Viewer({ scene, selectedId, outline, analysis, onSelect, onOutline, busy }) {
  const full = [0, 0, scene.width, scene.height]
  const [view, setView] = useState(full)
  const [mode, setMode] = useState('roof')
  const [split, setSplit] = useState(50)
  const [edit, setEdit] = useState(null) // {points, drawing}
  const svg = useRef(), moved = useRef(false)
  const unit = view[2] / 700 // keeps handles about the same size on screen

  useEffect(() => { setView([0, 0, scene.width, scene.height]); setEdit(null); setMode('roof') }, [scene.id])
  useEffect(() => { if (analysis) setMode(m => (m === 'compare' ? m : 'panels')) }, [analysis?.id, analysis?.updated])

  const at = e => { const p = new DOMPoint(e.clientX, e.clientY).matrixTransform(svg.current.getScreenCTM().inverse()); return [p.x, p.y] }
  const inside = ([x, y]) => [Math.min(scene.width, Math.max(0, x)), Math.min(scene.height, Math.max(0, y))].map(v => Math.round(v * 100) / 100)
  const zoom = (k, c) => setView(([x, y, w, h]) => {
    const nw = Math.min(scene.width * 1.5, Math.max(30, w * k)), f = nw / w
    const [cx, cy] = c || [x + w / 2, y + h / 2]
    return [cx - (cx - x) * f, cy - (cy - y) * f, nw, h * f]
  })
  useEffect(() => {
    const el = svg.current, wheel = e => { e.preventDefault(); zoom(e.deltaY > 0 ? 1.2 : 1 / 1.2, at(e)) }
    el.addEventListener('wheel', wheel, { passive: false })
    return () => el.removeEventListener('wheel', wheel)
  }, [scene.id])

  const track = (onMove) => {
    const up = () => { window.removeEventListener('pointermove', onMove); window.removeEventListener('pointerup', up); window.removeEventListener('pointercancel', up) }
    window.addEventListener('pointermove', onMove); window.addEventListener('pointerup', up); window.addEventListener('pointercancel', up)
  }
  const pan = e => {
    if (e.button) return
    moved.current = false
    const sx = e.clientX, sy = e.clientY, start = view, scale = 1 / svg.current.getScreenCTM().a
    track(m => {
      const dx = m.clientX - sx, dy = m.clientY - sy
      if (Math.hypot(dx, dy) > 4) moved.current = true
      if (moved.current) setView([start[0] - dx * scale, start[1] - dy * scale, start[2], start[3]])
    })
  }
  const dragPoint = i => e => {
    e.stopPropagation()
    moved.current = true // a drag that ends on the image must not add a point
    track(m => { const p = inside(at(m)); setEdit(s => ({ ...s, points: s.points.map((q, j) => (j === i ? p : q)) })) })
  }
  const insert = (i, p) => e => {
    e.stopPropagation()
    setEdit(s => ({ ...s, points: [...s.points.slice(0, i + 1), p, ...s.points.slice(i + 1)] }))
  }
  const remove = i => setEdit(s => (s.points.length > 3 ? { ...s, points: s.points.filter((_, j) => j !== i) } : s))
  const click = e => { if (!moved.current && edit?.drawing) { const p = inside(at(e)); setEdit(s => ({ ...s, points: [...s.points, p] })) } }

  const compare = mode === 'compare' && !edit, showPanels = mode === 'panels' && analysis && !edit
  const cut = scene.width * split / 100
  return (
    <div className="absolute inset-0 flex flex-col bg-[#0d1916]">
      <div className="flex flex-wrap items-center gap-2 border-b border-line bg-white px-3 py-2">
        {!edit ? <>
          <div className="flex overflow-hidden rounded-md border border-line" role="group" aria-label="Image view">
            {MODES.map(([k, label]) => <button key={k} aria-pressed={mode === k} disabled={k === 'panels' && !analysis} onClick={() => setMode(k)}
              className={`px-3 py-1.5 font-semibold disabled:opacity-40 ${mode === k ? 'bg-pine text-white' : 'bg-white hover:bg-wash'}`}>{label}</button>)}
          </div>
          <button className="btn" disabled={!outline || busy} onClick={() => setEdit({ points: outline.map(p => [...p]), drawing: false })}><Pencil size={15} />Edit boundary</button>
          <button className="btn" disabled={busy} onClick={() => setEdit({ points: [], drawing: true })}><Scan size={15} />Draw new</button>
        </> : <>
          <span className="mr-auto text-muted">{edit.drawing ? 'Click each corner of the roof, then use the boundary.' : 'Drag points to move them. Click a small dot to add a point, double-click a point to remove it.'}</span>
          {edit.drawing && <button className="btn" disabled={!edit.points.length} onClick={() => setEdit(s => ({ ...s, points: s.points.slice(0, -1) }))}>Undo point</button>}
          <button className="btn" onClick={() => setEdit(null)}>Cancel</button>
          <button className="btn btn-main" disabled={edit.points.length < 3} onClick={() => { onOutline(edit.points, edit.drawing); setEdit(null) }}>Use this boundary</button>
        </>}
      </div>
      <div className="relative min-h-0 flex-1">
        <svg ref={svg} viewBox={view.join(' ')} className={`h-full w-full touch-none select-none ${edit?.drawing ? 'cursor-crosshair' : 'cursor-grab'}`}
          onPointerDown={pan} onClick={click} role="img" aria-label="Satellite image with rooftop detection">
          <image href={`/api/scenes/${scene.id}/image.png`} width={scene.width} height={scene.height} preserveAspectRatio="none" />
          {compare && <>
            <clipPath id="right"><rect x={cut} y="0" width={scene.width - cut} height={scene.height} /></clipPath>
            <image href={`/api/scenes/${scene.id}/mask.png`} width={scene.width} height={scene.height} preserveAspectRatio="none" clipPath="url(#right)" />
            <line x1={cut} x2={cut} y1="0" y2={scene.height} stroke="#fff" strokeWidth={2 * unit} />
          </>}
          {!compare && !edit && scene.buildings.map(b => (
            <polygon key={b.id} points={pts(b.polygon)} className="cursor-pointer" fill={mode === 'roof' ? 'rgb(255 255 255 / .1)' : 'transparent'}
              stroke={mode === 'roof' ? '#fff' : 'rgb(255 255 255 / .25)'} strokeWidth={1.2 * unit} onClick={() => !moved.current && !busy && onSelect(b.id)}>
              <title>{`${b.area_m2} m², ${Math.round(b.confidence * 100)}% model probability. Click to analyse.`}</title>
            </polygon>))}
          {!compare && !edit && outline && <g pointerEvents="none">
            <polygon points={pts(outline)} fill={showPanels ? 'none' : 'rgb(242 169 59 / .4)'} stroke="#f2a93b" strokeWidth={2.5 * unit} strokeLinejoin="round" />
            {showPanels && <>
              {analysis.roof.holes.map((h, i) => <polygon key={i} points={pts(h)} fill="none" stroke="#f2a93b" strokeWidth={1.5 * unit} />)}
              {analysis.layout.setback_outline.map((h, i) => <polygon key={i} points={pts(h)} fill="none" stroke="#fff" strokeWidth={unit} strokeDasharray={`${4 * unit} ${3 * unit}`} />)}
              {analysis.layout.panels.map((p, i) => <polygon key={i} points={pts(p)} fill="#16386b" stroke="#cfe0f5" strokeWidth={0.35} />)}
            </>}
          </g>}
          {!edit && scene.marker && <g pointerEvents="none"><circle cx={scene.marker[0]} cy={scene.marker[1]} r={5 * unit} fill="#123c33" stroke="#fff" strokeWidth={2 * unit} /></g>}
          {edit && <>
            {edit.drawing ? <polyline points={pts(edit.points)} fill="rgb(242 169 59 / .25)" stroke="#f2a93b" strokeWidth={2 * unit} pointerEvents="none" />
              : <polygon points={pts(edit.points)} fill="rgb(242 169 59 / .25)" stroke="#f2a93b" strokeWidth={2 * unit} pointerEvents="none" />}
            {!edit.drawing && edit.points.map((p, i) => {
              const q = edit.points[(i + 1) % edit.points.length], m = [(p[0] + q[0]) / 2, (p[1] + q[1]) / 2]
              return <circle key={'m' + i} cx={m[0]} cy={m[1]} r={3.5 * unit} fill="#f2a93b" className="cursor-copy" onPointerDown={e => e.stopPropagation()} onClick={insert(i, m)} />
            })}
            {edit.points.map((p, i) => <circle key={i} cx={p[0]} cy={p[1]} r={6 * unit} fill="#fff" stroke="#123c33" strokeWidth={2 * unit} className="cursor-move"
              onPointerDown={dragPoint(i)} onClick={e => e.stopPropagation()} onDoubleClick={() => remove(i)} />)}
          </>}
        </svg>
        <div className="absolute bottom-3 right-3 flex flex-col gap-1">
          {[[Plus, 'Zoom in', () => zoom(1 / 1.4)], [Minus, 'Zoom out', () => zoom(1.4)], [RotateCcw, 'Reset view', () => setView(full)]].map(([I, label, f]) =>
            <button key={label} className="btn !p-2" title={label} aria-label={label} onClick={f}><I size={16} /></button>)}
        </div>
        {compare && <label className="absolute inset-x-0 bottom-4 mx-auto flex w-[min(26rem,70%)] items-center gap-3 rounded-md bg-white px-3 py-2 text-xs font-semibold">
          Original<input type="range" min="0" max="100" value={split} onChange={e => setSplit(+e.target.value)} className="flex-1 accent-pine" aria-label="Comparison position" />AI detection</label>}
      </div>
      <p className="bg-white px-3 py-1.5 text-xs text-muted">
        {scene.buildings.length} rooftops detected. Resolution {scene.gsd_m[0].toFixed(2)} × {scene.gsd_m[1].toFixed(2)} m per pixel ({scene.georef === 'user' ? 'entered by you' : 'from the image'}). {scene.crs}
      </p>
    </div>
  )
}
