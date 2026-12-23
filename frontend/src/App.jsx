import { ArrowLeft, History, LoaderCircle, MapPinned, Satellite, Search as Find, Sun, Trash2, Upload, X } from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'
import { api, num } from './api'
import MapView from './MapView'
import Results from './Results'
import Search from './Search'
import Viewer from './Viewer'

function HistoryList({ onOpen, onDeleted }) {
  const [q, setQ] = useState(''), [rows, setRows] = useState(null), [err, setErr] = useState('')
  const load = useCallback(() => api('/analyses?q=' + encodeURIComponent(q)).then(r => { setRows(r); setErr('') }).catch(e => setErr(e.message)), [q])
  useEffect(() => { const t = setTimeout(load, 150); return () => clearTimeout(t) }, [load])
  const del = async r => {
    if (!window.confirm(`Delete the saved analysis "${r.name}"? This cannot be undone.`)) return
    try { await api('/analyses/' + r.id, { method: 'DELETE' }); onDeleted(r.id); load() } catch (e) { setErr(e.message) }
  }
  return <div className="p-4">
    <input className="field" placeholder="Filter by name" aria-label="Filter saved analyses" value={q} onChange={e => setQ(e.target.value)} />
    {err && <p className="mt-3 text-red-700">{err}</p>}
    {rows?.length === 0 && <p className="mt-4 text-muted">{q ? 'No saved analysis matches.' : 'Analyses are saved here automatically.'}</p>}
    <ul className="mt-2">{rows?.map(r => <li key={r.id} className="flex items-center gap-2 border-b border-line">
      <button className="min-w-0 flex-1 py-2.5 text-left hover:text-pine-2" onClick={() => onOpen(r.id)}>
        <span className="block truncate font-semibold">{r.name}</span>
        <span className="text-xs text-muted">{num(r.roof_area)} m², {num(r.capacity, 1)} kWp, {new Date(r.updated).toLocaleDateString('en-IN')}</span></button>
      <button className="btn !border-0 !p-2" aria-label={`Delete ${r.name}`} title="Delete" onClick={() => del(r)}><Trash2 size={16} /></button></li>)}</ul>
  </div>
}

function UploadForm({ place, onUpload, busy }) {
  const [file, setFile] = useState(null), [gsd, setGsd] = useState('')
  return <form className="space-y-3 p-4" onSubmit={e => { e.preventDefault(); onUpload(file, gsd) }}>
    <h2 className="text-lg font-bold">Upload a satellite image</h2>
    <p className="text-muted">Use this for places outside the Mumbai imagery. Rooftops must be seen from directly above.</p>
    <label className="block font-semibold">Image (GeoTIFF, PNG or JPEG)
      <input type="file" required accept=".tif,.tiff,.png,.jpg,.jpeg" className="field mt-1 font-normal" onChange={e => setFile(e.target.files[0])} /></label>
    <label className="block font-semibold">Ground resolution, metres per pixel
      <input type="number" step="any" min="0.05" max="2" className="field mt-1 font-normal" placeholder="for example 0.3" value={gsd} onChange={e => setGsd(e.target.value)} />
      <span className="text-xs font-normal text-muted">Leave blank for a GeoTIFF, which already contains it. All areas depend on this number.</span></label>
    <p className="text-xs text-muted">{place ? `Image centre: ${place.lat.toFixed(5)}, ${place.lon.toFixed(5)} (the map marker)` : 'For PNG and JPEG, first place the map marker at the centre of the image.'}</p>
    <button className="btn btn-main w-full" disabled={!file || busy}><Upload size={16} />Detect rooftops</button>
  </form>
}

