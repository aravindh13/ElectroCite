import { useState } from 'react'
import { learning } from './api'
import { FlipCard } from './FlipCard'
import type { Rating } from './types'
import { Empty, ErrorBox, Loading, PLAIN, useAction, useLoad } from './ui'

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
      {/* keyed by card, so the next card appears front up without turning past its answer */}
      <FlipCard key={card.id} card={card} flipped={revealed} onFlip={() => setRevealed(!revealed)} />
      {revealed && (
        <div className="flex flex-wrap gap-2">
          {RATINGS.map(([rating, label]) => (
            <button key={rating} className={PLAIN} disabled={action.busy} onClick={() => rate(rating)}>
              {label}
            </button>
          ))}
        </div>
      )}
      {action.error && <ErrorBox message={action.error} />}
    </div>
  )
}
