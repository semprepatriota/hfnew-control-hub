"""The Forge 50/50: editor vertical isolado para unir dois vídeos."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from PIL import Image
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask

from config import settings
from routes.forge import (
    _create_headline_band_image,
    _normalize_forge_headline,
    generate_forge_headline_with_chatgpt,
)
from services.forge.ffmpeg_service import probe_media
from services.render_coordinator import coordinated_render
from utils.user_context import get_current_user_context
from services.member_storage import member_module_root, workspace_module_roots
from utils.workspace_storage import (
    WorkspaceStorageError,
    media_workspace_context,
    signed_workspace_media_url,
    workspace_module_root,
)


router = APIRouter(prefix="/api/forge5050", tags=["forge5050"])

ALLOWED_VIDEO_EXTENSIONS = {".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi"}
ALLOWED_BOTTOM_IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}
ALLOWED_LOGO_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}
HISTORY_LOGO_VIDEO = Path(__file__).resolve().parent.parent / "assets" / "forge5050" / "history_logo.mp4"
HISTORY_LOGO_MASK = Path(__file__).resolve().parent.parent / "assets" / "forge5050" / "history_logo_mask.png"
MAX_UPLOAD_MB = int(getattr(settings, "FORGE2_MAX_UPLOAD_MB", 2048))
MAX_LOGO_MB = 25
PLATFORM_RENDER_PROFILES = {
    "youtube": {"label": "YouTube", "format": "Shorts vertical", "width": 1080, "height": 1920},
    "instagram": {"label": "Instagram", "format": "Reels vertical", "width": 1080, "height": 1920},
    "tiktok": {"label": "TikTok", "format": "Vídeo vertical", "width": 1080, "height": 1920},
}

# Impede duas renderizações concorrentes do mesmo processo, que poderiam
# consumir toda a CPU/RAM da VPS e deixar a API sem resposta.
FORGE5050_RENDER_LOCK = threading.Lock()
FORGE5050_MAX_RENDER_SECONDS = 180.0


def _forge5050_ffmpeg_threads() -> str:
    """Evita que um render longo monopolize todos os recursos da VPS."""
    try:
        return str(max(1, min(int(os.getenv("FORGE_5050_FFMPEG_THREADS", "2") or "2"), 4)))
    except ValueError:
        return "2"


def _forge5050_render_timeout() -> int:
    try:
        return max(300, min(int(os.getenv("FORGE_5050_RENDER_TIMEOUT_SECONDS", "1200") or "1200"), 1800))
    except ValueError:
        return 1200


LEGACY_HEADLINE_PALETTES = {
    "stepOrange": "purpleGold",
    "stepBlue": "purpleGold",
    "stepCoral": "breakingFlash",
    "stepSpectrum": "doubleTicker",
    "blackGold": "purpleGold",
    "redBlack": "breakingFlash",
    "whiteBlack": "doubleTicker",
}


class CreateProjectRequest(BaseModel):
    title: str = Field(default="Novo projeto The Forge 50/50", min_length=1, max_length=140)


class HookRequest(BaseModel):
    context: str = Field(default="", max_length=1800)
    current_headline: str = Field(default="", max_length=120)


class EditorConfig(BaseModel):
    top_video: str = ""
    bottom_video: str = ""
    top_start: float = Field(default=0.0, ge=0.0)
    top_end: float = Field(default=0.0, ge=0.0)
    bottom_start: float = Field(default=0.0, ge=0.0)
    bottom_end: float = Field(default=0.0, ge=0.0)
    top_crop_x: float = Field(default=0.5, ge=0.0, le=1.0)
    top_crop_y: float = Field(default=0.5, ge=0.0, le=1.0)
    bottom_crop_x: float = Field(default=0.5, ge=0.0, le=1.0)
    bottom_crop_y: float = Field(default=0.5, ge=0.0, le=1.0)
    top_volume: float = Field(default=1.0, ge=0.0, le=2.0)
    bottom_volume: float = Field(default=0.0, ge=0.0, le=2.0)
    audio_mode: str = Field(default="top", pattern="^(top|bottom|both|none)$")
    render_mode: str = Field(default="split", pattern="^(split|top_only)$")
    top_flip: str = Field(default="none", pattern="^(none|horizontal|vertical)$")
    bottom_flip: str = Field(default="none", pattern="^(none|horizontal|vertical)$")
    bottom_image_format: str = Field(default="vertical", pattern="^(vertical|square)$")
    top_ratio: float = Field(default=0.5, ge=0.3, le=0.7)
    headline_text: str = Field(default="", max_length=120)
    headline_enabled: bool = False
    headline_y: float = Field(default=0.5, ge=0.0, le=1.0)
    headline_position: str = Field(default="none", pattern="^(none|top|middle|bottom)$")
    headline_ratio: float = Field(default=0.10, ge=0.06, le=0.20)
    headline_font_scale: float = Field(default=1.0, ge=0.7, le=1.8)
    headline_palette: str = Field(default="purpleGold", pattern="^(purpleGold|breakingFlash|liveHf|doubleTicker)$")
    logo_enabled: bool = False
    logo_filename: str = ""
    logo_x: float = Field(default=0.5, ge=0.0, le=1.0)
    logo_y: float = Field(default=0.15, ge=0.0, le=1.0)
    logo_scale: float = Field(default=0.18, ge=0.04, le=0.60)
    logo_opacity: float = Field(default=1.0, ge=0.0, le=1.0)


def _scope_root(context: dict | None = None) -> Path:
    # Each team member of the internal workspace has a private folder.
    return member_module_root("forge_50_50", context=context)


def _projects_root(context: dict | None = None) -> Path:
    root = (_scope_root(context) / "projects").resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def _validate_project_id(project_id: str) -> str:
    if not re.fullmatch(r"forge5050_[0-9]{8}_[0-9]{6}_[a-f0-9]{8}", project_id or ""):
        raise HTTPException(status_code=400, detail="ID de projeto 50/50 inválido")
    return project_id


def _path_is_within(path: Path, root: Path) -> bool:
    """Valida caminhos com Path.relative_to, sem falsos positivos de prefixo."""
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def _project_dir(project_id: str) -> Path:
    _validate_project_id(project_id)
    root = _projects_root()
    path = (root / project_id).resolve()
    if not _path_is_within(path, root):
        raise HTTPException(status_code=400, detail="Caminho de projeto inválido")
    path.mkdir(parents=True, exist_ok=True)
    (path / "videos").mkdir(exist_ok=True)
    (path / "logo").mkdir(exist_ok=True)
    (path / "renders").mkdir(exist_ok=True)
    return path


def _existing_project_dir(project_id: str, context: dict | None = None) -> Path:
    """Retorna somente projetos existentes; não cria pastas em GET/DELETE."""
    _validate_project_id(project_id)
    root = _projects_root(context)
    path = (root / project_id).resolve()
    if not _path_is_within(path, root) or not path.is_dir():
        raise HTTPException(status_code=404, detail="Projeto 50/50 não encontrado")
    return path


def _media_project_dir(project_id: str, context: dict | None = None) -> Path:
    """Media links do not carry the member, so search the workspace's member folders."""
    _validate_project_id(project_id)
    try:
        return _existing_project_dir(project_id, context)
    except HTTPException:
        pass
    for base in workspace_module_roots("forge_50_50", context):
        candidate = (base / "projects" / project_id).resolve()
        if _path_is_within(candidate, (base / "projects").resolve()) and candidate.is_dir():
            return candidate
    raise HTTPException(status_code=404, detail="Projeto 50/50 não encontrado")


