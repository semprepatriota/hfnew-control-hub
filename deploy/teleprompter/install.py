"""Add the Teleprompter API to the live backend with additive, rollback-capable changes.

Run on the VPS by deploy.ps1. `python install.py --check <backend_root>` only
verifies that every integration point is found, without writing anything.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

PRODUCTION_ROOT = Path("/root/ALLIANCE-DARK/backend")
SHARED = ["main.py", "services/access_policy.py", "services/admin_store.py"]
PROTECTED = ["routes/forge.py", "routes/forge2.py", "routes/forge_5050.py", "routes/forge_max.py", "routes/top10.py"]
FILES = ["routes/teleprompter.py", "services/teleprompter_service.py", "tests/test_teleprompter.py"]


def insert(text, marker, addition, identity, before=True):
    if identity in text:
        return text
    if text.count(marker) != 1:
        raise RuntimeError(f"Ponto de integracao nao encontrado ou ambiguo: {identity}")
    return text.replace(marker, addition + marker if before else marker + addition, 1)


def integrations(root):
    changes = {}
    text = (root / "main.py").read_text(encoding="utf-8-sig")
    text = insert(text, "app.include_router(forge_5050.router)",
                  "\nfrom routes import teleprompter\napp.include_router(teleprompter.router)",
                  "app.include_router(teleprompter.router)", before=False)
    text = insert(text, '"forge5050": True,', '"teleprompter": True,\n            ', '"teleprompter": True,')
    changes["main.py"] = text

    text = (root / "services/access_policy.py").read_text(encoding="utf-8-sig")
    text = insert(text, '    {"key": "forge_7030",',
                  '    {"key": "teleprompter", "label": "Teleprompter", "frontend_path": "/teleprompter", "customer_visible": True},\n',
                  '"key": "teleprompter"')
    text = insert(text, '    ("/api/forge5050", "forge_5050"),', '    ("/api/teleprompter", "teleprompter"),\n',
                  '("/api/teleprompter", "teleprompter")')
    changes["services/access_policy.py"] = text

    text = (root / "services/admin_store.py").read_text(encoding="utf-8-sig")
    text = insert(text, "    prefixes = (\n", '        ("/api/teleprompter", "teleprompter"),\n',
                  '("/api/teleprompter", "teleprompter")', before=False)
    changes["services/admin_store.py"] = text

    for name, content in changes.items():
        compile(content, name, "exec")
    return changes


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def http(path, headers=None):
    request = urllib.request.Request("http://127.0.0.1:9000" + path, headers=headers or {})
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()


def wait_healthy():
    for _ in range(40):
        try:
            code, body = http("/api/status")
            if code == 200:
                return json.loads(body)
        except (OSError, ValueError):
            pass
        time.sleep(1)
    raise RuntimeError("A API nao voltou a responder apos o reinicio")


def verify_package(package):
    additions = package / "backend"
    manifest = json.loads((package / "manifest.json").read_text(encoding="utf-8"))
    if sorted(manifest) != sorted(FILES):
        raise RuntimeError("Manifesto do pacote nao confere com a lista de arquivos")
    for relative, expected in manifest.items():
        path = (additions / relative).resolve()
        if not path.is_relative_to(additions.resolve()) or digest(path) != expected:
            raise RuntimeError(f"Pacote invalido: {relative}")
    return additions


def install(root, package):
    root = root.resolve()
    if root != PRODUCTION_ROOT:
        raise RuntimeError("Raiz de producao inesperada")
    additions = verify_package(package)
    if shutil.disk_usage(root).free < 128 * 1024 * 1024:
        raise RuntimeError("Espaco livre abaixo de 128 MB. Nada foi aplicado.")
    changes = integrations(root)
    protected = {name: digest(root / name) for name in PROTECTED if (root / name).is_file()}

    # Restarting the API must not cut a render in progress: take the same lock the Forge workers use.
    from redis import Redis
    redis = Redis.from_url(os.getenv("HFNEW_REDIS_URL", "redis://127.0.0.1:6379/0"), socket_timeout=3)
    redis.ping()
    capacity = redis.lock("hfnew:render:capacity", timeout=600)
    print("Aguardando capacidade de render livre...", flush=True)
    if not capacity.acquire(blocking=True, blocking_timeout=30):
        raise RuntimeError("Ha render em producao. Nada foi aplicado; tente apos concluir.")

    backup = Path("/root") / ("hfnew-teleprompter-backup-" + datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S"))
    originals = {}
    restarted = False
    try:
        if subprocess.run(["pgrep", "-x", "ffmpeg"], capture_output=True).returncode == 0:
            raise RuntimeError("FFmpeg em uso. Instalacao adiada para nao interromper a producao.")
        for relative in [*SHARED, *FILES]:
            path = root / relative
            originals[relative] = path.exists()
            if path.exists():
                target = backup / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, target)
        for relative in FILES:
            target = root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(additions / relative, target)
        for relative, content in changes.items():
            (root / relative).write_text(content, encoding="utf-8")
        for relative in [*SHARED, *FILES]:
            compile((root / relative).read_text(encoding="utf-8"), relative, "exec")
        environment = {**os.environ, "PYTHONPATH": str(root)}
        subprocess.run([str(root / "venv/bin/python"), str(root / "tests/test_teleprompter.py"), "-v"],
                       cwd=root, env=environment, check=True, timeout=300)
        if any(digest(root / name) != original for name, original in protected.items()):
            raise RuntimeError("Arquivo de outro modulo alterado durante a instalacao")
        if subprocess.run(["pgrep", "-x", "ffmpeg"], capture_output=True).returncode == 0:
            raise RuntimeError("Um processamento iniciou. A instalacao sera revertida antes de reiniciar a API.")
        subprocess.run(["systemctl", "restart", "hfnew-api"], check=True)
        restarted = True
        status = wait_healthy()
        if not status.get("modules", {}).get("teleprompter"):
            raise RuntimeError("Teleprompter nao registrado na API")
        if http("/api/teleprompter/scripts")[0] != 401:
            raise RuntimeError("Falha na protecao de autenticacao do Teleprompter")
        if http("/api/top10/projects")[0] != 401:
            raise RuntimeError("TOP 10 deixou de responder como antes")
        print("API_HEALTH=OK\nAUTH_PROTECTION=OK\nOTHER_MODULES=UNCHANGED\nTELEPROMPTER_BACKEND=OK", flush=True)
        print(f"BACKUP={backup}", flush=True)
    except Exception:
        for relative, existed in originals.items():
            target = root / relative
            if existed:
                shutil.copy2(backup / relative, target)
            else:
                target.unlink(missing_ok=True)
        if restarted:
            subprocess.run(["systemctl", "restart", "hfnew-api"], check=False)
            wait_healthy()
        print(f"ROLLBACK=concluido\nBACKUP={backup}", flush=True)
        raise
    finally:
        try:
            capacity.release()
        except Exception:
            pass


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "--check":
        verify_package(Path(__file__).resolve().parent)
        integrations(Path(sys.argv[2]))
        print("TELEPROMPTER_INTEGRATION_CHECK=OK")
    else:
        install(PRODUCTION_ROOT, Path(__file__).resolve().parent)
