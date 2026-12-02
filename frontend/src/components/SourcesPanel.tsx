import type { Source } from '../types'
import { SourceCard } from './SourceCard'

export function SourceList({ sources, activeId }: { sources: Source[]; activeId?: string }) {
  return (
    <div className="space-y-2">
      {sources.map((s) => (
        <SourceCard key={s.id} source={s} active={s.id === activeId} />
      ))}
    </div>
  )
}

export function SourcesPanel({ sources, activeId }: { sources: Source[]; activeId?: string }) {
  return (
    <aside className="hidden w-96 shrink-0 overflow-y-auto border-l border-slate-200 p-4 lg:block">
      <h2 className="mb-3 text-sm font-semibold tracking-wide text-slate-500 uppercase">Sources</h2>
      {sources.length ? (
        <SourceList sources={sources} activeId={activeId} />
      ) : (
        <p className="text-sm text-slate-500">
          Textbook passages supporting the selected answer appear here.
        </p>
      )}
    </aside>
  )
}
