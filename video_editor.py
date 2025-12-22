import os
import subprocess
import shutil
import json

class VideoEditor:
    def __init__(self, ffmpeg_path=None):
        self.ffmpeg = ffmpeg_path or shutil.which("ffmpeg") or "ffmpeg"
        
        # Tenta achar o ffprobe (irmão do ffmpeg para ler dados)
        self.ffprobe = shutil.which("ffprobe") or "ffprobe"
        if os.path.exists(str(ffmpeg_path).replace("ffmpeg.exe", "ffprobe.exe")):
             self.ffprobe = str(ffmpeg_path).replace("ffmpeg.exe", "ffprobe.exe")

    def get_duration(self, video_path):
        """Descobre a duração do vídeo em segundos"""
        try:
            cmd = [
                self.ffprobe, 
                "-v", "error", 
                "-show_entries", "format=duration", 
                "-of", "json", 
                video_path
            ]
            result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            data = json.loads(result.stdout)
            return float(data['format']['duration'])
        except Exception as e:
            print(f"⚠ Erro ao ler duração: {e}")
            return None

    def processar_video(self, input_video, output_video, overlay_img=None, music_audio=None):
        if not shutil.which(self.ffmpeg) and not (os.path.exists(self.ffmpeg) and os.access(self.ffmpeg, os.X_OK)):
             print(f"⚠ FFmpeg não encontrado! Salvando cópia.")
             shutil.copy(input_video, output_video)
             return

        # 1. Descobre a duração exata para limitar o processamento
        duration = self.get_duration(input_video)
        
        cmd = [self.ffmpeg, "-y", "-i", input_video]
        filter_complex = ""
        inputs_count = 1
        
        map_v = "0:v"
        map_a = None 

        # 2. Adiciona Patrocínio
        if overlay_img and os.path.exists(overlay_img):
            cmd.extend(["-i", overlay_img])
            filter_complex += f"[{inputs_count}:v]scale=500:-1[wm];[0:v][wm]overlay=(main_w-overlay_w)/2:main_h-overlay_h-10[v];"
            map_v = "[v]"
            inputs_count += 1

        # 3. Adiciona Música
        if music_audio and os.path.exists(music_audio):
            cmd.extend(["-i", music_audio])
            # Loop infinito na música
            filter_complex += f"[{inputs_count}:a]aloop=loop=-1:size=2e+9,volume=0.3[a];"
            map_a = "[a]" 
            inputs_count += 1

        if filter_complex:
            cmd.extend(["-filter_complex", filter_complex.rstrip(";")])
        
        cmd.extend(["-map", map_v])
        if map_a: cmd.extend(["-map", map_a, "-c:a", "aac"]) 
        
        # --- CORREÇÃO DE TRAVAMENTO ---
        # Se conseguimos ler a duração, forçamos o ffmpeg a parar nela (-t)
        if duration:
            cmd.extend(["-t", str(duration)])
        
        cmd.extend([
            "-c:v", "libx264", "-preset", "ultrafast", 
            "-pix_fmt", "yuv420p", 
            "-movflags", "+faststart", # Ajuda no streaming
            output_video
        ])

        print(f"🎬 Processando ({duration}s)...")
        try:
            # Timeout de 60 segundos para não travar eternamente
            subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=60)
            
            if os.path.exists(output_video) and os.path.getsize(output_video) > 0:
                print("✅ Edição concluída!")
            else:
                raise Exception("Arquivo vazio")
                
        except subprocess.TimeoutExpired:
            print("⏰ Tempo limite excedido no FFmpeg!")
            shutil.copy(input_video, output_video)
        except Exception as e:
            print(f"❌ Falha: {e}")
            shutil.copy(input_video, output_video)