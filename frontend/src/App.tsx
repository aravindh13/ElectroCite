import { useRef, useState } from 'react'
import { chat } from './api'
import { ChatWorkspace } from './components/ChatWorkspace'
import { DocumentsView } from './components/DocumentsView'
import { Header, type View } from './components/Header'
import { SourcesPanel } from './components/SourcesPanel'
import { LearnView, type Tab } from './learning/LearnView'
import type { Seed } from './learning/Practice'
import type { Language, Turn } from './types'

export default function App() {
  const [turns, setTurns] = useState<Turn[]>([])
  const [busy, setBusy] = useState(false)
  const [language, setLanguage] = useState<Language>('auto')
  const [selected, setSelected] = useState<{ turnId: number; sourceId?: string }>()
  const conversationId = useRef<string | null>(null)
  const nextId = useRef(1)
  const [view, setView] = useState<View>('chat')
  // Learn is mounted on first visit and then kept, so unfinished work is not lost.
  const [learn, setLearn] = useState<{ id: number; tab: Tab; seed: Seed }>()

  function show(next: View) {
    if (next === 'learn' && !learn) setLearn({ id: 0, tab: 'dashboard', seed: {} })
    setView(next)
  }

  function practise(question: string) {
    setLearn({ id: Date.now(), tab: 'practice', seed: { question } })
    setView('learn')
  }

  async function ask(question: string) {
    if (busy) return
    const id = nextId.current++
    const update = (patch: Partial<Turn>) =>
      setTurns((all) => all.map((t) => (t.id === id ? { ...t, ...patch } : t)))
    setTurns((all) => [...all, { id, question }])
    setBusy(true)
    try {
      const response = await chat(question, conversationId.current, language)
      conversationId.current = response.conversation_id
      update({ response })
      setSelected({ turnId: id })
    } catch (err) {
      update({ error: err instanceof Error ? err.message : 'Something went wrong.' })
    } finally {
      setBusy(false)
    }
  }

  function newChat() {
    setTurns([])
    setSelected(undefined)
    conversationId.current = null
  }

  const shown = turns.find((t) => t.id === selected?.turnId)

  return (
    <div className="flex h-dvh flex-col bg-slate-50 text-slate-900">
      <Header busy={busy} view={view} onView={show} onNewChat={newChat} />
      {learn && (
        <div className="flex min-h-0 flex-1" style={view !== 'learn' ? { display: 'none' } : undefined}>
          <LearnView start={learn} />
        </div>
      )}
      {view === 'documents' && (
        <div className="flex min-h-0 flex-1">
          <DocumentsView />
        </div>
      )}
      <div className="flex min-h-0 flex-1" style={view !== 'chat' ? { display: 'none' } : undefined}>
        <ChatWorkspace
          turns={turns}
          busy={busy}
          activeId={selected?.sourceId}
          onAsk={ask}
          language={language}
          onLanguage={setLanguage}
          onCite={(turnId, sourceId) => setSelected({ turnId, sourceId })}
          onPractise={practise}
        />
        <SourcesPanel sources={shown?.response?.sources ?? []} activeId={selected?.sourceId} />
      </div>
    </div>
  )
}
