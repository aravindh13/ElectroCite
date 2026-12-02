import ReactMarkdown from 'react-markdown'
import rehypeKatex from 'rehype-katex'
import remarkMath from 'remark-math'
import type { ChatResponse, EvidenceStatus } from '../types'
import { ComponentCard } from './ComponentCard'
import { pageLabel } from './SourceCard'
import { SolutionCard } from './SolutionCard'
import { SourceList } from './SourcesPanel'

const BADGE: Record<EvidenceStatus, [string, string]> = {
  sufficient: ['bg-emerald-100 text-emerald-800', 'Supported by cited evidence'],
  partial: ['bg-amber-100 text-amber-800', 'Partially supported'],
  insufficient: ['bg-slate-200 text-slate-700', 'Not established from the sources'],
}

interface Props {
  response: ChatResponse
  activeId?: string
  onCite: (sourceId?: string) => void
  onPractise: () => void
}

export function AnswerMessage({ response, activeId, onCite, onPractise }: Props) {
  const [badge, label] = BADGE[response.evidence_status]
  // Turn validated [C#] markers into links so they can be rendered as buttons.
  const markdown = response.answer.replace(/\[(C\d+)\]/g, '[$1](#cite-$1)')
  const chip = 'rounded bg-indigo-100 px-1.5 text-xs font-medium text-indigo-700 hover:bg-indigo-200'

  const solution = response.solution
  return (
    <div className="rounded-lg border border-slate-200 bg-white p-4">
      {response.interpreted_question && (
        <p className="mb-2 text-sm text-slate-500">
          Showing results for: <em>{response.interpreted_question}</em>
        </p>
      )}
      {response.follow_up_of && (
        <p className="mb-2 text-sm text-slate-500">
          Following up on: <em>{response.follow_up_of}</em>
        </p>
      )}
      <button onClick={() => onCite()} className={`rounded-full px-2.5 py-0.5 text-xs ${badge}`}>
        {label}
      </button>
      <div className="answer mt-3 leading-relaxed">
        <ReactMarkdown
          remarkPlugins={[remarkMath]}
          rehypePlugins={[rehypeKatex]}
          components={{
            a: ({ href, children }) =>
              href?.startsWith('#cite-') ? (
                <button className={`mx-0.5 ${chip}`} onClick={() => onCite(href.slice(6))}>
                  {children}
                </button>
              ) : (
                <span>{children}</span>
              ),
          }}
        >
          {markdown}
        </ReactMarkdown>
      </div>
      {response.component && <ComponentCard card={response.component} onCite={onCite} />}
      {/* A refusal is already the answer text; only a mixed question repeats it in the card. */}
      {solution && (solution.status === 'success' || solution.message !== response.answer) && (
        <SolutionCard solution={solution} />
      )}
      {response.sources.length > 0 && (
        <>
          <button className="mt-3 text-sm text-indigo-700 underline" onClick={onPractise}>
            Practise this topic
          </button>
          <ul className="mt-4 flex flex-wrap gap-2 border-t border-slate-100 pt-3">
            {response.sources.map((s) => (
              <li key={s.id}>
                <button className={`py-1 ${chip}`} onClick={() => onCite(s.id)}>
                  {s.id} · {s.document}, {pageLabel(s)}
                </button>
              </li>
            ))}
          </ul>
          {/* Small screens have no side panel, so the cards sit under the answer. */}
          <details className="mt-3 lg:hidden">
            <summary className="cursor-pointer text-sm text-slate-600">Show excerpts</summary>
            <div className="mt-2">
              <SourceList sources={response.sources} activeId={activeId} />
            </div>
          </details>
        </>
      )}
    </div>
  )
}
