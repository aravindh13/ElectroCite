import type { ComponentCard as Card, Spec } from '../types'

const FIELDS = ['name', 'category', 'working_principle', 'characteristics', 'applications', 'advantages', 'limitations']
const RATING: Record<Spec['rating'], string> = {
  absolute_maximum: 'Absolute maximum',
  electrical_characteristic: 'Electrical characteristic',
  recommended: 'Recommended',
  unconfirmed: 'Category not confirmed',
}
const title = (key: string) => key[0].toUpperCase() + key.slice(1).replace('_', ' ')

export function ComponentCard({ card, onCite }: { card: Card; onCite: (id: string) => void }) {
  const cite = (id: string) => (
    <button key={id} className="ml-1 rounded bg-indigo-100 px-1.5 text-xs text-indigo-700" onClick={() => onCite(id)}>
      {id}
    </button>
  )
  return (
    <section className="mt-4 rounded-md border border-slate-200 p-3 text-sm" aria-label="Component details">
      {card.parts.length > 0 && <h3 className="font-semibold">{card.parts.join(', ')}</h3>}
      <dl className="mt-2 space-y-1">
        {FIELDS.map((key) => {
          const field = card.fields[key]
          return (
            <div key={key}>
              <dt className="inline font-medium">{title(key)}: </dt>
              <dd className="inline">
                {field ? (
                  <>
                    {field.text}
                    {field.citations.map(cite)}
                  </>
                ) : (
                  <span className="text-slate-400">Not available in the loaded sources</span>
                )}
              </dd>
            </div>
          )
        })}
      </dl>
      {card.specs.length > 0 && (
        <div className="mt-3 overflow-x-auto">
          <table className="w-full text-left">
            <thead>
              <tr className="border-b border-slate-200">
                {['Part', 'Parameter', 'Value', 'Conditions', 'Type', 'Source'].map((h) => (
                  <th key={h} className="py-1 pr-3 font-medium">{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {card.specs.map((s, i) => (
                <tr key={i} className="border-b border-slate-100 align-top">
                  <td className="py-1 pr-3">{s.part}</td>
                  <td className="py-1 pr-3">{s.parameter}</td>
                  <td className="py-1 pr-3 whitespace-nowrap">
                    {s.value} {s.unit}
                    {s.conflict && <span className="ml-1 text-amber-700">(sources differ)</span>}
                  </td>
                  <td className="py-1 pr-3">{s.conditions || '—'}</td>
                  <td className="py-1 pr-3">{RATING[s.rating]}</td>
                  <td className="py-1">{cite(s.citation)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {card.rejected_specs > 0 && (
        <p className="mt-2 text-slate-500">
          {card.rejected_specs} figure(s) could not be verified in the sources and are not shown.
        </p>
      )}
    </section>
  )
}
