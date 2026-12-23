export class ApiError extends Error {
  constructor(message, data) { super(message); this.data = data }
}

export async function api(path, { json, form, ...opts } = {}) {
  if (json) Object.assign(opts, { method: opts.method || 'POST', body: JSON.stringify(json), headers: { 'Content-Type': 'application/json' } })
  if (form) Object.assign(opts, { method: 'POST', body: form })
  let r
  try { r = await fetch('/api' + path, opts) } catch (e) {
    if (e.name === 'AbortError') throw e
    throw new ApiError('Cannot reach the SolarSite server. Check that its window is still open.')
  }
  if (r.status === 204) return null
  const body = await r.json().catch(() => null)
  if (!r.ok) {
    const d = body?.detail
    const msg = typeof d === 'string' ? d
      : Array.isArray(d) ? d.map(x => `${x.loc?.at(-1) ?? 'Input'}: ${x.msg.replace(/^Value error, /, '')}`).join('. ')
      : d?.message || `The request failed (HTTP ${r.status}).`
    throw new ApiError(msg, d)
  }
  return body
}

export const num = (n, d = 0) => Number(n).toLocaleString('en-IN', { maximumFractionDigits: d, minimumFractionDigits: 0 })
export const inr = n => (n < 0 ? '−₹' : '₹') + num(Math.abs(n))
export const pts = p => p.map(q => q.join(',')).join(' ')
