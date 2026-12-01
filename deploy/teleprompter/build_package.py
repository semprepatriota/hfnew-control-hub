"""Write manifest.json (SHA-256 of every backend file) and build the archive
that deploy.ps1 sends to the VPS. Run from any folder:

    python deploy/teleprompter/build_package.py
"""
import hashlib
import json
import tarfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
FILES = ["routes/teleprompter.py", "services/teleprompter_service.py", "tests/test_teleprompter.py"]
ARCHIVE = HERE / "dist" / "teleprompter-backend.tar.gz"


def build_manifest():
    manifest = {name: hashlib.sha256((HERE / "backend" / name).read_bytes()).hexdigest() for name in FILES}
    (HERE / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def build_archive():
    ARCHIVE.parent.mkdir(exist_ok=True)
    with tarfile.open(ARCHIVE, "w:gz") as tar:
        tar.add(HERE / "install.py", arcname="install.py")
        tar.add(HERE / "manifest.json", arcname="manifest.json")
        for name in FILES:
            tar.add(HERE / "backend" / name, arcname=f"backend/{name}")
    return ARCHIVE


if __name__ == "__main__":
    build_manifest()
    print(f"PACKAGE={build_archive()}")
