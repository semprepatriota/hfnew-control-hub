"""TOP 10 projects and bounded, sequential video exports."""

from __future__ import annotations

import hashlib
import hmac
import json
import mimetypes
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlencode

from fastapi import HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from PIL import Image, ImageDraw, ImageFont
from pydantic import BaseModel, Field, model_validator

from config import settings
from services.forge.ffmpeg_service import probe_media
from services.render_coordinator import render_slot
from services.top10_headline_service import HeadlineConfig, prepare_headlines
from services.top10_logo_service import LOGO_VIDEO_EXT, logo_overlay, validate_logo_video
from services.top10_cta_service import cta_overlay
from utils.user_context import get_current_user_context, reset_current_user, set_current_user
from utils.workspace_storage import workspace_module_root, workspace_storage_scope, write_json_atomic
from services.member_storage import member_module_root, workspace_module_roots

COUNTERS_ROOT = Path(__file__).resolve().parent.parent / "assets" / "top10" / "counters"
MODELS = json.loads((COUNTERS_ROOT / "manifest.json").read_text(encoding="utf-8"))["models"]
FPS = 30
INTRO_HEADLINE_DROP_PX = 416
WIDTH, HEIGHT = 1080, 1920
MAX_UPLOAD_BYTES = 512 * 1024 * 1024
MAX_INSERT_BYTES = 100 * 1024 * 1024
MAX_VIDEO_SECONDS = 300
MAX_OUTPUT_SECONDS = 600
VIDEO_EXT = {".mp4", ".mov", ".m4v", ".mkv", ".webm"}
AUDIO_EXT = {".mp3", ".wav", ".m4a", ".aac", ".ogg"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp"}
_LOCKS: dict[str, threading.RLock] = {}
_GUARD = threading.RLock()
_EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix="top10-export")
_ACTIVE: set[str] = set()


class SceneConfig(BaseModel):
    asset_id: str = ""
    start: float = Field(default=0, ge=0, le=MAX_VIDEO_SECONDS)
    end: float = Field(default=0, ge=0, le=MAX_VIDEO_SECONDS)
    x: float = Field(default=0.5, ge=0, le=1)
    y: float = Field(default=0.5, ge=0, le=1)
    zoom: float = Field(default=1, ge=1, le=3)
    volume: float = Field(default=1, ge=0, le=1)
    headline: HeadlineConfig = Field(default_factory=HeadlineConfig)

    @model_validator(mode="after")
    def align_frames(self):
        self.start = int(self.start * FPS + 0.5) / FPS
        self.end = int(self.end * FPS + 0.5) / FPS
        return self


class InsertConfig(BaseModel):
    asset_id: str = ""
    start: float = Field(default=0, ge=0, le=MAX_VIDEO_SECONDS)
    duration: float = Field(default=2, ge=2 / FPS, le=5)
    volume: float = Field(default=0, ge=0, le=1)

    @model_validator(mode="after")
    def align_frames(self):
        self.start = int(self.start * FPS + 0.5) / FPS
        self.duration = min((1.5, 2.0, 3.0), key=lambda value: abs(value - self.duration))
        return self


class Top10Config(BaseModel):
    model: str = Field(default="pink3d", pattern=r'^[a-z][a-z0-9_]{0,31}$')
    format: str = Field(default="classic", pattern=r'^(classic|anime_5|top3)$')
    counters_enabled: bool = True
    scenes: list[SceneConfig] = Field(default_factory=lambda: [SceneConfig() for _ in range(10)], min_length=10, max_length=10)
    inserts: list[InsertConfig] = Field(default_factory=lambda: [InsertConfig() for _ in range(3)], min_length=3, max_length=3)
    anime_inserts: list[InsertConfig] = Field(default_factory=lambda: [InsertConfig() for _ in range(5)], min_length=5, max_length=5)
    counter_volume: float = Field(default=0.6, ge=0, le=1)
    music_volume: float = Field(default=0.15, ge=0, le=1)
    title_enabled: bool = False
    title: str = Field(default="", max_length=180)
    title_size: int = Field(default=68, ge=24, le=120)
    title_color: str = "#ffffff"
    title_y: float = Field(default=0.08, ge=0, le=0.85)
    logo_enabled: bool = False
    logo_x: float = Field(default=0.12, ge=0, le=1)
    logo_y: float = Field(default=0.66, ge=0, le=1)
    logo_size: float = Field(default=0.14, ge=0.04, le=0.4)
    logo_opacity: float = Field(default=1, ge=0, le=1)
    logo_round: bool = True
    logo_layout_version: int = Field(default=6, ge=0, le=6)
    cta_enabled: bool = True

    @model_validator(mode="before")
    @classmethod
    def lock_logo_layout(cls, values):
        if isinstance(values, dict):
            inserts = values.get('inserts')
            if isinstance(inserts, list) and len(inserts) == 2:
                inserts = [*inserts, InsertConfig().model_dump()]
            return {**values, **({'inserts': inserts} if inserts is not None else {}),
                    'logo_x': .12, 'logo_y': .66, 'logo_size': .14,
                    'logo_opacity': 1, 'logo_round': True, 'logo_layout_version': 6}
        return values

    @model_validator(mode="after")
    def validate_color(self):
        if self.model not in MODELS:
            raise ValueError("Modelo de contador nao instalado")
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", self.title_color):
            raise ValueError("Cor do titulo invalida")
        return self


