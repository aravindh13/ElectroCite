import type { ReactNode } from 'react'
import ReactMarkdown from 'react-markdown'
import rehypeKatex from 'rehype-katex'
import remarkMath from 'remark-math'
import type { Solution } from '../types'
import { SourceList } from './SourcesPanel'

const Md = ({ children }: { children: string }) => (
  <ReactMarkdown remarkPlugins={[remarkMath]} rehypePlugins={[rehypeKatex]}>
    {children}
  </ReactMarkdown>
)

const Section = ({ title, children }: { title: string; children: ReactNode }) => (
  <section className="border-t border-slate-100 pt-3">
    <h3 className="mb-1 text-xs font-semibold tracking-wide text-slate-500 uppercase">{title}</h3>
    <div className="answer space-y-1 text-sm leading-relaxed">{children}</div>
  </section>
)

const title = (s: string) => s.replace(/_/g, ' ').replace(/^\w/, (c) => c.toUpperCase())

/** A worked solution. Every number here comes from SymPy; the LLM only words the answer above. */
export function SolutionCard({ solution: s }: { solution: Solution }) {
  if (s.status !== 'success' || !s.calculation) {
    return (
      <div role="alert" className="mt-4 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
        <strong>{title(s.status)}:</strong> {s.message}
      </div>
    )
  }
  const v = s.validation
  const checks: [string, boolean | undefined][] = [
    ['Math', v?.mathematical],
    ['Units', v?.units],
    ['Electrical', v?.electrical],
  ]
  return (
    <div className="mt-4 space-y-3 rounded-lg border border-slate-200 bg-slate-50 p-4">
      <Section title="A · Problem understanding">
        <Md>{`Type: **${s.categories.map(title).join(' + ')}**. Find the **${s.unknown_variable}**.`}</Md>
        <ul className="list-disc pl-5">
          {s.given_values.map((q) => (
            <li key={q.name}>
              <Md>{`$${q.name}$ (${q.description}) = ${q.value} ${q.unit}`}</Md>
            </li>
          ))}
        </ul>
      </Section>
      <Section title="B · Formula">
        {s.equations.map((e) => (
          <Md key={e}>{`$$${e}$$`}</Md>
        ))}
        <p className="text-xs text-slate-500">
          {s.sources.length
            ? `From ${s.sources.map((x) => `${x.section.split(' ')[0]} p.${x.page}`).join(', ')}`
            : 'General circuit identity: no matching textbook passage was found.'}
        </p>
      </Section>
      <Section title="C · Calculation">
        {s.steps.map((step, i) => (
          <Md key={i}>{step}</Md>
        ))}
      </Section>
      <Section title="D · Final result">
        <div className="text-lg font-semibold text-indigo-700">
          <Md>{`${s.unknown_variable} = ${s.calculation.display}`}</Md>
        </div>
        <div className="flex flex-wrap gap-2">
          {checks.map(([name, ok]) => (
            <span
              key={name}
              className={`rounded-full px-2 py-0.5 text-xs ${ok ? 'bg-emerald-100 text-emerald-800' : 'bg-red-100 text-red-800'}`}
            >
              {ok ? '✓' : '✗'} {name} check
            </span>
          ))}
        </div>
        {v?.notes.map((n) => (
          <p key={n} className="text-xs text-slate-600">
            {n}
          </p>
        ))}
      </Section>
      <Section title="E · Sources">
        {s.sources.length ? (
          <details>
            <summary className="cursor-pointer text-slate-600">
              {s.sources.length} textbook passage(s) for the formula
            </summary>
            <div className="mt-2">
              <SourceList sources={s.sources} />
            </div>
          </details>
        ) : (
          <p className="text-slate-600">No verified textbook citation for this formula.</p>
        )}
      </Section>
    </div>
  )
}
