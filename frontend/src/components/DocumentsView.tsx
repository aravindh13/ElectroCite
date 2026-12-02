import { Trash2, Upload } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { listDocuments, removeDocument, uploadDocument } from '../api'
import { BUTTON, ErrorBox, INPUT, Loading, PANEL, PLAIN, useAction, useLoad } from '../learning/ui'

const TYPES = {
  textbook: 'Textbook',
  reference: 'Reference',
  lecture_notes: 'Lecture notes',
  lab_manual: 'Lab manual',
  datasheet: 'Datasheet',
}

export function DocumentsView() {
  const listing = useLoad(listDocuments)
  const action = useAction()
  const [file, setFile] = useState<File>()
  const [title, setTitle] = useState('')
  const [type, setType] = useState('textbook')
  const input = useRef<HTMLInputElement>(null)
  const job = listing.data?.job
  const indexing = job?.state === 'indexing'

  useEffect(() => {
    if (!indexing) return
    const timer = setInterval(listing.reload, 3000)
    return () => clearInterval(timer)
  }, [indexing, listing.reload])

  const upload = () =>
    action.run(async () => {
      if (!file) return
      if (file.size > 100 * 1024 * 1024) throw new Error('The PDF is larger than 100 MB.')
      listing.setData(await uploadDocument(file, title.trim(), type))
      setFile(undefined)
      setTitle('')
      if (input.current) input.current.value = ''
    })

  const remove = (id: string, name: string) => {
    if (!window.confirm(`Remove “${name}” and its uploaded PDF?`)) return
    action.run(async () => listing.setData(await removeDocument(id)))
  }

  return (
    <main className="mx-auto w-full max-w-3xl space-y-3 overflow-y-auto p-4">
      <form
        className={`${PANEL} space-y-3`}
        onSubmit={(e) => {
          e.preventDefault()
          upload()
        }}
      >
        <h2 className="font-medium">Upload a document</h2>
        <label className="block text-sm">
          PDF file (up to 100 MB, with selectable text)
          <input
            ref={input}
            type="file"
            accept="application/pdf,.pdf"
            className={INPUT}
            onChange={(e) => {
              const next = e.target.files?.[0]
              setFile(next)
              if (next) setTitle(next.name.replace(/\.pdf$/i, '').replace(/[_-]+/g, ' ').slice(0, 120))
            }}
          />
        </label>
        <div className="grid gap-2 sm:grid-cols-3">
          <label className="text-sm sm:col-span-2">
            Title
            <input className={INPUT} maxLength={120} value={title} onChange={(e) => setTitle(e.target.value)} />
          </label>
          <label className="text-sm">
            Type
            <select className={INPUT} value={type} onChange={(e) => setType(e.target.value)}>
              {Object.entries(TYPES)
                .filter(([id]) => id !== 'datasheet')
                .map(([id, label]) => (
                  <option key={id} value={id}>{label}</option>
                ))}
            </select>
          </label>
        </div>
        <button className={`${BUTTON} flex items-center gap-1`} disabled={action.busy || indexing || !file || !title.trim()}>
          <Upload className="size-4" aria-hidden /> Upload
        </button>
        {action.busy && <Loading label="Sending…" />}
        {indexing && <Loading label={`Indexing “${job.title}”. A large book can take many minutes.`} />}
      </form>
      {action.error && <ErrorBox message={action.error} />}
      {job?.state === 'error' && <ErrorBox message={`${job.title}: ${job.detail}`} />}
      {listing.error ? (
        <ErrorBox message={listing.error} retry={listing.reload} />
      ) : !listing.data ? (
        <Loading />
      ) : (
        <ul className="space-y-2">
          {listing.data.documents.map((d) => (
            <li key={d.document_id} className={`${PANEL} flex items-center gap-3`}>
              <div className="min-w-0 flex-1">
                <p className="truncate font-medium">{d.title}</p>
                <p className="text-xs text-slate-500">
                  {TYPES[d.document_type]} · {d.uploaded ? 'uploaded' : 'built in'} ·{' '}
                  {d.searchable ? 'searchable' : 'not indexed yet'}
                </p>
              </div>
              {d.uploaded && (
                <button
                  aria-label={`Remove ${d.title}`}
                  className={PLAIN}
                  disabled={action.busy || indexing}
                  onClick={() => remove(d.document_id, d.title)}
                >
                  <Trash2 className="size-4" aria-hidden />
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
    </main>
  )
}