def _now() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat()


def project_root(project_id: str, context: dict | None = None) -> Path:
    if not re.fullmatch(r"top10_[a-f0-9]{24}", project_id):
        raise HTTPException(400, "Projeto TOP 10 invalido")
    # Each team member of the internal workspace has a private folder.
    root = member_module_root("top10", context=context) / "projects"
    path = (root / project_id).resolve()
    if not path.is_relative_to(root.resolve()):
        raise HTTPException(400, "Caminho invalido")
    return path


def _lock(project_id: str):
    key = str(project_root(project_id))
    with _GUARD:
        return _LOCKS.setdefault(key, threading.RLock())


def read_project(project_id: str) -> dict:
    path = project_root(project_id) / "project.json"
    if not path.is_file():
        raise HTTPException(404, "Projeto TOP 10 nao encontrado")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise HTTPException(500, "Nao foi possivel ler o projeto") from exc


def _write(data: dict):
    data["updated_at"] = _now()
    data["revision"] = int(data.get("revision", 0)) + 1
    write_json_atomic(project_root(data["id"]) / "project.json", data)
    return data


def _assert_idle(data: dict):
    job = data.get("job")
    if job and get_job(data["id"], job)["status"] in {"queued", "running", "cancelling"}:
        raise HTTPException(409, "Aguarde ou cancele a exportacao deste projeto")


def create_project(title: str) -> dict:
    project_id = f"top10_{uuid.uuid4().hex[:24]}"
    path = project_root(project_id)
    for folder in ("files", "renders", "jobs"):
        (path / folder).mkdir(parents=True, exist_ok=True)
    return public_project(_write({
        "id": project_id, "title": title.strip() or "Novo TOP 10", "created_at": _now(),
        "revision": 0, "config": Top10Config().model_dump(), "assets": {}, "music": "", "logo": "",
        "last_render": None, "job": None,
    }))


