import { useState } from 'react'
import { learning } from './api'
import type { Difficulty, Kind, PracticeBatch, Selection } from './types'
import {
  BUTTON, CountSelect, DifficultySelect, Empty, ErrorBox, GENERATED, INPUT, KindChecks, Loading,
  Markdown, PANEL, PLAIN, Source, TopicFields, chosen, clean, useAction,
} from './ui'

export interface Seed {
  question?: string
  mistakes?: boolean
}

export function Practice({ seed }: { seed: Seed }) {
  const action = useAction()
  const [selection, setSelection] = useState<Selection>({})
  const [question, setQuestion] = useState(seed.question ?? '')
  const [mistakes, setMistakes] = useState(!!seed.mistakes)
  const [difficulty, setDifficulty] = useState<Difficulty>('medium')
  const [count, setCount] = useState(3)
  const [kinds, setKinds] = useState<Kind[]>(['short', 'numerical'])
  const [batch, setBatch] = useState<PracticeBatch>()
  const [shown, setShown] = useState<number[]>([])
  const ready = kinds.length > 0 && (mistakes || question.trim().length >= 3 || chosen(selection))

  const generate = () =>
    action.run(async () => {
      setBatch(undefined)
      setShown([])
      setBatch(
        await learning.practice({
          ...(mistakes ? {} : { ...clean(selection), question: question.trim() || undefined }),
          difficulty, count, kinds, from_mistakes: mistakes,
        }),
      )
    })

  return (
    <div className="space-y-3">
      <form
        className={`${PANEL} space-y-2`}
        onSubmit={(e) => {
          e.preventDefault()
          generate()
        }}
      >
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={mistakes} onChange={(e) => setMistakes(e.target.checked)} />
          Practise from my quiz mistakes
        </label>
        {!mistakes && (
          <>
            <label className="block text-sm">
              Questions similar to (optional)
              <input className={INPUT} maxLength={1000} placeholder="e.g. What is Ohm's law?" value={question} onChange={(e) => setQuestion(e.target.value)} />
            </label>
            <TopicFields value={selection} onChange={setSelection} />
          </>
        )}
        <div className="flex flex-wrap items-end gap-3">
          <DifficultySelect value={difficulty} onChange={setDifficulty} />
          <CountSelect value={count} onChange={setCount} />
        </div>
        <KindChecks all={['short', 'mcq', 'true_false', 'numerical']} value={kinds} onChange={setKinds} />
        <button className={BUTTON} disabled={action.busy || !ready}>Generate questions</button>
        {action.busy && <Loading label="Writing and checking questions…" />}
      </form>
      {action.error && <ErrorBox message={action.error} />}
      {batch && (
        <>
          <p className="text-xs text-slate-500">
            {batch.focus && `Focus from your records: ${batch.focus}. `}
            {GENERATED}
            {batch.duplicates > 0 && ` ${batch.duplicates} repeat(s) skipped.`}
            {batch.rejected > 0 && ` ${batch.rejected} item(s) failed checks.`}
          </p>
          {batch.questions.length === 0 && <Empty>Only questions you have already seen were written. Try another topic.</Empty>}
          {batch.questions.map((q, n) => (
            <article key={q.id} className={`${PANEL} space-y-2`}>
              <p className="text-xs text-slate-500">Question {n + 1} · {q.difficulty}</p>
              <Markdown>{q.text}</Markdown>
              {q.options && (
                <ul className="list-disc pl-5 text-sm">
                  {q.options.map((o) => (
                    <li key={o}><Markdown>{o}</Markdown></li>
                  ))}
                </ul>
              )}
              {shown.includes(q.id) ? (
                <div className="space-y-2 border-t border-slate-100 pt-2">
                  <div className="font-medium"><Markdown>{`Answer: ${q.answer}`}</Markdown></div>
                  <div className="text-sm"><Markdown>{q.explanation}</Markdown></div>
                  <Source source={q.ref} />
                </div>
              ) : (
                <button className={PLAIN} onClick={() => setShown((s) => [...s, q.id])}>Show answer</button>
              )}
            </article>
          ))}
        </>
      )}
    </div>
  )
}
