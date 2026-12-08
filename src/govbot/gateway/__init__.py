"""GovBot gateway (GovBot BE).

    GOVBOT_SIGNING_KEY=... python -m govbot.gateway serve          # or: uvicorn govbot.gateway:create_app --factory
    python -m govbot.gateway tenant add "My app" --origin http://localhost:8000
    python -m govbot.gateway key new <tenant_id>
"""
from .app import create_app
from .config import Settings
from .llm import LlmClient, StubLlm
from .store import Store

__all__ = ["create_app", "Settings", "Store", "LlmClient", "StubLlm"]
