import os
from datetime import datetime
import cv2

def get_creation_time(file_path):
    time_stamp = os.path.getmtime(file_path)
    return datetime.fromtimestamp(time_stamp).strftime('%d/%m/%Y %H:%M')

def ensure_thumbnail(video_name: str, video_dir: str, thumb_dir: str):
    video_path = os.path.join(video_dir, video_name)
    thumb_name = video_name.replace(".mp4", ".jpg")
    thumb_path = os.path.join(thumb_dir, thumb_name)

    if not os.path.exists(thumb_path):
        cap = cv2.VideoCapture(video_path)
        success, frame = cap.read()
        if success:
            height, width = frame.shape[:2]
            ratio = 320 / float(width)
            dim = (320, int(height * ratio))
            resized = cv2.resize(frame, dim, interpolation=cv2.INTER_AREA)
            cv2.imwrite(thumb_path, resized)
        cap.release()
    
    return thumb_name

def handle_exception(loop, context):
    msg = context.get("exception", context.get("message"))
    if "WinError 10054" in str(msg) or isinstance(msg, ConnectionResetError):
        return 
    loop.default_exception_handler(context)