import yaml
import cv2
import threading
import time


class Cam:
    def __init__(self, cam_id=0):
        self.connected = False
        self.cap = None
        self.frame = None
        self.cam_id = cam_id

        # Dados carregados do YAML
        self.user = ''
        self.password = ''
        self.ip_cam_1 = ''
        self.ip_cam_2 = ''
        self.port = ''
        self.resolution = ''

    def get_data(self):
        with open('cam_config.yaml', 'r') as load:
            data = yaml.safe_load(load)

        self.user = data['user']
        self.password = data['password']
        self.ip_cam_1 = data['ip_cam_1']
        self.ip_cam_2 = data['ip_cam_2']
        self.port = data['port']
        self.resolution = [data['width'], data['height']]

    def rtsp_cam(self):
        if self.cam_id == 1:
            rtsp_url = (
            f"rtsp://{self.user}:{self.password}@{self.ip_cam_1}:{self.port}/"
            f"Stream/Channels/101"
        )
        else:
            rtsp_url = (
                f"rtsp://{self.user}:{self.password}@{self.ip_cam_2}:{self.port}/"
                f"Stream/Channels/101"
            )

        print(f"URL RTSP: {rtsp_url}")
        self.cap = cv2.VideoCapture(rtsp_url, cv2.CAP_FFMPEG)

    def connect(self):
        self.get_data()
        self.rtsp_cam()

        if not self.cap.isOpened():
            print("❌ Erro ao abrir RTSP!")
            return

        print("✅ Conectado!")

        self.connected = True
        t = threading.Thread(target=self.get_video, daemon=True)
        t.start()

    def get_video(self):
        print("📸 Thread da câmera iniciada...")

        while self.connected:
            if self.cap is None:
                time.sleep(0.1)
                continue

            ret, frame = self.cap.read()
            if ret:
                self.frame = frame
            else:
                print("⚠ Falha ao ler frame RTSP")
                time.sleep(0.05)