def list_projects() -> list[dict]:
    root = member_module_root("top10") / "projects"
    if not root.is_dir():
        return []
    projects = []
    for path in root.glob("top10_*/project.json"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            projects.append(public_project(data))
        except (OSError, ValueError):
            continue
    return sorted(projects, key=lambda data: data["updated_at"], reverse=True)


def _signature(resource: str, scope: str, expires: int) -> str:
    return hmac.new(str(settings.SECRET_KEY).encode(), f"{scope}\n{expires}\n{resource}".encode(), hashlib.sha256).hexdigest()


def media_url(project_id: str, filename: str) -> str:
    resource = f"/api/top10/media/{project_id}/{filename}"
    scope = workspace_storage_scope()
    expires = int(time.time()) + 7 * 86400
    return f"{resource}?{urlencode({'scope': scope, 'expires': expires, 'sig': _signature(resource, scope, expires)})}"


def resolve_media(project_id: str, filename: str, scope: str, expires: int, sig: str) -> Path:
    if not re.fullmatch(r"[a-zA-Z0-9_-]{3,96}", scope) or expires < int(time.time()):
        raise HTTPException(403, "Link de midia invalido ou expirado")
    resource = f"/api/top10/media/{project_id}/{filename}"
    if not hmac.compare_digest(_signature(resource, scope, expires), sig):
        raise HTTPException(403, "Assinatura de midia invalida")
    context = {"workspace_type": "internal" if scope == "legacy_owner" else "personal", "storage_scope": scope}
    root = project_root(project_id, context)
    if not root.is_dir():
        # Signed links carry only the workspace; find the member folder that owns the project.
        root = next((base / "projects" / project_id for base in workspace_module_roots("top10", context)
                     if (base / "projects" / project_id / "project.json").is_file()), root)
    if not re.fullmatch(r"[A-Za-z0-9_-]+\.(mp4|mov|m4v|mkv|webm|mp3|wav|m4a|aac|ogg|png|jpg|jpeg|webp)", filename):
        raise HTTPException(404, "Arquivo nao encontrado")
    for folder in ("files", "renders"):
        path = (root / folder / filename).resolve()
        if path.is_relative_to((root / folder).resolve()) and path.is_file():
            return path
    raise HTTPException(404, "Arquivo nao encontrado")


def public_project(data: dict) -> dict:
    result = {**data, "assets": {}}
    result['config'] = Top10Config(**data['config']).model_dump()
    result['anime'] = {asset_id: {**entry, 'url': media_url(data['id'], entry['filename'])}
                       for asset_id, entry in data.get('anime', {}).items() if entry.get('filename')}
    result['scene_headlines'] = {slot: {**entry, 'url': media_url(data['id'], entry['filename'])}
                                 for slot, entry in data.get('scene_headlines', {}).items()}
    for key, asset in data.get("assets", {}).items():
        result["assets"][key] = {**asset, "url": media_url(data["id"], asset["filename"])}
        if asset.get("thumbnail"):
            result["assets"][key]["thumbnail_url"] = media_url(data["id"], asset["thumbnail"])
    if data.get("title_image"):
        result["title_image_url"] = media_url(data["id"], data["title_image"])
    if data.get("last_render"):
        result["last_render"] = {**data["last_render"], "url": media_url(data["id"], data["last_render"]["filename"])}
    if data.get("job"):
        result["job_state"] = get_job(data["id"], data["job"])
    return result


def _font(size: int):
    candidates = [os.getenv("TOP10_FONT_PATH", ""), "C:/Windows/Fonts/arialbd.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"]
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return ImageFont.truetype(candidate, size)
    raise HTTPException(503, "Fonte do TOP 10 nao instalada")


def _title_image(data: dict):
    config = Top10Config(**data["config"])
    if not config.title_enabled or not config.title.strip():
        data["title_image"] = ""
        return
    digest = hashlib.sha256(f"{config.title}|{config.title_size}|{config.title_color}".encode()).hexdigest()[:16]
    filename = f"title_{digest}.png"
    path = project_root(data["id"]) / "files" / filename
    if not path.exists():
        font = _font(config.title_size)
        image = Image.new("RGBA", (WIDTH, 520))
        draw = ImageDraw.Draw(image)
        lines, line = [], ""
        for word in config.title.split():
            candidate = f"{line} {word}".strip()
            if draw.textbbox((0, 0), candidate, font=font, stroke_width=3)[2] > 920 and line:
                lines.append(line)
                line = word
            else:
                line = candidate
        if line:
            lines.append(line)
        if len(lines) > 4 or any(draw.textlength(line, font=font) > 920 for line in lines):
            raise HTTPException(400, "Reduza o titulo ou o tamanho da fonte para caber no video")
        y = 10
        for line in lines:
            box = draw.textbbox((0, 0), line, font=font, stroke_width=3)
            draw.text((WIDTH / 2, y - box[1]), line, font=font, anchor="mt", fill=config.title_color, stroke_width=3, stroke_fill="#111111")
            y += config.title_size * 1.25
        image.crop((0, 0, WIDTH, min(520, int(y + 10)))).save(path)
    data["title_image"] = filename


def save_project(project_id: str, title: str, config: Top10Config, revision: int) -> dict:
    with _lock(project_id):
        data = read_project(project_id)
        _assert_idle(data)
        if revision != data["revision"]:
            raise HTTPException(409, "Projeto mudou em outra janela. Reabra o projeto para continuar.")
        for scene in config.scenes:
            if scene.asset_id:
                asset = data["assets"].get(scene.asset_id)
                if not asset or asset["kind"] != "video":
                    raise HTTPException(400, "Cena nao pertence a este projeto")
                end = scene.end or asset["duration"]
                if scene.start >= end or end > asset["duration"] + 0.05:
                    raise HTTPException(400, "O inicio deve vir antes do fim e respeitar a duracao da cena")
        for insert in (*config.inserts, *config.anime_inserts):
            if not insert.asset_id:
                continue
            asset = data["assets"].get(insert.asset_id)
            if not asset or asset["kind"] not in {"insert_image", "insert_video"}:
                raise HTTPException(400, "Extra nao pertence a este projeto")
            if asset["kind"] == "insert_image" and insert.start:
                raise HTTPException(400, "Imagem extra nao possui ponto de inicio")
            if asset["kind"] == "insert_video" and insert.start + 2 / FPS > asset["duration"] + 0.05:
                raise HTTPException(400, "Inicio do microvideo excede sua duracao")
        data.update(title=title.strip() or "TOP 10", config=config.model_dump())
        _title_image(data)
        prepare_headlines(data)
        return public_project(_write(data))


def delete_project(project_id: str):
    with _lock(project_id):
        data = read_project(project_id)
        _assert_idle(data)
        shutil.rmtree(project_root(project_id))


def add_asset(project_id: str, path: Path, kind: str, original_name: str, slot: int | None) -> dict:
    with _lock(project_id):
        data = read_project(project_id)
        _assert_idle(data)
        asset_id = path.stem
        asset = {"id": asset_id, "kind": kind, "filename": path.name, "name": Path(original_name).name[:180], "size": path.stat().st_size}
        if kind in {"insert", "anime_insert"}:
            if slot not in (range(7, 10) if kind == "insert" else range(5, 10)):
                raise HTTPException(400, "Escolha o extra entre cenas ou apos a cena 1")
            if path.suffix.lower() in VIDEO_EXT:
                media = probe_media(path)
                if media.duration < 2 / FPS or media.duration > MAX_VIDEO_SECONDS or not media.width or not media.height:
                    raise HTTPException(400, "Microvideo invalido")
                thumbnail = path.with_suffix(".jpg")
                subprocess.run([settings.FFMPEG_BIN, "-nostdin", "-hide_banner", "-loglevel", "error", "-i", str(path),
                                "-frames:v", "1", "-vf", "scale=240:-2", "-y", str(thumbnail)],
                               check=True, capture_output=True, timeout=60)
                asset.update(kind="insert_video", duration=media.duration, width=media.width, height=media.height,
                             has_audio=bool(media.audio_codec), thumbnail=thumbnail.name)
                duration = 2
            else:
                with Image.open(path) as image:
                    image.verify()
                with Image.open(path) as image:
                    if image.width > 8000 or image.height > 8000:
                        raise HTTPException(400, "Imagem extra muito grande")
                    asset.update(kind="insert_image", width=image.width, height=image.height, has_audio=False)
                duration = 2
            field, first, count = ("inserts", 7, 3) if kind == "insert" else ("anime_inserts", 5, 5)
            data["config"].setdefault(field, [])
            while len(data["config"][field]) < count:
                data["config"][field].append(InsertConfig().model_dump())
            old_id = data["config"][field][slot - first]["asset_id"]
            data["config"][field][slot - first] = InsertConfig(asset_id=asset_id, duration=max(2 / FPS, duration)).model_dump()
            data["assets"][asset_id] = asset
            old_asset = None
            if old_id and not any(entry["asset_id"] == old_id for key in ("inserts", "anime_inserts")
                                  for entry in data["config"].get(key, [])):
                old_asset = data["assets"].pop(old_id, None)
            result = public_project(_write(data))
            if old_asset and old_asset["kind"] in {"insert_image", "insert_video"}:
                for key in ("filename", "thumbnail"):
                    if old_asset.get(key):
                        (project_root(project_id) / "files" / old_asset[key]).unlink(missing_ok=True)
            return result
        if kind in {"video", "music"} or (kind == "logo" and path.suffix.lower() in LOGO_VIDEO_EXT):
            media = probe_media(path)
            if kind == "logo":
                validate_logo_video(media)
            if media.duration <= 0 or media.duration > (MAX_VIDEO_SECONDS if kind == "video" else 3600):
                raise HTTPException(400, "Duracao invalida. Cada cena aceita ate 5 minutos.")
            if kind == "video" and (not media.width or not media.height):
                raise HTTPException(400, "O arquivo nao contem video")
            if kind == "music" and not media.audio_codec:
                raise HTTPException(400, "O arquivo nao contem audio")
            asset.update(duration=media.duration, width=media.width, height=media.height, has_audio=bool(media.audio_codec))
            if kind == "video":
                thumbnail = path.with_suffix(".jpg")
                subprocess.run([settings.FFMPEG_BIN, "-nostdin", "-hide_banner", "-loglevel", "error", "-i", str(path), "-frames:v", "1", "-vf", "scale=240:-2", "-y", str(thumbnail)], check=True, capture_output=True, timeout=60)
                asset["thumbnail"] = thumbnail.name
                if slot is None or not 0 <= slot < 10:
                    raise HTTPException(400, "Posicao da cena invalida")
                data["config"]["scenes"][slot] = SceneConfig(asset_id=asset_id, end=media.duration).model_dump()
            elif kind == "music":
                data["music"] = asset_id
            else:
                asset['animated'] = True
                data['logo'] = asset_id
                data['config']['logo_enabled'] = True
        else:
            with Image.open(path) as image:
                image.verify()
            with Image.open(path) as image:
                if image.width > 8000 or image.height > 8000:
                    raise HTTPException(400, "Logo muito grande")
                asset.update(width=image.width, height=image.height)
            data["logo"] = asset_id
            data["config"]["logo_enabled"] = True
        data["assets"][asset_id] = asset
        return public_project(_write(data))


def delete_asset(project_id: str, asset_id: str) -> dict:
    with _lock(project_id):
        data = read_project(project_id)
        _assert_idle(data)
        asset = data["assets"].pop(asset_id, None)
        if not asset:
            raise HTTPException(404, "Arquivo nao encontrado")
        anime = data.get('anime', {}).pop(asset_id, None)
        for i, scene in enumerate(data["config"]["scenes"]):
            if scene["asset_id"] == asset_id:
                data["config"]["scenes"][i] = SceneConfig().model_dump()
        for field in ("inserts", "anime_inserts"):
            for i, insert in enumerate(data["config"].get(field, [])):
                if insert["asset_id"] == asset_id:
                    data["config"][field][i] = InsertConfig().model_dump()
        for key in ("music", "logo"):
            if data.get(key) == asset_id:
                data[key] = ""
        _write(data)
        root = project_root(project_id) / "files"
        for key in ("filename", "thumbnail"):
            if asset.get(key):
                (root / asset[key]).unlink(missing_ok=True)
        if anime and anime.get('filename'):
            (root / anime['filename']).unlink(missing_ok=True)
        return public_project(data)


def counter_path(model: str, rank: int) -> Path:
    if model not in MODELS or rank not in range(1, 11):
        raise HTTPException(404, "Contador nao encontrado")
    path = COUNTERS_ROOT / model / f"{rank:02d}.mp4"
    if not path.is_file():
        raise HTTPException(503, "Modelo de contador ainda nao instalado")
    return path


def timeline(data: dict) -> list[dict]:
    config = Top10Config(**data["config"])
    items, frame = [], 0
    for i, scene in enumerate(config.scenes):
        if config.format == 'top3' and i < 7:
            continue
        if config.format == 'anime_5' and i < 5:
            continue
        if not scene.asset_id:
            continue
        asset = data["assets"].get(scene.asset_id)
        if not asset:
            raise HTTPException(400, f"Adicione o video da cena {10-i}")
        end = min(scene.end or asset["duration"], asset["duration"])
        scene_frames = int((end - scene.start) * FPS + 0.5)
        if scene_frames < 2:
            raise HTTPException(400, f"O corte da cena {10-i} e curto demais")
        if config.counters_enabled:
            model = MODELS[config.model]
            count_frames = model.get("frames_by_rank", {}).get(str(10-i), model["frames"])
            items.append({"kind": "counter", "rank": 10-i, "frames": count_frames, "from": frame})
            frame += count_frames
        items.append({"kind": "scene", "rank": 10-i, "slot": i, "frames": scene_frames, "from": frame})
        frame += scene_frames
        anime = data.get('anime', {}).get(scene.asset_id)
        framing = {key: getattr(scene, key) for key in ('start', 'end', 'x', 'y', 'zoom')}
        if config.format == 'anime_5' and anime and anime.get('approved') and anime.get('framing') == framing:
            path = project_root(data['id']) / 'files' / anime['filename']
            if not path.is_file():
                raise HTTPException(409, f"Imagem anime da cena {10-i} nao esta disponivel")
            items.append({"kind": "anime", "rank": 10-i, "slot": i, "frames": 24, "from": frame,
                          "filename": anime['filename']})
            frame += 24
        if (config.format == 'anime_5' and i in range(5, 10)) or (config.format == 'top3' and i in (7, 8, 9)):
            insert = config.anime_inserts[i - 5] if config.format == 'anime_5' else config.inserts[i - 7]
            if insert.asset_id:
                extra = data['assets'].get(insert.asset_id)
                if not extra or extra['kind'] not in {'insert_image', 'insert_video'}:
                    raise HTTPException(400, f'Extra da cena {10-i} indisponivel')
                if extra['kind'] == 'insert_video' and insert.start + 2 / FPS > extra['duration'] + .05:
                    raise HTTPException(400, 'Inicio do microvideo excede sua duracao')
                if not (project_root(data['id']) / 'files' / extra['filename']).is_file():
                    raise HTTPException(409, 'Arquivo extra nao esta disponivel')
                insert_frames = max(2, int(insert.duration * FPS + .5))
                items.append({'kind': 'insert', 'rank': 10-i, 'slot': i, 'frames': insert_frames,
                              'from': frame, 'asset_id': extra['id']})
                frame += insert_frames
    if not items:
        raise HTTPException(400, "Adicione pelo menos uma cena para exportar")
    if frame / FPS > MAX_OUTPUT_SECONDS:
        raise HTTPException(400, "A montagem completa aceita ate 10 minutos")
    return items


def _job_path(project_id: str, job_id: str) -> Path:
    if not re.fullmatch(r"job_[a-f0-9]{24}", job_id):
        raise HTTPException(400, "Exportacao invalida")
    return project_root(project_id) / "jobs" / f"{job_id}.json"


def get_job(project_id: str, job_id: str) -> dict:
    path = _job_path(project_id, job_id)
    if not path.is_file():
        raise HTTPException(404, "Exportacao nao encontrada")
    with _GUARD:
        job = json.loads(path.read_text(encoding="utf-8"))
        if job["status"] in {"queued", "running", "cancelling"} and str(path) not in _ACTIVE:
            job.update(status="failed", error="Exportacao interrompida pelo reinicio do servico. O projeto foi preservado.")
            write_json_atomic(path, job)
    return job


def start_render(project_id: str, revision: int) -> dict:
    with _lock(project_id):
        data = read_project(project_id)
        _assert_idle(data)
        if revision != data["revision"]:
            raise HTTPException(409, "Salve os ajustes atuais antes de exportar")
        items = timeline(data)
        for item in items:
            if item["kind"] == "counter":
                counter_path(data["config"]["model"], item["rank"])
        seconds = sum(item["frames"] for item in items) / FPS
        if shutil.disk_usage(project_root(project_id)).free < 512 * 1024**2 + int(seconds * 2_500_000):
            raise HTTPException(507, "Espaco insuficiente para exportar com reserva de seguranca")
        job_id = f"job_{uuid.uuid4().hex[:24]}"
        path = _job_path(project_id, job_id)
        with _GUARD:
            if len(_ACTIVE) >= 4:
                raise HTTPException(409, "A fila do TOP 10 esta cheia. Aguarde uma exportacao terminar.")
            _ACTIVE.add(str(path))
        job = {"id": job_id, "status": "queued", "progress": 0, "created_at": _now(), "error": "", "cancel_requested": False}
        write_json_atomic(path, job)
        data["job"] = job_id
        _write(data)
        context = dict(get_current_user_context())
        try:
            _EXECUTOR.submit(_worker, data, job_id, context)
        except Exception:
            with _GUARD:
                _ACTIVE.discard(str(path))
            job.update(status="failed", error="Nao foi possivel iniciar a exportacao")
            write_json_atomic(path, job)
            raise HTTPException(503, job["error"])
        return job


def cancel_render(project_id: str, job_id: str) -> dict:
    with _GUARD:
        job = get_job(project_id, job_id)
        if job["status"] in {"queued", "running", "cancelling"}:
            job.update(cancel_requested=True, status="cancelled" if job["status"] == "queued" else "cancelling")
            write_json_atomic(_job_path(project_id, job_id), job)
        return job


def _update_job(path: Path, **updates):
    with _GUARD:
        job = json.loads(path.read_text(encoding="utf-8"))
        if job.get("cancel_requested") and updates.get("status") not in {"cancelled", "failed"}:
            raise InterruptedError("Exportacao cancelada")
        job.update(updates)
        write_json_atomic(path, job)


def _run(args: list[str], job_path: Path, timeout: float = 1800):
    with tempfile.TemporaryFile() as errors:
        process = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=errors)
        started = time.monotonic()
        try:
            while process.poll() is None:
                job = json.loads(job_path.read_text(encoding="utf-8"))
                if job.get("cancel_requested"):
                    raise InterruptedError("Exportacao cancelada")
                if time.monotonic() - started > timeout:
                    raise RuntimeError("O processamento excedeu o tempo limite")
                time.sleep(0.2)
            if process.returncode:
                errors.seek(0, 2)
                errors.seek(max(0, errors.tell() - 2500))
                detail = errors.read().decode("utf-8", errors="replace")
                raise RuntimeError(f"FFmpeg falhou: {detail[-1600:]}")
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=10)


