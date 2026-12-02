import { LoaderCircle, TriangleAlert } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import ReactMarkdown from 'react-markdown'
import rehypeKatex from 'rehype-katex'
import remarkMath from 'remark-math'
import { pageLabel } from '../components/SourceCard'
import { learning } from './api'
import type { Catalog, Difficulty, Kind, Ref, Selection } from './types'

export const BUTTON =
  'rounded-md bg-indigo-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50'
export const PLAIN =
  'rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm hover:bg-slate-100 disabled:opacity-50'
export const INPUT = 'w-full rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-sm'
export const PANEL = 'rounded-lg border border-slate-200 bg-white p-4'

export const Markdown = ({ children }: { children: string }) => (
  <div className="answer leading-relaxed">
    <ReactMarkdown remarkPlugins={[remarkMath]} rehypePlugins={[rehypeKatex]}>
      {children}
    </ReactMarkdown>
  </div>
)

export const Source = ({ source }: { source: Ref }) => (
  <p className="text-xs text-slate-500">
    {source.document} · {source.chapter} · {source.section} ·{' '}
    <span className="font-medium text-slate-700">{pageLabel(source)}</span>
  </p>
)

export const Loading = ({ label = 'Loading…' }: { label?: string }) => (
  <p role="status" className="flex items-center gap-2 text-sm text-slate-600">
    <LoaderCircle className="size-4 animate-spin" aria-hidden /> {label}
  </p>
)

export const ErrorBox = ({ message, retry }: { message: string; retry?: () => void }) => (
  <div
    role="alert"
    className="flex items-start gap-2 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-800"
  >
    <TriangleAlert className="size-4 shrink-0" aria-hidden />
    <span>{message}</span>
    {retry && (
      <button onClick={retry} className="ml-auto font-medium underline">
        Retry
      </button>
    )}
  </div>
)

export const Empty = ({ children }: { children: React.ReactNode }) => (
  <p className="rounded-lg border border-dashed border-slate-300 p-6 text-center text-sm text-slate-600">
    {children}
  </p>
)

/** Load once, and again on reload(). */
export function useLoad<T>(load: () => Promise<T>) {
  const [data, setData] = useState<T>()
  const [error, setError] = useState<string>()
  const [version, setVersion] = useState(0)
  useEffect(() => {
    let live = true
    setError(undefined)
    load().then(
      (d) => live && setData(d),
      (e: Error) => live && setError(e.message),
    )
    return () => {
      live = false
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [version])
  const reload = useCallback(() => setVersion((v) => v + 1), [])
  return { data, error, reload, setData }
}

/** Run one action at a time and keep its error. */
export function useAction() {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string>()
  async function run(action: () => Promise<void>) {
    if (busy) return
    setBusy(true)
    setError(undefined)
    try {
      await action()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Something went wrong.')
    } finally {
      setBusy(false)
    }
  }
  return { busy, error, run }
}

export function TopicFields({ value, onChange }: { value: Selection; onChange: (s: Selection) => void }) {
  const { data } = useLoad<Catalog>(learning.catalog)
  const chapters = value.document ? Object.keys(data?.[value.document] ?? {}) : []
  return (
    <div className="grid gap-2 sm:grid-cols-3">
      <label className="text-sm">
        Topic
        <input
          className={INPUT}
          maxLength={200}
          placeholder="e.g. Ohm's law"
          value={value.topic ?? ''}
          onChange={(e) => onChange({ ...value, topic: e.target.value })}
        />
      </label>
      <label className="text-sm">
        Textbook
        <select
          className={INPUT}
          value={value.document ?? ''}
          onChange={(e) => onChange({ topic: value.topic, document: e.target.value || undefined })}
        >
          <option value="">Any textbook</option>
          {Object.keys(data ?? {}).map((d) => (
            <option key={d}>{d}</option>
          ))}
        </select>
      </label>
      <label className="text-sm">
        Chapter
        <select
          className={INPUT}
          disabled={!value.document}
          value={value.chapter ?? ''}
          onChange={(e) => onChange({ ...value, chapter: e.target.value || undefined })}
        >
          <option value="">Any chapter</option>
          {chapters.map((c) => (
            <option key={c}>{c}</option>
          ))}
        </select>
      </label>
    </div>
  )
}

export const clean = (s: Selection): Selection => ({ ...s, topic: s.topic?.trim() || undefined })
export const chosen = (s: Selection) => !!(s.topic?.trim().length! >= 2 || s.document || s.chapter)

export function DifficultySelect({ value, onChange }: { value: Difficulty; onChange: (d: Difficulty) => void }) {
  return (
    <label className="text-sm">
      Difficulty
      <select className={INPUT} value={value} onChange={(e) => onChange(e.target.value as Difficulty)}>
        <option value="easy">Easy</option>
        <option value="medium">Medium</option>
        <option value="hard">Hard</option>
      </select>
    </label>
  )
}

export function CountSelect({ value, onChange }: { value: number; onChange: (n: number) => void }) {
  return (
    <label className="text-sm">
      How many
      <select className={INPUT} value={value} onChange={(e) => onChange(Number(e.target.value))}>
        {[3, 5, 8, 10].map((n) => (
          <option key={n}>{n}</option>
        ))}
      </select>
    </label>
  )
}

const KIND_LABEL: Record<Kind, string> = {
  short: 'Short answer',
  mcq: 'Multiple choice',
  true_false: 'True or false',
  numerical: 'Numerical',
}

export function KindChecks({ all, value, onChange }: { all: Kind[]; value: Kind[]; onChange: (k: Kind[]) => void }) {
  return (
    <fieldset className="flex flex-wrap gap-3 text-sm">
      <legend className="sr-only">Question types</legend>
      {all.map((k) => (
        <label key={k} className="flex items-center gap-1">
          <input
            type="checkbox"
            checked={value.includes(k)}
            onChange={(e) => onChange(e.target.checked ? [...value, k] : value.filter((v) => v !== k))}
          />
          {KIND_LABEL[k]}
        </label>
      ))}
    </fieldset>
  )
}

export const GENERATED = 'Generated practice from textbook passages — not a textbook exercise.'
