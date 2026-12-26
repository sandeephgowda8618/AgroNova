import { useInfiniteQuery, useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'
import { Icon } from '@/components/Icon'
import { PersonName } from '@/components/Person'
import { Badge, Empty, ErrorNote, PageHeader, Segmented, Spinner } from '@/components/ui'
import { api, type Page } from '@/lib/api'
import { relative } from '@/lib/format'
import { useCropName, useProfile } from '@/lib/queries'
import type { Post } from '@/lib/types'

type Sort = 'new' | 'top' | 'unanswered'

export function PostCard({ post }: { post: Post }) {
  const { t, i18n } = useTranslation()
  const cropName = useCropName()
  return (
    <Link to={`/community/${post.post_id}`} className="card block bg-white ring-1 ring-black/5 transition-colors hover:bg-mist">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <PersonName id={post.author_id} withAvatar />
        <span className="text-pewter">· {relative(post.created_at, i18n.language)}</span>
      </div>
      <h3 className="mt-3 font-display text-xl font-medium leading-snug" lang={post.language}>{post.title}</h3>
      <p className="mt-2 line-clamp-3 text-graphite" lang={post.language}>{post.body}</p>
      <div className="mt-4 flex flex-wrap items-center gap-2 text-sm text-pewter">
        {post.crop_codes.map((c) => <Badge key={c}>{cropName(c)}</Badge>)}
        {post.verified_count > 0 && <Badge tone="lime"><Icon name="verified" size={14} /> {t('community.expertAnswered', 'Expert answer')}</Badge>}
        <span className="ml-auto inline-flex items-center gap-4">
          <span className="inline-flex items-center gap-1"><Icon name="arrowUp" size={16} /> {post.score}</span>
          <span className="inline-flex items-center gap-1"><Icon name="chat" size={16} /> {post.comment_count}</span>
        </span>
      </div>
    </Link>
  )
}

export default function Community() {
  const { t, i18n } = useTranslation()
  const cropName = useCropName()
  const profile = useProfile()
  const [sort, setSort] = useState<Sort>('new')
  const [crop, setCrop] = useState<string | null>(null)
  // UC-COM-04: the feed shows posts in the farmer's language by default; "All languages" shows the rest
  const [allLanguages, setAllLanguages] = useState(false)
  const language = allLanguages ? undefined : i18n.language.slice(0, 2)
  const [q, setQ] = useState('')
  const [search, setSearch] = useState('')
  const feed = useInfiniteQuery({
    queryKey: ['posts', sort, crop, language],
    queryFn: ({ pageParam }) => api.get<Page<Post>>('posts', { sort, crop, language, limit: 20, cursor: pageParam }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (last) => last.next_cursor ?? undefined,
    enabled: !search,
  })
  const results = useQuery({
    queryKey: ['posts', 'search', search],
    queryFn: () => api.get<{ items: Post[] }>('posts/search', { q: search }),
    enabled: search.length >= 2,
  })
  const posts = search ? results.data?.items ?? [] : feed.data?.pages.flatMap((p) => p.items) ?? []
  const loading = search ? results.isLoading : feed.isLoading
  const error = search ? results.error : feed.error

  return (
    <>
      <PageHeader eyebrow={t('community.eyebrow', 'Community')} title={t('community.title', 'Farmers helping farmers')}
        lead={t('community.lead', 'Ask a question, share what worked, and get answers checked by verified experts.')}
        actions={<Link to="/community/new" className="btn-primary"><Icon name="plus" size={18} /> {t('community.ask', 'Ask the community')}</Link>} />
      <div className="page">
        <form role="search" className="relative max-w-xl" onSubmit={(e) => { e.preventDefault(); setSearch(q.trim()) }}>
          <label htmlFor="post-search" className="sr-only">{t('community.search', 'Search posts')}</label>
          <Icon name="search" size={20} className="pointer-events-none absolute top-1/2 left-5 -translate-y-1/2 text-pewter" />
          <input id="post-search" type="search" className="field pl-12" placeholder={t('community.searchPlaceholder', 'Search questions and answers')}
            value={q} onChange={(e) => { setQ(e.target.value); if (!e.target.value) setSearch('') }} />
        </form>
        {!search && (
          <div className="mt-6 flex flex-wrap items-center gap-4">
            <Segmented label={t('community.sort', 'Sort')} value={sort} onChange={setSort} options={[
              { value: 'new', label: t('community.new', 'Newest') }, { value: 'top', label: t('community.top', 'Top') },
              { value: 'unanswered', label: t('community.unanswered', 'Unanswered') }]} />
            <button className="chip" aria-pressed={allLanguages} onClick={() => setAllLanguages(!allLanguages)}>
              {t('community.allLanguages', 'All languages')}
            </button>
            {(profile.data?.crop_codes.length ?? 0) > 0 && (
              <div role="group" aria-label={t('community.filterCrop', 'Filter by crop')} className="flex flex-wrap gap-2">
                {profile.data!.crop_codes.map((c) => (
                  <button key={c} className="chip" aria-pressed={crop === c} onClick={() => setCrop(crop === c ? null : c)}>{cropName(c)}</button>
                ))}
              </div>
            )}
          </div>
        )}
        <section className="mt-8" aria-live="polite">
          {loading ? <Spinner /> : error ? <ErrorNote error={error} /> : posts.length === 0 ? (
            <Empty icon="people" title={search ? t('community.noResults', 'No posts match your search') : t('community.emptyTitle', 'No posts yet')}
              body={t('community.emptyBody', 'Be the first to ask. Someone nearby may have faced the same problem.')}
              action={<Link to="/community/new" className="btn-primary">{t('community.ask', 'Ask the community')}</Link>} />
          ) : (
            <div className="grid gap-4 lg:grid-cols-2">{posts.map((p) => <PostCard key={p.post_id} post={p} />)}</div>
          )}
          {!search && feed.hasNextPage && (
            <div className="mt-8 flex justify-center">
              <button className="btn-quiet" onClick={() => feed.fetchNextPage()} disabled={feed.isFetchingNextPage}>
                {feed.isFetchingNextPage ? t('common.loading', 'Loading…') : t('common.more', 'Show more')}
              </button>
            </div>
          )}
        </section>
      </div>
    </>
  )
}
