import { Pencil, Trash2 } from 'lucide-react'
import { useState } from 'react'
import { learning } from './api'
import type { Card, Selection } from './types'
import {
  BUTTON, CountSelect, Empty, ErrorBox, INPUT, Loading, Markdown, PANEL, PLAIN, Source, TopicFields,
  chosen, clean, useAction, useLoad,
} from './ui'

const ORIGIN = { generated: 'Generated', edited: 'Generated, edited by you', manual: 'Written by you' }

function CardForm({ card, onSave, onCancel, busy }: {
  card?: Card
  onSave: (v: { front: string; back: string }) => void
  onCancel: () => void
  busy: boolean
}) {
  const [front, setFront] = useState(card?.front ?? '')
  const [back, setBack] = useState(card?.back ?? '')
  return (
    <form
      className={`${PANEL} space-y-2`}
      onSubmit={(e) => {
        e.preventDefault()
        onSave({ front: front.trim(), back: back.trim() })
      }}
    >
      <label className="block text-sm">
        Question
        <textarea className={INPUT} required maxLength={300} value={front} onChange={(e) => setFront(e.target.value)} />
      </label>
      <label className="block text-sm">
        Answer
        <textarea className={INPUT} required maxLength={600} value={back} onChange={(e) => setBack(e.target.value)} />
      </label>
      <div className="flex gap-2">
        <button className={BUTTON} disabled={busy || !front.trim() || !back.trim()}>Save</button>
        <button type="button" className={PLAIN} onClick={onCancel}>Cancel</button>
      </div>
    </form>
  )
}

const load = () => learning.cards()

export function Flashcards() {
  const cards = useLoad(load)
  const action = useAction()
  const [selection, setSelection] = useState<Selection>({})
  const [count, setCount] = useState(5)
  const [note, setNote] = useState<string>()
  const [editing, setEditing] = useState<number | 'new'>()

  const generate = () =>
    action.run(async () => {
      setNote(undefined)
      const batch = await learning.generateCards({ ...clean(selection), count })
      const skipped = [
        batch.duplicates && `${batch.duplicates} you already had`,
        batch.rejected && `${batch.rejected} that failed checks`,
      ].filter(Boolean)
      setNote(`Saved ${batch.cards.length} card(s)${skipped.length ? `; skipped ${skipped.join(' and ')}` : ''}.`)
      cards.reload()
    })

  const save = (value: { front: string; back: string }) =>
    action.run(async () => {
      if (editing === 'new') await learning.addCard(value)
      else if (editing) await learning.editCard(editing, value)
      setEditing(undefined)
      cards.reload()
    })

  const remove = (card: Card) => {
    if (!window.confirm(`Delete this card and its review history?\n\n${card.front}`)) return
    action.run(async () => {
      await learning.deleteCard(card.id)
      cards.reload()
    })
  }

  const groups = new Map<string, Card[]>()
  for (const c of cards.data ?? []) {
    const name = c.ref ? `${c.ref.document} › ${c.ref.chapter} › ${c.ref.section}` : 'My cards'
    groups.set(name, [...(groups.get(name) ?? []), c])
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
        <div className="flex flex-wrap items-end gap-2">
          <CountSelect value={count} onChange={setCount} />
          <button className={BUTTON} disabled={action.busy || !chosen(selection)}>Generate flashcards</button>
          <button type="button" className={PLAIN} onClick={() => setEditing('new')}>Write my own</button>
        </div>
        {action.busy && <Loading label="Reading the textbooks and writing cards…" />}
        {note && <p role="status" className="text-sm text-slate-600">{note}</p>}
      </form>
      {action.error && <ErrorBox message={action.error} />}
      {editing === 'new' && <CardForm busy={action.busy} onSave={save} onCancel={() => setEditing(undefined)} />}
      {cards.error ? (
        <ErrorBox message={cards.error} retry={cards.reload} />
      ) : !cards.data ? (
        <Loading />
      ) : cards.data.length === 0 ? (
        <Empty>No flashcards yet. Choose a topic above to make some.</Empty>
      ) : (
        [...groups].map(([name, list]) => (
          <section key={name} className="space-y-2">
            <h3 className="text-sm font-medium text-slate-600">{name}</h3>
            {list.map((c) =>
              editing === c.id ? (
                <CardForm key={c.id} card={c} busy={action.busy} onSave={save} onCancel={() => setEditing(undefined)} />
              ) : (
                <article key={c.id} className={`${PANEL} space-y-2`}>
                  <div className="flex items-start gap-2">
                    <div className="min-w-0 flex-1 font-medium"><Markdown>{c.front}</Markdown></div>
                    <button aria-label="Edit card" className={PLAIN} onClick={() => setEditing(c.id)}>
                      <Pencil className="size-4" aria-hidden />
                    </button>
                    <button aria-label="Delete card" className={PLAIN} disabled={action.busy} onClick={() => remove(c)}>
                      <Trash2 className="size-4" aria-hidden />
                    </button>
                  </div>
                  <Markdown>{c.back}</Markdown>
                  {c.ref && <Source source={c.ref} />}
                  <p className="text-xs text-slate-500">
                    {ORIGIN[c.origin]} · {c.category} · {c.difficulty} ·{' '}
                    {c.new ? 'new' : `next review ${new Date(c.due).toLocaleString()}`}
                    {c.mastered && ' · mastered'}
                  </p>
                </article>
              ),
            )}
          </section>
        ))
      )}
    </div>
  )
}
