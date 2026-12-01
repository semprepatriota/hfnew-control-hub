"""Local stand-in for the backend config module (tests only, never deployed)."""
class _Settings:
    STORAGE_DIR = "/tmp/teleprompter-local"
    OPENAI_MODEL = "gpt-4.1-mini"
    SECRET_KEY = "local"

settings = _Settings()
