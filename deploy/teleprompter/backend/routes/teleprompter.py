"""Teleprompter API: synced scripts and ChatGPT script writing.

Module access ("teleprompter") is enforced by the shared access policy through
the /api/teleprompter prefix registered by the installer.
"""
from fastapi import APIRouter

from services import teleprompter_service as service

router = APIRouter(prefix="/api/teleprompter", tags=["teleprompter"])


@router.get("/health")
def health():
    return {"status": "operational", "module": "teleprompter", "ai_configured": service.ai_configured()}


@router.get("/scripts")
def list_scripts():
    return service.list_scripts()


@router.put("/scripts/sync")
def sync_scripts(body: service.SyncRequest):
    return service.sync_scripts(body)


@router.post("/generate")
def generate(body: service.GenerateRequest):
    return service.generate_script(body)
