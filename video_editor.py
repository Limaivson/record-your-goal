import json
import os
import shutil
import subprocess


class VideoEditor:
    def __init__(self, ffmpeg_path=None):
        self.ffmpeg = ffmpeg_path or shutil.which("ffmpeg") or "ffmpeg"
        self.ffprobe = shutil.which("ffprobe") or "ffprobe"
        if ffmpeg_path and os.path.exists(str(ffmpeg_path).replace("ffmpeg.exe", "ffprobe.exe")):
            self.ffprobe = str(ffmpeg_path).replace("ffmpeg.exe", "ffprobe.exe")

    def get_duration(self, video_path):
        """Descobre a duração do vídeo em segundos."""
        try:
            cmd = [
                self.ffprobe,
                "-v", "error",
                "-show_entries", "format=duration",
                "-of", "json",
                video_path,
            ]
            result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            data = json.loads(result.stdout)
            return float(data["format"]["duration"])
        except Exception as e:
            print(f"⚠ Erro ao ler duração: {e}")
            return None

    @staticmethod
    def _overlay_coords(position: str) -> str:
        positions = {
            "bottom": "(main_w-overlay_w)/2:main_h-overlay_h-16",
            "top": "(main_w-overlay_w)/2:16",
            "top_left": "16:16",
            "top_right": "main_w-overlay_w-16:16",
            "bottom_left": "16:main_h-overlay_h-16",
            "bottom_right": "main_w-overlay_w-16:main_h-overlay_h-16",
            "center": "(main_w-overlay_w)/2:(main_h-overlay_h)/2",
        }
        return positions.get(position, positions["bottom"])

    def processar_video(
        self,
        input_video,
        output_video,
        overlay_img=None,
        music_audio=None,
        position: str = "bottom",
        banner_width: int = 420,
    ) -> bool:
        if not shutil.which(self.ffmpeg) and not (
            os.path.exists(self.ffmpeg) and os.access(self.ffmpeg, os.X_OK)
        ):
            print("⚠ FFmpeg não encontrado! Salvando cópia.")
            shutil.copy(input_video, output_video)
            return False

        duration = self.get_duration(input_video)

        cmd = [self.ffmpeg, "-y", "-i", input_video]
        filter_complex = ""
        inputs_count = 1

        map_v = "0:v"
        map_a = None

        if overlay_img and os.path.exists(overlay_img):
            cmd.extend(["-i", overlay_img])
            coords = self._overlay_coords(position)
            filter_complex += (
                f"[{inputs_count}:v]scale={banner_width}:-1[wm];"
                f"[0:v][wm]overlay={coords}[v];"
            )
            map_v = "[v]"
            inputs_count += 1

        if music_audio and os.path.exists(music_audio):
            cmd.extend(["-i", music_audio])
            filter_complex += f"[{inputs_count}:a]aloop=loop=-1:size=2e+9,volume=0.3[a];"
            map_a = "[a]"
            inputs_count += 1

        if filter_complex:
            cmd.extend(["-filter_complex", filter_complex.rstrip(";")])

        cmd.extend(["-map", map_v])
        if map_a:
            cmd.extend(["-map", map_a, "-c:a", "aac"])

        if duration:
            cmd.extend(["-t", str(duration)])

        cmd.extend([
            "-c:v", "libx264",
            "-preset", "ultrafast",
            "-pix_fmt", "yuv420p",
            "-movflags", "+faststart",
            output_video,
        ])

        print(f"🎬 Processando ({duration}s)...")
        try:
            subprocess.run(
                cmd,
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                timeout=120,
            )

            if os.path.exists(output_video) and os.path.getsize(output_video) > 0:
                print("✅ Edição concluída!")
                return True
            raise RuntimeError("Arquivo de saída vazio")
        except subprocess.TimeoutExpired:
            print("⏰ Tempo limite excedido no FFmpeg!")
            return False
        except Exception as e:
            print(f"❌ Falha na edição: {e}")
            return False