def _read_project(project_id: str) -> dict[str, Any]:
    path = _existing_project_dir(project_id) / "project.json"
    if not path.exists():
        raise HTTPException(status_code=404, detail="Projeto 50/50 não encontrado")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=500, detail="Projeto 50/50 está corrompido") from exc


def _write_project(project_id: str, data: dict[str, Any]) -> dict[str, Any]:
    path = _project_dir(project_id) / "project.json"
    temp = path.with_suffix(".json.tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(path)
    return data


def _asset_url(project_id: str, filename: str) -> str:
    return signed_workspace_media_url(f"/api/forge5050/projects/{project_id}/files/{filename}")


def _public_project(data: dict[str, Any], project_id: str) -> dict[str, Any]:
    result = dict(data)
    config = dict(result.get("config") or {})
    legacy_palette = config.get("headline_palette")
    if legacy_palette in LEGACY_HEADLINE_PALETTES:
        config["headline_palette"] = LEGACY_HEADLINE_PALETTES[legacy_palette]
    result["config"] = config
    result["videos"] = [
        {**video, "url": _asset_url(project_id, video["filename"])}
        for video in data.get("videos", [])
    ]
    if result.get("logo"):
        result["logo"] = {
            **result["logo"],
            "url": _asset_url(project_id, result["logo"]["filename"]),
        }
    if result.get("last_render"):
        result["last_render"] = {
            **result["last_render"],
            "url": _asset_url(project_id, result["last_render"]["filename"]),
        }
        result["last_render"]["variants"] = {
            platform: {
                **variant,
                "url": _asset_url(project_id, variant["filename"]),
            }
            for platform, variant in (result["last_render"].get("variants") or {}).items()
        }
    return result


def _new_project(title: str) -> dict[str, Any]:
    project_id = f"forge5050_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:8]}"
    data = {
        "id": project_id,
        "title": title.strip(),
        "created_at": datetime.now().isoformat(),
        "updated_at": datetime.now().isoformat(),
        "videos": [],
        "logo": None,
        "config": EditorConfig().model_dump(),
        "last_render": None,
    }
    _write_project(project_id, data)
    return data


def _safe_filename(filename: str, *, allow_image: bool = False) -> str:
    original = Path(filename or "video.mp4")
    ext = original.suffix.lower()
    allowed = ALLOWED_VIDEO_EXTENSIONS | (ALLOWED_BOTTOM_IMAGE_EXTENSIONS if allow_image else set())
    if ext not in allowed:
        detail = "A mídia inferior deve ser um vídeo ou uma imagem PNG, JPG, JPEG ou WEBP" if allow_image else "Formato de vídeo não permitido"
        raise HTTPException(status_code=400, detail=detail)
    return f"{uuid.uuid4().hex[:12]}{ext}"


def _safe_logo_filename(filename: str) -> str:
    ext = Path(filename or "logo.png").suffix.lower()
    if ext not in ALLOWED_LOGO_EXTENSIONS:
        raise HTTPException(status_code=400, detail="A logo deve ser PNG, JPG, JPEG ou WEBP")
    return f"logo_{uuid.uuid4().hex[:12]}{ext}"


def _video_by_filename(data: dict[str, Any], filename: str) -> dict[str, Any]:
    video = next((item for item in data.get("videos", []) if item.get("filename") == filename), None)
    if not video:
        raise HTTPException(status_code=400, detail="Vídeo não pertence a este projeto")
    return video


def _media_path(project_id: str, filename: str) -> Path:
    project_dir = _existing_project_dir(project_id)
    path = (project_dir / "videos" / filename).resolve()
    base = (project_dir / "videos").resolve()
    if not _path_is_within(path, base) or not path.exists():
        raise HTTPException(status_code=404, detail="Arquivo de vídeo não encontrado")
    return path


def _logo_path(project_id: str, filename: str) -> Path:
    project_dir = _existing_project_dir(project_id)
    path = (project_dir / "logo" / filename).resolve()
    base = (project_dir / "logo").resolve()
    if not _path_is_within(path, base) or not path.exists():
        raise HTTPException(status_code=404, detail="Logo não encontrada no projeto")
    return path


def _assert_valid_mp4(path: Path) -> None:
    """Confirma que o arquivo final é um MP4 legível antes de publicá-lo."""
    if not path.exists() or path.stat().st_size < 1024:
        raise HTTPException(status_code=500, detail="A renderização gerou um arquivo MP4 vazio ou incompleto")
    try:
        with path.open("rb") as handle:
            header = handle.read(32)
        if b"ftyp" not in header:
            raise HTTPException(status_code=500, detail="A renderização não gerou um contêiner MP4 válido")
        probe = probe_media(path)
        if probe.width <= 0 or probe.height <= 0 or probe.duration <= 0:
            raise HTTPException(status_code=500, detail="O MP4 final não possui vídeo legível")
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail="O MP4 final não passou na validação do FFprobe") from exc


