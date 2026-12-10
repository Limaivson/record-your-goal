import asyncio
import json
import os
import re
import shutil
import threading
import time
import uuid
from datetime import datetime
from typing import Dict, List, Optional

import uvicorn
from fastapi import (
    BackgroundTasks,
    FastAPI,
    File,
    Header,
    HTTPException,
    Query,
    Request,
    UploadFile,
    WebSocket,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel

from config_loader import load_config
from video_editor import VideoEditor

_cfg = load_config()
_rec_cfg = _cfg["recording"]
_srv_cfg = _cfg["server"]
_trig_cfg = _cfg["triggers"]

VIDEO_DIR = _rec_cfg["output_dir"]
THUMB_DIR = _rec_cfg["thumbnails_dir"]
ASSETS_DIR = _rec_cfg["assets_dir"]
BANNERS_DIR = os.path.join(ASSETS_DIR, "banners")
DATA_DIR = "data"
STORE_FILE = os.path.join(DATA_DIR, "store.json")

RETENTION_DAYS = int(_rec_cfg["retention_days"])
CHUNK_SIZE = int(_srv_cfg["chunk_size_kb"]) * 1024
HOST = _srv_cfg["host"]
PORT = int(_srv_cfg["port"])
SIGNAL_FILE = _trig_cfg.get("signal_file", "trigger.signal")
FFMPEG_PATH = _rec_cfg.get("ffmpeg_path", "ffmpeg")

for d in [VIDEO_DIR, THUMB_DIR, ASSETS_DIR, BANNERS_DIR, DATA_DIR]:
    os.makedirs(d, exist_ok=True)

app = FastAPI(title="Record your goal API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class ConnectionManager:
    def __init__(self):
        self.active_connections: List[WebSocket] = []

    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        self.active_connections.append(websocket)

    def disconnect(self, websocket: WebSocket):
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)

    async def broadcast(self, message: str):
        for connection in list(self.active_connections):
            try:
                await connection.send_text(message)
            except Exception:
                self.disconnect(connection)


manager = ConnectionManager()
_store_lock = threading.Lock()


def _load_store() -> Dict:
    with _store_lock:
        if not os.path.exists(STORE_FILE):
            return {"videos": {}, "groups": {}}
        try:
            with open(STORE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                data.setdefault("videos", {})
                data.setdefault("groups", {})
                return data
        except Exception:
            return {"videos": {}, "groups": {}}


def _save_store(data: Dict) -> None:
    with _store_lock:
        tmp_path = STORE_FILE + ".tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp_path, STORE_FILE)


# ------------------------------------------------------------------------------
# Models
# ------------------------------------------------------------------------------

class VideoModel(BaseModel):
    filename: str
    title: str
    camera: str
    created_at: float
    size_mb: float
    group_id: Optional[str] = None
    group_name: Optional[str] = None
    banner_applied: Optional[str] = None
    video_url: str
    thumbnail_url: str


class VideoUpdateRequest(BaseModel):
    title: Optional[str] = None
    group_id: Optional[str] = None


class ApplyBannerRequest(BaseModel):
    banner_name: str
    position: str = "bottom"
    banner_width: int = 420
    include_music: bool = False


class GroupCreateRequest(BaseModel):
    name: str
    date: Optional[str] = None        # YYYY-MM-DD
    start_time: Optional[str] = None  # HH:MM
    end_time: Optional[str] = None    # HH:MM
    notes: Optional[str] = ""


class GroupUpdateRequest(BaseModel):
    name: Optional[str] = None
    date: Optional[str] = None
    start_time: Optional[str] = None
    end_time: Optional[str] = None
    notes: Optional[str] = None


class GroupAssignRequest(BaseModel):
    filenames: List[str]


class GroupModel(BaseModel):
    id: str
    name: str
    date: Optional[str] = None
    start_time: Optional[str] = None
    end_time: Optional[str] = None
    notes: str = ""
    created_at: float
    video_count: int = 0


# ------------------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------------------

_FILENAME_RE = re.compile(r"^replay_(\d{8}_\d{6})(?:_(.+))?$")


def _parse_group_window(group: Dict) -> Optional[tuple]:
    date_str = group.get("date")
    start_str = group.get("start_time")
    end_str = group.get("end_time")
    if not (date_str and start_str and end_str):
        return None
    try:
        start_ts = datetime.strptime(f"{date_str} {start_str}", "%Y-%m-%d %H:%M").timestamp()
        end_ts = datetime.strptime(f"{date_str} {end_str}", "%Y-%m-%d %H:%M").timestamp()
        if end_ts <= start_ts:
            end_ts += 86400
        return (start_ts, end_ts)
    except ValueError:
        return None


def _auto_assign_ungrouped_videos(store: Dict) -> bool:
    """Associa automaticamente vídeos sem grupo que estejam dentro do horário de algum grupo."""
    windows = []
    for gid, g in store.get("groups", {}).items():
        w = _parse_group_window(g)
        if w:
            windows.append((gid, w[0], w[1]))
    if not windows or not os.path.exists(VIDEO_DIR):
        return False

    changed = False
    for f in os.listdir(VIDEO_DIR):
        if not (f.endswith(".mp4") or f.endswith(".webm")) or f.endswith("_tmp.mp4"):
            continue
        meta = store["videos"].get(f, {})
        if meta.get("group_id") and meta.get("group_id") in store["groups"]:
            continue
        created_ts, _ = parse_video_info(f, os.path.join(VIDEO_DIR, f))
        for gid, start_ts, end_ts in windows:
            if start_ts <= created_ts <= end_ts:
                store["videos"].setdefault(f, {})["group_id"] = gid
                changed = True
                break
    return changed


def clean_old_videos():
    print("🧹 Verificando vídeos antigos para limpeza...")
    now = time.time()
    cutoff = RETENTION_DAYS * 86400

    count = 0
    store = _load_store()
    changed = False
    try:
        for f in os.listdir(VIDEO_DIR):
            full_path = os.path.join(VIDEO_DIR, f)
            if os.path.isfile(full_path) and os.stat(full_path).st_mtime < (now - cutoff):
                try:
                    os.remove(full_path)
                    thumb = os.path.join(THUMB_DIR, ensure_thumbnail(f))
                    if os.path.exists(thumb):
                        os.remove(thumb)
                    if f in store["videos"]:
                        del store["videos"][f]
                        changed = True
                    count += 1
                except Exception as e:
                    print(f"Erro ao apagar {f}: {e}")
    except Exception as e:
        print(f"Erro na limpeza: {e}")

    if changed:
        _save_store(store)
    if count > 0:
        print(f"🗑 {count} vídeos antigos apagados.")


def parse_video_info(filename: str, full_path: str):
    name_clean = os.path.splitext(filename)[0]
    match = _FILENAME_RE.match(name_clean)
    camera = "CAM1"
    created_ts = None

    if match:
        date_part = match.group(1)
        if match.group(2):
            camera = match.group(2)
        try:
            created_ts = datetime.strptime(date_part, "%Y%m%d_%H%M%S").timestamp()
        except Exception:
            pass

    if created_ts is None:
        try:
            created_ts = os.path.getmtime(full_path)
        except Exception:
            created_ts = 0.0

    return created_ts, camera


def ensure_thumbnail(video_name: str) -> str:
    return video_name.replace(".mp4", ".jpg").replace(".webm", ".jpg")


def _safe_video_path(filename: str) -> str:
    safe_name = os.path.basename(filename)
    return os.path.join(VIDEO_DIR, safe_name)


def _resolve_banner_path(banner_name: str) -> Optional[str]:
    safe_name = os.path.basename(banner_name)
    candidate = os.path.join(BANNERS_DIR, safe_name)
    if os.path.exists(candidate):
        return candidate
    legacy = os.path.join(ASSETS_DIR, safe_name)
    if os.path.exists(legacy):
        return legacy
    return None


def _process_banner_task(
    filename: str,
    banner_name: str,
    banner_path: str,
    position: str,
    banner_width: int,
    include_music: bool,
    loop: asyncio.AbstractEventLoop,
):
    video_path = _safe_video_path(filename)
    if not os.path.exists(video_path):
        return

    music_path = os.path.join(ASSETS_DIR, "music.mp3") if include_music else None
    if music_path and not os.path.exists(music_path):
        music_path = None

    temp_out = video_path.replace(".mp4", "_banner_tmp.mp4")
    editor = VideoEditor(ffmpeg_path=FFMPEG_PATH)
    ok = editor.processar_video(
        input_video=video_path,
        output_video=temp_out,
        overlay_img=banner_path,
        music_audio=music_path,
        position=position,
        banner_width=banner_width,
    )

    if ok and os.path.exists(temp_out) and os.path.getsize(temp_out) > 0:
        os.replace(temp_out, video_path)
        store = _load_store()
        meta = store["videos"].setdefault(filename, {})
        meta["banner"] = banner_name
        _save_store(store)
        asyncio.run_coroutine_threadsafe(manager.broadcast("update_list"), loop)
    elif os.path.exists(temp_out):
        try:
            os.remove(temp_out)
        except OSError:
            pass


# ------------------------------------------------------------------------------
# Routes
# ------------------------------------------------------------------------------

@app.get("/api/health")
async def health():
    return {"status": "ok", "timestamp": time.time()}


@app.post("/api/trigger")
async def remote_trigger():
    """Dispara o salvamento remoto criando o arquivo de sinal."""
    with open(SIGNAL_FILE, "w", encoding="utf-8") as f:
        f.write(str(time.time()))
    return {"status": "triggered"}


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await manager.connect(websocket)
    try:
        await websocket.send_text("connected")
        while True:
            await asyncio.sleep(10)
    except Exception:
        manager.disconnect(websocket)


@app.get("/api/videos", response_model=List[VideoModel])
async def list_videos(
    request: Request,
    search: Optional[str] = Query(None),
    camera: Optional[str] = Query(None),
    group_id: Optional[str] = Query(None),
    date: Optional[str] = Query(None),
    ungrouped: bool = Query(False),
):
    videos = []
    base_url = str(request.base_url).rstrip("/")
    store = _load_store()
    if _auto_assign_ungrouped_videos(store):
        _save_store(store)
    videos_meta = store.get("videos", {})
    groups_meta = store.get("groups", {})

    try:
        files = os.listdir(VIDEO_DIR)
    except Exception:
        return []

    search_lower = search.strip().lower() if search else None

    for f in files:
        if not (f.endswith(".mp4") or f.endswith(".webm")):
            continue
        full_path = os.path.join(VIDEO_DIR, f)
        try:
            size_mb = os.path.getsize(full_path) / (1024 * 1024)
            created_ts, cam_name = parse_video_info(f, full_path)
            meta = videos_meta.get(f, {})
            title = meta.get("title") or os.path.splitext(f)[0]
            vid_group_id = meta.get("group_id")
            if vid_group_id and vid_group_id not in groups_meta:
                vid_group_id = None
            vid_group_name = groups_meta[vid_group_id]["name"] if vid_group_id else None

            if camera and cam_name.lower() != camera.strip().lower():
                continue
            if group_id and vid_group_id != group_id:
                continue
            if ungrouped and vid_group_id is not None:
                continue
            if date:
                vid_date = datetime.fromtimestamp(created_ts).strftime("%Y-%m-%d")
                if vid_date != date:
                    continue
            if search_lower:
                haystack = f"{f} {title} {cam_name} {vid_group_name or ''}".lower()
                if search_lower not in haystack:
                    continue

            thumb = ensure_thumbnail(f)
            videos.append(
                {
                    "filename": f,
                    "title": title,
                    "camera": cam_name,
                    "created_at": created_ts,
                    "size_mb": round(size_mb, 2),
                    "group_id": vid_group_id,
                    "group_name": vid_group_name,
                    "banner_applied": meta.get("banner"),
                    "video_url": f"{base_url}/content/video/{f}",
                    "thumbnail_url": f"{base_url}/content/thumb/{thumb}",
                }
            )
        except Exception:
            continue

    videos.sort(key=lambda x: x["created_at"], reverse=True)
    return videos


@app.patch("/api/video/{filename}")
async def update_video(filename: str, payload: VideoUpdateRequest):
    video_path = _safe_video_path(filename)
    if not os.path.exists(video_path):
        raise HTTPException(status_code=404, detail="Vídeo não encontrado")

    store = _load_store()
    meta = store["videos"].setdefault(filename, {})

    if payload.title is not None:
        meta["title"] = payload.title.strip()

    if payload.group_id is not None:
        if payload.group_id == "":
            meta["group_id"] = None
        else:
            if payload.group_id not in store["groups"]:
                raise HTTPException(status_code=404, detail="Grupo não encontrado")
            meta["group_id"] = payload.group_id

    _save_store(store)
    await manager.broadcast("update_list")
    return {"status": "ok", "filename": filename, "meta": meta}


@app.delete("/api/video/{filename}")
async def delete_video(filename: str):
    video_path = _safe_video_path(filename)
    thumb_path = os.path.join(THUMB_DIR, ensure_thumbnail(os.path.basename(filename)))

    deleted = False
    if os.path.exists(video_path):
        try:
            os.remove(video_path)
            deleted = True
        except Exception as e:
            raise HTTPException(500, f"Erro ao apagar vídeo: {e}")

    if os.path.exists(thumb_path):
        try:
            os.remove(thumb_path)
        except Exception:
            pass

    if deleted:
        store = _load_store()
        if filename in store["videos"]:
            del store["videos"][filename]
            _save_store(store)
        await manager.broadcast("update_list")
        return {"status": "deleted"}

    raise HTTPException(status_code=404, detail="Vídeo não encontrado")


@app.post("/api/video/{filename}/banner")
async def apply_banner_to_video(
    filename: str, payload: ApplyBannerRequest, background_tasks: BackgroundTasks
):
    video_path = _safe_video_path(filename)
    if not os.path.exists(video_path):
        raise HTTPException(status_code=404, detail="Vídeo não encontrado")

    banner_path = _resolve_banner_path(payload.banner_name)
    if not banner_path:
        raise HTTPException(status_code=404, detail="Banner não encontrado")

    loop = asyncio.get_running_loop()
    background_tasks.add_task(
        _process_banner_task,
        filename,
        payload.banner_name,
        banner_path,
        payload.position,
        payload.banner_width,
        payload.include_music,
        loop,
    )
    return {"status": "processing", "filename": filename, "banner": payload.banner_name}


# ------------------------------------------------------------------------------
# Banners
# ------------------------------------------------------------------------------

@app.get("/api/banners")
async def list_banners(request: Request):
    base_url = str(request.base_url).rstrip("/")
    banners = []
    for f in sorted(os.listdir(BANNERS_DIR)):
        if f.lower().endswith((".png", ".jpg", ".jpeg", ".webp")):
            banners.append({"name": f, "url": f"{base_url}/api/banners/{f}"})

    default_banner = os.path.join(ASSETS_DIR, "banner.png")
    if os.path.exists(default_banner) and not any(b["name"] == "banner.png" for b in banners):
        banners.insert(0, {"name": "banner.png", "url": f"{base_url}/api/banners/banner.png"})

    return banners


@app.post("/api/banners")
async def upload_banner(file: UploadFile = File(...)):
    ext = os.path.splitext(file.filename or "banner.png")[1].lower()
    if ext not in (".png", ".jpg", ".jpeg", ".webp"):
        raise HTTPException(400, "Formato inválido. Use PNG, JPG ou WEBP.")

    safe_name = os.path.basename(file.filename or f"banner_{int(time.time())}{ext}")
    dest = os.path.join(BANNERS_DIR, safe_name)
    with open(dest, "wb") as buf:
        shutil.copyfileobj(file.file, buf)

    return {"status": "ok", "name": safe_name}


@app.get("/api/banners/{name}")
async def get_banner(name: str):
    path = _resolve_banner_path(name)
    if not path:
        raise HTTPException(404, "Banner não encontrado")
    return FileResponse(path)


@app.delete("/api/banners/{name}")
async def delete_banner(name: str):
    safe_name = os.path.basename(name)
    path = os.path.join(BANNERS_DIR, safe_name)
    if os.path.exists(path):
        os.remove(path)
        return {"status": "deleted"}
    raise HTTPException(404, "Banner não encontrado")


# ------------------------------------------------------------------------------
# Grupos (Horas Contratadas)
# ------------------------------------------------------------------------------

@app.get("/api/groups", response_model=List[GroupModel])
async def list_groups():
    store = _load_store()
    if _auto_assign_ungrouped_videos(store):
        _save_store(store)
    groups = store.get("groups", {})
    videos_meta = store.get("videos", {})

    counts: Dict[str, int] = {}
    for fname, meta in videos_meta.items():
        gid = meta.get("group_id")
        if gid and os.path.exists(_safe_video_path(fname)):
            counts[gid] = counts.get(gid, 0) + 1

    result = []
    for gid, g in groups.items():
        result.append(
            {
                "id": gid,
                "name": g["name"],
                "date": g.get("date"),
                "start_time": g.get("start_time"),
                "end_time": g.get("end_time"),
                "notes": g.get("notes", ""),
                "created_at": g.get("created_at", 0.0),
                "video_count": counts.get(gid, 0),
            }
        )

    result.sort(key=lambda x: x["created_at"], reverse=True)
    return result


@app.post("/api/groups", response_model=GroupModel)
async def create_group(payload: GroupCreateRequest):
    store = _load_store()
    gid = uuid.uuid4().hex[:8]
    now = time.time()
    group = {
        "id": gid,
        "name": payload.name.strip(),
        "date": payload.date,
        "start_time": payload.start_time,
        "end_time": payload.end_time,
        "notes": payload.notes or "",
        "created_at": now,
    }
    store["groups"][gid] = group
    _save_store(store)
    await manager.broadcast("update_list")
    return {**group, "video_count": 0}


@app.patch("/api/groups/{group_id}")
async def update_group(group_id: str, payload: GroupUpdateRequest):
    store = _load_store()
    group = store["groups"].get(group_id)
    if not group:
        raise HTTPException(404, "Grupo não encontrado")

    if payload.name is not None:
        group["name"] = payload.name.strip()
    if payload.date is not None:
        group["date"] = payload.date
    if payload.start_time is not None:
        group["start_time"] = payload.start_time
    if payload.end_time is not None:
        group["end_time"] = payload.end_time
    if payload.notes is not None:
        group["notes"] = payload.notes

    _save_store(store)
    await manager.broadcast("update_list")
    return {"status": "ok", "group": group}


@app.delete("/api/groups/{group_id}")
async def delete_group(group_id: str):
    store = _load_store()
    if group_id not in store["groups"]:
        raise HTTPException(404, "Grupo não encontrado")

    del store["groups"][group_id]
    for meta in store["videos"].values():
        if meta.get("group_id") == group_id:
            meta["group_id"] = None

    _save_store(store)
    await manager.broadcast("update_list")
    return {"status": "deleted"}


@app.post("/api/groups/{group_id}/assign")
async def assign_videos_to_group(group_id: str, payload: GroupAssignRequest):
    store = _load_store()
    if group_id not in store["groups"]:
        raise HTTPException(404, "Grupo não encontrado")

    assigned = 0
    for fname in payload.filenames:
        if os.path.exists(_safe_video_path(fname)):
            meta = store["videos"].setdefault(fname, {})
            meta["group_id"] = group_id
            assigned += 1

    _save_store(store)
    await manager.broadcast("update_list")
    return {"status": "ok", "assigned": assigned}


@app.post("/api/groups/{group_id}/auto-match")
async def auto_match_group(group_id: str):
    """Associa automaticamente vídeos gravados dentro da data e hora contratada do grupo."""
    store = _load_store()
    group = store["groups"].get(group_id)
    if not group:
        raise HTTPException(404, "Grupo não encontrado")

    window = _parse_group_window(group)
    if not window:
        raise HTTPException(400, "Defina data (YYYY-MM-DD), hora inicial e final (HH:MM) no grupo.")
    start_ts, end_ts = window

    matched = 0
    for f in os.listdir(VIDEO_DIR):
        if not (f.endswith(".mp4") or f.endswith(".webm")):
            continue
        created_ts, _ = parse_video_info(f, os.path.join(VIDEO_DIR, f))
        if start_ts <= created_ts <= end_ts:
            meta = store["videos"].setdefault(f, {})
            meta["group_id"] = group_id
            matched += 1

    _save_store(store)
    await manager.broadcast("update_list")
    return {"status": "ok", "matched": matched}


@app.post("/api/config/upload")
async def upload_asset(type: str, file: UploadFile = File(...)):
    """Type: 'music' ou 'banner'"""
    if type == "music":
        filename = "music.mp3"
    elif type == "banner":
        filename = "banner.png"
    else:
        raise HTTPException(400, "Tipo inválido")

    file_path = os.path.join(ASSETS_DIR, filename)
    with open(file_path, "wb") as buffer:
        shutil.copyfileobj(file.file, buffer)

    return {"status": "ok", "file": filename}


@app.get("/content/video/{filename}")
async def get_video(
    filename: str,
    range: str = Header(None),
    download: bool = Query(False),
):
    path = _safe_video_path(filename)
    if not os.path.exists(path):
        raise HTTPException(404, "Vídeo não encontrado")

    if download:
        return FileResponse(path, media_type="video/mp4", filename=filename)

    file_size = os.path.getsize(path)
    start = 0
    end = file_size - 1

    if range:
        try:
            start = int(range.replace("bytes=", "").split("-")[0])
        except Exception:
            start = 0

    chunk_limit = start + CHUNK_SIZE
    if chunk_limit < end:
        end = chunk_limit

    content_length = end - start + 1

    def iterfile():
        with open(path, "rb") as f:
            f.seek(start)
            yield f.read(content_length)

    headers = {
        "Content-Range": f"bytes {start}-{end}/{file_size}",
        "Accept-Ranges": "bytes",
        "Content-Length": str(content_length),
        "Content-Type": "video/mp4",
    }
    return StreamingResponse(
        iterfile(), status_code=206, headers=headers, media_type="video/mp4"
    )


@app.get("/content/thumb/{filename}")
async def get_thumb(filename: str):
    path = os.path.join(THUMB_DIR, os.path.basename(filename))
    if os.path.exists(path):
        return FileResponse(path)
    raise HTTPException(404, "Thumbnail não encontrada")


@app.on_event("startup")
async def startup_event():
    clean_old_videos()

    async def watch_folder():
        def _snapshot():
            try:
                return {
                    f
                    for f in os.listdir(VIDEO_DIR)
                    if (f.endswith(".mp4") or f.endswith(".webm"))
                    and not f.endswith("_tmp.mp4")
                }
            except Exception:
                return set()

        last_files = _snapshot()

        while True:
            await asyncio.sleep(2)
            current_files = _snapshot()
            if current_files != last_files:
                last_files = current_files
                await asyncio.sleep(0.5)
                await manager.broadcast("update_list")

    asyncio.create_task(watch_folder())


if __name__ == "__main__":
    uvicorn.run(app, host=HOST, port=PORT)
