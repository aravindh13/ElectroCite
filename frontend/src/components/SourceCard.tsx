import type { Source } from '../types'

export const pageLabel = (s: Pick<Source, 'page' | 'page_end'>) =>
  s.page_end > s.page ? `PDF pages ${s.page}–${s.page_end}` : `PDF page ${s.page}`

export function SourceCard({ source, active }: { source: Source; active: boolean }) {
  return (
    <article
      className={`rounded-lg border bg-white p-3 text-sm ${
        active ? 'border-indigo-500 ring-2 ring-indigo-200' : 'border-slate-200'
      }`}
    >
      <p className="font-medium">
        <span className="mr-2 rounded bg-indigo-100 px-1.5 text-indigo-700">{source.id}</span>
        {source.document}
      </p>
      {source.document_type === 'datasheet' && (
        <p className="mt-1 text-xs font-medium text-amber-700">
          Manufacturer datasheet
          {source.url?.startsWith('https://') && (
            <>
              {' · '}
              <a className="underline" href={source.url} target="_blank" rel="noreferrer">
                original
              </a>
            </>
          )}
        </p>
      )}
      <p className="mt-1 text-slate-600">
        {source.chapter} · {source.section}
      </p>
      <p className="font-medium text-slate-800">{pageLabel(source)}</p>
      <blockquote className="mt-2 border-l-2 border-slate-300 pl-2 text-slate-500">
        {source.excerpt}
      </blockquote>
    </article>
  )
}
