import { learning } from './api'
import { BUTTON, Empty, ErrorBox, Loading, PANEL, PLAIN, useLoad } from './ui'
import type { Topic } from './types'

const load = () => Promise.all([learning.progress(), learning.topics(), learning.recommendations()])

function TopicList({ title, topics }: { title: string; topics: Topic[] }) {
  return (
    <section className={PANEL}>
      <h3 className="font-medium">{title}</h3>
      {topics.length === 0 ? (
        <p className="mt-1 text-sm text-slate-500">Nothing here yet.</p>
      ) : (
        <ul className="mt-1 space-y-1 text-sm">
          {topics.map((t) => (
            <li key={`${t.document} ${t.section}`}>
              {t.section}{' '}
              <span className="text-slate-500">
                {t.correct}/{t.answered} correct
                {t.improvement && ` · last five ${t.improvement.latest}% (before ${t.improvement.previous}%)`}
              </span>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

export function Dashboard({ onGo }: { onGo: (tab: 'review' | 'quiz' | 'mistakes' | 'flashcards') => void }) {
  const { data, error, reload } = useLoad(load)
  if (error) return <ErrorBox message={error} retry={reload} />
  if (!data) return <Loading />
  const [p, topics, advice] = data

  if (!p.cards_total && !p.quiz_attempts && !p.quizzes_unfinished) {
    return (
      <Empty>
        No learning activity yet.{' '}
        <button className="underline" onClick={() => onGo('flashcards')}>Make some flashcards</button> or{' '}
        <button className="underline" onClick={() => onGo('quiz')}>take a quiz</button>.
      </Empty>
    )
  }

  const stats: [string, string | number][] = [
    ['Flashcards', p.cards_total],
    ['Due now', p.cards_due],
    ['Reviewed', p.cards_reviewed],
    ['Mastered', p.cards_mastered],
    ['Quiz attempts', p.quiz_attempts],
    ['Average score', p.average_score === null ? '–' : `${p.average_score}%`],
    ['Best score', p.highest_score === null ? '–' : `${p.highest_score}%`],
    ['Answers right / wrong', `${p.answers_correct} / ${p.answers_incorrect}`],
  ]
  const peak = Math.max(1, ...p.activity.map((d) => d.reviews + d.answers))

  return (
    <div className="space-y-3">
      <dl className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        {stats.map(([label, value]) => (
          <div key={label} className={PANEL}>
            <dt className="text-xs text-slate-500">{label}</dt>
            <dd className="text-xl font-semibold">{value}</dd>
          </div>
        ))}
      </dl>
      {p.quizzes_unfinished > 0 && (
        <p className="text-sm text-slate-600">
          {p.quizzes_unfinished} quiz(zes) not submitted yet.{' '}
          <button className="underline" onClick={() => onGo('quiz')}>Open quizzes</button>
        </p>
      )}
      <section className={PANEL}>
        <h3 className="font-medium">Activity, last 30 days</h3>
        <div className="mt-2 flex h-16 items-end gap-px" role="img" aria-label="Reviews and quiz answers per day">
          {p.activity.map((d) => (
            <div
              key={d.date}
              title={`${d.date}: ${d.reviews} reviews, ${d.answers} quiz answers`}
              className="flex-1 rounded-t bg-indigo-500"
              style={{ height: `${Math.max(2, (100 * (d.reviews + d.answers)) / peak)}%`, opacity: d.reviews + d.answers ? 1 : 0.2 }}
            />
          ))}
        </div>
      </section>
      <section className={PANEL}>
        <h3 className="font-medium">Recommended next</h3>
        {advice.length === 0 ? (
          <p className="mt-1 text-sm text-slate-500">No cards are due and no topic is flagged by your records.</p>
        ) : (
          <ul className="mt-2 space-y-2 text-sm">
            {advice.map((a) => (
              <li key={a.message} className="flex flex-wrap items-center gap-2">
                <span>{a.message}</span>
                <button className={`ml-auto ${a.kind === 'review' ? BUTTON : PLAIN}`} onClick={() => onGo(a.kind === 'review' ? 'review' : 'mistakes')}>
                  {a.kind === 'review' ? 'Review now' : 'Practise mistakes'}
                </button>
              </li>
            ))}
          </ul>
        )}
      </section>
      <div className="grid gap-3 sm:grid-cols-2">
        <TopicList title="Strong topics" topics={topics.sections.filter((t) => t.status === 'strong')} />
        <TopicList title="Topics to improve" topics={topics.sections.filter((t) => t.status === 'weak')} />
      </div>
      {topics.chapters.length > 0 && (
        <section className={PANEL}>
          <h3 className="font-medium">By chapter</h3>
          <ul className="mt-1 space-y-1 text-sm">
            {topics.chapters.map((c) => (
              <li key={`${c.document} ${c.chapter}`}>
                {c.document}, {c.chapter}: <span className="text-slate-500">{c.accuracy}% of {c.answered} answers</span>
              </li>
            ))}
          </ul>
        </section>
      )}
      <p className="text-xs text-slate-500">
        A topic is flagged after 3 answers: below 60% correct to improve, 80% or more strong. Progress is
        kept for this browser only.
      </p>
    </div>
  )
}
