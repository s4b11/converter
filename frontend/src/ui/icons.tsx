import type { LucideIcon } from 'lucide-react'

/** Decorative UI icon (accessible labels belong on the parent control). */
export function Icon({ as: Glyph, size = 18, sw = 1.75 }: { as: LucideIcon; size?: number; sw?: number }) {
  return <Glyph className="i" size={size} strokeWidth={sw} aria-hidden="true" focusable="false" />
}

export function BrandMark({ size = 30 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true" focusable="false">
      <rect width="32" height="32" rx="10" fill="#2563EB" />
      <g transform="translate(4 4)" fill="none" stroke="#fff" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
        <path d="M8 3 4 7l4 4" />
        <path d="M4 7h16" />
        <path d="m16 21 4-4-4-4" />
        <path d="M20 17H4" />
      </g>
    </svg>
  )
}
