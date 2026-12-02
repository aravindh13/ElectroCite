import { BookOpen, Plus } from 'lucide-react'
import { useEffect, useState } from 'react'
import { health } from '../api'
import type { Health } from '../types'

function describe(state: Health | null | undefined, busy: boolean): [string, string] {
  if (busy) return ['bg-amber-500', 'Searching textbooks…']
  if (state === undefined) return ['bg-slate-400', 'Connecting…']
  if (state === null) return ['bg-red-500', 'Backend offline']
  if (!state.index_ready) return ['bg-red-500', 'Index not built']
  if (!state.llm_configured) return ['bg-amber-500', `No ${state.llm_provider} API key`]
  if (state.index_stale) return ['bg-amber-500', 'Index out of date']
  return ['bg-emerald-500', 'Ready']
}

export type View = 'chat' | 'learn' | 'documents'

interface Props {
  busy: boolean
  view: View
  onView: (view: View) => void
  onNewChat: () => void
}

export function Header({ busy, view, onView, onNewChat }: Props) {
  const [state, setState] = useState<Health | null>()

  useEffect(() => {
    const check = () => health().then(setState, () => setState(null))
    check()
    const timer = setInterval(check, 15000)
    return () => clearInterval(timer)
  }, [])

  const [dot, label] = describe(state, busy)

  return (
    <header className="flex items-center gap-3 border-b border-slate-200 bg-white px-4 py-3">
      <BookOpen className="size-5 shrink-0 text-indigo-600" aria-hidden />
      <h1 className="truncate font-semibold">Electronics Book Assistant</h1>
      <p role="status" className="ml-auto flex items-center gap-2 text-sm text-slate-600">
        <span className={`size-2 rounded-full ${dot}`} />
        {label}
      </p>
      <nav className="flex items-center gap-1">
        {(['chat', 'learn', 'documents'] as const).map((v) => (
          <button
            key={v}
            onClick={() => onView(v)}
            aria-current={view === v ? 'page' : undefined}
            className={`rounded-md px-2.5 py-1.5 text-sm capitalize ${view === v ? 'bg-indigo-100 font-medium text-indigo-800' : 'text-slate-600 hover:bg-slate-100'}`}
          >
            {v}
          </button>
        ))}
        <button
          onClick={onNewChat}
          disabled={busy}
          hidden={view !== 'chat'}
          className="flex items-center gap-1 rounded-md border border-slate-300 px-2.5 py-1.5 text-sm hover:bg-slate-100 disabled:opacity-50"
        >
          <Plus className="size-4" aria-hidden /> New chat
        </button>
      </nav>
    </header>
  )
}
