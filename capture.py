import cv2
import time
import os
import threading
import logging
import gc # Garbage Collector para limpar memória
from collections import deque
from datetime import datetime
from cam import Cam 
from video_editor import VideoEditor 

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s', datefmt='%H:%M:%S')

class CaptureSystem:
    def __init__(self, segundos=30, fps=30, pasta="lances"):
        self.fps = fps
        self.buffer_len = segundos * fps
        self.pasta_destino = pasta
        
        self.buffer_lock = threading.Lock()
        self.buffer = deque(maxlen=self.buffer_len)
        self.stop_event = threading.Event()
        self.camera_1 = Cam()
        self.camera_2 = Cam()
        self.frame_delay = 1.0 / self.fps

        os.makedirs(self.pasta_destino, exist_ok=True)
        os.makedirs("thumbnails", exist_ok=True)
        os.makedirs("assets", exist_ok=True) 

    def start(self):
        try:
            logging.info("Iniciando sistema...")
            self.camera_1.connect()
            self.camera_2.connect()

            while self.camera_1.frame is None or self.camera_2.frame is None:
                time.sleep(0.1)

            threading.Thread(target=self._capture_loop, daemon=True, args=1).start()
            threading.Thread(target=self._capture_loop, daemon=True, args=2).start()
            
            self._run_interface()

        except Exception as e:
            logging.critical(f"Erro fatal: {e}")
        finally:
            self.cleanup()

    def _capture_loop(self, cam: int):
        while not self.stop_event.is_set():
            start_time = time.time()
            
            if cam == 1:
                camera = self.camera_1
            else:
                camera = self.camera_2

            if camera.frame is not None:
                frame_otimizado = cv2.resize(camera.frame, (854, 480), interpolation=cv2.INTER_NEAREST)
                
                with self.buffer_lock:
                    self.buffer.append(frame_otimizado)
            
            elapsed = time.time() - start_time
            time.sleep(max(0, self.frame_delay - elapsed))

    def trigger_save(self):
        threading.Thread(target=self._save_worker).start()

    def _save_worker(self):
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        nome_arquivo = f"replay_{timestamp}.mp4"
        filepath = os.path.join(self.pasta_destino, nome_arquivo)

        logging.info("🔒 Copiando buffer...")
        with self.buffer_lock:
            if len(self.buffer) < self.fps:
                logging.warning("Buffer insuficiente.")
                return
            frames = list(self.buffer)

        logging.info(f"💾 Escrevendo {len(frames)} frames no disco...")
        
        try:
            h, w, _ = frames[0].shape
            
            writer = cv2.VideoWriter(filepath, cv2.VideoWriter_fourcc(*"mp4v"), self.fps, (w, h))
            for f in frames: writer.write(f)
            writer.release()
            
            thumb_path = os.path.join("thumbnails", f"replay_{timestamp}.jpg")
            if frames:
                frame_capa = frames[-1]
                ratio = 320 / float(w)
                dim = (320, int(h * ratio))
                resized = cv2.resize(frame_capa, dim, interpolation=cv2.INTER_AREA)
                cv2.imwrite(thumb_path, resized)
            
            logging.info("🧹 Liberando RAM para edição...")
            del frames 
            gc.collect() 
            logging.info("🎨 Iniciando edição...")
            editor = VideoEditor() 
            banner_path = os.path.join("assets", "banner.png")
            music_path = os.path.join("assets", "music.mp3")
            temp_output = filepath.replace(".mp4", "_final.mp4")
            
            editor.processar_video(
                input_video=filepath, 
                output_video=temp_output, 
                overlay_img=banner_path if os.path.exists(banner_path) else None, 
                music_audio=music_path if os.path.exists(music_path) else None
            )
            
            if os.path.exists(temp_output) and os.path.getsize(temp_output) > 0:
                os.remove(filepath)
                os.rename(temp_output, filepath)
                logging.info("✨ Sucesso!")
            else:
                logging.warning("⚠ Edição falhou.")

        except Exception as e:
            logging.error(f"Erro ao salvar: {e}")

    def _run_interface(self):
        logging.info("COMANDOS: [G] + Enter para Gravar | [Q] + Enter para Sair")
        
        while not self.stop_event.is_set():
            try:
                if os.path.exists("trigger.signal"):
                    os.remove("trigger.signal")
                    logging.info("📱 Gatilho remoto recebido!")
                    self.trigger_save()
                
                cmd = input() 
                if cmd.strip().lower() == 'g':
                    logging.info("🔴 Gatilho manual!")
                    self.trigger_save()
                elif cmd.strip().lower() == 'q':
                    self.stop_event.set()
            except EOFError:
                time.sleep(0.5)
            except Exception:
                time.sleep(0.5)

    def cleanup(self):
        self.stop_event.set()

if __name__ == "__main__":
    system = CaptureSystem(segundos=30, fps=30)
    system.start()