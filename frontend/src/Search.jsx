import { MapPin, Search as Icon } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { api } from './api'

export default function Search({ onPick, value }) {
  const [q, setQ] = useState('')
  const [hits, setHits] = useState([])
  const [open, setOpen] = useState(false)
  const [active, setActive] = useState(0)
  const [note, setNote] = useState('')
  const typed = useRef(false)

  useEffect(() => { typed.current = false; setQ(value || ''); setOpen(false) }, [value])
  useEffect(() => {
    if (!typed.current || !q.trim()) { setHits([]); setNote(''); return }
    const ctl = new AbortController()
    const t = setTimeout(async () => {
      try {
        const r = await api('/geocode?q=' + encodeURIComponent(q), { signal: ctl.signal })
        setHits(r); setActive(0); setOpen(true)
        setNote(r.length ? '' : q.trim().length < 3 ? 'Type at least 3 letters.' : 'No places found.')
      } catch (e) { if (e.name !== 'AbortError') { setHits([]); setNote(e.message); setOpen(true) } }
    }, 300)
    return () => { clearTimeout(t); ctl.abort() }
  }, [q])

  const pick = h => { typed.current = false; setQ(h.label); setOpen(false); onPick({ lat: h.lat, lon: h.lon, name: h.label }) }
  const key = e => {
    if (e.key === 'ArrowDown') { e.preventDefault(); setActive(a => Math.min(a + 1, hits.length - 1)) }
    if (e.key === 'ArrowUp') { e.preventDefault(); setActive(a => Math.max(a - 1, 0)) }
    if (e.key === 'Enter' && open && hits[active]) pick(hits[active])
    if (e.key === 'Escape') setOpen(false)
  }
  return (
    <div className="relative min-w-0 flex-1 max-w-2xl" onBlur={e => !e.currentTarget.contains(e.relatedTarget) && setOpen(false)}>
      <Icon size={17} className="absolute left-3 top-1/2 -translate-y-1/2 text-muted" />
      <input className="field !py-2 !pl-9" value={q} role="combobox" aria-expanded={open} aria-controls="places" aria-label="Building name, address or coordinates"
        placeholder="Building, address or coordinates (19.0760, 72.8777)" autoComplete="off" onKeyDown={key}
        onFocus={() => hits.length && setOpen(true)} onChange={e => { typed.current = true; setQ(e.target.value) }} />
      {open && (hits.length > 0 || note) && (
        <ul id="places" role="listbox" className="absolute inset-x-0 top-full z-[1200] mt-1 max-h-80 overflow-auto rounded-md border border-line bg-white py-1 text-ink shadow-lg">
          {note && <li className="px-3 py-2 text-muted">{note}</li>}
          {hits.map((h, i) => (
            <li key={i} role="option" aria-selected={i === active} onMouseDown={e => { e.preventDefault(); pick(h) }} onMouseEnter={() => setActive(i)}
              className={`flex cursor-pointer gap-2 px-3 py-2 ${i === active ? 'bg-wash' : ''}`}>
              <MapPin size={16} className="mt-0.5 shrink-0 text-muted" />
              <span className="min-w-0"><span className="block truncate font-medium">{h.name || h.label}</span><span className="block truncate text-xs text-muted">{h.detail}</span></span>
            </li>))}
        </ul>)}
    </div>
  )
}
