// Mirrors backend/app/schemas.py
export type EvidenceStatus = 'sufficient' | 'partial' | 'insufficient'

export interface Source {
  id: string
  document: string
  chapter: string
  section: string
  page: number
  page_end: number
  excerpt: string
  score: number
  document_type?: 'textbook' | 'datasheet'
  url?: string | null
}

export type Language = 'auto' | 'en' | 'ta' | 'both'

export interface Spec {
  part: string
  parameter: string
  value: string
  unit: string
  conditions: string
  rating: 'absolute_maximum' | 'electrical_characteristic' | 'recommended' | 'unconfirmed'
  citation: string
  conflict: boolean
}

export interface ComponentCard {
  parts: string[]
  missing_parts: string[]
  fields: Record<string, { text: string; citations: string[] } | null>
  specs: Spec[]
  rejected_specs: number
}

export interface Quantity {
  name: string // LaTeX symbol
  description: string
  value: number
  unit: string
  si_value: number
  si_unit: string
}

export interface Solution {
  status:
    | 'success'
    | 'needs_clarification'
    | 'unsupported'
    | 'invalid_units'
    | 'invalid_input'
    | 'underdetermined'
    | 'inconsistent'
  message: string
  problem_type: string | null
  categories: string[]
  given_values: Quantity[]
  unknown_variable: string | null
  formula: string | null // LaTeX
  equations: string[] // LaTeX
  variables: Record<string, string>
  steps: string[] // Markdown with inline LaTeX
  calculation: { expression: string; result: number; unit: string; display: string } | null
  validation: { mathematical: boolean; units: boolean; electrical: boolean; notes: string[] } | null
  sources: Source[]
  explanation: string | null
}

export interface ChatResponse {
  answer: string
  sources: Source[]
  evidence_status: EvidenceStatus
  conversation_id: string
  interpreted_question?: string | null
  solution?: Solution | null
  request_id?: string | null
  task?: 'definition' | 'explanation' | 'comparison' | 'formula' | 'numerical' | 'mixed' | 'ambiguous' | null
  follow_up_of?: string | null // the earlier question used to resolve "it"/"its"
  component?: ComponentCard | null
}

export interface Health {
  status: 'ok'
  index_ready: boolean
  index_stale: boolean
  chunks: number
  documents: string[]
  retrieval_mode: string
  llm_provider: string
  llm_configured: boolean
}

// UI state: one question and what came back for it
export interface Turn {
  id: number
  question: string
  response?: ChatResponse
  error?: string
}

export interface DocumentList {
  documents: {
    document_id: string
    title: string
    document_type: 'textbook' | 'reference' | 'lecture_notes' | 'lab_manual' | 'datasheet'
    uploaded: boolean
    searchable: boolean
  }[]
  job: { state: 'idle' | 'indexing' | 'error'; title: string; detail: string }
}