def _worker(data: dict, job_id: str, context: dict):
    token = set_current_user(context)
    job_path = _job_path(data["id"], job_id)
    try:
        if not job_path.exists() or json.loads(job_path.read_text(encoding="utf-8")).get("cancel_requested"):
            return
        with render_slot("top10", wait_timeout_seconds=1800):
            _update_job(job_path, status="running", started_at=_now())
            result = render_project(data, job_path)
            with _lock(data["id"]):
                current = read_project(data["id"])
                current["last_render"] = result
                _write(current)
            _update_job(job_path, progress=100, status="completed", finished_at=_now(), filename=result["filename"])
    except InterruptedError:
        if job_path.exists():
            _update_job(job_path, status="cancelled", finished_at=_now())
    except Exception as exc:
        if job_path.exists():
            _update_job(job_path, status="failed", error=str(exc)[-1800:], finished_at=_now())
    finally:
        with _GUARD:
            _ACTIVE.discard(str(job_path))
        reset_current_user(token)


def render_project(data: dict, job_path: Path) -> dict:
    config = Top10Config(**data["config"])
    prepare_headlines(data)
    root = project_root(data["id"])
    items = timeline(data)
    first_scene_slot = next((part['slot'] for part in items if part['kind'] == 'scene'), None)
    cta_scene_slots = {part['slot'] for part in [part for part in items if part['kind'] == 'scene'][-3:]}
    filename = f"top10_{uuid.uuid4().hex[:16]}.mp4"
    output = root / "renders" / filename
    with tempfile.TemporaryDirectory(prefix="top10_", dir=root) as temporary:
        temp = Path(temporary)
        segments = []
        for n, item in enumerate(items):
            scene = config.scenes[item.get("slot", 0)]
            is_scene = item['kind'] == 'scene'
            insert = (config.anime_inserts[item['slot'] - 5] if config.format == 'anime_5' else
                      config.inserts[item['slot'] - 7]) if item['kind'] == 'insert' else None
            asset = data['assets'].get(scene.asset_id if is_scene else item.get('asset_id'))
            source = root / 'files' / item['filename'] if item['kind'] == 'anime' else (
                root / "files" / asset["filename"] if asset else counter_path(config.model, item["rank"]))
            seconds = item["frames"] / FPS
            loop_insert = bool(insert and asset['kind'] == 'insert_video' and
                               asset['duration'] - insert.start < seconds - 1 / FPS)
            seek_start = scene.start if is_scene else insert.start if insert else 0
            if loop_insert and insert.start:
                trimmed = temp / f'insert_loop_{n:02d}.mp4'
                _run([settings.FFMPEG_BIN, '-nostdin', '-hide_banner', '-loglevel', 'error', '-y',
                      '-ss', f'{insert.start:.6f}', '-i', str(source),
                      '-t', f'{asset["duration"] - insert.start:.6f}', '-map', '0:v:0', '-map', '0:a?',
                      '-c:v', 'libx264', '-threads', '2', '-preset', 'veryfast', '-crf', '20',
                      '-pix_fmt', 'yuv420p', '-c:a', 'aac', str(trimmed)], job_path)
                source = trimmed
                seek_start = 0
            command = [settings.FFMPEG_BIN, "-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-threads", "2", "-filter_complex_threads", "1"]
            if loop_insert:
                command += ['-stream_loop', '-1']
            if is_scene or (insert and asset['kind'] == 'insert_video'):
                command += ["-ss", f"{seek_start:.6f}"]
            if item['kind'] == 'anime' or (insert and asset['kind'] == 'insert_image'):
                command += ['-loop', '1']
            command += ["-i", str(source)]
            has_audio = bool(asset["has_audio"]) if asset else (False if item['kind'] == 'anime' else bool(probe_media(source).audio_codec))
            audio_index = 0
            next_input = 1
            if not has_audio:
                command += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
                audio_index, next_input = 1, 2
            zoom, x, y = (scene.zoom, scene.x, scene.y) if is_scene else (1, 0.5, 0.5)
            sw, sh = round(WIDTH * zoom / 2) * 2, round(HEIGHT * zoom / 2) * 2
            filters = [f"[0:v]scale={sw}:{sh}:force_original_aspect_ratio=increase,crop={WIDTH}:{HEIGHT}:(in_w-{WIDTH})*{x}:(in_h-{HEIGHT})*{y},setsar=1,fps={FPS},tpad=stop_mode=clone:stop_duration=0.1[v]"]
            label = "v"
            headline = data.get('scene_headlines', {}).get(str(item.get('slot')))
            if is_scene and headline:
                caption = scene.headline
                hx = round(WIDTH * min(caption.x, 1 - caption.width))
                hy = round(HEIGHT * max(0, min(caption.y, 1 - caption.height) - .015))
                intro_headline = config.counters_enabled is False and item['slot'] == first_scene_slot
                if intro_headline:
                    hy = min(HEIGHT - round(HEIGHT * caption.height), hy + INTRO_HEADLINE_DROP_PX)
                command += ['-threads', '1', '-loop', '1', '-i', str(root / 'files' / headline['filename'])]
                headline_enable = ":enable='lt(t,0.4)'" if intro_headline else ''
                filters.append(f'[{label}][{next_input}:v]overlay={hx}:{hy}:format=auto{headline_enable}[captioned]')
                next_input += 1
                label = 'captioned'
            elif is_scene and data.get("title_image") and config.title_enabled:
                command += ["-threads", "1", "-loop", "1", "-i", str(root / "files" / data["title_image"])]
                filters.append(f"[{label}][{next_input}:v]overlay=0:{round(HEIGHT*config.title_y)}:format=auto[title]")
                next_input += 1
                label = "title"
            logo = data["assets"].get(data.get("logo"))
            if logo and config.logo_enabled:
                logo_inputs, logo_filters = logo_overlay(logo, config, root, next_input, label, item['from'], FPS, WIDTH, HEIGHT)
                command += logo_inputs
                filters.extend(logo_filters)
                next_input += logo_inputs.count('-i')
                label = "branded"
            if config.cta_enabled and (config.format != 'top3' or (is_scene and item['slot'] in cta_scene_slots)):
                cta_inputs, cta_filters, cta_label = cta_overlay(
                    next_input, label, 0 if config.format == 'top3' else item['from'],
                    item['frames'], item['frames'] if config.format == 'top3' else sum(part['frames'] for part in items),
                    FPS, per_scene=config.format == 'top3')
                command += cta_inputs
                filters.extend(cta_filters)
                label = cta_label
            # Explicit HD color metadata keeps browser PNG colors stable after H.264 export.
            filters.append(f'[{label}]scale=out_color_matrix=bt709,format=yuv420p,setparams=colorspace=bt709:color_primaries=bt709:color_trc=bt709[encoded]')
            label = 'encoded'
            volume = (scene.volume if is_scene else
                      insert.volume if insert and asset['kind'] == 'insert_video' else
                      0 if insert or item['kind'] == 'anime' else config.counter_volume)
            filters.append(f"[{audio_index}:a]volume={volume},aresample=48000,apad[a]")
            target = temp / f"segment_{n:02d}.mov"
            # PCM avoids accumulating AAC encoder padding at twenty clip boundaries.
            command += ["-filter_complex", ";".join(filters), "-map", f"[{label}]", "-map", "[a]", "-frames:v", str(item["frames"]), "-t", f"{seconds:.6f}", "-c:v", "libx264", "-threads", "2", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", "-profile:v", "high", "-level:v", "4.2", "-c:a", "pcm_s16le", "-ar", "48000", "-ac", "2", "-video_track_timescale", "15360", str(target)]
            _run(command, job_path)
            segments.append(target)
            _update_job(job_path, progress=round((n + 1) / len(items) * 88), stage=f"Trecho {n+1}/{len(items)}")
        concat = temp / "segments.txt"
        concat.write_text("".join(f"file '{path.name}'\nduration {item['frames']/FPS:.6f}\n" for path, item in zip(segments, items)), encoding="utf-8")
        joined = temp / "joined.mp4"
        duration = sum(item["frames"] for item in items) / FPS
        _run([settings.FFMPEG_BIN, "-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(concat), "-t", f"{duration:.6f}", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(joined)], job_path)
        music = data["assets"].get(data.get("music"))
        final = temp / "final.mp4"
        if music and config.music_volume > 0:
            fade = max(0, duration - 0.5)
            _run([settings.FFMPEG_BIN, "-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-i", str(joined), "-stream_loop", "-1", "-i", str(root / "files" / music["filename"]), "-filter_complex", f"[1:a]volume={config.music_volume},afade=t=out:st={fade}:d=0.5[m];[0:a][m]amix=inputs=2:duration=first:normalize=0[a]", "-map", "0:v", "-map", "[a]", "-t", f"{duration:.6f}", "-c:v", "copy", "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "192k", "-movflags", "+faststart", str(final)], job_path)
        else:
            shutil.copyfile(joined, final)
        probe = probe_media(final)
        if probe.video_codec != "h264" or probe.width != WIDTH or probe.height != HEIGHT or abs(probe.duration - duration) > 0.35 or final.stat().st_size < 1024:
            raise RuntimeError("O arquivo exportado nao passou na verificacao de duracao e formato")
        _update_job(job_path, progress=98, stage="Verificando MP4")
        shutil.move(final, output)
    return {"filename": filename, "duration": duration, "width": WIDTH, "height": HEIGHT, "size": output.stat().st_size, "created_at": _now()}


def stream_media(path: Path, request: Request, download: bool = False):
    size = path.stat().st_size
    if not size:
        raise HTTPException(404, "Arquivo vazio")
    headers = {"Accept-Ranges": "bytes", "Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff"}
    if download:
        headers.update({"Content-Disposition": f'attachment; filename="{path.name}"', "Cache-Control": "no-store"})
    start, end, status = 0, size - 1, 200
    value = request.headers.get("range", "")
    if value:
        match = re.fullmatch(r"bytes=(\d*)-(\d*)", value)
        if not match or not any(match.groups()):
            return Response(status_code=416, headers={**headers, "Content-Range": f"bytes */{size}"})
        a, b = match.groups()
        start = int(a) if a else max(0, size - int(b))
        end = min(int(b), size - 1) if a and b else size - 1
        if start > end or start >= size or (not a and int(b) == 0):
            return Response(status_code=416, headers={**headers, "Content-Range": f"bytes */{size}"})
        status = 206
        headers["Content-Range"] = f"bytes {start}-{end}/{size}"
    headers["Content-Length"] = str(end - start + 1)
    content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    if request.method == "HEAD":
        return Response(status_code=status, media_type=content_type, headers=headers)
    def chunks():
        remaining = end - start + 1
        with path.open("rb") as source:
            source.seek(start)
            while remaining:
                chunk = source.read(min(remaining, 256 * 1024))
                if not chunk:
                    break
                remaining -= len(chunk)
                yield chunk
    return StreamingResponse(chunks(), status_code=status, media_type=content_type, headers=headers)
