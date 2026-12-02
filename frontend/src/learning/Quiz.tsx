import { useEffect, useState } from 'react'
import { learning } from './api'
import type { Difficulty, Kind, Question, Quiz as QuizData, QuizResult, Selection } from './types'
import {
  BUTTON, CountSelect, DifficultySelect, ErrorBox, GENERATED, INPUT, KindChecks, Loading, Markdown,
  PANEL, PLAIN, Source, TopicFields, chosen, clean, useAction, useLoad,
} from './ui'

type Answers = Record<number, string | number | boolean>

function AnswerField({ q, value, onChange }: { q: Question; value?: string | number | boolean; onChange: (v?: string | number | boolean) => void }) {
  if (q.kind === 'numerical') {
    return (
      <input
        className={`${INPUT} max-w-xs`}
        maxLength={60}
        placeholder="Value with unit, e.g. 2 mA"
        aria-label="Your answer"
        value={(value as string) ?? ''}
        onChange={(e) => onChange(e.target.value.trim() ? e.target.value : undefined)}
      />
    )
  }
  const options: [string | number | boolean, string][] =
    q.kind === 'mcq' ? q.options!.map((o, i) => [i, o]) : [[true, 'True'], [false, 'False']]
  return (
    <fieldset className="space-y-1">
      <legend className="sr-only">Your answer</legend>
      {options.map(([v, label]) => (
        <label key={String(v)} className="flex items-start gap-2 text-sm">
          <input type="radio" className="mt-1" name={`q${q.id}`} checked={value === v} onChange={() => onChange(v)} />
          <Markdown>{label}</Markdown>
        </label>
      ))}
    </fieldset>
  )
}

function Timer({ quiz }: { quiz: QuizData }) {
  const end = new Date(quiz.created_at).getTime() + quiz.time_limit_s! * 1000
  const [now, setNow] = useState(Date.now())
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(t)
  }, [])
  const left = Math.max(0, Math.round((end - now) / 1000))
  return (
    <p className={`text-sm font-medium ${left ? 'text-slate-700' : 'text-red-700'}`}>
      {left ? `Time left ${Math.floor(left / 60)}:${String(left % 60).padStart(2, '0')}` : 'Time is up. You can still submit; it will be marked late.'}
    </p>
  )
}

function Results({ result, onDone }: { result: QuizResult; onDone: () => void }) {
  return (
    <div className="space-y-3">
      <div className={PANEL}>
        <p className="text-lg font-semibold">
          Score {result.score}/{result.total} ({Math.round((100 * result.score) / result.total)}%)
        </p>
        {result.late && <p className="text-sm text-amber-700">Submitted after the time limit.</p>}
        <button className={`mt-2 ${BUTTON}`} onClick={onDone}>Back to quizzes</button>
      </div>
      {result.questions.map((q, n) => (
        <article key={q.id} className={`${PANEL} space-y-2`}>
          <p className={`text-xs font-medium ${q.correct ? 'text-emerald-700' : 'text-red-700'}`}>
            Question {n + 1}: {q.correct ? 'correct' : 'incorrect'}
          </p>
          <Markdown>{q.text}</Markdown>
          <p className="text-sm">Your answer: {q.your_answer ?? 'not answered'}</p>
          <div className="text-sm font-medium"><Markdown>{`Correct answer: ${q.correct_answer}`}</Markdown></div>
          <div className="text-sm"><Markdown>{q.explanation}</Markdown></div>
          <Source source={q.ref} />
        </article>
      ))}
    </div>
  )
}