export default function App() {
  const [health, setHealth] = useState(null), [coverage, setCoverage] = useState(null)
  const [place, setPlace] = useState(null), [scene, setScene] = useState(null)
  const [selected, setSelected] = useState(null), [outline, setOutline] = useState(null), [manual, setManual] = useState(false)
  const [analysis, setAnalysis] = useState(null), [settings, setSettings] = useState(null)
  const [tab, setTab] = useState('map'), [panel, setPanel] = useState('main')
  const [busy, setBusy] = useState(''), [error, setError] = useState(null)
  const moveId = useRef(0)

  useEffect(() => {
    api('/health').then(h => { setHealth(h); setSettings(s => s || h.defaults) }).catch(e => setError({ message: e.message }))
    api('/coverage').then(setCoverage).catch(() => {})
  }, [])

  const run = async (label, fn) => {
    setBusy(label); setError(null)
    try { await fn() } catch (e) { setError({ message: e.message, nearest: e.data?.nearest }) } finally { setBusy('') }
  }
  const choose = p => { moveId.current++; setPlace({ ...p, fly: true }); setTab('map'); setError(null) }
  const move = async ({ lat, lon }) => {
    const id = ++moveId.current
    setPlace({ lat, lon, name: `${lat.toFixed(5)}, ${lon.toFixed(5)}` }); setError(null)
    if (!health?.geocoding) return
    try { const r = await api(`/reverse?lat=${lat}&lon=${lon}`); if (r && id === moveId.current) setPlace(p => ({ ...p, fly: false, name: r.label })) } catch { /* the coordinates stay as the name */ }
  }

  const calculate = async (sc, { id = null, polygon = null, assumptions = settings, analysisId = null, name }) => {
    const d = await api('/analyses', { json: { scene_id: sc.id, building_id: id, polygon, assumptions: assumptions || {}, analysis_id: analysisId, name: name || sc.name } })
    setAnalysis(d); setOutline(d.roof.polygon); setPanel('main')
  }
  const showScene = async sc => {
    setScene(sc); setAnalysis(null); setManual(false); setSelected(sc.selected_id); setTab('image'); setPanel('main')
    setOutline(sc.buildings.find(b => b.id === sc.selected_id)?.polygon || null)
    if (sc.selected_id !== null) { setBusy('Calculating solar potential'); await calculate(sc, { id: sc.selected_id }) }
  }
  const find = () => run('Finding the building in the satellite image', async () => showScene(await api('/find-building', { json: { lat: place.lat, lon: place.lon, name: place.name } })))
  const upload = (file, gsd) => run('Detecting rooftops in your image', async () => {
    const f = new FormData(); f.append('file', file)
    if (gsd) f.append('gsd', gsd)
    if (place) { f.append('lat', place.lat); f.append('lon', place.lon) }
    const sc = await api('/upload', { form: f })
    setPlace({ lat: sc.lat, lon: sc.lon, name: sc.name, fly: true })
    await showScene(sc)
  })
  const select = id => run('Calculating solar potential', async () => {
    setSelected(id); setManual(false); setAnalysis(null); setOutline(scene.buildings.find(b => b.id === id).polygon)
    await calculate(scene, { id }) // a different roof is a new analysis
  })
  const useOutline = (polygon, fresh) => run('Calculating solar potential', async () => {
    const id = fresh ? null : selected
    setSelected(id); setManual(true); setOutline(polygon)
    await calculate(scene, { id, polygon, analysisId: fresh ? null : analysis?.id })
  })
  const apply = a => run('Recalculating', async () => {
    await calculate(scene, { id: selected, polygon: manual ? outline : null, assumptions: a, analysisId: analysis.id, name: analysis.name })
    setSettings(a)
  })
  const open = id => run('Opening the saved analysis', async () => {
    const d = await api('/analyses/' + id), sc = await api('/scenes/' + d.scene_id)
    setScene(sc); setSelected(d.roof.building_id); setManual(d.roof.method === 'manual'); setOutline(d.roof.polygon); setAnalysis(d); setSettings(d.assumptions)
    setPlace({ lat: d.lat, lon: d.lon, name: d.name, fly: true }); setTab('image'); setPanel('main')
  })

  return (
    <div className="flex h-full flex-col">
      <header className="flex flex-wrap items-center gap-3 bg-pine px-4 py-2.5 text-white">
        <h1 className="flex items-center gap-2 text-lg font-bold"><Sun size={22} className="text-sun" />SolarSite AI</h1>
        <div className="order-last flex w-full min-w-0 gap-2 text-ink md:order-none md:w-auto md:flex-1">
          <Search onPick={choose} value={place?.name} />
          <button className="btn !border-sun !bg-sun hover:!brightness-105" disabled={!place || !!busy} onClick={find}><Find size={16} />Find Building</button>
        </div>
        <nav className="ml-auto flex gap-2 text-ink">
          <button className="btn" aria-pressed={panel === 'upload'} onClick={() => setPanel(p => (p === 'upload' ? 'main' : 'upload'))}><Upload size={16} />Upload</button>
          <button className="btn" aria-pressed={panel === 'history'} onClick={() => setPanel(p => (p === 'history' ? 'main' : 'history'))}><History size={16} />Saved</button>
        </nav>
      </header>
      {error && <div role="alert" className="flex items-center gap-3 border-b border-[#e3b2aa] bg-[#fdf0ee] px-4 py-2">
        <p className="flex-1">{error.message}</p>
        {error.nearest && <button className="btn" onClick={() => choose({ lat: error.nearest[0], lon: error.nearest[1], name: `${error.nearest[0].toFixed(5)}, ${error.nearest[1].toFixed(5)}` })}>Go to nearest imagery</button>}
        <button aria-label="Dismiss" onClick={() => setError(null)}><X size={18} /></button></div>}
      <main className="flex min-h-0 flex-1 flex-col lg:flex-row">
        <div className="relative min-h-[45vh] flex-1">
          <MapView place={place} onMove={move} coverage={coverage} scene={scene} analysis={analysis} visible={tab === 'map' || !scene} />
          {scene && tab === 'image' && <Viewer scene={scene} selectedId={selected} outline={outline} analysis={analysis} onSelect={select} onOutline={useOutline} busy={!!busy} />}
          {scene && <div className={`absolute z-[1000] flex overflow-hidden rounded-md border border-line bg-white shadow ${tab === 'image' ? 'right-3 top-16' : 'right-3 top-3'}`} role="group" aria-label="Main view">
            {[['map', MapPinned, 'Map'], ['image', Satellite, 'Satellite']].map(([k, I, label]) => <button key={k} aria-pressed={tab === k} onClick={() => setTab(k)}
              className={`flex items-center gap-1.5 px-3 py-2 font-semibold ${tab === k ? 'bg-pine text-white' : 'hover:bg-wash'}`}><I size={16} />{label}</button>)}</div>}
          {busy && <div role="status" className="absolute left-1/2 top-1/2 z-[1100] flex -translate-x-1/2 -translate-y-1/2 items-center gap-3 rounded-md bg-white px-5 py-3 font-semibold shadow-lg"><LoaderCircle size={20} className="animate-spin text-pine-2" />{busy}</div>}
        </div>
        <aside className="w-full shrink-0 overflow-auto border-l border-line bg-white lg:w-[400px]">
          {panel !== 'main' && <button className="flex items-center gap-1 px-4 pt-3 text-muted hover:text-ink" onClick={() => setPanel('main')}><ArrowLeft size={15} />Back</button>}
          {panel === 'history' ? <HistoryList onOpen={open} onDeleted={id => analysis?.id === id && setAnalysis(null)} />
            : panel === 'upload' ? <UploadForm place={place} onUpload={upload} busy={!!busy} />
            : analysis ? <Results d={analysis} defaults={health?.defaults || analysis.assumptions} onApply={apply} busy={!!busy} />
            : <div className="space-y-4 p-5">
              <h2 className="text-xl font-bold">{scene ? 'Choose a rooftop' : 'Check a rooftop for solar'}</h2>
              {scene ? <>{scene.warnings.map(w => <p key={w}>{w}</p>)}<p className="text-muted">Click an outlined rooftop in the image, or use Draw new to trace it yourself.</p></>
                : <><p>Search for a building or click it on the map, drag the marker onto its roof, then press Find Building.</p>
                  <p className="text-muted">The dashed outline shows where satellite imagery is available. Elsewhere, upload your own image.</p></>}
              {health && !health.imagery_tiles && <p className="rounded-md bg-[#fff8e8] p-3">No satellite imagery is installed. Run setup.bat, then reload this page.</p>}
              {health && !health.geocoding && <p className="rounded-md bg-[#fff8e8] p-3">Place search is off until GEOAPIFY_API_KEY is set in the .env file. Coordinates and map clicks work.</p>}
              {health && !health.model_ready && <p className="rounded-md bg-[#fdf0ee] p-3">The model file is missing, so rooftops cannot be detected.</p>}
            </div>}
        </aside>
      </main>
    </div>
  )
}
