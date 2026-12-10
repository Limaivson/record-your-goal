import os
import time
import shutil
from datetime import datetime
from fastapi import FastAPI, Query, Request, HTTPException, UploadFile, File, WebSocket, WebSocketDisconnect, Header 
from fastapi.responses import StreamingResponse, FileResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import List
import uvicorn
import asyncio


from config_loader import load_config

_cfg = load_config()
_rec_cfg = _cfg["recording"]
_srv_cfg = _cfg["server"]

VIDEO_DIR = _rec_cfg["output_dir"]
THUMB_DIR = _rec_cfg["thumbnails_dir"]
ASSETS_DIR = _rec_cfg["assets_dir"]
RETENTION_DAYS = int(_rec_cfg["retention_days"])
CHUNK_SIZE = int(_srv_cfg["chunk_size_kb"]) * 1024
HOST = _srv_cfg["host"]
PORT = int(_srv_cfg["port"])

for d in [VIDEO_DIR, THUMB_DIR, ASSETS_DIR]:
    os.makedirs(d, exist_ok=True)

app = FastAPI(title="Record your goal API")

app.add_middleware(
    CORSMiddleware, allow_origins=["*"], allow_credentials=True, allow_methods=["*"], allow_headers=["*"],
)

class ConnectionManager:
    def __init__(self):
        self.active_connections: List[WebSocket] = []
    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        self.active_connections.append(websocket)
    def disconnect(self, websocket: WebSocket):
        self.active_connections.remove(websocket)
    async def broadcast(self, message: str):
        for connection in self.active_connections:
            try: await connection.send_text(message)
            except: pass

manager = ConnectionManager()

class VideoModel(BaseModel):
    filename: str
    created_at: float
    size_mb: float
    video_url: str
    thumbnail_url: str

def clean_old_videos():
    print("🧹 Verificando vídeos antigos para limpeza...")
    now = time.time()
    cutoff = RETENTION_DAYS * 86400
    
    count = 0
    try:
        for f in os.listdir(VIDEO_DIR):
            full_path = os.path.join(VIDEO_DIR, f)
            if os.path.isfile(full_path):
                if os.stat(full_path).st_mtime < (now - cutoff):
                    try:
                        os.remove(full_path)
                        thumb = os.path.join(THUMB_DIR, f.replace(".mp4", ".jpg").replace(".webm", ".jpg"))
                        if os.path.exists(thumb): os.remove(thumb)
                        count += 1
                    except Exception as e:
                        print(f"Erro ao apagar {f}: {e}")
    except Exception as e:
        print(f"Erro na limpeza: {e}")

    if count > 0:
        print(f"🗑 {count} vídeos antigos apagados.")

def get_date_from_filename(filename, full_path):
    try:
        name_clean = os.path.splitext(filename)[0]
        if name_clean.startswith("replay_"):
            date_part = name_clean.replace("replay_", "")
            for fmt in ["%Y%m%d_%H%M%S", "%Y-%m-%d_%H-%M-%S"]:
                try:
                    dt = datetime.strptime(date_part, fmt)
                    return dt.timestamp()
                except: continue
    except: pass
    
    try: return os.path.getmtime(full_path)
    except: return 0.0

def ensure_thumbnail(video_name):
    return video_name.replace(".mp4", ".jpg").replace(".webm", ".jpg")


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await manager.connect(websocket)
    try:
        await websocket.send_text("connected")
        while True: await asyncio.sleep(10)
    except: manager.disconnect(websocket)

@app.get("/api/videos", response_model=List[VideoModel])
async def list_videos(request: Request):
    videos = []
    base_url = str(request.base_url).rstrip("/")
    try:
        files = os.listdir(VIDEO_DIR)
    except: return []

    for f in files:
        if f.endswith(".mp4") or f.endswith(".webm"):
            full_path = os.path.join(VIDEO_DIR, f)
            try:
                size_mb = os.path.getsize(full_path) / (1024 * 1024)
                real_date = get_date_from_filename(f, full_path)
                
                thumb = ensure_thumbnail(f)
                
                videos.append({
                    "filename": f,
                    "created_at": real_date,
                    "size_mb": round(size_mb, 2),
                    "video_url": f"{base_url}/content/video/{f}",
                    "thumbnail_url": f"{base_url}/content/thumb/{thumb}"
                })
            except: continue
    
    videos.sort(key=lambda x: x['created_at'], reverse=True)
    return videos

@app.delete("/api/video/{filename}")
async def delete_video(filename: str):
    video_path = os.path.join(VIDEO_DIR, filename)
    thumb_name = filename.replace(".mp4", ".jpg").replace(".webm", ".jpg")
    thumb_path = os.path.join(THUMB_DIR, thumb_name)
    
    deleted = False
    if os.path.exists(video_path):
        try:
            os.remove(video_path)
            deleted = True
        except Exception as e:
            raise HTTPException(500, f"Erro ao apagar vídeo: {e}")
            
    if os.path.exists(thumb_path):
        try: os.remove(thumb_path)
        except: pass
        
    if deleted:
        await manager.broadcast("update_list")
        return {"status": "deleted"}
        
    raise HTTPException(status_code=404, detail="Vídeo não encontrado")

@app.post("/api/config/upload")
async def upload_asset(type: str, file: UploadFile = File(...)):
    """
    Type: 'music' ou 'banner'
    """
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
    download: bool = Query(False)
):
    path = os.path.join(VIDEO_DIR, filename)
    if not os.path.exists(path): return HTTPException(404)
    
    if download:
        return FileResponse(
            path, 
            media_type="video/mp4", 
            filename=filename
        )
    # ---------------------------------------

    file_size = os.path.getsize(path)
    start = 0
    end = file_size - 1
    
    if range:
        try: start = int(range.replace("bytes=", "").split("-")[0])
        except: start = 0
    
    chunk_limit = start + CHUNK_SIZE
    if chunk_limit < end: end = chunk_limit
    
    content_length = end - start + 1
    
    def iterfile():
        with open(path, "rb") as f:
            f.seek(start)
            yield f.read(content_length)
            
    headers = {
        "Content-Range": f"bytes {start}-{end}/{file_size}", 
        "Accept-Ranges": "bytes", 
        "Content-Length": str(content_length), 
        "Content-Type": "video/mp4"
    }
    return StreamingResponse(iterfile(), status_code=206, headers=headers, media_type="video/mp4")

@app.get("/content/thumb/{filename}")
async def get_thumb(filename: str):
    path = os.path.join(THUMB_DIR, filename)
    if os.path.exists(path): return FileResponse(path)
    return HTTPException(404)

@app.on_event("startup")
async def startup_event():
    clean_old_videos()
    
    async def watch_folder():
        try:
            last_count = len(os.listdir(VIDEO_DIR))
        except:
            last_count = 0
            
        while True:
            await asyncio.sleep(2)
            try:
                current_files = os.listdir(VIDEO_DIR)
                current = len(current_files)
                if current != last_count:
                    last_count = current
                    await manager.broadcast("update_list")
            except: pass
    asyncio.create_task(watch_folder())

if __name__ == "__main__":
    uvicorn.run(app, host=HOST, port=PORT)