"""The API contract. frontend/src/types.ts mirrors this file."""

from typing import Annotated, Literal

from pydantic import BaseModel, StringConstraints

EvidenceStatus = Literal["sufficient", "partial", "insufficient"]
Task = Literal[
    "definition", "explanation", "comparison", "formula", "numerical", "mixed", "ambiguous",
    "component",
]
Language = Literal["en", "ta", "both"]


class ChatRequest(BaseModel):
    question: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)
    ]
    conversation_id: str | None = None
    language: Literal["auto", "en", "ta", "both"] = "auto"  # auto: read it from the question


class Source(BaseModel):
    id: str  # the [C#] marker used in the answer
    document: str
    chapter: str
    section: str
    page: int  # original PDF page
    page_end: int
    excerpt: str
    score: float
    document_type: Literal["textbook", "datasheet"] = "textbook"
    url: str | None = None  # where a datasheet was downloaded from


SolveStatus = Literal[
    "success", "needs_clarification", "unsupported", "invalid_units", "invalid_input",
    "underdetermined", "inconsistent",
]


class Quantity(BaseModel):
    name: str  # LaTeX symbol, e.g. R_{1}
    description: str
    value: float  # as written
    unit: str  # as written, e.g. kΩ
    si_value: float
    si_unit: str


class Calculation(BaseModel):
    expression: str  # LaTeX substitution, e.g. \frac{20}{10}
    result: float  # SI value, from SymPy
    unit: str  # SI unit
    display: str  # e.g. "2 mA"


class Validation(BaseModel):
    mathematical: bool  # finite, and every equation is satisfied by the result
    units: bool  # Pint dimensional check of the solved expression
    electrical: bool  # e.g. resistances > 0, divider output <= source
    notes: list[str] = []


class Solution(BaseModel):
    """A deterministic calculation. Numbers come from SymPy, never from the LLM."""

    status: SolveStatus
    message: str = ""  # why there is no result (clarification, unsupported, ...)
    problem_type: str | None = None
    categories: list[str] = []
    given_values: list[Quantity] = []
    unknown_variable: str | None = None
    formula: str | None = None  # general form, LaTeX
    equations: list[str] = []  # equations actually solved, LaTeX
    variables: dict[str, str] = {}
    steps: list[str] = []  # Markdown with inline LaTeX
    calculation: Calculation | None = None
    validation: Validation | None = None
    sources: list[Source] = []  # textbook passages for the formula; empty = no citation found
    explanation: str | None = None  # LLM wording, checked against the calculation

    @property
    def verified(self) -> bool:
        v = self.validation
        return self.status == "success" and bool(v and v.mathematical and v.units and v.electrical)


class CardField(BaseModel):
    text: str
    citations: list[str]  # source ids, never empty


class Spec(BaseModel):
    """One figure copied from a cited passage. The value and unit were found there; that the
    parameter name belongs to that value is not machine-checked."""

    part: str
    parameter: str
    value: str
    unit: str
    conditions: str = ""
    rating: Literal["absolute_maximum", "electrical_characteristic", "recommended", "unconfirmed"]
    citation: str
    conflict: bool = False  # the loaded sources give different figures


class ComponentCard(BaseModel):
    parts: list[str]
    missing_parts: list[str] = []
    fields: dict[str, CardField | None]  # None = not available in the loaded sources
    specs: list[Spec] = []
    rejected_specs: int = 0  # offered by the model but not found in a source; never shown


class ChatResponse(BaseModel):
    answer: str
    sources: list[Source]
    evidence_status: EvidenceStatus
    conversation_id: str
    interpreted_question: str | None = None  # set when spelling was corrected
    solution: Solution | None = None  # set for numerical and mixed questions
    request_id: str | None = None  # also in the X-Request-ID header; quote it in bug reports
    task: Task | None = None  # how the question was handled
    follow_up_of: str | None = None  # the earlier question used to resolve "it"/"its"
    language: Language = "en"
    component: ComponentCard | None = None


class Health(BaseModel):
    status: Literal["ok"]
    index_ready: bool
    index_stale: bool
    chunks: int
    documents: list[str]
    retrieval_mode: str
    llm_provider: str
    llm_configured: bool
