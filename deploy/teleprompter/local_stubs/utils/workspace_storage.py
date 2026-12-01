import json
import os
import tempfile
from pathlib import Path

from config import settings
from utils.user_context import get_current_user_context

def workspace_module_root(module, context=None):
    context = context or get_current_user_context() or {}
    return Path(settings.STORAGE_DIR) / "workspaces" / context.get("storage_scope", "default") / module

def write_json_atomic(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False)
    os.replace(tmp, path)
