import { useMutation } from '@tanstack/react-query'
import clsx from 'clsx'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { api } from '@/lib/api'
import { Icon } from './Icon'

export function Vote({ type, id, score, mine, disabled }: { type: 'post' | 'comment'; id: string; score: number; mine: -1 | 0 | 1 | null; disabled?: boolean }) {
  const { t } = useTranslation()
  const [state, setState] = useState({ score, mine: mine ?? 0 })
  const vote = useMutation({
    mutationFn: (value: -1 | 0 | 1) => api.put<{ score: number; my_vote: -1 | 0 | 1 }>('votes', { target_type: type, target_id: id, value }),
    onSuccess: (r) => setState({ score: r.score, mine: r.my_vote }),
  })
  const cast = (v: 1 | -1) => vote.mutate(state.mine === v ? 0 : v)
  return (
    <div className="inline-flex items-center gap-1 rounded-full bg-ash p-1" role="group" aria-label={t('community.votes', 'Votes')}>
      <button className={clsx('grid size-9 place-items-center rounded-full', state.mine === 1 ? 'bg-forest text-white' : 'hover:bg-white')}
        aria-pressed={state.mine === 1} aria-label={t('community.upvote', 'Helpful')} disabled={disabled || vote.isPending} onClick={() => cast(1)}>
        <Icon name="arrowUp" size={18} />
      </button>
      <span className="min-w-6 text-center text-sm font-semibold tabular-nums" aria-live="polite">{state.score}</span>
      <button className={clsx('grid size-9 place-items-center rounded-full', state.mine === -1 ? 'bg-charcoal text-white' : 'hover:bg-white')}
        aria-pressed={state.mine === -1} aria-label={t('community.downvote', 'Not helpful')} disabled={disabled || vote.isPending} onClick={() => cast(-1)}>
        <Icon name="arrowDown" size={18} />
      </button>
    </div>
  )
}