export function Quiz() {
  const past = useLoad(learning.quizzes)
  const action = useAction()
  const [selection, setSelection] = useState<Selection>({})
  const [difficulty, setDifficulty] = useState<Difficulty>('medium')
  const [count, setCount] = useState(5)
  const [kinds, setKinds] = useState<Kind[]>(['mcq', 'true_false', 'numerical'])
  const [minutes, setMinutes] = useState(0)
  const [quiz, setQuiz] = useState<QuizData>()
  const [answers, setAnswers] = useState<Answers>({})
  const [result, setResult] = useState<QuizResult>()

  const start = (next: QuizData) => {
    setAnswers({})
    setResult(undefined)
    setQuiz(next)
  }
  const close = () => {
    setQuiz(undefined)
    setResult(undefined)
    past.reload()
  }
  const generate = () =>
    action.run(async () => {
      start(await learning.generateQuiz({ ...clean(selection), difficulty, count, kinds, time_limit_s: minutes ? minutes * 60 : undefined }))
      past.reload()
    })
  const open = (id: number, done: boolean) =>
    action.run(async () => {
      if (done) setResult(await learning.results(id))
      else start(await learning.quiz(id))
    })
  const submit = () => {
    const missing = quiz!.questions.length - Object.keys(answers).length
    if (!window.confirm(missing ? `${missing} question(s) are unanswered and will count as wrong. Submit?` : 'Submit your answers?')) return
    action.run(async () => {
      setResult(await learning.submit(quiz!.id, answers))
      setQuiz(undefined)
    })
  }

  if (result) return <Results result={result} onDone={close} />

  if (quiz) {
    return (
      <div className="space-y-3">
        <div className="flex flex-wrap items-center gap-3">
          <h3 className="font-medium">Quiz: {quiz.topic}</h3>
          {quiz.time_limit_s && <Timer quiz={quiz} />}
          <button className={`ml-auto ${PLAIN}`} onClick={close}>Finish later</button>
        </div>
        <p className="text-xs text-slate-500">{GENERATED}{quiz.rejected ? ` ${quiz.rejected} item(s) failed checks and were left out.` : ''}</p>
        {quiz.questions.map((q, n) => (
          <article key={q.id} className={`${PANEL} space-y-2`}>
            <p className="text-xs text-slate-500">Question {n + 1} · {q.difficulty}</p>
            <Markdown>{q.text}</Markdown>
            <AnswerField
              q={q}
              value={answers[q.id]}
              onChange={(v) =>
                setAnswers((a) => {
                  const next = { ...a }
                  if (v === undefined) delete next[q.id]
                  else next[q.id] = v
                  return next
                })
              }
            />
          </article>
        ))}
        <button className={BUTTON} disabled={action.busy} onClick={submit}>Submit quiz</button>
        {action.error && <ErrorBox message={action.error} />}
      </div>
    )
  }

  return (
    <div className="space-y-3">
      <form
        className={`${PANEL} space-y-2`}
        onSubmit={(e) => {
          e.preventDefault()
          generate()
        }}
      >
        <TopicFields value={selection} onChange={setSelection} />
        <div className="flex flex-wrap items-end gap-3">
          <DifficultySelect value={difficulty} onChange={setDifficulty} />
          <CountSelect value={count} onChange={setCount} />
          <label className="text-sm">
            Time limit
            <select className={INPUT} value={minutes} onChange={(e) => setMinutes(Number(e.target.value))}>
              <option value={0}>None</option>
              <option value={5}>5 minutes</option>
              <option value={10}>10 minutes</option>
              <option value={20}>20 minutes</option>
            </select>
          </label>
        </div>
        <KindChecks all={['mcq', 'true_false', 'numerical']} value={kinds} onChange={setKinds} />
        <button className={BUTTON} disabled={action.busy || !chosen(selection) || !kinds.length}>Create quiz</button>
        {action.busy && <Loading label="Writing and checking questions…" />}
      </form>
      {action.error && <ErrorBox message={action.error} />}
      {past.error ? (
        <ErrorBox message={past.error} retry={past.reload} />
      ) : (
        past.data?.map((q) => (
          <div key={q.id} className={`${PANEL} flex flex-wrap items-center gap-2 text-sm`}>
            <span className="font-medium">{q.topic}</span>
            <span className="text-slate-500">
              {q.difficulty} · {q.question_count} questions · {new Date(q.created_at).toLocaleDateString()}
              {q.score !== null && ` · ${q.score}/${q.total}`}
            </span>
            <button className={`ml-auto ${PLAIN}`} disabled={action.busy} onClick={() => open(q.id, q.score !== null)}>
              {q.score !== null ? 'Results' : 'Continue'}
            </button>
          </div>
        ))
      )}
    </div>
  )
}
