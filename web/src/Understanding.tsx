import type { Area } from './api'

const percent = (x: number) => `${Math.round(x * 100)}%`

/** Drop the folders every area shares: `src/shop/cart.py` next to `src/shop/tax.py`. */
function shorten(areas: Area[]): (name: string) => string {
  const parts = areas.map((a) => a.area.split('/').slice(0, -1))
  let shared = 0
  while (parts.length > 1 && parts.every((p) => p[shared] && p[shared] === parts[0][shared])) shared++
  return (name) => name.split('/').slice(shared).join('/')
}

/**
 * What the exam currently believes about each part of the code. The bar is the 80% interval: it
 * starts wide, because nothing is known, and answers narrow it. The dot is the best estimate.
 */
export function Understanding({ areas, active }: { areas: Area[]; active?: string }) {
  const short = shorten(areas)
  return (
    <ul className="map">
      {areas.map((a) => (
        <li key={a.area} className={a.area === active ? 'active' : ''} data-known={a.answers > 0}>
          <span className="map-name" title={a.area}>
            {short(a.area)}
          </span>
          <span
            className="map-track"
            role="img"
            aria-label={
              a.answers
                ? `about ${percent(a.mean)}, between ${percent(a.low)} and ${percent(a.high)}`
                : 'not examined yet'
            }
          >
            <span
              className="map-band"
              style={{ left: percent(a.low), width: percent(a.high - a.low) }}
            />
            <span className="map-dot" style={{ left: percent(a.mean) }} />
          </span>
          <span className="map-value">{a.answers ? percent(a.mean) : '?'}</span>
        </li>
      ))}
    </ul>
  )
}
