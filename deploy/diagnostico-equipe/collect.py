"""READ-ONLY diagnostic for per-member separation in Forge Max 3.0 and TOP 10.

Runs on the VPS, changes nothing. Collects only backend SOURCE files that deal
with users, workspaces, storage scopes, Forge Max and TOP 10, redacts anything
that looks like a secret, adds a structure summary of the storage folders
(folder counts only, no file names or user data) and prints the result as a
base64 zip between markers so deploy.ps1 can save it on the Desktop.
"""
import base64
import io
import json
import re
import subprocess
import zipfile
from pathlib import Path

ROOT = Path('/root/ALLIANCE-DARK/backend')
STORAGE = ROOT.parent / 'storage'
EXPLICIT = [
    'main.py', 'utils/workspace_storage.py', 'utils/user_context.py', 'utils/request_auth.py',
    'services/access_policy.py', 'routes/forge_max.py', 'routes/resumable_uploads.py',
    'routes/top10.py', 'services/top10_service.py', 'services/top10_forge_max_bridge.py',
    'services/top10_headline_service.py', 'services/top10_cta_service.py',
    'tests/test_top10.py',
]
SECRET = re.compile(r'(?i)((?:secret|password|passwd|token|api[_-]?key|private[_-]?key|client[_-]?secret|dsn)\w*\s*[:=]\s*)'
                    r'([\'"])([^\'"\n]{6,})\2')
EMAIL = re.compile(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}')
URL_CREDENTIALS = re.compile(r'(://)[^/\s:@]+:[^/\s@]+@')
NEVER_INCLUDE = {'config.py', 'settings.py', '.env', 'secrets.py', 'local_settings.py'}
LONG_TOKEN = re.compile(r'\b(sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|AIza[0-9A-Za-z_-]{20,}|ya29\.[0-9A-Za-z_-]{20,})\b')


def redact(text):
    text = SECRET.sub(lambda m: m.group(1) + m.group(2) + 'REDACTED' + m.group(2), text)
    text = URL_CREDENTIALS.sub(r'\1REDACTED@', text)
    text = EMAIL.sub('email@oculto', text)
    return LONG_TOKEN.sub('REDACTED', text)


def wanted():
    files = {name for name in EXPLICIT if (ROOT / name).is_file() and Path(name).name not in NEVER_INCLUDE}
    for folder in ['services/forge_max', 'tests']:
        for path in (ROOT / folder).glob('*.py'):
            if folder == 'services/forge_max' or 'forge_max' in path.name or 'top10' in path.name or 'workspace' in path.name:
                files.add(str(path.relative_to(ROOT)))
    # Every backend source that defines or uses storage scopes / user context.
    result = subprocess.run(['grep', '-rlE', 'storage_scope|workspace_module_root|set_current_user|def get_current_user_context',
                             '--include=*.py', '.'], cwd=ROOT, capture_output=True, text=True)
    for line in result.stdout.splitlines():
        name = line[2:] if line.startswith('./') else line
        if name.startswith(('venv/', 'storage/', '.git/')) or '/site-packages/' in name or Path(name).name in NEVER_INCLUDE:
            continue
        files.add(name)
    return sorted(files)


def storage_summary():
    summary = {}
    if not STORAGE.is_dir():
        return {'storage': 'nao encontrado'}
    for module in ['forge_max_extractor', 'top10']:
        root_dir = STORAGE / module
        summary[f'{module} (raiz)'] = len([p for p in root_dir.rglob('*') if p.is_dir()]) if root_dir.is_dir() else 0
    users = STORAGE / 'users'
    if users.is_dir():
        scopes = [p for p in users.iterdir() if p.is_dir()]
        summary['users: quantidade de pastas de escopo'] = len(scopes)
        modules = {}
        for scope in scopes:
            for module in scope.iterdir():
                if module.is_dir():
                    modules[module.name] = modules.get(module.name, 0) + 1
        summary['users: modulos por escopo'] = modules
        summary['users: formato dos nomes (exemplos mascarados)'] = sorted({re.sub(r'[0-9a-f]', 'x', p.name)[:40] for p in scopes})[:10]
    summary['storage: pastas de primeiro nivel'] = sorted(p.name for p in STORAGE.iterdir() if p.is_dir())
    return summary


def main():
    buffer = io.BytesIO()
    names = wanted()
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as archive:
        for name in names:
            path = ROOT / name
            if path.stat().st_size > 400_000:
                archive.writestr('PULADO_GRANDE_' + name.replace('/', '__') + '.txt', f'{path.stat().st_size} bytes')
                continue
            archive.writestr('backend/' + name, redact(path.read_text(encoding='utf-8-sig', errors='replace')))
        routes = subprocess.run(['grep', '-rnE', '@router\\.(get|post|put|delete|patch)|APIRouter\\(', 'routes'],
                                cwd=ROOT, capture_output=True, text=True).stdout
        archive.writestr('rotas.txt', routes)
        archive.writestr('armazenamento.json', json.dumps(storage_summary(), indent=2, ensure_ascii=False))
        archive.writestr('arquivos_incluidos.txt', '\n'.join(names))
    print('DIAGNOSTICO_INICIO')
    print(base64.b64encode(buffer.getvalue()).decode())
    print('DIAGNOSTICO_FIM')


if __name__ == '__main__':
    main()
