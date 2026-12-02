import { LoaderCircle, TriangleAlert } from 'lucide-react'
import { useEffect, useRef } from 'react'
import type { Language, Turn } from '../types'
import { AnswerMessage } from './AnswerMessage'
import { ChatInput } from './ChatInput'

const SUGGESTIONS = [
  "Explain Ohm's law",
  'What is the voltage divider rule?',
  'How does a PN junction behave under forward bias?',
  'Explain 2N3904',
  "Explain Ohm's law in Tamil",
  'Calculate the current through a 10 ohm resistor connected to a 20V supply.',
  'A 12 V source drives 100 Ω and 2.2 kΩ in series. Calculate the current.',
]

interface Props {
  turns: Turn[]
  busy: boolean
  activeId?: string
  onAsk: (question: string) => void
  language: Language
  onLanguage: (language: Language) => void
  onCite: (turnId: number, sourceId?: string) => void
  onPractise: (question: string) => void
}

export function ChatWorkspace({ turns, busy, activeId, onAsk, language, onLanguage, onCite, onPractise }: Props) {
  const end = useRef<HTMLDivElement>(null)
  // Braces matter: newer browsers return a Promise from scrollIntoView, which React rejects as a cleanup.
  useEffect(() => {
    end.current?.scrollIntoView({ block: 'end' })
  }, [turns])

  return (
    <main className="flex min-w-0 flex-1 flex-col">
      <div className="flex-1 overflow-y-auto p-4">
        <div className="mx-auto max-w-3xl space-y-4">
          {turns.length === 0 && (
            <section className="py-10 text-center">
              <h2 className="text-2xl font-semibold">Ask your textbooks</h2>
              <p className="mt-2 text-slate-600">
                Answers come from James M. Fiore's DC circuits and semiconductor texts, with the
                original PDF page for every source.
              </p>
              <div className="mt-6 grid gap-2 sm:grid-cols-2">
                {SUGGESTIONS.map((q) => (
                  <button
                    key={q}
                    onClick={() => onAsk(q)}
                    className="rounded-lg border border-slate-200 bg-white p-3 text-left text-sm hover:border-indigo-400"
                  >
                    {q}
                  </button>
                ))}
              </div>
            </section>
          )}
          {turns.map((t) => (
            <section key={t.id} className="space-y-2">
              <p className="ml-auto w-fit max-w-[85%] rounded-lg bg-indigo-600 px-3 py-2 whitespace-pre-wrap text-white">
                {t.question}
              </p>
              {t.response ? (
                <AnswerMessage
                  response={t.response}
                  activeId={activeId}
                  onCite={(sourceId) => onCite(t.id, sourceId)}
                  onPractise={() =>
                    onPractise(t.response!.follow_up_of ? `${t.response!.follow_up_of} ${t.question}` : t.response!.interpreted_question ?? t.question)
                  }
                />
              ) : t.error ? (
                <div
                  role="alert"
                  className="flex items-start gap-2 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-800"
                >
                  <TriangleAlert className="size-4 shrink-0" aria-hidden />
                  <span>{t.error}</span>
                  <button
                    disabled={busy}
                    onClick={() => onAsk(t.question)}
                    className="ml-auto font-medium underline disabled:opacity-50"
                  >
                    Retry
                  </button>
                </div>
              ) : (
                <p role="status" className="flex items-center gap-2 p-3 text-sm text-slate-500">
                  <LoaderCircle className="size-4 animate-spin" aria-hidden />
                  Searching the sources and writing an answer… A local model can take a few minutes.
                </p>
              )}
            </section>
          ))}
          <div ref={end} />
        </div>
      </div>
      <ChatInput busy={busy} onSubmit={onAsk} language={language} onLanguage={onLanguage} />
    </main>
  )
}
