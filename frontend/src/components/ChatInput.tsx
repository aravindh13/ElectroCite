import { SendHorizontal } from 'lucide-react'
import { useState } from 'react'

export function ChatInput({ busy, onSubmit }: { busy: boolean; onSubmit: (q: string) => void }) {
  const [text, setText] = useState('')

  function submit() {
    const question = text.trim()
    if (!question || busy) return
    setText('')
    onSubmit(question)
  }

  return (
    <form
      className="flex gap-2 border-t border-slate-200 bg-white p-3"
      onSubmit={(e) => {
        e.preventDefault()
        submit()
      }}
    >
      <textarea
        aria-label="Your question"
        value={text}
        maxLength={1000}
        rows={2}
        placeholder="Ask about DC circuits or semiconductor devices…"
        className="flex-1 resize-none rounded-md border border-slate-300 px-3 py-2 focus:border-indigo-500 focus:outline-none"
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault()
            submit()
          }
        }}
      />
      <button
        type="submit"
        disabled={busy || !text.trim()}
        className="flex items-center gap-1 self-end rounded-md bg-indigo-600 px-4 py-2 text-white hover:bg-indigo-700 disabled:opacity-40"
      >
        <SendHorizontal className="size-4" aria-hidden /> Ask
      </button>
    </form>
  )
}
