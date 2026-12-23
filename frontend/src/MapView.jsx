import L from 'leaflet'
import { useEffect, useRef } from 'react'

const pin = L.divIcon({
  className: '', iconSize: [30, 40], iconAnchor: [15, 39],
  html: '<svg width="30" height="40" viewBox="0 0 30 40"><path d="M15 39C15 39 28 24 28 14A13 13 0 0 0 2 14C2 24 15 39 15 39Z" fill="#123c33" stroke="#fff" stroke-width="2"/><circle cx="15" cy="14" r="5" fill="#f2a93b"/></svg>',
})

export default function MapView({ place, onMove, coverage, scene, analysis, visible }) {
  const el = useRef(), map = useRef(), marker = useRef(), extra = useRef(), move = useRef(onMove), fitted = useRef(false)
  move.current = onMove

  useEffect(() => {
    const m = map.current = L.map(el.current, { zoomControl: false }).setView([19.076, 72.877], 12)
    L.control.zoom({ position: 'bottomright' }).addTo(m)
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', { maxZoom: 21, maxNativeZoom: 19, attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors' }).addTo(m)
    extra.current = L.layerGroup().addTo(m)
    m.on('click', e => { const p = e.latlng.wrap(); move.current({ lat: p.lat, lon: p.lng }) })
    const ro = new ResizeObserver(() => m.invalidateSize())
    ro.observe(el.current)
    return () => { ro.disconnect(); m.remove(); marker.current = null }
  }, [])

  useEffect(() => {
    if (!coverage?.geometry) return
    const layer = L.geoJSON(coverage, { interactive: false, style: { color: '#123c33', weight: 2, dashArray: '6 5', fillColor: '#f2a93b', fillOpacity: 0.07 } }).addTo(map.current)
    if (!fitted.current && !marker.current) map.current.fitBounds(layer.getBounds(), { padding: [20, 20] })
    fitted.current = true
    return () => layer.remove()
  }, [coverage])

  useEffect(() => {
    if (!place) return
    const at = [place.lat, place.lon]
    if (!marker.current) {
      marker.current = L.marker(at, { icon: pin, draggable: true, title: 'Drag to the building', alt: 'Building location' }).addTo(map.current)
      marker.current.on('dragend', () => { const p = marker.current.getLatLng().wrap(); move.current({ lat: p.lat, lon: p.lng }) })
    } else marker.current.setLatLng(at)
    if (place.fly) map.current.setView(at, 18)
    else if (!map.current.getBounds().contains(at)) map.current.panTo(at)
  }, [place])

  useEffect(() => {
    const g = extra.current
    g.clearLayers()
    if (scene) L.imageOverlay(`/api/scenes/${scene.id}/image.png`, scene.bounds, { opacity: 0.95, alt: 'Satellite image used' }).addTo(g)
    if (analysis) L.polygon(analysis.roof.lonlat.map(([x, y]) => [y, x]), { color: '#f2a93b', weight: 3, fillOpacity: 0.2, interactive: false }).addTo(g)
  }, [scene, analysis])

  return <div ref={el} className={`absolute inset-0 z-0 ${visible ? '' : 'invisible'}`} aria-label="Street map" />
}
