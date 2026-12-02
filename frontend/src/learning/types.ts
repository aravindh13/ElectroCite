// Mirrors backend/app/learning/schemas.py and progress.py.

export interface Ref {
  document: string
  chapter: string
  section: string
  page: number
  page_end: number
}

export type Difficulty = 'easy' | 'medium' | 'hard'
export type Rating = 'again' | 'hard' | 'good' | 'easy'
export type Kind = 'short' | 'mcq' | 'true_false' | 'numerical'
export type Catalog = Record<string, Record<string, string[]>>

export interface Selection {
  topic?: string
  document?: string
  chapter?: string
}

export interface Card {
  id: number
  front: string
  back: string
  category: string
  difficulty: Difficulty
  origin: 'generated' | 'edited' | 'manual'
  ref: Ref | null
  due: string
  new: boolean
  mastered: boolean
}

export interface CardBatch {
  cards: Card[]
  rejected: number
  duplicates: number
}

export interface Question {
  id: number
  kind: Kind
  text: string
  options: string[] | null
  difficulty: Difficulty
}

export interface Quiz {
  id: number
  topic: string
  time_limit_s: number | null
  created_at: string
  submitted: boolean
  questions: Question[]
  rejected: number
}

export interface QuizSummary {
  id: number
  topic: string
  difficulty: Difficulty
  question_count: number
  created_at: string
  score: number | null
  total: number | null
}

export interface QuizResult {
  quiz_id: number
  score: number
  total: number
  late: boolean
  questions: (Question & {
    your_answer: string | null
    correct: boolean
    correct_answer: string
    explanation: string
    ref: Ref
  })[]
}

export interface PracticeBatch {
  questions: (Question & { answer: string; explanation: string; ref: Ref })[]
  rejected: number
  duplicates: number
  focus: string | null
}

export interface Progress {
  cards_total: number
  cards_new: number
  cards_due: number
  cards_reviewed: number
  cards_mastered: number
  reviews: number
  quiz_attempts: number
  quizzes_unfinished: number
  average_score: number | null
  highest_score: number | null
  answers_correct: number
  answers_incorrect: number
  activity: { date: string; reviews: number; answers: number }[]
}

export interface Topic {
  document: string
  chapter: string
  section: string
  answered: number
  correct: number
  accuracy: number
  status: 'weak' | 'developing' | 'strong' | 'not_enough_data'
  improvement: { previous: number; latest: number } | null
}

export interface Topics {
  sections: Topic[]
  chapters: { document: string; chapter: string; answered: number; correct: number; accuracy: number }[]
}

export interface Recommendation {
  kind: 'review' | 'practise'
  section: string | null
  message: string
}
