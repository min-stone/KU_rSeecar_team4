#v2v_app.py
import tkinter as tk
from tkinter import messagebox
import queue
import threading
import time
import subprocess
import socket
import pickle
import cv2
from PIL import Image, ImageTk
from v2v_logic import V2VClientLogic

try:
    from picamera2 import Picamera2
except ImportError:
    print("[WARN] Picamera2 not found. Running in simulation mode.")
    Picamera2 = None


class V2VUnifiedApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Unified V2V Blackbox (Front Vehicle)")
        self.root.attributes('-fullscreen', True)
        self.root.configure(bg="black")
        self.root.bind("<Double-Button-1>", self.on_double_click)
        self.root.bind("<Escape>", lambda e: self.on_close())

        # 공용 리소스
        self.picam2 = None
        self.frame_queue = queue.Queue(maxsize=2)

        # 스레드 제어
        self.stop_event = threading.Event()
        self.v2v_client = None
        self.sender_monitor_thread = None
        self.streaming_thread = None

        self.init_camera()

        # 비디오 라벨
        self.video_label = tk.Label(self.root, bg="black")
        self.video_label.pack(fill="both", expand=True)

        # 상태 텍스트
        self.status_label = tk.Label(
            self.root,
            text="Status: Idle",
            fg="white",
            bg="black",
            font=("Arial", 14)
        )
        self.status_label.place(relx=0.01, rely=0.95, anchor="sw")

        # 알림 라벨
        self.alert_label = tk.Label(
            self.root,
            text="",
            fg="black",
            bg="#FFFF00",
            font=("Arial", 18, "bold"),
            padx=10,
            pady=5,
            relief=tk.RAISED
        )
        self.alert_label.place_forget()

        # V2V 로직 초기화
        self.v2v_client = V2VClientLogic(self.picam2, self.frame_queue, self.update_status_label)

        # 송신 감시 스레드
        self.sender_monitor_thread = threading.Thread(target=self.monitor_incoming_connections, daemon=True)
        self.sender_monitor_thread.start()

        self.update_video_display()

    # ------------------------------- 카메라 초기화 -------------------------------
    def init_camera(self):
        if not Picamera2:
            return
        try:
            self.picam2 = Picamera2()
            config = self.picam2.create_preview_configuration(main={"size": (640, 480), "format": "XRGB8888"})
            self.picam2.configure(config)
            self.picam2.start()
            print("[INFO] Camera initialized successfully.")
        except Exception as e:
            messagebox.showerror("Camera Error", f"Failed to initialize camera: {e}")
            self.root.destroy()

    # ------------------------------- 화면 갱신 -------------------------------
    def update_video_display(self):
        img_to_show = None
        try:
            if self.v2v_client and self.v2v_client.is_receiving:
                try:
                    jpeg_buffer = self.frame_queue.get_nowait()
                    frame_bgr = cv2.imdecode(jpeg_buffer, cv2.IMREAD_COLOR)
                    frame_rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
                    img_to_show = Image.fromarray(frame_rgb)
                except (queue.Empty, cv2.error):
                    pass
            elif self.picam2:
                frame_bgr = self.picam2.capture_array()
                frame_rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
                img_to_show = Image.fromarray(frame_rgb)

            if img_to_show:
                w, h = self.video_label.winfo_width(), self.video_label.winfo_height()
                if w > 1 and h > 1:
                    resized_img = img_to_show.resize((w, h), Image.Resampling.BILINEAR)
                    img_tk = ImageTk.PhotoImage(image=resized_img)
                    self.video_label.imgtk = img_tk
                    self.video_label.config(image=img_tk)
        except Exception as e:
            print(f"[ERROR] Video display update failed: {e}")

        self.root.after(16, self.update_video_display)  # 60fps 주기

    # ------------------------------- 상태 표시 -------------------------------
    def update_status_label(self, text, color="white"):
        self.status_label.config(text=text, fg=color)

    # ------------------------------- 제어 이벤트 -------------------------------
    def on_double_click(self, event):
        if self.v2v_client.main_thread and self.v2v_client.main_thread.is_alive():
            self.v2v_client.stop()
            self.update_status_label("Status: Idle", "white")
        else:
            self.v2v_client.start()
            self.update_status_label("Status: Connecting...", "green")

    # ------------------------------- 송신 감시 -------------------------------
    def monitor_incoming_connections(self):
        known_macs = set()
        print("[SENDER] Monitoring for connections...")
        while not self.stop_event.is_set():
            current_macs = set(self._get_connected_macs())
            new_macs = current_macs - known_macs
            for mac in new_macs:
                ip = self._get_ip_by_mac(mac)
                if ip:
                    print(f"[SENDER] New device: {mac} | IP: {ip}")
                    self.root.after(0, self.auto_start_streaming, ip)
            known_macs = current_macs
            time.sleep(5)

    # ------------------------------- 자동 송신 시작 -------------------------------
    def auto_start_streaming(self, ip_address):
        if self.streaming_thread and self.streaming_thread.is_alive():
            print("[SENDER] Stream already running.")
            return
        self.alert_label.config(text=f"STREAMING START TO {ip_address}")
        self.alert_label.place(relx=0.99, rely=0.05, anchor="ne")
        self.root.after(3000, self.alert_label.place_forget)
        self.streaming_thread = threading.Thread(target=self._video_streaming_task, args=(ip_address,), daemon=True)
        self.streaming_thread.start()
        print(f"[SENDER] Started streaming to {ip_address}")

    # ------------------------------- UDP 송신 소켓 -------------------------------
    def _create_udp_sender(self):
        udp_socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            udp_socket.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 2 * 1024 * 1024)
        except Exception as e:
            print(f"[WARN] SO_SNDBUF set failed: {e}")
        return udp_socket

    # ------------------------------- 실시간 + 화질 향상 송신 -------------------------------
    def _video_streaming_task(self, ip_address):
        """실시간 유지 + 화질 향상형 스트리밍 (320x180, Q=55)"""
        udp_socket = self._create_udp_sender()
        print(f"[SENDER] Balanced stream → {ip_address}")

        encode_params = [int(cv2.IMWRITE_JPEG_QUALITY), 55]
        target_size = (320, 180)

        while not self.stop_event.is_set():
            try:
                frame = self.picam2.capture_array()
                if frame is None or frame.size == 0:
                    time.sleep(0.01)
                    continue

                frame = cv2.resize(frame, target_size, interpolation=cv2.INTER_LINEAR)
                ok, buffer = cv2.imencode('.jpg', frame, encode_params)
                if not ok:
                    continue

                payload = pickle.dumps(buffer, protocol=pickle.HIGHEST_PROTOCOL)
                if len(payload) <= 65507:
                    udp_socket.sendto(payload, (ip_address, 8485))

                # 20~25fps 속도 제한
                time.sleep(0.018)

            except Exception as e:
                print(f"[SENDER] Send error: {e}")
                time.sleep(0.05)
                continue

        udp_socket.close()
        print(f"[SENDER] Stream stopped for {ip_address}")

    # ------------------------------- 네트워크 유틸 -------------------------------
    def _get_connected_macs(self):
        try:
            output = subprocess.check_output(['iw', 'dev', 'wlan0', 'station', 'dump']).decode()
            return [line.split()[1] for line in output.split('\n') if line.startswith('Station')]
        except Exception:
            return []

    def _get_ip_by_mac(self, target_mac):
        try:
            with open('/proc/net/arp') as f:
                for line in f.readlines()[1:]:
                    parts = line.split()
                    if len(parts) >= 6 and parts[3].lower() == target_mac.lower() and parts[5] == 'wlan0':
                        return parts[0]
        except Exception:
            return None
        return None

    # ------------------------------- 종료 -------------------------------
    def on_close(self):
        print("[SYSTEM] Closing...")
        self.stop_event.set()
        if self.v2v_client:
            self.v2v_client.stop()
        if self.sender_monitor_thread:
            self.sender_monitor_thread.join(timeout=1)
        if self.streaming_thread:
            self.streaming_thread.join(timeout=1)
        if self.picam2:
            self.picam2.stop()
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    app = V2VUnifiedApp(root)
    root.mainloop()
