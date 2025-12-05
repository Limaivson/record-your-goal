from pydantic import BaseModel

class VideoModel(BaseModel):
    filename: str
    created_at: str
    size_mb: float
    video_url: str
    thumbnail_url: str