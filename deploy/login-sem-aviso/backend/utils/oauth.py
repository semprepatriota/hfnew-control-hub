"""
Google OAuth 2.0 e YouTube API utilities
"""
import os
import json
import secrets
from typing import Optional, Dict
from cryptography.fernet import Fernet
import base64
import hashlib
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
import requests
import jwt
from urllib.parse import urlencode
from config import settings
from utils.workspace_storage import read_json_file, write_json_atomic

# Cache em memoria para fluxos recentes. O arquivo abaixo evita perda do state
# quando o backend reinicia ou troca de processo antes do callback do Google.
_oauth_sessions = {}
_oauth_exchange_results = {}
OAUTH_STATES_FILE = Path(settings.STORAGE_DIR) / "oauth_states.json"
OAUTH_STATE_TTL_MINUTES = 30
OAUTH_EXCHANGE_CACHE_MINUTES = 5
_OAUTH_STATE_LOCK = threading.RLock()

# ============================================================================
# ENCRYPTION UTILITIES
# ============================================================================

def get_cipher():
    """Obter cipher Fernet para criptografia"""
    key = settings.ENCRYPTION_KEY.encode()
    if len(key) < 32:
        # Pad key com hash se necessário
        key = hashlib.sha256(key).digest()
    else:
        key = key[:32]

    # Converter para base64 (requerido pelo Fernet)
    key_b64 = base64.urlsafe_b64encode(key)
    return Fernet(key_b64)

def encrypt_token(token: str) -> str:
    """Criptografar token de acesso"""
    cipher = get_cipher()
    encrypted = cipher.encrypt(token.encode())
    return encrypted.decode()

def decrypt_token(encrypted_token: str) -> str:
    """Descriptografar token de acesso"""
    try:
        cipher = get_cipher()
        decrypted = cipher.decrypt(encrypted_token.encode())
        return decrypted.decode()
    except Exception as e:
        raise ValueError(f"Erro ao descriptografar token: {str(e)}")

def is_authorized_email(email: str) -> bool:
    """Verificar se o email Google está na lista autorizada."""
    if not settings.AUTHORIZED_USERS:
        return True

    normalized = (email or "").strip().lower()
    allowed = {item.strip().lower() for item in settings.AUTHORIZED_USERS if item.strip()}
    return normalized in allowed

def get_google_user_identity(access_token: str) -> Dict:
    """Obter identidade do usuário Google via OpenID Connect."""
    response = requests.get(
        "https://openidconnect.googleapis.com/v1/userinfo",
        headers={"Authorization": f"Bearer {access_token}"},
        timeout=20
    )
    response.raise_for_status()
    payload = response.json()
    return {
        "sub": payload.get("sub", ""),
        "email": payload.get("email", ""),
        "name": payload.get("name", ""),
        "given_name": payload.get("given_name", ""),
        "family_name": payload.get("family_name", ""),
        "picture": payload.get("picture", ""),
        "verified_email": bool(payload.get("verified_email")),
    }

def create_dashboard_session_token(user_identity: Dict, source: str = "dashboard") -> str:
    """Criar token JWT curto para a sessão do dashboard."""
    now = datetime.now(timezone.utc)
    expires_in_minutes = max(15, int(getattr(settings, "SESSION_TOKEN_EXPIRE_MINUTES", 720)))
    payload = {
        "sub": user_identity.get("sub", ""),
        "email": user_identity.get("email", ""),
        "name": user_identity.get("name", ""),
        "picture": user_identity.get("picture", ""),
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=expires_in_minutes)).timestamp()),
        "scope": "dashboard_access",
        "source": source,
    }
    return jwt.encode(payload, settings.SECRET_KEY, algorithm="HS256")

def decode_dashboard_session_token(token: str) -> Dict:
    """Decodificar token JWT do dashboard."""
    payload = jwt.decode(
        token,
        settings.SECRET_KEY,
        algorithms=["HS256"],
        options={"verify_iat": False}
    )
    from services.security_store import is_session_revoked

    if is_session_revoked(token):
        raise jwt.InvalidTokenError("Sessao revogada")
    return payload

# ============================================================================
# OAUTH UTILITIES
# ============================================================================

def _load_oauth_states() -> Dict:
    raw = read_json_file(OAUTH_STATES_FILE, {})
    return raw if isinstance(raw, dict) else {}


def _save_oauth_states(states: Dict):
    write_json_atomic(OAUTH_STATES_FILE, states)


def _cleanup_oauth_states(states: Dict) -> Dict:
    now = datetime.now()
    cleaned = {}
    for state, data in states.items():
        try:
            created_at = datetime.fromisoformat(data.get("created_at", ""))
        except Exception:
            continue

        if now - created_at <= timedelta(minutes=OAUTH_STATE_TTL_MINUTES):
            cleaned[state] = data

    return cleaned


