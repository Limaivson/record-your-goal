import cv2
import time
import os
import threading
import logging
import serial
import serial.tools.list_ports
from collections import deque
from datetime import datetime
from cam import Cam 

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s', datefmt='%H:%M:%S')

class CaptureSystem:
    def __init__(self, segundos=30, fps=30, pasta="videos_salvos", porta_arduino=None):
        self.fps = fps
        self.buffer_len = segundos * fps
        self.pasta_destino = pasta
        self.porta_arduino = porta_arduino
        
        self.buffer_lock = threading.Lock()
        self.buffer = deque(maxlen=self.buffer_len)
        self.stop_event = threading.Event()
        self.camera = Cam()
        self.frame_delay = 1.0 / self.fps

        os.makedirs(self.pasta_destino, exist_ok=True)

    def start(self):
        try:
            logging.info("Iniciando sistema...")
            self.camera.connect()
            
            tentativas = 0
            while self.camera.frame is None:
                time.sleep(0.1)
                tentativas += 1
                if tentativas > 50: raise TimeoutError("Câmera não responde.")

            threading.Thread(target=self._capture_loop, daemon=True).start()
            
            if self.porta_arduino:
                threading.Thread(target=self._arduino_worker, daemon=True).start()
            else:
                logging.info("Nenhuma porta Serial definida. Modo apenas Teclado.")

            self._run_interface()

        except Exception as e:
            logging.critical(f"Erro fatal: {e}")
        finally:
            self.cleanup()

    def _capture_loop(self):
        """Thread que enche o buffer"""
        while not self.stop_event.is_set():
            start_time = time.time()
            if self.camera.frame is not None:
                with self.buffer_lock:
                    self.buffer.append(self.camera.frame.copy())
            
            elapsed = time.time() - start_time
            time.sleep(max(0, self.frame_delay - elapsed))

    def _arduino_worker(self):
        """Thread dedicada a escutar o botão físico via USB"""
        try:
            arduino = serial.Serial(self.porta_arduino, 9600, timeout=1)
            logging.info(f"✅ Arduino conectado na porta {self.porta_arduino}")
            
            while not self.stop_event.is_set():
                if arduino.in_waiting > 0:
                    linha = arduino.readline().decode('utf-8').strip()
                    
                    if linha == "SAVE":
                        logging.info("🔴 Botão Físico Pressionado!")
                        self.trigger_save()
                
                time.sleep(0.05)

        except serial.SerialException as e:
            logging.error(f"❌ Erro no Arduino: {e}")
            logging.warning("O sistema continuará funcionando pelo Teclado.")

    def trigger_save(self):
        """Dispara o salvamento em background"""
        threading.Thread(target=self._save_worker).start()

    def _save_worker(self):
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        filepath = os.path.join(self.pasta_destino, f"replay_{timestamp}.mp4")

        with self.buffer_lock:
            if len(self.buffer) < self.fps:
                logging.warning("Buffer insuficiente.")
                return
            frames = list(self.buffer)

        logging.info(f"💾 Salvando {len(frames)} frames...")
        
        try:
            h, w, _ = frames[0].shape
            writer = cv2.VideoWriter(filepath, cv2.VideoWriter_fourcc(*"avc1"), self.fps, (w, h))
            for f in frames: writer.write(f)
            writer.release()
            logging.info("✅ Salvo!")
        except Exception as e:
            logging.error(f"Erro ao salvar: {e}")

    def _run_interface(self):
        logging.info("COMANDOS: [G] ou [Botão Físico] para salvar | [Q] Sair")
        while not self.stop_event.is_set():
            if self.camera.frame is not None:
                cv2.imshow("Sistema Replay (Híbrido)", self.camera.frame)
            
            key = cv2.waitKey(1) & 0xFF
            if key == ord('g'):
                logging.info("⌨ Tecla G pressionada!")
                self.trigger_save()
            elif key == ord('q'):
                self.stop_event.set()
                break
        cv2.destroyAllWindows()

    def cleanup(self):
        self.stop_event.set()
        logging.info("Encerrando...")

def listar_portas():
    ports = serial.tools.list_ports.comports()
    print("\nPortas Seriais Disponíveis:")
    for port, desc, hwid in ports:
        print(f" -> {port}: {desc}")
    print("-" * 30)

if __name__ == "__main__":
    listar_portas() 
    
    PORTA_ARDUINO = None
    
    system = CaptureSystem(segundos=10, fps=30, porta_arduino=PORTA_ARDUINO)
    system.start()