def _download_format(path: Path) -> tuple[str, str]:
    """Lê o codec/pixel format sem depender do player do Windows."""
    result = subprocess.run(
        [
            settings.FFPROBE_BIN,
            "-v", "error",
            "-select_streams", "v:0",
            "-show_entries", "stream=codec_name,pix_fmt",
            "-of", "json",
            str(path),
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    if result.returncode != 0:
        return "", ""
    try:
        stream = (json.loads(result.stdout).get("streams") or [{}])[0]
    except (json.JSONDecodeError, IndexError):
        return "", ""
    return str(stream.get("codec_name") or "").lower(), str(stream.get("pix_fmt") or "").lower()


def _remove_temp_download(path: Path) -> None:
    path.unlink(missing_ok=True)


def _prepare_windows_compatible_download(path: Path) -> tuple[Path, str | None]:
    """Converte apenas formatos antigos que o reprodutor padrão do Windows rejeita."""
    codec, pixel_format = _download_format(path)
    if codec == "h264" and pixel_format == "yuv420p" and path.suffix.lower() == ".mp4":
        return path, None

    normalized = path.with_name(f".{path.stem}.windows-{uuid.uuid4().hex[:8]}.mp4")
    ffmpeg_threads = _forge5050_ffmpeg_threads()
    command = [
        settings.FFMPEG_BIN,
        "-nostdin", "-hide_banner", "-loglevel", "error",
        "-i", str(path),
        "-map", "0:v:0",
        "-map", "0:a:0?",
        "-c:v", "libx264",
        "-profile:v", "high",
        "-level:v", "4.2",
        "-pix_fmt", "yuv420p",
        "-preset", "veryfast",
        "-threads", ffmpeg_threads,
        "-c:a", "aac",
        "-ar", "48000",
        "-b:a", "192k",
        "-movflags", "+faststart",
        "-y", str(normalized),
    ]
    try:
        result = subprocess.run(command, capture_output=True, text=True, check=False, timeout=_forge5050_render_timeout())
    except subprocess.TimeoutExpired as exc:
        normalized.unlink(missing_ok=True)
        raise HTTPException(status_code=504, detail="A preparação do MP4 compatível excedeu o tempo limite") from exc
    if result.returncode != 0 or not normalized.exists():
        normalized.unlink(missing_ok=True)
        raise HTTPException(status_code=500, detail=(result.stderr or "Falha ao preparar MP4 compatível com Windows")[-1600:])
    try:
        _assert_valid_mp4(normalized)
    except HTTPException:
        normalized.unlink(missing_ok=True)
        raise
    return normalized, normalized


def _duration_window(start: float, end: float, media: dict[str, Any]) -> float:
    duration = float(media.get("duration") or 0.0)
    safe_start = min(max(start, 0.0), max(duration - 0.05, 0.0))
    safe_end = min(max(end, 0.0), duration) if end > 0 else duration
    if safe_end <= safe_start:
        safe_end = duration
    return max(0.05, safe_end - safe_start)


def _safe_trim_start(value: float, media: dict[str, Any]) -> float:
    duration = float(media.get("duration") or 0.0)
    return min(max(float(value or 0.0), 0.0), max(duration - 0.05, 0.0))


def _media_has_audio(media: dict[str, Any], path: Path) -> bool:
    """Também detecta áudio de projetos antigos sem codec salvo no JSON."""
    if media.get("media_type") == "image":
        return False
    if media.get("audio_codec"):
        return True
    try:
        return bool(probe_media(path).audio_codec)
    except Exception:
        return False


def _visual_flip_filter(value: str) -> str:
    if value == "horizontal":
        return ",hflip"
    if value == "vertical":
        return ",vflip"
    return ""


def _create_forge5050_headline_band_image(
    headline: str,
    width: int,
    height: int,
    output_path: str,
    palette_id: str = "purpleGold",
    font_scale: float = 1.0,
) -> None:
    """Usa exatamente o mesmo renderizador de headline do The Forge 70/30."""
    _create_headline_band_image(
        headline,
        width,
        height,
        output_path,
        palette_id=palette_id,
        font_scale=font_scale,
    )


def _selected_audio_volume(value: float) -> float:
    """A faixa escolhida deve ser audível; silêncio explícito usa o modo sem áudio."""
    numeric = max(0.0, min(float(value or 0.0), 2.0))
    return numeric if numeric > 0 else 1.0


def _apply_headline_overlay(
    video_path: str,
    headline_text: str,
    headline_y: float,
    headline_ratio: float,
    headline_font_scale: float,
    headline_palette: str,
    duration: float,
) -> None:
    """Renderiza a faixa na mesma posição contínua usada pelo preview do Forge 50/50."""
    headline = _normalize_forge_headline(headline_text or "")
    if not headline:
        return

    width = 1080
    height = 1920
    safe_ratio = min(max(float(headline_ratio or 0.1), 0.06), 0.20)
    band_height = max(2, int(round(height * safe_ratio)) & ~1)
    safe_y = min(max(float(headline_y or 0.0), 0.0), 1.0)
    overlay_y = max(0, int(round((height - band_height) * safe_y)))
    ffmpeg_threads = _forge5050_ffmpeg_threads()
    ffmpeg_timeout = _forge5050_render_timeout()

    with tempfile.TemporaryDirectory(prefix="forge5050_headline_") as temp_dir:
        headline_path = str(Path(temp_dir) / "headline.png")
        temp_output = str(Path(temp_dir) / "headline.mp4")
        _create_forge5050_headline_band_image(
            headline,
            width,
            band_height,
            headline_path,
            headline_palette,
            headline_font_scale,
        )
        command = [
            settings.FFMPEG_BIN,
            "-nostdin",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            video_path,
            "-loop",
            "1",
            "-i",
            headline_path,
            "-filter_complex",
            f"[1:v]scale={width}:{band_height}[headline];[0:v][headline]overlay=x=0:y={overlay_y}:format=auto[out]",
            "-map",
            "[out]",
            "-map",
            "0:a?",
            "-t",
            f"{max(float(duration or 0.05), 0.05):.3f}",
            "-shortest",
            "-c:v",
            "libx264",
            "-profile:v",
            "high",
            "-level:v",
            "4.2",
            "-pix_fmt",
            "yuv420p",
            "-threads",
            ffmpeg_threads,
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-preset",
            "veryfast",
            "-movflags",
            "+faststart",
            "-y",
            temp_output,
        ]
        result = subprocess.run(command, capture_output=True, text=True, check=False, timeout=ffmpeg_timeout)
        if result.returncode != 0 or not Path(temp_output).exists():
            raise HTTPException(status_code=500, detail=(result.stderr or "Falha ao aplicar headline no Forge 50/50")[-1600:])
        shutil.move(temp_output, video_path)


def _apply_logo_overlay(
    video_path: str,
    logo_path: str,
    logo_x: float,
    logo_y: float,
    logo_scale: float,
    logo_opacity: float,
    duration: float,
) -> None:
    """Aplica a logo como camada RGBA, mantendo o MP4 compatível com Windows."""
    with Image.open(logo_path) as image:
        logo_width, logo_height = image.size
    if logo_width <= 0 or logo_height <= 0:
        raise HTTPException(status_code=400, detail="A imagem da logo está inválida")

    canvas_width = 1080
    canvas_height = 1920
    target_width = max(16, int(round(canvas_width * min(max(float(logo_scale), 0.04), 0.60))))
    target_height = max(16, int(round(target_width * logo_height / logo_width)))
    center_x = min(max(float(logo_x), 0.0), 1.0) * canvas_width
    center_y = min(max(float(logo_y), 0.0), 1.0) * canvas_height
    overlay_x = min(max(int(round(center_x - target_width / 2)), 0), max(0, canvas_width - target_width))
    overlay_y = min(max(int(round(center_y - target_height / 2)), 0), max(0, canvas_height - target_height))
    opacity = min(max(float(logo_opacity), 0.0), 1.0)
    ffmpeg_timeout = _forge5050_render_timeout()
    ffmpeg_threads = _forge5050_ffmpeg_threads()

    with tempfile.TemporaryDirectory(prefix="forge5050_logo_") as temp_dir:
        temp_output = str(Path(temp_dir) / "logo.mp4")
        command = [
            settings.FFMPEG_BIN,
            "-nostdin", "-hide_banner", "-loglevel", "error",
            "-i", video_path,
            "-loop", "1", "-i", logo_path,
            "-filter_complex",
            f"[1:v]scale={target_width}:{target_height}:force_original_aspect_ratio=decrease,format=rgba,colorchannelmixer=aa={opacity:.4f}[logo];[0:v][logo]overlay=x={overlay_x}:y={overlay_y}:format=auto[out]",
            "-map", "[out]", "-map", "0:a?",
            "-t", f"{max(float(duration or 0.05), 0.05):.3f}",
            "-shortest",
            "-c:v", "libx264", "-profile:v", "high", "-level:v", "4.2", "-pix_fmt", "yuv420p",
            "-threads", ffmpeg_threads,
            "-c:a", "aac", "-ar", "48000", "-b:a", "192k",
            "-preset", "veryfast", "-movflags", "+faststart", "-y", temp_output,
        ]
        try:
            result = subprocess.run(command, capture_output=True, text=True, check=False, timeout=ffmpeg_timeout)
        except subprocess.TimeoutExpired as exc:
            raise HTTPException(status_code=504, detail="A aplicação da logo excedeu o tempo limite") from exc
        if result.returncode != 0 or not Path(temp_output).exists():
            raise HTTPException(status_code=500, detail=(result.stderr or "Falha ao aplicar a logo no vídeo")[-1600:])
        shutil.move(temp_output, video_path)


def _render(project_id: str, data: dict[str, Any], config: EditorConfig) -> dict[str, Any]:
    top = _video_by_filename(data, config.top_video)
    if top.get("media_type") == "image":
        raise HTTPException(status_code=400, detail="O Vídeo 1 precisa continuar sendo um vídeo")
    render_top_only = config.render_mode == "top_only"
    bottom = None if render_top_only else _video_by_filename(data, config.bottom_video)
    top_path = _media_path(project_id, top["filename"])
    bottom_path = _media_path(project_id, bottom["filename"]) if bottom else None
    bottom_is_image = bool(bottom and bottom.get("media_type") == "image")
    top_start = _safe_trim_start(config.top_start, top)
    bottom_start = 0.0 if bottom_is_image or not bottom else _safe_trim_start(config.bottom_start, bottom)
    top_duration = _duration_window(top_start, config.top_end, top)
    bottom_duration = top_duration if bottom_is_image or not bottom else _duration_window(bottom_start, config.bottom_end, bottom)
    output_duration = top_duration if render_top_only else max(top_duration, bottom_duration)
    if output_duration > FORGE5050_MAX_RENDER_SECONDS + 0.05:
        raise HTTPException(status_code=400, detail="O Forge 50/50 aceita renderizações de até 3 minutos. Ajuste o corte de duração de um dos vídeos.")
    top_height = 1920 if render_top_only else max(2, int(round(1920 * config.top_ratio)) & ~1)
    bottom_height = 0 if render_top_only else max(2, 1920 - top_height)
    output_path = _project_dir(project_id) / "renders" / f"forge5050_{uuid.uuid4().hex[:12]}.mp4"

    # Logo e headline entram no mesmo filtergraph do vídeo. Antes, cada camada
    # disparava um novo encode completo, o que multiplicava o tempo de um vídeo de 3 minutos.
    logo_path: Path | None = None
    if config.logo_enabled:
        if not config.logo_filename:
            raise HTTPException(status_code=400, detail="Ative a logo somente depois de enviar uma imagem")
        logo_path = _logo_path(project_id, config.logo_filename)

    headline = _normalize_forge_headline(config.headline_text) if config.headline_enabled else ""
    ffmpeg_threads = _forge5050_ffmpeg_threads()
    try:
        with tempfile.TemporaryDirectory(prefix="forge5050_render_") as temp_dir:
            command: list[str] = [
                settings.FFMPEG_BIN, "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
                "-threads", ffmpeg_threads, "-filter_threads", ffmpeg_threads,
            ]
            if top_start > 0:
                command += ["-ss", f"{top_start:.3f}"]
            command += ["-t", f"{top_duration:.3f}", "-i", str(top_path)]
            if bottom:
                if bottom_is_image:
                    command += ["-loop", "1", "-framerate", "30", "-t", f"{output_duration:.3f}", "-i", str(bottom_path)]
                else:
                    # -stream_loop repete a leitura no demuxer sem guardar cada frame na RAM.
                    bottom_needs_loop = bottom_duration + 0.05 < output_duration
                    if bottom_start > 0:
                        command += ["-ss", f"{bottom_start:.3f}"]
                    if bottom_needs_loop:
                        command += ["-stream_loop", "-1"]
                    command += ["-t", f"{(output_duration if bottom_needs_loop else bottom_duration):.3f}", "-i", str(bottom_path)]

            overlay_input_index = 1 if render_top_only else 2
            headline_path = ""
            headline_band_height = 0
            headline_overlay_y = 0
            if headline:
                headline_band_height = max(2, int(round(1920 * min(max(float(config.headline_ratio), 0.06), 0.20))) & ~1)
                headline_overlay_y = max(0, int(round((1920 - headline_band_height) * min(max(float(config.headline_y), 0.0), 1.0))))
                headline_path = str(Path(temp_dir) / "headline.png")
                _create_forge5050_headline_band_image(
                    headline,
                    1080,
                    headline_band_height,
                    headline_path,
                    config.headline_palette,
                    config.headline_font_scale,
                )
                command += ["-loop", "1", "-framerate", "30", "-i", headline_path]

            animated_logo = bool(logo_path and logo_path.suffix.lower() == ".mp4")
            if logo_path:
                if animated_logo:
                    if not HISTORY_LOGO_MASK.is_file():
                        raise HTTPException(status_code=500, detail="Máscara da logo animada não instalada")
                    command += ["-stream_loop", "-1", "-t", f"{output_duration:.3f}", "-i", str(logo_path)]
                    command += ["-loop", "1", "-framerate", "30", "-i", str(HISTORY_LOGO_MASK)]
                else:
                    command += ["-loop", "1", "-framerate", "30", "-i", str(logo_path)]

            top_x = f"(in_w-1080)*{config.top_crop_x:.5f}"
            top_y = f"(in_h-{top_height})*{config.top_crop_y:.5f}"
            top_flip = _visual_flip_filter(config.top_flip)
            filters = [
                f"[0:v]scale=1080:{top_height}:force_original_aspect_ratio=increase,crop=1080:{top_height}:x={top_x}:y={top_y}{top_flip},setsar=1,fps=30,tpad=stop_mode=clone:stop_duration={max(output_duration + 1.0, 1.0):.3f}[topv]",
            ]
            video_label = "topv"
            if bottom:
                bottom_x = f"(in_w-1080)*{config.bottom_crop_x:.5f}"
                bottom_y = f"(in_h-{bottom_height})*{config.bottom_crop_y:.5f}"
                bottom_flip = _visual_flip_filter(config.bottom_flip)
                if bottom_is_image and config.bottom_image_format == "square":
                    bottom_filter = (
                        f"[1:v]scale=1080:1080:force_original_aspect_ratio=decrease,"
                        f"pad=1080:1080:(ow-iw)/2:(oh-ih)/2:color=black,"
                        f"scale=1080:{bottom_height}:force_original_aspect_ratio=increase,"
                        f"crop=1080:{bottom_height}:x={bottom_x}:y={bottom_y}"
                    )
                else:
                    bottom_filter = f"[1:v]scale=1080:{bottom_height}:force_original_aspect_ratio=increase,crop=1080:{bottom_height}:x={bottom_x}:y={bottom_y}"
                bottom_filter += f"{bottom_flip},setsar=1,fps=30,tpad=stop_mode=clone:stop_duration=0.10[bottomv]"
                filters.extend([bottom_filter, "[topv][bottomv]vstack=inputs=2[stacked]"])
                video_label = "stacked"
            if headline:
                filters.append(f"[{overlay_input_index}:v]scale=1080:{headline_band_height}[headlinev]")
                filters.append(f"[{video_label}][headlinev]overlay=x=0:y={headline_overlay_y}:format=auto[withheadline]")
                video_label = "withheadline"
                overlay_input_index += 1
            if logo_path:
                if animated_logo:
                    logo_width, logo_height = 500, 500
                else:
                    with Image.open(logo_path) as image:
                        logo_width, logo_height = image.size
                if logo_width <= 0 or logo_height <= 0:
                    raise HTTPException(status_code=400, detail="A imagem da logo está inválida")
                target_width = max(16, int(round(1080 * min(max(float(config.logo_scale), 0.04), 0.60))))
                target_height = max(16, int(round(target_width * logo_height / logo_width)))
                center_x = min(max(float(config.logo_x), 0.0), 1.0) * 1080
                center_y = min(max(float(config.logo_y), 0.0), 1.0) * 1920
                overlay_x = min(max(int(round(center_x - target_width / 2)), 0), max(0, 1080 - target_width))
                overlay_y = min(max(int(round(center_y - target_height / 2)), 0), max(0, 1920 - target_height))
                opacity = min(max(float(config.logo_opacity), 0.0), 1.0)
                if animated_logo:
                    filters.append(f"[{overlay_input_index}:v]scale={target_width}:{target_height},format=rgb24[logorgb]")
                    filters.append(f"[{overlay_input_index + 1}:v]scale={target_width}:{target_height},format=gray[logoalpha]")
                    filters.append(f"[logorgb][logoalpha]alphamerge,colorchannelmixer=aa={opacity:.4f}[logov]")
                else:
                    filters.append(f"[{overlay_input_index}:v]scale={target_width}:{target_height}:force_original_aspect_ratio=decrease,format=rgba,colorchannelmixer=aa={opacity:.4f}[logov]")
                filters.append(f"[{video_label}][logov]overlay=x={overlay_x}:y={overlay_y}:format=auto[withlogo]")
                video_label = "withlogo"

            audio_map = None
            if config.audio_mode != "none":
                top_has_audio = _media_has_audio(top, top_path)
                bottom_has_audio = bool(bottom and bottom_path and _media_has_audio(bottom, bottom_path))
                if render_top_only and top_has_audio:
                    filters.append(f"[0:a]volume={_selected_audio_volume(config.top_volume):.3f},apad[aout]")
                    audio_map = "[aout]"
                elif config.audio_mode == "top" and top_has_audio:
                    filters.append(f"[0:a]volume={_selected_audio_volume(config.top_volume):.3f},apad[aout]")
                    audio_map = "[aout]"
                elif config.audio_mode == "bottom" and bottom_has_audio and bottom:
                    filters.append(f"[1:a]volume={_selected_audio_volume(config.bottom_volume):.3f},apad[aout]")
                    audio_map = "[aout]"
                elif config.audio_mode == "both" and bottom:
                    audio_labels = []
                    if top_has_audio:
                        filters.append(f"[0:a]volume={_selected_audio_volume(config.top_volume):.3f},apad[a0]")
                        audio_labels.append("[a0]")
                    if bottom_has_audio:
                        filters.append(f"[1:a]volume={_selected_audio_volume(config.bottom_volume):.3f},apad[a1]")
                        audio_labels.append("[a1]")
                    if len(audio_labels) == 2:
                        filters.append("[a0][a1]amix=inputs=2:duration=longest:dropout_transition=2[aout]")
                        audio_map = "[aout]"
                    elif len(audio_labels) == 1:
                        filters.append(f"{audio_labels[0]}anull[aout]")
                        audio_map = "[aout]"

            command += ["-filter_complex", ";".join(filters), "-map", f"[{video_label}]"]
            if audio_map:
                command += ["-map", audio_map, "-c:a", "aac", "-ar", "48000", "-b:a", "192k"]
            else:
                command += ["-an"]
            command += [
                "-t", f"{output_duration:.3f}",
                "-c:v", "libx264", "-profile:v", "high", "-level:v", "4.2", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-r", "30",
                "-movflags", "+faststart", str(output_path),
            ]
            result = subprocess.run(command, capture_output=True, text=True, check=False, timeout=_forge5050_render_timeout())
            if result.returncode != 0 or not output_path.exists():
                detail = (result.stderr or "Falha ao renderizar The Forge 50/50")[-1600:]
                if result.returncode in {-9, 137}:
                    detail = "O FFmpeg foi interrompido por falta de memória na VPS. Reduza temporariamente a duração ou tente novamente após a correção de loop."
                raise HTTPException(status_code=500, detail=f"Render 50/50 falhou em {output_duration:.1f}s: {detail}")
            _assert_valid_mp4(output_path)
    except subprocess.TimeoutExpired as exc:
        output_path.unlink(missing_ok=True)
        raise HTTPException(status_code=504, detail="A renderização excedeu o tempo limite configurado de 20 minutos") from exc
    except HTTPException:
        output_path.unlink(missing_ok=True)
        raise

    variants = {}
    for platform, profile in PLATFORM_RENDER_PROFILES.items():
        variant_path = _project_dir(project_id) / "renders" / f"{output_path.stem}_{platform}.mp4"
        shutil.copy2(output_path, variant_path)
        variants[platform] = {
            "platform": platform,
            "label": profile["label"],
            "format": profile["format"],
            "filename": variant_path.name,
            "duration": output_duration,
            "width": profile["width"],
            "height": profile["height"],
            "created_at": datetime.now().isoformat(),
        }

    render = {
        "filename": output_path.name,
        "duration": output_duration,
        "width": 1080,
        "height": 1920,
        "created_at": datetime.now().isoformat(),
        "variants": variants,
    }
    data["last_render"] = render
    data["updated_at"] = datetime.now().isoformat()
    _write_project(project_id, data)
    return render


@router.get("/health")
async def forge5050_health():
    return {"status": "operational", "module": "the_forge_50_50", "phase": "phase_1_video_pair"}


@router.get("/projects")
async def list_forge5050_projects():
    projects = []
    for path in sorted(_projects_root().iterdir(), reverse=True):
        if path.is_dir() and (path / "project.json").exists():
            try:
                data = json.loads((path / "project.json").read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            projects.append(_public_project(data, path.name))
    return {"projects": projects}


@router.post("/projects")
async def create_forge5050_project(request: CreateProjectRequest):
    data = _new_project(request.title)
    return _public_project(data, data["id"])


@router.get("/projects/{project_id}")
async def get_forge5050_project(project_id: str):
    return _public_project(_read_project(project_id), project_id)


@router.delete("/projects/{project_id}")
async def delete_forge5050_project(project_id: str):
    root = _existing_project_dir(project_id)
    shutil.rmtree(root)
    return {"deleted": True, "project_id": project_id}


@router.post("/projects/{project_id}/logo")
async def upload_forge5050_logo(project_id: str, file: UploadFile = File(...)):
    data = _read_project(project_id)
    filename = _safe_logo_filename(file.filename or "logo.png")
    logo_dir = _project_dir(project_id) / "logo"
    logo_dir.mkdir(parents=True, exist_ok=True)
    path = logo_dir / filename
    total = 0
    try:
        with path.open("wb") as output:
            while chunk := await file.read(1024 * 1024):
                total += len(chunk)
                if total > MAX_LOGO_MB * 1024 * 1024:
                    raise HTTPException(status_code=413, detail=f"A logo excede {MAX_LOGO_MB} MB")
                output.write(chunk)
        with Image.open(path) as image:
            image.verify()
        with Image.open(path) as image:
            width, height = image.size
    except HTTPException:
        path.unlink(missing_ok=True)
        raise
    except Exception as exc:
        path.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail="O arquivo enviado não é uma imagem válida") from exc

    old_logo = data.get("logo") or {}
    if old_logo.get("filename"):
        (_project_dir(project_id) / "logo" / old_logo["filename"]).unlink(missing_ok=True)
    data["logo"] = {
        "filename": filename,
        "original_name": file.filename or filename,
        "size_bytes": path.stat().st_size,
        "width": width,
        "height": height,
    }
    data.setdefault("config", {}).update({"logo_filename": filename, "logo_enabled": True})
    data["last_render"] = None
    data["updated_at"] = datetime.now().isoformat()
    return _public_project(_write_project(project_id, data), project_id)


@router.post("/projects/{project_id}/logo/history")
async def use_forge5050_history_logo(project_id: str):
    data = _read_project(project_id)
    if not HISTORY_LOGO_VIDEO.is_file() or not HISTORY_LOGO_MASK.is_file():
        raise HTTPException(status_code=503, detail="Logo HISTORY animada indisponível")
    filename = "logo_history.mp4"
    logo_dir = _project_dir(project_id) / "logo"
    logo_dir.mkdir(parents=True, exist_ok=True)
    old_logo = data.get("logo") or {}
    shutil.copy2(HISTORY_LOGO_VIDEO, logo_dir / filename)
    if old_logo.get("filename") and old_logo["filename"] != filename:
        (logo_dir / old_logo["filename"]).unlink(missing_ok=True)
    data["logo"] = {
        "filename": filename,
        "original_name": "HISTORY animada",
        "media_type": "video",
        "size_bytes": (logo_dir / filename).stat().st_size,
        "width": 500,
        "height": 500,
    }
    data.setdefault("config", {}).update({"logo_filename": filename, "logo_enabled": True})
    data["last_render"] = None
    data["updated_at"] = datetime.now().isoformat()
    return _public_project(_write_project(project_id, data), project_id)


@router.delete("/projects/{project_id}/logo")
async def delete_forge5050_logo(project_id: str):
    data = _read_project(project_id)
    logo = data.get("logo") or {}
    if logo.get("filename"):
        (_project_dir(project_id) / "logo" / logo["filename"]).unlink(missing_ok=True)
    data["logo"] = None
    data.setdefault("config", {}).update({"logo_filename": "", "logo_enabled": False})
    data["last_render"] = None
    data["updated_at"] = datetime.now().isoformat()
    return _public_project(_write_project(project_id, data), project_id)


@router.post("/projects/{project_id}/upload")
async def upload_forge5050_video(project_id: str, slot: str, file: UploadFile = File(...)):
    if slot not in {"top", "bottom"}:
        raise HTTPException(status_code=400, detail="Slot deve ser top ou bottom")
    data = _read_project(project_id)
    filename = _safe_filename(file.filename or "video.mp4", allow_image=slot == "bottom")
    path = _project_dir(project_id) / "videos" / filename
    is_image = Path(filename).suffix.lower() in ALLOWED_BOTTOM_IMAGE_EXTENSIONS
    total = 0
    try:
        with path.open("wb") as output:
            while chunk := await file.read(1024 * 1024):
                total += len(chunk)
                if total > MAX_UPLOAD_MB * 1024 * 1024:
                    raise HTTPException(status_code=413, detail=f"Vídeo excede {MAX_UPLOAD_MB} MB")
                output.write(chunk)
        if is_image:
            with Image.open(path) as image:
                image.verify()
            with Image.open(path) as image:
                width, height = image.size
            if width <= 0 or height <= 0:
                raise HTTPException(status_code=400, detail="A imagem inferior não possui dimensões válidas")
            info = {
                "width": width,
                "height": height,
                "duration": 0.0,
                "size_bytes": path.stat().st_size,
                "video_codec": "image",
                "audio_codec": "",
                "media_type": "image",
            }
        else:
            info = probe_media(path).model_dump()
            info["media_type"] = "video"
    except HTTPException:
        path.unlink(missing_ok=True)
        raise
    except Exception:
        path.unlink(missing_ok=True)
        raise
    old = next((item for item in data.get("videos", []) if item.get("slot") == slot), None)
    if old:
        (_project_dir(project_id) / "videos" / old["filename"]).unlink(missing_ok=True)
        data["videos"] = [item for item in data.get("videos", []) if item.get("slot") != slot]
    info.update({"slot": slot, "filename": filename, "original_name": file.filename or filename})
    data.setdefault("videos", []).append(info)
    data["config"][f"{slot}_video"] = filename
    # Um vídeo substituído não deve herdar o corte do arquivo anterior.
    data["config"][f"{slot}_start"] = 0.0
    data["config"][f"{slot}_end"] = 0.0
    if is_image:
        data["config"]["bottom_volume"] = 0.0
        if data["config"].get("audio_mode") in {"bottom", "both"}:
            data["config"]["audio_mode"] = "top"
    data["updated_at"] = datetime.now().isoformat()
    _write_project(project_id, data)
    return _public_project(data, project_id)


@router.delete("/projects/{project_id}/media/{filename}")
async def delete_forge5050_media(project_id: str, filename: str):
    data = _read_project(project_id)
    media = next((item for item in data.get("videos", []) if item.get("filename") == filename), None)
    if not media:
        raise HTTPException(status_code=404, detail="Mídia não encontrada neste projeto")

    project_dir = _existing_project_dir(project_id)
    videos_root = (project_dir / "videos").resolve()
    target = (videos_root / filename).resolve()
    if not _path_is_within(target, videos_root):
        raise HTTPException(status_code=400, detail="Caminho de mídia inválido")

    original = json.loads(json.dumps(data))
    pending = videos_root / f".delete-{uuid.uuid4().hex}"
    if target.exists():
        target.replace(pending)

    try:
        data["videos"] = [item for item in data.get("videos", []) if item.get("filename") != filename]
        config = data.setdefault("config", {})
        affected_slots = {
            slot for slot in ("top", "bottom")
            if config.get(f"{slot}_video") == filename or media.get("slot") == slot
        }
        for slot in affected_slots:
            config[f"{slot}_video"] = ""
            config[f"{slot}_start"] = 0.0
            config[f"{slot}_end"] = 0.0
            config[f"{slot}_crop_x"] = 0.5
            config[f"{slot}_crop_y"] = 0.5
            config[f"{slot}_flip"] = "none"

        audio_mode = config.get("audio_mode", "top")
        remaining_by_slot = {item.get("slot"): item for item in data["videos"]}
        if "top" in affected_slots and audio_mode in {"top", "both"}:
            bottom = remaining_by_slot.get("bottom")
            config["audio_mode"] = "bottom" if bottom and bottom.get("media_type") != "image" else "none"
        if "bottom" in affected_slots and audio_mode in {"bottom", "both"}:
            config["audio_mode"] = "top" if remaining_by_slot.get("top") else "none"

        data["updated_at"] = datetime.now().isoformat()
        _write_project(project_id, data)
        pending.unlink(missing_ok=True)
    except Exception as exc:
        _write_project(project_id, original)
        if pending.exists() and not target.exists():
            pending.replace(target)
        if isinstance(exc, HTTPException):
            raise
        raise HTTPException(status_code=500, detail="Não foi possível excluir a mídia do projeto") from exc

    return _public_project(data, project_id)


@router.put("/projects/{project_id}/config")
async def save_forge5050_config(project_id: str, config: EditorConfig):
    data = _read_project(project_id)
    if config.top_video:
        top_media = _video_by_filename(data, config.top_video)
        if top_media.get("media_type") == "image":
            raise HTTPException(status_code=400, detail="O Vídeo 1 precisa continuar sendo um vídeo")
    if config.bottom_video:
        _video_by_filename(data, config.bottom_video)
    if config.logo_enabled:
        if not config.logo_filename:
            raise HTTPException(status_code=400, detail="Envie uma logo antes de ativar essa opção")
        _logo_path(project_id, config.logo_filename)
    data["config"] = config.model_dump()
    data["updated_at"] = datetime.now().isoformat()
    return _public_project(_write_project(project_id, data), project_id)


@router.post("/generate-hook")
async def generate_forge5050_hook(request: HookRequest):
    """Gerar hook/CTA manualmente com o mesmo agente central do Forge 70/30."""
    context = re.sub(r"\s+", " ", request.context or "").strip()
    result = generate_forge_headline_with_chatgpt(
        extracted_text=context or "União de dois vídeos em formato vertical 50/50",
        current_headline=request.current_headline,
        image_path="",
    )
    return {
        "headline": result.get("headline", ""),
        "generated": bool(result.get("generated")),
        "source": result.get("source", "fallback"),
        "error": result.get("error", ""),
    }


@router.post("/projects/{project_id}/render")
@coordinated_render("forge_50_50")
def render_forge5050(project_id: str, config: EditorConfig | None = None):
    if not FORGE5050_RENDER_LOCK.acquire(blocking=False):
        raise HTTPException(status_code=409, detail="Outra renderização do Forge 50/50 já está em andamento")
    try:
        data = _read_project(project_id)
        raw_config = (config.model_dump() if config else dict(data.get("config") or {}))
        raw_config["headline_palette"] = LEGACY_HEADLINE_PALETTES.get(raw_config.get("headline_palette"), raw_config.get("headline_palette", "purpleGold"))
        active_config = EditorConfig(**raw_config)
        render = _render(project_id, data, active_config)
        return {"status": "completed", **render, "url": _asset_url(project_id, render["filename"])}
    finally:
        FORGE5050_RENDER_LOCK.release()


@router.delete("/projects/{project_id}/render")
async def delete_forge5050_render(project_id: str):
    data = _read_project(project_id)
    last_render = data.get("last_render") or {}
    filenames = {last_render.get("filename")}
    filenames.update(
        variant.get("filename")
        for variant in (last_render.get("variants") or {}).values()
        if isinstance(variant, dict)
    )
    renders_root = (_existing_project_dir(project_id) / "renders").resolve()
    deleted = 0
    for filename in filenames:
        if not filename:
            continue
        path = (renders_root / str(filename)).resolve()
        if _path_is_within(path, renders_root) and path.exists():
            path.unlink()
            deleted += 1
    data["last_render"] = None
    data["updated_at"] = datetime.now().isoformat()
    _write_project(project_id, data)
    return {"deleted": deleted}


@router.get("/projects/{project_id}/files/{filename}")
async def serve_forge5050_file(
    project_id: str,
    filename: str,
    ws: str = Query(default=""),
    expires: int = Query(default=0),
    sig: str = Query(default=""),
):
    resource = f"/api/forge5050/projects/{project_id}/files/{filename}"
    try:
        media_context = media_workspace_context(resource, ws, expires, sig)
    except WorkspaceStorageError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    project_dir = _media_project_dir(project_id, media_context)
    path = (project_dir / "videos" / filename).resolve()
    render_path = (project_dir / "renders" / filename).resolve()
    logo_path = (project_dir / "logo" / filename).resolve()
    base = project_dir.resolve()
    selected = path if path.exists() else render_path if render_path.exists() else logo_path
    if not _path_is_within(selected, base) or not selected.exists():
        raise HTTPException(status_code=404, detail="Arquivo não encontrado")
    return FileResponse(selected)


@router.get("/projects/{project_id}/files/{filename}/download")
def download_forge5050_file(
    project_id: str,
    filename: str,
    ws: str = Query(default=""),
    expires: int = Query(default=0),
    sig: str = Query(default=""),
):
    """Entrega o MP4 como arquivo, separado do endpoint usado pelo player."""
    resource = f"/api/forge5050/projects/{project_id}/files/{filename}"
    try:
        media_context = media_workspace_context(resource, ws, expires, sig)
    except WorkspaceStorageError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    project_dir = _media_project_dir(project_id, media_context)
    path = (project_dir / "videos" / filename).resolve()
    render_path = (project_dir / "renders" / filename).resolve()
    base = project_dir.resolve()
    selected = path if path.exists() else render_path
    if not _path_is_within(selected, base) or not selected.exists():
        raise HTTPException(status_code=404, detail="Arquivo não encontrado")
    download_path, temporary_path = _prepare_windows_compatible_download(selected)
    download_name = selected.name if selected.suffix.lower() == ".mp4" else f"{selected.stem}.mp4"
    return FileResponse(
        download_path,
        media_type="video/mp4",
        filename=download_name,
        background=BackgroundTask(_remove_temp_download, temporary_path) if temporary_path else None,
        headers={
            "Cache-Control": "no-store",
            "Content-Encoding": "identity",
            "Accept-Ranges": "bytes",
            "X-Content-Type-Options": "nosniff",
        },
    )
