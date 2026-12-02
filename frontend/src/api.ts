import type { ChatResponse, DocumentList, Health, Language } from './types'

export const UNREACHABLE = 'Cannot reach the backend. Check that it is running on port 8000.'

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`/api/v1${path}`, init).catch(() => {
    throw new Error(UNREACHABLE)
  })
  const body = await res.json().catch(() => null)
  if (res.ok && body) return body as T
  const ref = res.headers.get('X-Request-ID')
  if (typeof body?.detail === 'string') throw new Error(ref ? `${body.detail} (ref ${ref})` : body.detail)
  if (res.status === 422) throw new Error('Please enter a question of up to 1000 characters.')
  throw new Error(UNREACHABLE)
}

export const chat = (question: string, conversationId: string | null, language: Language = 'auto') =>
  request<ChatResponse>('/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ question, conversation_id: conversationId, language }),
  })

export const health = () => request<Health>('/health')

export const listDocuments = () => request<DocumentList>('/documents')

export const uploadDocument = (file: File, title: string, type: string) =>
  request<DocumentList>(`/documents?${new URLSearchParams({ title, document_type: type })}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/pdf' },
    body: file,
  })

export const removeDocument = (id: string) =>
  request<DocumentList>(`/documents/${encodeURIComponent(id)}`, { method: 'DELETE' })
