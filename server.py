import os
from fastapi import FastAPI, Request, HTTPException, Header
from fastapi.responses import StreamingResponse, FileResponse
from fastapi.middleware.cors import CORSMiddleware
from typing import List
import uvicorn
from video_model import VideoModel
from utils import ensure_thumbnail, get_creation_time, handle_exception

app = FastAPI(title="Record your goal")

video_DIR = 'lances'
thumb_DIR = 'thumbnails'
chunk_size = 1024 * 1024
port = 8000

os.makedirs(video_DIR, exist_ok=True)
os.makedirs(thumb_DIR, exist_ok=True)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.get("/api/videos", response_model=List[VideoModel])
async def list_videos(request: Request):
    """Lista todos os vídeos disponíveis com metadados completos"""
    videos = []
    
    try:
        files = sorted(os.listdir(video_DIR), key=lambda x: os.path.getmtime(os.path.join(video_DIR, x)), reverse=True)
    except FileNotFoundError:
        return []

    base_url = str(request.base_url).rstrip("/")

    for f in files:
        if f.endswith(".mp4"):
            full_path = os.path.join(video_DIR, f)
            
            thumb_filename = ensure_thumbnail(f, video_DIR, thumb_DIR)
            
            try:
                size_mb = os.path.getsize(full_path) / (1024 * 1024)
            except OSError:
                size_mb = 0

            videos.append({
                "filename": f,
                "created_at": get_creation_time(full_path),
                "size_mb": round(size_mb, 2),
                "video_url": f"{base_url}/content/video/{f}",
                "thumbnail_url": f"{base_url}/content/thumb/{thumb_filename}"
            })
            
    return videos

@app.get("/content/video/{filename}")
async def get_video(filename: str, range: str = Header(None)):
    path = os.path.join(video_DIR, filename)
    
    if not os.path.exists(path):
        raise HTTPException(status_code=404, detail="Vídeo não encontrado")

    file_size = os.path.getsize(path)
    
    start = 0
    end = file_size - 1
    
    if range:
        try:
            start_str = range.replace("bytes=", "").split("-")[0]
            start = int(start_str) if start_str else 0
        except ValueError:
            start = 0

    chunk_limit = start + chunk_size
    if chunk_limit < end:
        end = chunk_limit

    content_length = end - start + 1

    def file_iterator(start_byte, length):
        with open(path, "rb") as f:
            f.seek(start_byte)
            yield f.read(length)

    headers = {
        "Content-Range": f"bytes {start}-{end}/{file_size}",
        "Accept-Ranges": "bytes",
        "Content-Length": str(content_length),
        "Content-Type": "video/mp4",
    }

    return StreamingResponse(
        file_iterator(start, content_length),
        status_code=206,
        headers=headers,
        media_type="video/mp4"
    )

@app.get("/content/thumb/{filename}")
async def get_thumb(filename: str):
    path = os.path.join(thumb_DIR, filename)
    if os.path.exists(path):
        return FileResponse(path, media_type="image/jpeg")
    raise HTTPException(status_code=404, detail="Thumbnail não encontrada")

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=port)
