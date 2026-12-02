import { useState } from 'react'
import { learning } from './api'
import type { Rating } from './types'
import { BUTTON, Empty, ErrorBox, Loading, Markdown, PANEL, PLAIN, Source, useAction, useLoad } from './ui'

const RATINGS: [Rating, string][] = [
  ['again', 'Again — forgot'],
  ['hard', 'Hard — with difficulty'],
  ['good', 'Good — remembered'],
  ['easy', 'Easy — confident'],
]

/** One due card at a time. Leaving and returning resumes from what is still due. */
export function Review() {
  const due = useLoad(learning.due)
  const action = useAction()
  const [revealed, setRevealed] = useState(false)
  const [last, setLast] = useState<string>()
  const [key, setKey] = useState(() => crypto.randomUUID())

  if (due.error) return <ErrorBox message={due.error} retry={due.reload} />
  if (!due.data) return <Loading />
  const card = due.data[0]
  const note = last && <p role="status" className="text-sm text-slate-600">{last}</p>

  if (!card) {
    return (
      <div className="space-y-3">
        {note}
        <Empty>
          Nothing is due right now.{' '}
          <button className="underline" onClick={due.reload}>Check again</button>
        </Empty>
      </div>
    )
  }

  const rate = (rating: Rating) =>
    action.run(async () => {
      const review = await learning.review(card.id, rating, key)
      setLast(`Next review of that card: ${new Date(review.due).toLocaleString()}`)
      setRevealed(false)
      setKey(crypto.randomUUID())
      // a card rated "again" falls due within minutes and returns on a later check
      const rest = due.data!.slice(1)
      if (rest.length) due.setData(rest)
      else {
        due.setData(await learning.due())
      }
    })

  return (
    <div className="space-y-3">
      <p className="text-sm text-slate-600">{due.data.length} card(s) due</p>
      {note}
      <article className={`${PANEL} space-y-3`}>
        <div className="text-lg font-medium"><Markdown>{card.front}</Markdown></div>
        {revealed ? (
          <>
            <div className="border-t border-slate-100 pt-3"><Markdown>{card.back}</Markdown></div>
            {card.ref && <Source source={card.ref} />}
            <div className="flex flex-wrap gap-2">
              {RATINGS.map(([rating, label]) => (
                <button key={rating} className={PLAIN} disabled={action.busy} onClick={() => rate(rating)}>
                  {label}
                </button>
              ))}
            </div>
          </>
        ) : (
          <button className={BUTTON} onClick={() => setRevealed(true)}>Show answer</button>
        )}
      </article>
      {action.error && <ErrorBox message={action.error} />}
    </div>
  )
}
