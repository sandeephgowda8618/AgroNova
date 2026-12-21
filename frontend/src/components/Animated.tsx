import { lazy, Suspense, useState } from 'react'

/* The React Bits effects pull in motion (~120 kB gzip). They are loaded after first paint,
   render the plain text meanwhile, and are skipped entirely for prefers-reduced-motion. */
const BlurTextImpl = lazy(() => import('./reactbits/BlurText'))
const CountUpImpl = lazy(() => import('./reactbits/CountUp'))

const reduced = () => typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches

export function BlurText({ text, className }: { text: string; className?: string }) {
  const [settled, setSettled] = useState(reduced)
  if (settled && reduced()) return <span className={className}>{text}</span>
  // data-animating marks the heading while it fades in (the E2E accessibility scan waits for it to settle).
  return (
    <span data-animating={settled ? undefined : ''}>
      <Suspense fallback={<span className={className}>{text}</span>}>
        <BlurTextImpl text={text} animateBy="words" delay={90} className={className} onAnimationComplete={() => setSettled(true)} />
      </Suspense>
    </span>
  )
}

export function CountUp({ to, locale }: { to: number; locale: string }) {
  const plain = new Intl.NumberFormat(locale).format(Math.round(to))
  if (reduced()) return <>{plain}</>
  return (
    <Suspense fallback={<>{plain}</>}>
      <CountUpImpl to={to} separator="," duration={1} trigger="view" />
    </Suspense>
  )
}