def _cleanup_oauth_exchange_results():
    now = datetime.now()
    expired_states = []
    for state, data in _oauth_exchange_results.items():
        try:
            created_at = datetime.fromisoformat(data.get("created_at", ""))
        except Exception:
            expired_states.append(state)
            continue

        if now - created_at > timedelta(minutes=OAUTH_EXCHANGE_CACHE_MINUTES):
            expired_states.append(state)

    for state in expired_states:
        _oauth_exchange_results.pop(state, None)


def _clean_dashboard_context(context: Optional[Dict]) -> Dict:
    if not context:
        return {}
    return {
        "email": (context.get("email") or "").strip().lower(),
        "name": context.get("name") or "",
        "picture": context.get("picture") or "",
        "user_id": context.get("user_id") or "",
        "workspace_id": context.get("workspace_id") or "",
        "storage_scope": context.get("storage_scope") or "",
    }


def _store_oauth_state(state: str, flow_type: str, dashboard_context: Optional[Dict] = None):
    session_data = {
        "flow_type": flow_type,
        "created_at": datetime.now().isoformat(),
        "dashboard_context": _clean_dashboard_context(dashboard_context),
    }
    with _OAUTH_STATE_LOCK:
        _oauth_sessions[state] = session_data
        states = _cleanup_oauth_states(_load_oauth_states())
        states[state] = session_data
        _save_oauth_states(states)


def _decode_signed_oauth_state(state: str) -> Optional[Dict]:
    try:
        payload = jwt.decode(
            state,
            settings.SECRET_KEY,
            algorithms=["HS256"],
            options={"verify_iat": False}
        )
    except Exception:
        return None

    if payload.get("scope") != "oauth_state":
        return None

    return {
        "flow_type": payload.get("flow_type") or "youtube_connection",
        "created_at": datetime.fromtimestamp(payload.get("iat", datetime.now().timestamp())).isoformat(),
        "dashboard_context": _clean_dashboard_context(payload.get("dashboard_context") or {}),
    }


def _consume_oauth_state(state: str) -> Dict:
    with _OAUTH_STATE_LOCK:
        session_data = _oauth_sessions.pop(state, None)
        states = _cleanup_oauth_states(_load_oauth_states())
        if not session_data:
            session_data = states.get(state)
        states.pop(state, None)
        _save_oauth_states(states)

    if not session_data:
        raise ValueError("State OAuth invalido, expirado ou ja utilizado. Inicie a conexao novamente.")

    try:
        created_at = datetime.fromisoformat(session_data.get("created_at", ""))
    except Exception:
        raise ValueError("State OAuth inválido. Inicie a conexão novamente.")

    if datetime.now() - created_at > timedelta(minutes=OAUTH_STATE_TTL_MINUTES):
        raise ValueError("State expirado. Inicie a conexão com o YouTube novamente.")

    return session_data

def get_oauth_credentials_dict() -> Dict:
    """Obter dicionário de credenciais OAuth 2.0 do Google"""
    return {
        "installed": {
            "client_id": settings.GOOGLE_CLIENT_ID,
            "client_secret": settings.GOOGLE_CLIENT_SECRET,
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "redirect_uris": [settings.GOOGLE_REDIRECT_URI]
        }
    }

# Basic sign-in scopes: Google does not show the "unverified app" screen for them.
DASHBOARD_LOGIN_SCOPES = ["openid", "email", "profile"]


def oauth_scopes_for_flow(flow_type: str) -> list:
    """The HUB login asks only for identity; YouTube scopes are requested only
    when a channel is connected (flow 'youtube_connection')."""
    if flow_type == "dashboard":
        return list(DASHBOARD_LOGIN_SCOPES)
    return list(settings.GOOGLE_OAUTH_SCOPES)


def get_authorization_url(flow_type: str = "youtube_connection", dashboard_context: Optional[Dict] = None) -> tuple:
    """
    Gerar URL de autorização OAuth 2.0.
    O state é persistido em arquivo para sobreviver a reinícios do backend.
    """
    try:
        now = datetime.now(timezone.utc)
        state_payload = {
            "scope": "oauth_state",
            "flow_type": flow_type,
            "nonce": secrets.token_urlsafe(16),
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(minutes=OAUTH_STATE_TTL_MINUTES)).timestamp()),
        }
        cleaned_dashboard_context = _clean_dashboard_context(dashboard_context)
        if cleaned_dashboard_context.get("email"):
            state_payload["dashboard_context"] = cleaned_dashboard_context

        state = jwt.encode(
            state_payload,
            settings.SECRET_KEY,
            algorithm="HS256"
        )
        _store_oauth_state(state, flow_type, cleaned_dashboard_context)

        params = {
            "response_type": "code",
            "client_id": settings.GOOGLE_CLIENT_ID,
            "redirect_uri": settings.GOOGLE_REDIRECT_URI,
            "scope": " ".join(oauth_scopes_for_flow(flow_type)),
            "state": state,
            "access_type": "offline",
            "include_granted_scopes": "true",
            "prompt": "consent select_account",
        }
        if flow_type == "dashboard":
            # Entering the HUB only needs the e-mail. Asking for the YouTube
            # scopes here showed Google's "unverified app" screen on every login.
            params.update(access_type="online", include_granted_scopes="false", prompt="select_account")
        auth_url = f"https://accounts.google.com/o/oauth2/v2/auth?{urlencode(params)}"
        print(f"[DEBUG] OAuth session created - state: {state[:20]}...")

        return auth_url, state
    except Exception as e:
        import traceback
        print(f"[ERROR] get_authorization_url falhou: {str(e)}")
        print(f"[ERROR] {traceback.format_exc()}")
        raise

