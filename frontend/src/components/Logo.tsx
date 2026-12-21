export function Logo({ className = '' }: { className?: string }) {
  return (
    <span className={`inline-flex items-center gap-2 ${className}`}>
      <svg width="30" height="30" viewBox="0 0 32 32" aria-hidden>
        <rect width="32" height="32" rx="10" fill="#07503f" />
        <path d="M9 23c0-8 5-13 14-13 0 8-5 13-13 13" fill="#e8fe85" />
        <path d="M9 23l7-7" stroke="#07503f" strokeWidth="1.8" strokeLinecap="round" />
      </svg>
      <span className="font-display text-[1.35rem] font-semibold tracking-tight text-forest">AgroNova</span>
    </span>
  )
}
