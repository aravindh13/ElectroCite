import { UNREACHABLE } from '../api'
import type {
  Card, CardBatch, Catalog, Difficulty, Kind, PracticeBatch, Progress, Quiz, QuizResult,
  QuizSummary, Rating, Recommendation, Selection, Topics,
} from './types'

// An anonymous token kept in this browser. It separates learners; it is not a login.
const KEY = 'edio-learner'
let creating: Promise<string> | null = null

async function send(path: string, init: RequestInit) {
  return fetch(`/api/v1/learning${path}`, init).catch(() => {
    throw new Error(UNREACHABLE)
  })
}

async function token(): Promise<string> {
  const stored = localStorage.getItem(KEY)
  if (stored) return stored
  creating ??= (async () => {
    const res = await send('/learners', { method: 'POST' })
    if (!res.ok) throw new Error(UNREACHABLE)
    const { token } = await res.json()
    localStorage.setItem(KEY, token)
    return token as string
  })().finally(() => (creating = null))
  return creating
}

async function request<T>(path: string, method = 'GET', body?: unknown, retry = true): Promise<T> {
  const res = await send(path, {
    method,
    headers: { 'Content-Type': 'application/json', 'X-Learner-ID': await token() },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  if (res.status === 401 && retry) {
    localStorage.removeItem(KEY) // the server no longer knows it: start a new record
    return request<T>(path, method, body, false)
  }
  if (res.status === 204) return undefined as T
  const data = await res.json().catch(() => null)
  if (res.ok && data) return data as T
  if (typeof data?.detail === 'string') throw new Error(data.detail)
  if (res.status === 422) throw new Error('Please check the form: a value is missing or too long.')
  throw new Error(UNREACHABLE)
}

const query = (params: Record<string, string | undefined>) => {
  const set = Object.entries(params).filter((p): p is [string, string] => !!p[1])
  return set.length ? `?${new URLSearchParams(set)}` : ''
}

export const learning = {
  catalog: () => request<Catalog>('/catalog'),
  cards: (filters: Selection = {}) => request<Card[]>(`/flashcards${query({ ...filters })}`),
  due: () => request<Card[]>('/flashcards/due'),
  generateCards: (body: Selection & { count: number }) =>
    request<CardBatch>('/flashcards/generate', 'POST', body),
  addCard: (body: { front: string; back: string }) => request<Card>('/flashcards', 'POST', body),
  editCard: (id: number, body: { front: string; back: string }) =>
    request<Card>(`/flashcards/${id}`, 'PATCH', body),
  deleteCard: (id: number) => request<void>(`/flashcards/${id}`, 'DELETE'),
  review: (card_id: number, rating: Rating, key: string) =>
    request<{ due: string }>('/reviews', 'POST', { card_id, rating, key }),
  generateQuiz: (
    body: Selection & { difficulty: Difficulty; count: number; kinds: Kind[]; time_limit_s?: number },
  ) => request<Quiz>('/quizzes/generate', 'POST', body),
  quizzes: () => request<QuizSummary[]>('/quizzes'),
  quiz: (id: number) => request<Quiz>(`/quizzes/${id}`),
  submit: (id: number, answers: Record<number, string | number | boolean>) =>
    request<QuizResult>(`/quizzes/${id}/submit`, 'POST', { answers }),
  results: (id: number) => request<QuizResult>(`/quizzes/${id}/results`),
  practice: (
    body: Selection & {
      question?: string
      difficulty: Difficulty
      count: number
      kinds: Kind[]
      from_mistakes: boolean
    },
  ) => request<PracticeBatch>('/practice/generate', 'POST', body),
  progress: () => request<Progress>('/progress'),
  topics: () => request<Topics>('/progress/topics'),
  recommendations: () => request<Recommendation[]>('/recommendations'),
}
