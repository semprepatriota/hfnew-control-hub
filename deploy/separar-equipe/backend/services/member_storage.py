"""Per-member storage for Forge Max 3.0 and TOP 10 inside the internal workspace.

The internal (owner) workspace keeps one legacy folder per module. Team members
who log in with their own e-mail used to share it. With separation enabled,
the primary owner keeps the legacy folder exactly as it is and every other
member of the internal workspace gets ``<module>/members/<user_id>``.

Separation is OFF until ``<STORAGE_DIR>/identity/member_storage.json`` names the
primary owner, so an unconfigured server keeps the previous shared behaviour.
Isolated (guest) workspaces are already private and are not changed.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Iterator

from config import settings
from utils.user_context import get_current_user_context, normalize_email, user_id as user_id_for_email
from utils.workspace_storage import is_legacy_workspace, workspace_module_root

CONFIG_FILE = 'member_storage.json'
MEMBER_ID = re.compile(r'usr_[0-9a-f]{24}')


def config_path() -> Path:
    return Path(settings.STORAGE_DIR).expanduser().resolve() / 'identity' / CONFIG_FILE


def primary_email() -> str:
    try:
        data = json.loads(config_path().read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return ''
    if not isinstance(data, dict) or not data.get('enabled', True):
        return ''
    return normalize_email(data.get('primary_email'))


def member_partition(context: dict | None = None) -> str | None:
    """The member folder for this request, or None for the shared/primary folder."""
    current = context if context is not None else get_current_user_context()
    if not is_legacy_workspace(current):
        return None
    primary = primary_email()
    email = normalize_email(current.get('email'))
    if not primary or not email or email == primary:
        return None
    member = str(current.get('user_id') or '')
    return member if MEMBER_ID.fullmatch(member) else user_id_for_email(email)


def member_module_root(module: str, context: dict | None = None) -> Path:
    current = context if context is not None else get_current_user_context()
    root = workspace_module_root(module, context=current)
    member = member_partition(current)
    if member is None:
        return root
    path = (root / 'members' / member).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError('Pasta de membro invalida')
    path.mkdir(parents=True, exist_ok=True)
    return path


def workspace_module_roots(module: str, context: dict | None = None) -> Iterator[Path]:
    """The primary folder and every member folder of one workspace (lookups by id)."""
    current = context if context is not None else get_current_user_context()
    root = workspace_module_root(module, context=current)
    yield root
    members = root / 'members'
    if members.is_dir():
        for path in sorted(members.iterdir()):
            if path.is_dir() and MEMBER_ID.fullmatch(path.name):
                yield path
