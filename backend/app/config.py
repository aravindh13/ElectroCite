from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    llm_provider: Literal["gemini", "openai", "anthropic", "lmstudio"] = "gemini"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash"
    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-haiku-5-5"  # or claude-sonnet-5-5
    lmstudio_base_url: str = "http://localhost:1234/v1"
    lmstudio_api_key: str = "lm-studio"  # LM Studio ignores it unless authentication is on
    lmstudio_model: str = ""  # empty = the one language model LM Studio has loaded
    lmstudio_timeout_s: int = 600  # a 14B model on a laptop writes a few tokens a second
    lmstudio_max_tokens: int = 1400  # about 5 minutes; browsers give up on longer requests

    registry_file: Path = Path("sources.json")
    source_dir: Path = Path("EDIO_SVCE_Challenge_Complete")
    data_dir: Path = Path("data/processed")
    learning_db: Path = Path("data/learning.db")  # learner records, apart from the index

    embed_model: str = "BAAI/bge-m3"
    rerank_model: str = "BAAI/bge-reranker-base"
    rerank_max_length: int = 512  # tokens/pair; 256 is 2x faster but cut off evidence (eval q11)
    retrieval_mode: Literal["vector", "hybrid_norerank", "hybrid"] = "hybrid"
    retrieve_n: int = 30  # per retriever, before fusion
    rrf_k: int = 60
    candidates: int = 15  # fused candidates sent to the reranker
    top_k: int = 5  # passages sent to the LLM
    min_score: float = 0.45  # cosine gate (vector modes)
    # Reranker gate (hybrid) on the best passage. eval.run --calibrate, dev data: off-topic max
    # 0.29, on-topic min 0.53, so 0.30-0.50 behave alike there and 0.4 is kept.
    min_rerank_score: float = 0.4
    # Ranks 2-3 behind an accepted best passage may support it from this floor, set just above
    # the usual off-topic noise (<= 0.093). Scores order passages; they are not probabilities.
    min_support_score: float = 0.1
    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]

    @property
    def sources_path(self) -> Path:
        return ROOT / self.source_dir  # an absolute source_dir wins

    @property
    def uploads_path(self) -> Path:
        return self.sources_path / "uploads" / "uploads.json"  # documents added in the browser

    @property
    def learning_path(self) -> Path:
        return ROOT / self.learning_db

    @property
    def registry_path(self) -> Path:
        return ROOT / self.registry_file

    @property
    def data_path(self) -> Path:
        return ROOT / self.data_dir


settings = Settings()
