"""
app/config.py
─────────────
Centralised settings loaded from environment variables / .env file.
All configuration lives here — no magic strings scattered across modules.
"""

from functools import lru_cache
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ── App ──────────────────────────────────────────────────────
    app_env: str = "development"
    app_name: str = "Analytics AI Backend"
    debug: bool = True
    log_level: str = "INFO"

    # ── OpenAI / Compatible LLM ──────────────────────────────────
    openai_api_key: str = ""
    openai_base_url: str = ""          # Optional custom base URL (e.g. for OpenRouter, Groq, Ollama)
    llm_sql_model: str = "gpt-4o"
    llm_intent_model: str = "gpt-4o-mini"
    llm_temperature: float = 0.0

    @property
    def clean_openai_base_url(self) -> str | None:
        """Sanitizes the base URL by stripping trailing endpoints (/chat/completions) and whitespace."""
        if not self.openai_base_url:
            return None
        url = self.openai_base_url.strip()
        for suffix in ["/chat/completions", "/chat/completions/", "/embeddings", "/embeddings/"]:
            if url.endswith(suffix):
                url = url[:-len(suffix)]
        url = url.rstrip("/")
        return url or None

    # ── Anthropic (optional) ─────────────────────────────────────
    anthropic_api_key: str = ""

    # ── SQL Server ───────────────────────────────────────────────
    sqlserver_server: str = "localhost"
    sqlserver_port: int = 1433
    sqlserver_database: str = "your_db"
    sqlserver_user: str = "sa"
    sqlserver_password: str = ""
    sqlserver_driver: str = "ODBC Driver 17 for SQL Server"
    sqlserver_pool_size: int = 20
    sqlserver_max_overflow: int = 10
    sqlserver_query_timeout: int = 30

    # ── PostgreSQL (internal metadata) ───────────────────────────
    postgres_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/analytics_meta"

    # ── Redis ────────────────────────────────────────────────────
    redis_url: str = "redis://localhost:6379/0"
    cache_ttl_seconds: int = 300

    # ── Qdrant ───────────────────────────────────────────────────
    qdrant_url: str = "http://localhost:6333"
    qdrant_api_key: str = ""
    qdrant_collection_schema: str = "schema_embeddings"
    qdrant_collection_metrics: str = "metric_definitions"

    # ── Embeddings ───────────────────────────────────────────────
    embedding_model: str = "text-embedding-3-small"
    embedding_dimensions: int = 1536

    # ── Semantic Layer ───────────────────────────────────────────
    semantic_yaml_dir: str = "./semantic"
    included_tables: str = ""         # Comma-separated list of tables to restrict to (e.g. "Table1,Table2")
    max_tables_in_context: int = 3
    top_k_retrieval: int = 30
    top_k_after_rerank: int = 8

    # ── Insight / Summary Output Controls ────────────────────────
    summary_max_output_tokens: int = 700    # Max tokens the insight LLM may write
    summary_max_input_rows: int = 40        # Max result rows shown to the insight LLM
    qa_max_input_rows: int = 60             # Max result rows shown to the follow-up Q&A LLM
    summary_model: str = ""                 # Empty = reuse LLM_INTENT_MODEL

    # ── Vanna AI (SQL review + analytical insights) ──────────────
    vanna_enabled: bool = True
    vanna_model: str = ""                   # Empty = reuse LLM_SQL_MODEL (review needs a strong model)
    vanna_fast_model: str = ""              # Empty = reuse LLM_INTENT_MODEL (follow-up questions)
    vanna_vector_store: str = "memory"      # "memory" (instant, in-process) or "qdrant" (persistent, embedded)
    vanna_qdrant_prefix: str = "vanna_"     # Collection prefix when vanna_vector_store = "qdrant"
    vanna_review_enabled: bool = True       # Review generated SQL in parallel with execution
    vanna_review_timeout_seconds: float = 8.0
    vanna_review_min_confidence: float = 0.75   # Only an "incorrect" verdict at/above this triggers a retry
    vanna_analysis_max_tokens: int = 900
    vanna_analysis_sample_rows: int = 15    # Raw rows shown to the LLM (0 = send only computed aggregates)
    vanna_mask_personal_data: bool = True   # Explain: patient names / file no. / phone… are replaced before sending to the AI
    vanna_learned_examples_path: str = "./semantic/few_shots/learned_examples.yaml"
    inline_insights: bool = False           # True = old behaviour: narrative generated inside /query (slower)

    # ── Login & sessions ─────────────────────────────────────────
    session_cookie_name: str = "arm_session"
    session_cookie_secure: bool = False     # True when served over HTTPS
    session_idle_hours: int = 8             # Signed out after this long without activity
    session_max_hours: int = 24             # Absolute session lifetime
    login_max_failures: int = 5             # Wrong passwords before a short lockout
    login_lockout_minutes: int = 5

    # ── Ask AI chat history ──────────────────────────────────────
    chat_max_conversations: int = 20        # Per user; older chats are deleted
    chat_max_messages: int = 50             # Per conversation

    # ── Ask AI usage limit (AI-written answers only) ─────────────
    ai_question_limit: int = 30             # AI questions per user per window (0 = unlimited)
    ai_question_window_hours: int = 24      # Rolling window: a question frees up this many hours after it was asked

    # ── Agent ────────────────────────────────────────────────────
    max_sql_retries: int = 3
    max_result_rows: int = 1000
    clarification_timeout_seconds: int = 120

    @property
    def sqlserver_connection_string(self) -> str:
        """Build the pyodbc connection string for SQLAlchemy."""
        import urllib.parse

        # If a named instance is used (e.g. SERVER\INSTANCE), normalize slashes
        server = self.sqlserver_server.replace("\\\\", "\\")

        # For named instances, do NOT append ,port unless no instance was specified
        if "\\" not in server and self.sqlserver_port:
            server_part = f"{server},{self.sqlserver_port}"
        else:
            server_part = server

        params = urllib.parse.quote_plus(
            f"DRIVER={{{self.sqlserver_driver}}};"
            f"SERVER={server_part};"
            f"DATABASE={self.sqlserver_database};"
            f"UID={self.sqlserver_user};"
            f"PWD={self.sqlserver_password};"
            "TrustServerCertificate=yes;"
            "Encrypt=no;"
        )
        return f"mssql+pyodbc:///?odbc_connect={params}"


@lru_cache()
def get_settings() -> Settings:
    """Cached settings instance — instantiated once per process."""
    return Settings()
