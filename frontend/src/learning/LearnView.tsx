import { useState } from 'react'
import { Dashboard } from './Dashboard'
import { Flashcards } from './Flashcards'
import { Practice, type Seed } from './Practice'
import { Quiz } from './Quiz'
import { Review } from './Review'

export type Tab = 'dashboard' | 'flashcards' | 'review' | 'quiz' | 'practice'

const TABS: [Tab, string][] = [
  ['dashboard', 'Dashboard'],
  ['flashcards', 'Flashcards'],
  ['review', 'Review'],
  ['quiz', 'Quiz'],
  ['practice', 'Practice'],
]

/** `start` opens a tab with a prefilled practice request; change its `id` to open again. */
export function LearnView({ start }: { start: { id: number; tab: Tab; seed: Seed } }) {
  const [tab, setTab] = useState(start.tab)
  const [practice, setPractice] = useState({ id: start.id, seed: start.seed })
  const [seen, setSeen] = useState(start.id)
  if (start.id !== seen) {
    setSeen(start.id)
    setTab(start.tab)
    setPractice({ id: start.id, seed: start.seed })
  }

  return (
    <main className="min-w-0 flex-1 overflow-y-auto p-4">
      <div className="mx-auto max-w-3xl space-y-4">
        <nav className="flex flex-wrap gap-1" aria-label="Learning sections">
          {TABS.map(([id, label]) => (
            <button
              key={id}
              onClick={() => setTab(id)}
              aria-current={tab === id ? 'page' : undefined}
              className={`rounded-md px-3 py-1.5 text-sm ${tab === id ? 'bg-indigo-100 font-medium text-indigo-800' : 'text-slate-600 hover:bg-slate-100'}`}
            >
              {label}
            </button>
          ))}
        </nav>
        {tab === 'dashboard' && (
          <Dashboard
            onGo={(to) => {
              if (to !== 'mistakes') return setTab(to)
              setPractice({ id: Date.now(), seed: { mistakes: true } })
              setTab('practice')
            }}
          />
        )}
        {tab === 'flashcards' && <Flashcards />}
        {tab === 'review' && <Review />}
        {/* Kept mounted, so a half-answered quiz or a practice set survives a look elsewhere. */}
        <div hidden={tab !== 'quiz'}>
          <Quiz />
        </div>
        <div hidden={tab !== 'practice'}>
          <Practice key={practice.id} seed={practice.seed} />
        </div>
      </div>
    </main>
  )
}