def exchange_code_for_tokens(code: str, state: str) -> Dict:
    """
    Trocar código de autorização por tokens de acesso
    Usa o state persistido para identificar o fluxo iniciado.
    """
    try:
        _cleanup_oauth_exchange_results()

        cached_exchange = _oauth_exchange_results.get(state)
        if cached_exchange and cached_exchange.get("code") == code and cached_exchange.get("result"):
            print(f"[DEBUG] Reutilizando tokens em cache para state: {state[:20]}...")
            return dict(cached_exchange["result"])

        session_data = _consume_oauth_state(state)
        flow_type = session_data.get('flow_type') or 'youtube_connection'

        print(f"[DEBUG] Recuperado flow para state: {state[:20]}...")
        print(f"[DEBUG] Buscando token com code: {code[:20]}...")

        response = requests.post(
            "https://oauth2.googleapis.com/token",
            data={
                "code": code,
                "client_id": settings.GOOGLE_CLIENT_ID,
                "client_secret": settings.GOOGLE_CLIENT_SECRET,
                "redirect_uri": settings.GOOGLE_REDIRECT_URI,
                "grant_type": "authorization_code",
            },
            timeout=30
        )
        if not response.ok:
            try:
                error_payload = response.json()
            except Exception:
                error_payload = {"error": response.text}
            raise ValueError(f"Erro do Google ao trocar code por token: {error_payload}")

        token_payload = response.json()
        expires_in = int(token_payload.get("expires_in") or 0)
        token_expiry = (
            datetime.utcnow() + timedelta(seconds=expires_in)
        ).isoformat() if expires_in else None
        scopes = token_payload.get("scope") or " ".join(settings.GOOGLE_OAUTH_SCOPES)

        print(f"[DEBUG] Credenciais obtidas com sucesso")

        token_result = {
            "access_token": token_payload.get("access_token"),
            "refresh_token": token_payload.get("refresh_token"),
            "token_expiry": token_expiry,
            "token_uri": "https://oauth2.googleapis.com/token",
            "client_id": settings.GOOGLE_CLIENT_ID,
            "client_secret": settings.GOOGLE_CLIENT_SECRET,
            "scopes": scopes.split(),
            "flow_type": flow_type,
            "dashboard_context": _clean_dashboard_context(session_data.get("dashboard_context") or {}),
        }
        _oauth_exchange_results[state] = {
            "code": code,
            "created_at": datetime.now().isoformat(),
            "result": token_result,
        }
        return token_result
    except Exception as e:
        import traceback
        print(f"[ERROR] exchange_code_for_tokens falhou: {str(e)}")
        print(f"[ERROR] {traceback.format_exc()}")
        raise

def refresh_access_token(
    refresh_token: str,
    token_uri: str = None,
    client_id: str = None,
    client_secret: str = None
) -> Dict:
    """
    Atualizar token de acesso usando refresh token
    """
    try:
        import google.auth.transport.requests
        from google.oauth2.credentials import Credentials

        credentials = Credentials(
            token=None,
            refresh_token=refresh_token,
            token_uri=token_uri or "https://oauth2.googleapis.com/token",
            client_id=client_id or settings.GOOGLE_CLIENT_ID,
            client_secret=client_secret or settings.GOOGLE_CLIENT_SECRET
        )

        credentials.refresh(google.auth.transport.requests.Request())

        return {
            "access_token": credentials.token,
            "refresh_token": credentials.refresh_token,
            "token_expiry": credentials.expiry.isoformat() if credentials.expiry else None
        }
    except Exception as e:
        raise ValueError(f"Erro ao atualizar token: {str(e)}")

# ============================================================================
# YOUTUBE API UTILITIES
# ============================================================================

