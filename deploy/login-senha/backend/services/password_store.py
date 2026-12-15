"""E-mail + password sign-in for the HUB, independent of Google.

Passwords are stored only as scrypt hashes (random salt per password) in
<STORAGE_DIR>/identity/passwords.json (mode 0600). Only e-mails already in
AUTHORIZED_USERS can have a password. The primary owner sets a temporary
password for each team member, who must change it on first sign-in.
Repeated wrong attempts lock the e-mail for a while (brute-force guard).
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from pathlib import Path

from config import settings
from utils.user_context import normalize_email

MIN_LENGTH = 8
MAX_LENGTH = 200
MAX_FAILURES = 5
LOCK_SECONDS = 15 * 60
FAILURE_WINDOW_SECONDS = 15 * 60
SCRYPT = {'n': 2 ** 14, 'r': 8, 'p': 1, 'dklen': 32}

_LOCK = threading.RLock()


class PasswordError(ValueError):
    """Message safe to show to the user."""


class LockedOut(PasswordError):
    pass


def store_path() -> Path:
    return Path(settings.STORAGE_DIR).expanduser().resolve() / 'identity' / 'passwords.json'


def _read() -> dict:
    try:
        data = json.loads(store_path().read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {'users': {}}
    if not isinstance(data, dict) or not isinstance(data.get('users'), dict):
        return {'users': {}}
    return data


def _write(data: dict) -> None:
    path = store_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f'.{path.name}.{os.getpid()}.{threading.get_ident()}.tmp')
    temporary.write_text(json.dumps(data, indent=2), encoding='utf-8')
    try:
        temporary.chmod(0o600)
    except OSError:
        pass
    temporary.replace(path)


def authorized_emails() -> list[str]:
    seen = []
    for email in getattr(settings, 'AUTHORIZED_USERS', []) or []:
        email = normalize_email(email)
        if email and email not in seen:
            seen.append(email)
    return seen


def _hash(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode('utf-8'), salt=salt, maxmem=64 * 1024 * 1024, **SCRYPT)
    return 'scrypt${n}${r}${p}${salt}${digest}'.format(
        n=SCRYPT['n'], r=SCRYPT['r'], p=SCRYPT['p'],
        salt=base64.b64encode(salt).decode(), digest=base64.b64encode(digest).decode())


def _verify(password: str, stored: str) -> bool:
    try:
        scheme, n, r, p, salt, digest = stored.split('$')
        if scheme != 'scrypt':
            return False
        expected = base64.b64decode(digest)
        actual = hashlib.scrypt(password.encode('utf-8'), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p),
                                dklen=len(expected), maxmem=64 * 1024 * 1024)
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError):
        return False


def validate_new_password(password: str, email: str = '') -> None:
    password = str(password or '')
    if len(password) < MIN_LENGTH:
        raise PasswordError(f'A senha precisa ter pelo menos {MIN_LENGTH} caracteres.')
    if len(password) > MAX_LENGTH:
        raise PasswordError('A senha e longa demais.')
    if password.strip() != password:
        raise PasswordError('A senha nao pode comecar nem terminar com espaco.')
    if email and password.lower() == normalize_email(email):
        raise PasswordError('A senha nao pode ser igual ao e-mail.')
    if len(set(password)) < 4:
        raise PasswordError('Use uma senha menos repetitiva.')


def status(email: str) -> dict:
    email = normalize_email(email)
    entry = _read()['users'].get(email) or {}
    return {'email': email, 'has_password': bool(entry.get('hash')), 'must_change': bool(entry.get('must_change')),
            'updated_at': entry.get('updated_at') or ''}


def team_status() -> list[dict]:
    return [status(email) for email in authorized_emails()]


def set_temporary_password(email: str, password: str, by: str) -> dict:
    email = normalize_email(email)
    if email not in authorized_emails():
        raise PasswordError('Este e-mail nao esta autorizado no HUB.')
    validate_new_password(password, email)
    with _LOCK:
        data = _read()
        data['users'][email] = {'hash': _hash(password), 'must_change': True, 'updated_at': _now(), 'set_by': normalize_email(by),
                                'failures': [], 'locked_until': 0}
        _write(data)
    return status(email)


def change_password(email: str, current: str, new: str) -> dict:
    email = normalize_email(email)
    validate_new_password(new, email)
    with _LOCK:
        data = _read()
        entry = data['users'].get(email) or {}
        if entry.get('hash') and not _verify(str(current or ''), entry['hash']):
            raise PasswordError('A senha atual esta incorreta.')
        if entry.get('hash') and _verify(new, entry['hash']):
            raise PasswordError('A nova senha precisa ser diferente da atual.')
        data['users'][email] = {'hash': _hash(new), 'must_change': False, 'updated_at': _now(), 'set_by': email,
                                'failures': [], 'locked_until': 0}
        _write(data)
    return status(email)


def verify_login(email: str, password: str) -> dict:
    """Returns status() on success; raises PasswordError/LockedOut otherwise.
    The error never tells whether the e-mail exists."""
    email = normalize_email(email)
    generic = PasswordError('E-mail ou senha incorretos.')
    now = time.time()
    with _LOCK:
        data = _read()
        entry = data['users'].get(email)
        if not entry or not entry.get('hash') or email not in authorized_emails():
            # Spend the same time as a real check so timing does not reveal accounts.
            _verify(str(password or ''), _hash('timing-equaliser'))
            raise generic
        if float(entry.get('locked_until') or 0) > now:
            minutes = max(1, round((float(entry['locked_until']) - now) / 60))
            raise LockedOut(f'Muitas tentativas. Tente de novo em {minutes} minuto(s).')
        if not _verify(str(password or ''), entry['hash']):
            failures = [t for t in entry.get('failures', []) if now - float(t) < FAILURE_WINDOW_SECONDS] + [now]
            entry['failures'] = failures
            if len(failures) >= MAX_FAILURES:
                entry['locked_until'] = now + LOCK_SECONDS
                entry['failures'] = []
            data['users'][email] = entry
            _write(data)
            raise generic
        if entry.get('failures') or entry.get('locked_until'):
            entry['failures'], entry['locked_until'] = [], 0
            data['users'][email] = entry
            _write(data)
    return status(email)


def _now() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat()
