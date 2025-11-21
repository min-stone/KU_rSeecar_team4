# v2v_app.py
import tkinter as tk
from tkinter import messagebox
import queue
import threading
import time

# --- 프로젝트 모듈 임포트 ---
from v2v_logic import V2VClientLogic
import subprocess
import socket
import pickle
import cv2
from PIL import Image, ImageTk

try:
    from picamera2 import Picamera2
except ImportError:
    print("[WARN] Picamera2 not found. Running in simulation mode.")
    Picamera2 = None


# ==============================================================================
# v2v 통합 애플리케이션 클래스 (뒷차용: 송신 감시 기능 비활성화)
# ==============================================================================
class V2VUnifiedApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Unified V2V Blackbox")
        self.root.attributes('-fullscreen', True)  # 화면 전체 채우기
        self.root.configure(bg="black")
        self.root.bind("<Double-Button-1>", self.on_double_click)  # 두 번 클릭(터치) 이벤트 연결
        self.root.bind("<Escape>", lambda e: self.on_close())      # ESC로 종료

        # --- 공용 리소스 ---
        self.picam2 = None
        self.frame_queue = queue.Queue(maxsize=2)
        
        # --- 백그라운드 스레드 및 로직 관리 ---
        self.stop_event = threading.Event()  # 송신 감지 스레드 제어용
        self.v2v_client = None               # 수신 로직 (v2v_logic)
        self.sender_monitor_thread = None    # 송신 감지 스레드
        self.streaming_thread = None         # 영상 스트리밍 스레드
        
        self.init_camera()

        # 화면 전체를 비디오로 채우는 라벨
        self.video_label = tk.Label(self.root, bg="black")
        self.video_label.pack(fill="both", expand=True)

        # 상태 텍스트 (화면 왼쪽 아래에 표시)
        self.status_label = tk.Label(
            self.root,
            text="Status: Idle",
            fg="white",
            bg="black",
            font=("Arial", 14)
        )
        self.status_label.place(relx=0.01, rely=0.95, anchor="sw")

        # --- 수신 로직 초기화 ---
        self.v2v_client = V2VClientLogic(self.picam2, self.frame_queue, self.update_status_label)
        
        # 🚫 (수정됨) 송신 감시 스레드 실행 비활성화
        # self.sender_monitor_thread = threading.Thread(target=self.monitor_incoming_connections, daemon=True)
        # self.sender_monitor_thread.start()
        
        self.update_video_display()

    def init_camera(self):
        """앱에서 단 한번만 호출되는 단일 카메라 초기화 함수"""
        if not Picamera2: return
        try:
            self.picam2 = Picamera2()
            config = self.picam2.create_preview_configuration(main={"size": (640, 480), "format": "XRGB8888"})
            self.picam2.configure(config)
            self.picam2.start()
            print("[INFO] Unified camera initialized successfully.")
        except Exception as e:
            messagebox.showerror("Camera Error", f"Failed to initialize camera: {e}")
            self.root.destroy()

    def update_video_display(self):
        """지능형 비디오 업데이트: 수신 중이면 받은 영상을, 아니면 내 카메라를 표시"""
        img_to_show = None
        try:
            if self.v2v_client and self.v2v_client.is_receiving:
                try:
                    jpeg_buffer = self.frame_queue.get_nowait()
                    frame_bgr = cv2.imdecode(jpeg_buffer, cv2.IMREAD_COLOR)
                    frame_rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
                    img_to_show = Image.fromarray(frame_rgb)
                except (queue.Empty, cv2.error):
                    pass  # 큐가 비었거나 디코딩 오류 시 통과
            
            elif self.picam2:  # 수신 모드가 아닐 때 내 카메라 표시
                frame_bgr = self.picam2.capture_array()
                frame_rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
                img_to_show = Image.fromarray(frame_rgb)
                
            if img_to_show:
                w, h = self.video_label.winfo_width(), self.video_label.winfo_height()
                if w > 1 and h > 1:
                    resized_img = img_to_show.resize((w, h), Image.Resampling.LANCZOS)
                    img_tk = ImageTk.PhotoImage(image=resized_img)
                    self.video_label.imgtk = img_tk
                    self.video_label.config(image=img_tk)
        except Exception as e:
            print(f"Error in video display loop: {e}")

        self.root.after(33, self.update_video_display)

    def on_double_click(self, event):
        """더블클릭(터치 두 번) 시 Connect 동작"""
        if self.v2v_client.main_thread and self.v2v_client.main_thread.is_alive():
            self.v2v_client.stop()
            self.update_status_label("Status: Idle", "white")
        else:
            self.v2v_client.start()
            self.update_status_label("Status: Connecting...", "green")

    def toggle_receiver_mode(self):
        if self.v2v_client.main_thread and self.v2v_client.main_thread.is_alive():
            self.v2v_client.stop()
            self.update_status_label("Status: Idle", "white")
        else:
            self.v2v_client.start()
            self.update_status_label("Status: Connecting...", "green")

    def update_status_label(self, text, color="white"):
        self.status_label.config(text=text, fg=color)

    # --- 송신(Sender) 관련 메서드 (남겨두되 실행 안 됨) ---
    def monitor_incoming_connections(self):
        """백그라운드에서 핫스팟 접속을 계속 감시하는 스레드"""
        known_macs = set()
        print("[SENDER] Start monitoring for incoming connections... (disabled in rear vehicle)")
        while not self.stop_event.is_set():
            current_macs = set(self._get_connected_macs())
            new_macs = current_macs - known_macs
            for mac in new_macs:
                ip = self._get_ip_by_mac(mac)
                if ip:
                    print(f"[SENDER] (DISABLED) Detected device: {mac} | IP: {ip}")
            known_macs = current_macs
            time.sleep(5)

    def show_stream_confirmation(self, ip_address):
        """GUI 메인 스레드에서 실행되는 Yes/No 확인 창 (뒷차에서는 실행 안 됨)"""
        print(f"[INFO] show_stream_confirmation() called but disabled in rear vehicle (IP: {ip_address})")

    def _video_streaming_task(self, ip_address):
        """실제 영상 프레임을 UDP로 전송하는 스레드 작업"""
        print(f"[INFO] _video_streaming_task() disabled in rear vehicle. Ignoring request to stream to {ip_address}")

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

    def on_close(self):
        print("Closing application...")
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
