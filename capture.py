import cv2
import time
import os
import threading
import logging
import gc
from collections import deque
from datetime import datetime
import serial

try:
    from cam import Cam 
    from video_editor import VideoEditor
except ImportError:
    logging.warning("⚠ Arquivos 'cam.py' ou 'video_editor.py' não encontrados. Usando modo simulação/básico.")
    Cam = None
    VideoEditor = None

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s', datefmt='%H:%M:%S')

class CaptureSystem:
    def __init__(self, segundos=30, fps=30, pasta="lances"):
        self.fps = fps
        self.buffer_len = segundos * fps
        self.pasta_destino = pasta
        self.frame_delay = 1.0 / self.fps
        self.width = ''
        self.height = ''

        self.lock1 = threading.Lock()
        self.buffer1 = deque(maxlen=self.buffer_len)
        
        self.lock2 = threading.Lock()
        self.buffer2 = deque(maxlen=self.buffer_len)
        
        self.stop_event = threading.Event()

        if Cam:
            self.camera_1 = Cam(cam_id=1)
            self.camera_2 = Cam(cam_id=2)
        else:
            self.camera_1 = None
            self.camera_2 = None

        try:
            self.arduino = serial.Serial('/dev/ttyUSB0', 9600, timeout=1)
            logging.info("🔌 Arduino conectado com sucesso.")
        except Exception as e:
            logging.error(f"❌ Arduino não encontrado: {e}")
            self.arduino = None

        os.makedirs(self.pasta_destino, exist_ok=True)
        os.makedirs("thumbnails", exist_ok=True)
        os.makedirs("assets", exist_ok=True) 

    def start(self):
        try:
            logging.info("Iniciando sistema...")
            
            if self.camera_1: self.camera_1.connect()
            if self.camera_2: self.camera_2.connect()

            if self.camera_1 and self.camera_2:
                while self.camera_1.frame is None or self.camera_2.frame is None:
                    time.sleep(0.1)
                    if self.stop_event.is_set(): return

            threading.Thread(target=self._capture_loop, daemon=True, args=(1,)).start()
            threading.Thread(target=self._capture_loop, daemon=True, args=(2,)).start()
            
            if self.arduino:
                threading.Thread(target=self._arduino_loop, daemon=True).start()
            
            self._run_interface()

        except Exception as e:
            logging.critical(f"Erro fatal: {e}")
        finally:
            self.cleanup()

    def _arduino_loop(self):
        """Monitora a porta serial esperando o comando 'G'"""
        logging.info("👂 Monitorando botão do Arduino...")
        while not self.stop_event.is_set():
            try:
                if self.arduino and self.arduino.in_waiting > 0:
                    try:
                        cmd = self.arduino.readline().decode('utf-8', errors='ignore').strip()
                        if cmd.upper() == 'G':
                            logging.info("🔘 Botão Arduino Pressionado!")
                            self.trigger_save()
                            time.sleep(2)
                    except UnicodeDecodeError:
                        pass
                time.sleep(0.05)
            except Exception as e:
                logging.error(f"Erro Serial: {e}")
                time.sleep(1)

    def _capture_loop(self, cam_id: int):
        """Loop de captura específico para cada câmera"""
        logging.info(f"📸 Captura iniciada para Camera {cam_id}")
        self.width = self.camera_1.resolution[0]
        self.height = self.camera_2.resolution[1]

        while not self.stop_event.is_set():
            start_time = time.time()
            
            if cam_id == 1:
                cam_obj = self.camera_1
                buffer_alvo = self.buffer1
                lock_alvo = self.lock1
            else:
                cam_obj = self.camera_2
                buffer_alvo = self.buffer2
                lock_alvo = self.lock2

            if cam_obj and cam_obj.frame is not None:
                frame_otimizado = cv2.resize(cam_obj.frame, (self.width, self.height), interpolation=cv2.INTER_NEAREST)
                
                with lock_alvo:
                    buffer_alvo.append(frame_otimizado)
            
            elapsed = time.time() - start_time
            time.sleep(max(0, self.frame_delay - elapsed))

    def trigger_save(self):
        logging.info("🎬 Gatilho recebido! Iniciando salvamento...")
        threading.Thread(target=self._save_worker).start()

    def _save_worker(self):
        """Salva os vídeos das duas câmeras separadamente"""
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        
        logging.info("🔒 Copiando buffers da memória...")
        with self.lock1:
            frames_cam1 = list(self.buffer1)
        with self.lock2:
            frames_cam2 = list(self.buffer2)
            
        logging.info(f"💾 Processando: CAM1({len(frames_cam1)} frames) | CAM2({len(frames_cam2)} frames)")

        tarefas = [
            (frames_cam1, "_CAM1"),
            (frames_cam2, "_CAM2")
        ]

        for frames, sufixo in tarefas:
            if not frames:
                continue

            nome_arquivo = f"replay_{timestamp}{sufixo}.mp4"
            filepath = os.path.join(self.pasta_destino, nome_arquivo)

            try:
                h, w, _ = frames[0].shape
                writer = cv2.VideoWriter(filepath, cv2.VideoWriter_fourcc(*"mp4v"), self.fps, (w, h))
                
                for f in frames:
                    writer.write(f)
                writer.release()
                
                logging.info(f"✅ Arquivo salvo: {filepath}")

                thumb_path = os.path.join("thumbnails", f"replay_{timestamp}{sufixo}.jpg")
                frame_capa = frames[-1]
                ratio = 320 / float(w)
                dim = (320, int(h * ratio))
                resized = cv2.resize(frame_capa, dim, interpolation=cv2.INTER_AREA)
                cv2.imwrite(thumb_path, resized)

                # if VideoEditor:
                #     self._processar_edicao(filepath)

            except Exception as e:
                logging.error(f"Erro ao salvar {sufixo}: {e}")

        del frames_cam1
        del frames_cam2
        gc.collect()
        logging.info("🏁 Processo de salvamento concluído.")

    def _processar_edicao(self, filepath):
        """Tenta aplicar overlay e música se a classe VideoEditor existir"""
        try:
            editor = VideoEditor()
            banner_path = os.path.join("assets", "banner.png")
            music_path = os.path.join("assets", "music.mp3")
            temp_output = filepath.replace(".mp4", "_final.mp4")

            if os.path.exists(banner_path) or os.path.exists(music_path):
                editor.processar_video(
                    input_video=filepath,
                    output_video=temp_output,
                    overlay_img=banner_path if os.path.exists(banner_path) else None,
                    music_audio=music_path if os.path.exists(music_path) else None
                )
                
                if os.path.exists(temp_output) and os.path.getsize(temp_output) > 0:
                    os.remove(filepath)
                    os.rename(temp_output, filepath)
        except Exception as e:
            logging.warning(f"Falha na edição automática: {e}")

    def _run_interface(self):
        logging.info("------------------------------------------------")
        logging.info("SISTEMA RODANDO")
        logging.info("Aguardando gatilho...")
        logging.info("------------------------------------------------")
        
        while not self.stop_event.is_set():
            try:
                if os.path.exists("trigger.signal"):
                    try:
                        os.remove("trigger.signal")
                        logging.info("📂 Gatilho detectado!")
                        self.trigger_save()
                    except OSError:
                        pass

                time.sleep(0.5)

            except KeyboardInterrupt:
                logging.info("Sinal de interrupção recebido.")
                self.stop_event.set()
            except Exception as e:
                logging.error(f"Erro no loop principal: {e}")
                time.sleep(1)

    def cleanup(self):
        logging.info("Limpando recursos...")
        self.stop_event.set()
        
        if self.arduino and self.arduino.is_open:
            try:
                self.arduino.close()
                logging.info("🔌 Porta Serial fechada.")
            except:
                pass

        try:
            cv2.destroyAllWindows()
        except Exception:
            pass

    def cleanup(self):
        self.stop_event.set()
        if self.arduino and self.arduino.is_open:
            self.arduino.close()
            logging.info("🔌 Porta Serial fechada.")

if __name__ == "__main__":
    system = CaptureSystem(segundos=20, fps=30)
    system.start()