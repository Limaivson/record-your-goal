import cv2
import time
import os
import threading
import logging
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
        self.camera = Cam()
        self.frame_delay = 1.0 / self.fps

        os.makedirs(self.pasta_destino, exist_ok=True)
        os.makedirs("thumbnails", exist_ok=True)
        os.makedirs("assets", exist_ok=True)

    def start(self):
        try:
            logging.info("Iniciando sistema...")
            self.camera.connect()
            
            while self.camera.frame is None:
                time.sleep(0.1)

            # Threads
            threading.Thread(target=self._capture_loop, daemon=True).start()
            self._run_interface()

        except Exception as e:
            logging.critical(f"Erro fatal: {e}")
        finally:
            self.cleanup()

    def _capture_loop(self):
        while not self.stop_event.is_set():
            start_time = time.time()
            if self.camera.frame is not None:
                with self.buffer_lock:
                    self.buffer.append(self.camera.frame.copy())
            
            elapsed = time.time() - start_time
            time.sleep(max(0, self.frame_delay - elapsed))

    def trigger_save(self):
        threading.Thread(target=self._save_worker).start()

    def _save_worker(self):
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        nome_arquivo = f"replay_{timestamp}.mp4"
        filepath = os.path.join(self.pasta_destino, nome_arquivo)

        # 1. Salva o Buffer no Disco
        with self.buffer_lock:
            if len(self.buffer) < self.fps:
                logging.warning("Buffer insuficiente.")
                return
            frames = list(self.buffer)

        logging.info(f"💾 Salvando {len(frames)} frames...")
        
        try:
            h, w, _ = frames[0].shape
            
            # Salva o arquivo cru (Raw)
            # Usando mp4v temporariamente pois é rápido para salvar do buffer
            writer = cv2.VideoWriter(filepath, cv2.VideoWriter_fourcc(*"mp4v"), self.fps, (w, h))
            for f in frames: writer.write(f)
            writer.release()
            
            # --- 2. GERA THUMBNAIL ---
            thumb_path = os.path.join("thumbnails", f"replay_{timestamp}.jpg")
            frame_capa = frames[-1]
            ratio = 320 / float(w)
            dim = (320, int(h * ratio))
            resized = cv2.resize(frame_capa, dim, interpolation=cv2.INTER_AREA)
            cv2.imwrite(thumb_path, resized)
            
            # --- 3. PÓS-PRODUÇÃO (A MÁGICA ACONTECE AQUI) ---
            logging.info("🎨 Aplicando Patrocínio e Música...")
            
            editor = VideoEditor() # Chama a classe que criamos
            
            # Define caminhos dos assets (que vieram do upload do App)
            banner_path = os.path.join("assets", "banner.png")
            music_path = os.path.join("assets", "music.mp3")
            
            # Nome temporário para o arquivo editado
            temp_output = filepath.replace(".mp4", "_final.mp4")
            
            # Processa!
            editor.processar_video(
                input_video=filepath, 
                output_video=temp_output, 
                overlay_img=banner_path if os.path.exists(banner_path) else None, 
                music_audio=music_path if os.path.exists(music_path) else None
            )
            
            # Se a edição deu certo (criou o arquivo novo), substitui o original
            if os.path.exists(temp_output):
                os.remove(filepath) # Apaga o cru
                os.rename(temp_output, filepath) # Renomeia o editado para ser o oficial
                logging.info("✨ Vídeo finalizado com sucesso!")
            else:
                logging.warning("⚠ Edição falhou, mantendo vídeo original sem efeitos.")

        except Exception as e:
            logging.error(f"Erro ao salvar: {e}")

    def _run_interface(self):
        logging.info("COMANDOS: [G] para Gravar | [Q] Sair")
        while not self.stop_event.is_set():
            # if self.camera.frame is not None:
                # cv2.imshow("Sistema Replay", self.camera.frame)
            
            key = cv2.waitKey(1) & 0xFF
            if key == ord('g'):
                logging.info("🔴 Gatilho acionado!")
                self.trigger_save()
            elif key == ord('q'):
                self.stop_event.set()
                break
        # cv2.destroyAllWindows()

    def cleanup(self):
        self.stop_event.set()

if __name__ == "__main__":
    system = CaptureSystem(segundos=30, fps=30)
    system.start()