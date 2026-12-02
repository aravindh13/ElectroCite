import { RotateCw } from 'lucide-react'
import type { Card } from './types'
import { Markdown, PLAIN, Source } from './ui'

/** Front: topic and question. Back: answer and source. Press the card, or the button, to turn it. */
export function FlipCard({ card, flipped, onFlip }: { card: Card; flipped: boolean; onFlip: () => void }) {
  return (
    <div className="space-y-2">
      <div className="flip cursor-pointer" onClick={onFlip}>
        <div className={`flip-inner ${flipped ? 'is-flipped' : ''}`}>
          <div
            aria-hidden={flipped}
            className="flip-face flex flex-col gap-3 bg-gradient-to-br from-indigo-600 to-indigo-800 text-white"
          >
            <p className="text-xs font-medium uppercase tracking-wide text-indigo-200">
              {card.ref ? card.ref.section : 'My card'}
            </p>
            <div className="my-auto text-center text-lg font-semibold">
              <Markdown>{card.front}</Markdown>
            </div>
            <p className="text-center text-xs text-indigo-200">Press the card to see the answer</p>
          </div>
          <div aria-hidden={!flipped} className="flip-face flip-back flex flex-col gap-3 border border-indigo-200 bg-white">
            <p className="text-xs font-medium uppercase tracking-wide text-indigo-600">Answer</p>
            <div className="my-auto">
              <Markdown>{card.back}</Markdown>
            </div>
            {card.ref && <Source source={card.ref} />}
          </div>
        </div>
      </div>
      <button type="button" className={`${PLAIN} flex items-center gap-1`} onClick={onFlip}>
        <RotateCw className="size-4" aria-hidden /> {flipped ? 'Show question' : 'Show answer'}
      </button>
    </div>
  )
}
