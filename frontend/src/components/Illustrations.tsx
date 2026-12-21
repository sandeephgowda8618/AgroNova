/** Flat SVG illustrations in the Arva palette (drawn for AgroNova; no external imagery). */
export function FieldsIllustration({ className = '' }: { className?: string }) {
  return (
    <svg viewBox="0 0 480 320" className={className} role="img" aria-hidden preserveAspectRatio="xMidYMax slice">
      <circle cx="370" cy="88" r="44" fill="#e8fe85" />
      <path d="M0 210c80-40 170-52 250-30s150 20 230-12v152H0Z" fill="#c3cda7" />
      <path d="M0 250c90-34 190-38 280-14s140 18 200 0v84H0Z" fill="#07503f" />
      <path d="M0 290c120-22 260-24 480-6v36H0Z" fill="#053a2e" />
      {[60, 110, 160, 210, 260, 310, 360, 410].map((x, i) => (
        <path key={x} d={`M${x} ${262 - (i % 3) * 4}c0-14 6-24 16-30-2 12-8 22-16 30Zm0 0c0-12-5-21-13-26 1 10 6 19 13 26Z`} fill="#e6ecd5" opacity=".9" />
      ))}
    </svg>
  )
}

export function LeafScanIllustration({ className = '' }: { className?: string }) {
  return (
    <svg viewBox="0 0 200 160" className={className} aria-hidden>
      <rect x="40" y="20" width="120" height="120" rx="26" fill="#ffffff" />
      <path d="M68 116c0-40 24-64 66-64 0 40-24 66-62 66" fill="#07503f" />
      <path d="M70 116l38-38" stroke="#e8fe85" strokeWidth="4" strokeLinecap="round" />
      <circle cx="116" cy="70" r="6" fill="#fceace" />
      <circle cx="98" cy="92" r="4" fill="#fceace" />
      <path d="M40 46V40a20 20 0 0 1 20-20h6M160 46v-6a20 20 0 0 0-20-20h-6M40 114v6a20 20 0 0 0 20 20h6M160 114v6a20 20 0 0 1-20 20h-6" stroke="#07503f" strokeWidth="4" fill="none" strokeLinecap="round" />
    </svg>
  )
}

export function MarketIllustration({ className = '' }: { className?: string }) {
  return (
    <svg viewBox="0 0 200 160" className={className} aria-hidden>
      <path d="M20 130h160" stroke="#07503f" strokeWidth="4" strokeLinecap="round" />
      <path d="M30 110l34-30 30 18 36-44 40 26" stroke="#07503f" strokeWidth="5" fill="none" strokeLinecap="round" strokeLinejoin="round" />
      <path d="M130 54l40 26v-24" stroke="#07503f" strokeWidth="0" fill="none" />
      <circle cx="130" cy="54" r="9" fill="#e8fe85" stroke="#07503f" strokeWidth="4" />
      <rect x="40" y="114" width="16" height="16" rx="4" fill="#b2cee7" />
      <rect x="74" y="104" width="16" height="26" rx="4" fill="#b2cee7" />
      <rect x="108" y="96" width="16" height="34" rx="4" fill="#b2cee7" />
      <rect x="142" y="86" width="16" height="44" rx="4" fill="#b2cee7" />
    </svg>
  )
}

export function VoiceIllustration({ className = '' }: { className?: string }) {
  return (
    <svg viewBox="0 0 200 160" className={className} aria-hidden>
      <rect x="78" y="24" width="44" height="74" rx="22" fill="#07503f" />
      <path d="M58 78a42 42 0 0 0 84 0M100 120v18M78 138h44" stroke="#07503f" strokeWidth="5" fill="none" strokeLinecap="round" />
      {[[30, 70, 20], [44, 62, 36], [156, 62, 36], [170, 70, 20]].map(([x, y, h]) => (
        <rect key={x} x={x - 3} y={y - h / 2 + 10} width="6" height={h} rx="3" fill="#e8fe85" stroke="#07503f" strokeWidth="2" />
      ))}
    </svg>
  )
}
