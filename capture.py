import cv2
import time
import os
import threading
from collections import deque
from datetime import datetime
from cam import Cam

class Capture:
    def __init__(self, segundos=30, fps=30, pasta="lances"):
        """
        Inicializa o sistema de captura "Replay".
        :param segundos: Tempo de buffer para manter na memória (ex: 30s).
        :param fps: Taxa de quadros desejada para a gravação.
        :param pasta: Nome da pasta onde os vídeos serão salvos.
        """
        self.fps = fps
        self.buffer_len = segundos * fps
        self.buffer = deque(maxlen=self.buffer_len)
        
        self.camera = Cam()
        
        self.frame_delay = 1.0 / self.fps 
        
        self.pasta_destino = pasta
        os.makedirs(self.pasta_destino, exist_ok=True)
        print(f"📂 Pasta de destino configurada: ./{self.pasta_destino}/")

    def start(self):
        """Inicia a conexão com a câmera, a thread de buffer e a interface."""
        print("🔌 Conectando à câmera...")
        self.camera.connect()

        while self.camera.frame is None:
            print("⏳ Aguardando sinal da câmera...")
            time.sleep(0.1)

        print("🎬 Câmera online! Sistema de Replay pronto.")
        
        threading.Thread(target=self.capture_thread, daemon=True).start()
        
        self.run_interface()

    def capture_thread(self):
        """
        Thread Produtora:
        Captura frames e coloca no buffer respeitando o tempo do FPS.
        Isso corrige o problema do vídeo ter "apenas 1 frame" ou ficar acelerado.
        """
        while True:
            start_time = time.time()
            
            if self.camera.frame is not None:
                self.buffer.append(self.camera.frame.copy())
            
            elapsed = time.time() - start_time
            sleep_time = max(0, self.frame_delay - elapsed)
            time.sleep(sleep_time)

    def save_video(self):
        """Salva o conteúdo atual do buffer em um arquivo de vídeo na pasta definida."""
        if len(self.buffer) < self.fps:
            print("⚠ Buffer ainda carregando... aguarde alguns segundos.")
            return

        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        nome_arquivo = f"replay_{timestamp}.mp4"
        caminho_completo = os.path.join(self.pasta_destino, nome_arquivo)
        
        print(f"\n💾 Iniciando gravação ({len(self.buffer)} frames) em: {caminho_completo}...")

        altura, largura, _ = self.buffer[0].shape
        
        writer = cv2.VideoWriter(
            caminho_completo,
            cv2.VideoWriter_fourcc(*"mp4v"),
            self.fps,
            (largura, altura)
        )

        frames_para_salvar = list(self.buffer)
        
        for frame in frames_para_salvar:
            writer.write(frame)

        writer.release()
        print("✅ Vídeo salvo com sucesso!\n")

    def run_interface(self):
        """Loop principal: Mostra a janela e escuta o teclado."""
        print("\n" + "="*40)
        print("   SISTEMA DE REPLAY INICIADO")
        print("   [ G ] -> Salvar Replay (Últimos segundos)")
        print("   [ Q ] -> Sair")
        print("="*40 + "\n")

        while True:
            if self.camera.frame is not None:
                cv2.imshow("Camera Preview (Pressione G para salvar)", self.camera.frame)

            key = cv2.waitKey(1) & 0xFF

            if key == ord('g'):
                self.save_video()
            
            elif key == ord('q'):
                print("👋 Encerrando sistema...")
                break
        
        cv2.destroyAllWindows()

if __name__ == "__main__":
    app = Capture(segundos=30, fps=30, pasta="lances")
    app.start()