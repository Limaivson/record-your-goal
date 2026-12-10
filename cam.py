import glob
import logging
import math
import os
import shutil
import subprocess
import threading
import time
from typing import Any, Dict, List, Optional
from urllib.parse import quote


class Cam:
    """Gerencia a captura contínua de uma câmera RTSP usando ring buffer via FFmpeg."""

    def __init__(self, cam_config: Dict[str, Any], recording_config: Dict[str, Any]):
        self.id: int = int(cam_config["id"])
        self.name: str = cam_config.get("name", f"CAM{self.id}")
        self.ip: str = cam_config["ip"]
        self.port: int = int(cam_config.get("port", 554))
        self.user: str = cam_config.get("user", "")
        self.password: str = cam_config.get("password", "")
        self.stream_path: str = cam_config.get("stream_path", "Stream/Channels/101").lstrip("/")
        self.width: int = int(cam_config.get("width", 1280))
        self.height: int = int(cam_config.get("height", 720))
        self.fps: int = int(cam_config.get("fps", 30))
        self.rtsp_transport: str = cam_config.get("rtsp_transport", "tcp")
        self.capture_mode: str = cam_config.get("capture_mode", "copy")

        self.ffmpeg: str = recording_config.get("ffmpeg_path", "ffmpeg")
        self.duration_seconds: int = int(recording_config.get("duration_seconds", 60))
        self.segment_duration: int = max(1, int(recording_config.get("segment_duration", 2)))
        self.resize_during_save: bool = bool(recording_config.get("resize_during_save", False))

        base_buffer = recording_config["buffer_dir"]
        self.buffer_dir: str = os.path.join(base_buffer, f"cam_{self.id}")
        self.needed_segments: int = max(1, math.ceil(self.duration_seconds / self.segment_duration))
        # Margem extra para evitar sobrescrita durante a concatenação
        self.wrap_count: int = self.needed_segments + 3

        self._stop_event = threading.Event()
        self._proc: Optional[subprocess.Popen] = None
        self._monitor_thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()

    @property
    def rtsp_url(self) -> str:
        if self.user:
            user_enc = quote(str(self.user), safe="")
            pass_enc = quote(str(self.password), safe="")
            auth = f"{user_enc}:{pass_enc}@"
        else:
            auth = ""
        return f"rtsp://{auth}{self.ip}:{self.port}/{self.stream_path}"

    def _clear_buffer_dir(self) -> None:
        os.makedirs(self.buffer_dir, exist_ok=True)
        for f in glob.glob(os.path.join(self.buffer_dir, "seg_*.ts")):
            try:
                os.remove(f)
            except OSError:
                pass

    def _build_ffmpeg_cmd(self) -> List[str]:
        segment_pattern = os.path.join(self.buffer_dir, "seg_%03d.ts")
        cmd = [
            self.ffmpeg,
            "-hide_banner",
            "-loglevel", "warning",
            "-rtsp_transport", self.rtsp_transport,
            "-i", self.rtsp_url,
            "-an",  # Sem áudio da câmera (música pode ser adicionada na edição)
        ]

        if self.capture_mode == "transcode":
            gop = max(1, self.fps * self.segment_duration)
            cmd.extend([
                "-vf", f"scale={self.width}:{self.height}",
                "-c:v", "libx264",
                "-preset", "ultrafast",
                "-tune", "zerolatency",
                "-g", str(gop),
                "-keyint_min", str(gop),
            ])
        else:
            cmd.extend(["-c:v", "copy"])

        cmd.extend([
            "-f", "segment",
            "-segment_time", str(self.segment_duration),
            "-segment_wrap", str(self.wrap_count),
            "-reset_timestamps", "1",
            "-segment_format", "mpegts",
            segment_pattern,
        ])
        return cmd

    def connect(self) -> None:
        if not shutil.which(self.ffmpeg) and not os.path.exists(self.ffmpeg):
            raise RuntimeError(f"FFmpeg não encontrado em '{self.ffmpeg}'.")

        self._stop_event.clear()
        self._clear_buffer_dir()
        self._monitor_thread = threading.Thread(
            target=self._run_loop, daemon=True, name=f"cam-{self.id}-ffmpeg"
        )
        self._monitor_thread.start()
        logging.info(
            f"📸 [{self.name}] Ring buffer iniciado ({self.duration_seconds}s em {self.buffer_dir}, modo={self.capture_mode})"
        )

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            cmd = self._build_ffmpeg_cmd()
            try:
                with self._lock:
                    if self._stop_event.is_set():
                        break
                    self._proc = subprocess.Popen(
                        cmd,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.PIPE,
                        text=True,
                    )

                _, stderr_out = self._proc.communicate()
                if not self._stop_event.is_set():
                    err_msg = (stderr_out or "").strip().splitlines()
                    last_err = err_msg[-1] if err_msg else "sem detalhes"
                    logging.warning(
                        f"⚠ [{self.name}] Stream RTSP caiu ({last_err}). Reconectando em 2s..."
                    )
                    time.sleep(2)
            except Exception as e:
                if not self._stop_event.is_set():
                    logging.error(f"❌ [{self.name}] Erro ao iniciar FFmpeg: {e}")
                    time.sleep(2)

    def get_recent_segments(self) -> List[str]:
        """Retorna os últimos segmentos .ts ordenados cronologicamente."""
        files = glob.glob(os.path.join(self.buffer_dir, "seg_*.ts"))
        valid_files = []
        for f in files:
            try:
                stat = os.stat(f)
                if stat.st_size > 0:
                    valid_files.append((stat.st_mtime, f))
            except OSError:
                continue

        valid_files.sort(key=lambda item: item[0])
        selected = [f for _, f in valid_files[-self.needed_segments:]]
        return selected

    def save_clip(self, output_path: str, thumb_path: Optional[str] = None) -> bool:
        """Concatena os últimos segmentos em MP4 e gera thumbnail sem carregar vídeo na RAM."""
        segments = self.get_recent_segments()
        if not segments:
            logging.warning(f"⚠ [{self.name}] Nenhum segmento disponível para salvar.")
            return False

        concat_list_path = os.path.join(
            self.buffer_dir, f"concat_{self.id}_{int(time.time() * 1000)}.txt"
        )
        try:
            with open(concat_list_path, "w", encoding="utf-8") as f:
                for seg in segments:
                    safe_path = os.path.abspath(seg).replace("\\", "/").replace("'", "'\\''")
                    f.write(f"file '{safe_path}'\n")

            cmd = [
                self.ffmpeg,
                "-y",
                "-hide_banner",
                "-loglevel", "error",
                "-f", "concat",
                "-safe", "0",
                "-i", concat_list_path,
            ]

            if self.resize_during_save:
                cmd.extend([
                    "-vf", f"scale={self.width}:{self.height}",
                    "-c:v", "libx264",
                    "-preset", "ultrafast",
                    "-pix_fmt", "yuv420p",
                ])
            else:
                cmd.extend(["-c", "copy", "-bsf:a", "aac_adtstoasc"])

            cmd.extend(["-movflags", "+faststart", output_path])

            result = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
            if result.returncode != 0 or not os.path.exists(output_path) or os.path.getsize(output_path) == 0:
                # Fallback sem bsf:a caso não haja stream de áudio ou formato diferente
                if not self.resize_during_save:
                    fallback_cmd = [
                        self.ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                        "-f", "concat", "-safe", "0", "-i", concat_list_path,
                        "-c:v", "copy", "-an", "-movflags", "+faststart", output_path,
                    ]
                    fallback_res = subprocess.run(
                        fallback_cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True
                    )
                    if fallback_res.returncode != 0:
                        logging.error(f"❌ [{self.name}] Erro ao concatenar vídeo: {fallback_res.stderr}")
                        return False
                else:
                    logging.error(f"❌ [{self.name}] Erro ao salvar vídeo: {result.stderr}")
                    return False

            if thumb_path:
                self._generate_thumbnail(output_path, thumb_path)

            return True
        finally:
            if os.path.exists(concat_list_path):
                try:
                    os.remove(concat_list_path)
                except OSError:
                    pass

    def _generate_thumbnail(self, video_path: str, thumb_path: str) -> None:
        cmd = [
            self.ffmpeg,
            "-y",
            "-hide_banner",
            "-loglevel", "error",
            "-sseof", "-1",
            "-i", video_path,
            "-vframes", "1",
            "-vf", "scale=320:-1",
            thumb_path,
        ]
        res = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        if res.returncode != 0:
            # Tenta primeiro frame se vídeo for muito curto
            cmd_first = [
                self.ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                "-i", video_path, "-vframes", "1", "-vf", "scale=320:-1", thumb_path,
            ]
            subprocess.run(cmd_first, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def stop(self) -> None:
        self._stop_event.set()
        with self._lock:
            if self._proc and self._proc.poll() is None:
                self._proc.terminate()
                try:
                    self._proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    self._proc.kill()
        logging.info(f"🛑 [{self.name}] Captura encerrada.")
