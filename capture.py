import logging
import os
import threading
import time
from datetime import datetime
from typing import Any, Dict, List, Optional

from cam import Cam
from config_loader import DEFAULT_CONFIG_PATH, load_config

try:
    import serial
except ImportError:
    serial = None

try:
    from gpiozero import Button as GpioButton
except ImportError:
    GpioButton = None

try:
    from video_editor import VideoEditor
except ImportError:
    VideoEditor = None

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    datefmt="%H:%M:%S",
)


class CaptureSystem:
    def __init__(self, config_path: str = DEFAULT_CONFIG_PATH):
        self.config = load_config(config_path)
        self.rec_cfg = self.config["recording"]
        self.trig_cfg = self.config["triggers"]

        self.pasta_destino: str = self.rec_cfg["output_dir"]
        self.thumbs_dir: str = self.rec_cfg["thumbnails_dir"]
        self.assets_dir: str = self.rec_cfg["assets_dir"]
        self.enable_editing: bool = bool(self.rec_cfg["enable_editing"])
        self.signal_file: str = self.trig_cfg["signal_file"]

        self.stop_event = threading.Event()
        self._save_lock = threading.Lock()
        self._button_last_trigger: Dict[int, float] = {}

        os.makedirs(self.pasta_destino, exist_ok=True)
        os.makedirs(self.thumbs_dir, exist_ok=True)
        os.makedirs(self.assets_dir, exist_ok=True)

        self.cameras: Dict[int, Cam] = {}
        for cam_cfg in self.config["active_cameras"]:
            cam = Cam(cam_cfg, self.rec_cfg)
            self.cameras[cam.id] = cam

        self.buttons: List[Dict[str, Any]] = self.trig_cfg["active_buttons"]
        self.arduino = None
        self.gpio_buttons: List[Any] = []

    def start(self) -> None:
        try:
            logging.info("Iniciando sistema...")
            if not self.cameras:
                logging.warning("⚠ Nenhuma câmera ativa configurada em config.yaml!")

            for cam in self.cameras.values():
                cam.connect()

            self._setup_triggers()
            self._run_interface()
        except Exception as e:
            logging.critical(f"Erro fatal: {e}")
        finally:
            self.cleanup()

    def _setup_triggers(self) -> None:
        serial_buttons = [b for b in self.buttons if b.get("type") == "serial"]
        serial_cfg = self.trig_cfg.get("serial", {})

        if serial_buttons and serial_cfg.get("enabled", True):
            if serial is None:
                logging.warning("⚠ Biblioteca 'pyserial' não instalada; botões seriais desativados.")
            else:
                port = serial_cfg.get("port", "/dev/ttyUSB0")
                baud = int(serial_cfg.get("baudrate", 9600))
                try:
                    self.arduino = serial.Serial(port, baud, timeout=1)
                    logging.info(f"🔌 Serial conectada em {port} ({baud} baud).")
                    threading.Thread(
                        target=self._arduino_loop,
                        args=(serial_buttons,),
                        daemon=True,
                        name="serial-trigger",
                    ).start()
                except Exception as e:
                    logging.error(f"❌ Serial ({port}) não encontrada: {e}")

        gpio_buttons_cfg = [b for b in self.buttons if b.get("type") == "gpio"]
        if gpio_buttons_cfg:
            if GpioButton is None:
                logging.warning("⚠ Biblioteca 'gpiozero' não disponível; botões GPIO desativados.")
            else:
                for btn_cfg in gpio_buttons_cfg:
                    pin = int(btn_cfg["gpio_pin"])
                    btn_obj = GpioButton(pin, pull_up=True, bounce_time=0.1)
                    btn_obj.when_pressed = lambda cfg=btn_cfg: self._handle_button_press(cfg)
                    self.gpio_buttons.append(btn_obj)
                    logging.info(f"🔘 Botão GPIO '{btn_cfg.get('name', pin)}' pronto no pino {pin}.")

    def _arduino_loop(self, serial_buttons: List[Dict[str, Any]]) -> None:
        """Monitora a porta serial para os comandos configurados nos botões."""
        cmd_map = {
            str(b.get("serial_command", "G")).strip().upper(): b
            for b in serial_buttons
        }
        logging.info(f"👂 Monitorando comandos seriais: {list(cmd_map.keys())}")

        while not self.stop_event.is_set():
            try:
                if self.arduino and self.arduino.in_waiting > 0:
                    cmd = self.arduino.readline().decode("utf-8", errors="ignore").strip().upper()
                    if cmd in cmd_map:
                        self._handle_button_press(cmd_map[cmd])
                time.sleep(0.05)
            except Exception as e:
                logging.error(f"Erro Serial: {e}")
                time.sleep(1)

    def _handle_button_press(self, btn_cfg: Dict[str, Any]) -> None:
        btn_id = int(btn_cfg.get("id", 0))
        cooldown = float(btn_cfg.get("cooldown_seconds", 2.0))
        now = time.time()

        last_time = self._button_last_trigger.get(btn_id, 0.0)
        if now - last_time < cooldown:
            return

        self._button_last_trigger[btn_id] = now
        name = btn_cfg.get("name", f"Botão {btn_id}")
        target_cams = btn_cfg.get("cameras") or list(self.cameras.keys())
        logging.info(f"🔘 [{name}] acionado! Câmeras alvo: {target_cams}")
        self.trigger_save(camera_ids=target_cams)

    def trigger_save(self, camera_ids: Optional[List[int]] = None) -> None:
        target_ids = camera_ids if camera_ids else list(self.cameras.keys())
        logging.info(f"🎬 Gatilho recebido! Salvando câmeras: {target_ids}")
        threading.Thread(
            target=self._save_worker, args=(target_ids,), daemon=True
        ).start()

    def _save_worker(self, camera_ids: List[int]) -> None:
        with self._save_lock:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            for cam_id in camera_ids:
                cam = self.cameras.get(int(cam_id))
                if not cam:
                    logging.warning(f"⚠ Câmera ID {cam_id} não encontrada ou desativada.")
                    continue

                sufixo = f"_{cam.name}"
                nome_arquivo = f"replay_{timestamp}{sufixo}.mp4"
                filepath = os.path.join(self.pasta_destino, nome_arquivo)
                thumb_path = os.path.join(
                    self.thumbs_dir, f"replay_{timestamp}{sufixo}.jpg"
                )

                ok = cam.save_clip(filepath, thumb_path=thumb_path)
                if ok:
                    logging.info(f"✅ Arquivo salvo: {filepath}")
                    if self.enable_editing and VideoEditor:
                        self._processar_edicao(filepath)

            logging.info("🏁 Processo de salvamento concluído.")

    def _processar_edicao(self, filepath: str) -> None:
        """Aplica overlay e música se habilitado em config.yaml."""
        try:
            editor = VideoEditor(ffmpeg_path=self.rec_cfg.get("ffmpeg_path"))
            banner_path = os.path.join(self.assets_dir, "banner.png")
            music_path = os.path.join(self.assets_dir, "music.mp3")
            temp_output = filepath.replace(".mp4", "_final.mp4")

            if os.path.exists(banner_path) or os.path.exists(music_path):
                editor.processar_video(
                    input_video=filepath,
                    output_video=temp_output,
                    overlay_img=banner_path if os.path.exists(banner_path) else None,
                    music_audio=music_path if os.path.exists(music_path) else None,
                )

                if os.path.exists(temp_output) and os.path.getsize(temp_output) > 0:
                    os.remove(filepath)
                    os.rename(temp_output, filepath)
        except Exception as e:
            logging.warning(f"Falha na edição automática: {e}")

    def _run_interface(self) -> None:
        logging.info("------------------------------------------------")
        logging.info(
            f"SISTEMA RODANDO | {len(self.cameras)} câmera(s) | "
            f"{self.rec_cfg['duration_seconds']}s de buffer | {len(self.buttons)} botão(ões)"
        )
        logging.info(f"Aguardando gatilho (ou arquivo '{self.signal_file}')...")
        logging.info("------------------------------------------------")

        while not self.stop_event.is_set():
            try:
                if os.path.exists(self.signal_file):
                    try:
                        os.remove(self.signal_file)
                        logging.info("📂 Gatilho por arquivo detectado!")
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

    def cleanup(self) -> None:
        logging.info("Limpando recursos...")
        self.stop_event.set()

        for cam in self.cameras.values():
            cam.stop()

        if self.arduino and self.arduino.is_open:
            try:
                self.arduino.close()
                logging.info("🔌 Porta Serial fechada.")
            except Exception:
                pass

        for btn in self.gpio_buttons:
            try:
                btn.close()
            except Exception:
                pass


if __name__ == "__main__":
    system = CaptureSystem()
    system.start()