def get_youtube_service(
    access_token: str,
    refresh_token: str = None,
    token_uri: str = None,
    client_id: str = None,
    client_secret: str = None
):
    """
    Obter cliente YouTube API usando access token
    """
    try:
        from google.oauth2.credentials import Credentials
        from googleapiclient.discovery import build

        credentials = Credentials(
            token=access_token,
            refresh_token=refresh_token,
            token_uri=token_uri or "https://oauth2.googleapis.com/token",
            client_id=client_id or settings.GOOGLE_CLIENT_ID,
            client_secret=client_secret or settings.GOOGLE_CLIENT_SECRET
        )
        return build("youtube", "v3", credentials=credentials)
    except ImportError:
        raise ImportError("google-api-python-client não está instalado")

def get_channel_infos(
    access_token: str,
    refresh_token: str = None,
    token_uri: str = None,
    client_id: str = None,
    client_secret: str = None
) -> Dict:
    """
    Obter informações do canal YouTube do usuário
    """
    try:
        service = get_youtube_service(
            access_token,
            refresh_token=refresh_token,
            token_uri=token_uri,
            client_id=client_id,
            client_secret=client_secret
        )

        request = service.channels().list(
            part="snippet,statistics",
            mine=True,
            maxResults=50,
        )

        response = request.execute()

        if response.get("items"):
            return [
                {
                    "channel_id": channel["id"],
                    "title": channel["snippet"]["title"],
                    "description": channel["snippet"]["description"],
                    "thumbnail": channel["snippet"]["thumbnails"]["default"]["url"],
                    "subscriber_count": channel["statistics"].get("subscriberCount", 0),
                    "view_count": channel["statistics"].get("viewCount", 0),
                    "video_count": channel["statistics"].get("videoCount", 0),
                }
                for channel in response["items"]
            ]
        else:
            raise ValueError("Nenhum canal encontrado")

    except Exception as e:
        raise ValueError(f"Erro ao obter informações dos canais: {str(e)}")


def get_channel_info(
    access_token: str,
    refresh_token: str = None,
    token_uri: str = None,
    client_id: str = None,
    client_secret: str = None,
) -> Dict:
    """Compatibilidade: retorna o primeiro canal autorizado."""
    channels = get_channel_infos(
        access_token,
        refresh_token=refresh_token,
        token_uri=token_uri,
        client_id=client_id,
        client_secret=client_secret,
    )
    return channels[0]

def upload_short_to_youtube(
    access_token: str,
    video_path: str,
    title: str,
    description: str,
    tags: list = None,
    category_id: str = "22",
    privacy_status: str = None,
    refresh_token: str = None,
    token_uri: str = None,
    client_id: str = None,
    client_secret: str = None
) -> list[Dict]:
    """
    Fazer upload de vídeo como YouTube Short
    """
    try:
        from googleapiclient.discovery import build
        from googleapiclient.http import MediaFileUpload
        from google.oauth2.credentials import Credentials
        import os

        if not os.path.exists(video_path):
            raise FileNotFoundError(f"Vídeo não encontrado: {video_path}")

        credentials = Credentials(
            token=access_token,
            refresh_token=refresh_token,
            token_uri=token_uri or "https://oauth2.googleapis.com/token",
            client_id=client_id or settings.GOOGLE_CLIENT_ID,
            client_secret=client_secret or settings.GOOGLE_CLIENT_SECRET
        )
        service = build("youtube", "v3", credentials=credentials)

        # Preparar metadados do vídeo
        body = {
            "snippet": {
                "title": title,
                "description": description,
                "tags": tags or [],
                "categoryId": category_id
            },
            "status": {
                "privacyStatus": (
                    (privacy_status or settings.YOUTUBE_PRIVACY_STATUS or "public").strip().lower()
                    if (privacy_status or settings.YOUTUBE_PRIVACY_STATUS)
                    else "public"
                ),
                "madeForKids": False
            }
        }
        if body["status"]["privacyStatus"] not in {"public", "unlisted", "private"}:
            body["status"]["privacyStatus"] = "public"

        # Preparar upload do arquivo
        media = MediaFileUpload(
            video_path,
            mimetype="video/mp4",
            resumable=True,
            chunksize=10 * 1024 * 1024  # 10 MB chunks
        )

        # Executar upload
        request = service.videos().insert(
            part="snippet,status",
            body=body,
            media_body=media,
            notifySubscribers=False
        )

        response = None
        while response is None:
            status, response = request.next_chunk()
            if status:
                print(f"Upload progress: {int(status.progress() * 100)}%")

        return {
            "video_id": response["id"],
            "title": response["snippet"]["title"],
            "url": f"https://www.youtube.com/watch?v={response['id']}",
            "short_url": f"https://youtube.com/shorts/{response['id']}",
            "status": response["status"]["privacyStatus"],
            "published_at": response["snippet"]["publishedAt"]
        }

    except Exception as e:
        raise ValueError(f"Erro ao fazer upload para YouTube: {str(e)}")
