#v2v_logic.py
import threading
import time
from enum import Enum, auto
import queue 

# --- 프로젝트 모듈 임포트 ---
from ocr_module import scan_frame_for_plate
from db_module import get_hotspot_info_by_plate
from wifi_connect import connect_to_hotspot
from receiver import start_receiver

# --- 상태를 명확하게 정의하기 위한 Enum 클래스 ---
class State(Enum):
    SCANNING = auto()      # 연결할 차량을 스캔하는 상태
    CONNECTING = auto()    # 특정 차량에 연결을 시도하는 상태
    RECEIVING = auto()     # 영상 수신 및 전환 감시를 동시에 하는 상태

class V2VClientLogic:
    """
    V2V 수신 기능의 모든 핵심 로직을 관리하는 클래스.
    '상태 머신' 기반으로 진정한 '자동 연결 전환'을 구현합니다.
    """
    def __init__(self, picam2_device, frame_queue, status_update_callback):
        self.picam2 = picam2_device
        self.frame_queue = frame_queue
        self.update_status = status_update_callback

        self.main_thread = None
        self.stop_event = threading.Event()
        
        self.is_receiving = False
        self.current_plate = None

    def start(self):
        """수신 모드를 시작합니다."""
        if self.main_thread and self.main_thread.is_alive():
            return
        self.stop_event.clear()
        self.main_thread = threading.Thread(target=self._state_machine_loop, daemon=True)
        self.main_thread.start()

    def stop(self):
        """수신 모드를 중지합니다."""
        self.update_status("Status: Disconnecting...")
        self.stop_event.set()
        if self.main_thread:
            self.main_thread.join(timeout=2)
        self.is_receiving = False
        self.current_plate = None
        self.update_status("Status: Idle")
        print("[Logic] V2V Client logic stopped.")

    def _state_machine_loop(self):
        """
        프로그램의 핵심 상태를 관리하는 메인 루프입니다.
        """
        state = State.SCANNING
        target_plate = None
        target_info = None

        while not self.stop_event.is_set():
            if state == State.SCANNING:
                self.is_receiving = False
                self.current_plate = None
                self.update_status("Status: Scanning for front vehicle...")
                target_plate, target_info = self._find_vehicle_to_connect()
                if target_plate:
                    state = State.CONNECTING # 차량을 찾았으면 '연결' 상태로 전환
                else:
                    break # 스캔 중단 (사용자가 취소)

            elif state == State.CONNECTING:
                self.update_status(f"Status: Connecting to {target_plate}...")
                if connect_to_hotspot(target_info['ssid'], target_info.get('pw', '')):
                    self.current_plate = target_plate
                    state = State.RECEIVING # 연결 성공 시 '수신' 상태로 전환
                else:
                    self.update_status(f"Status: Wi-Fi to {target_plate} failed. Rescanning...", "red")
                    time.sleep(3)
                    state = State.SCANNING # 연결 실패 시 다시 '스캔' 상태로

            elif state == State.RECEIVING:
                self.is_receiving = True
                self.update_status(f"Status: Connected to {self.current_plate}. Receiving...", "green")
                
                # '수신'과 '감시'를 동시에 시작하고, 새로운 차량 정보가 반환되면 받음
                new_target = self._start_receiving_and_monitoring()
                
                if new_target:
                    # 새로운 차량이 감지되어 전환해야 하는 경우
                    target_plate, target_info = new_target
                    state = State.CONNECTING # '연결' 상태로 전환
                else:
                    # 연결이 그냥 끊기거나 사용자가 취소한 경우
                    state = State.SCANNING # 다시 '스캔' 상태로

    def _find_vehicle_to_connect(self):
        """등록된 차량을 찾을 때까지 계속 스캔합니다."""
        while not self.stop_event.is_set():
            frame = self.picam2.capture_array()
            plate, info = scan_frame_for_plate(frame, get_hotspot_info_by_plate)
            if plate:
                return plate, info
            time.sleep(0.1)
        return None, None

    def _start_receiving_and_monitoring(self):
        """
        영상 수신 스레드와 '자동 전환' 감시 스레드를 동시에 시작합니다.
        감시 스레드가 새로운 차를 찾으면 그 정보를 반환하고,
        연결이 그냥 끊기면 None을 반환합니다.
        """
        new_target_queue = queue.Queue() # 감시 스레드가 찾은 새 차량 정보를 전달할 큐
        internal_stop_event = threading.Event()

        receiver_thread = threading.Thread(
            target=start_receiver, 
            args=(self.frame_queue.put, internal_stop_event), 
            daemon=True
        )
        monitor_thread = threading.Thread(
            target=self._monitor_for_switch,
            args=(internal_stop_event, new_target_queue),
            daemon=True
        )

        receiver_thread.start()
        monitor_thread.start()

        # 외부 중단 신호가 오거나, 수신 스레드가 끝날 때까지 대기
        while receiver_thread.is_alive() and not self.stop_event.is_set():
            time.sleep(0.5)
        
        internal_stop_event.set()
        receiver_thread.join(timeout=1)
        monitor_thread.join(timeout=1)

        try:
            # 큐에서 새로운 차량 정보를 가져옴
            return new_target_queue.get_nowait()
        except queue.Empty:
            # 큐가 비어있으면, 자동 전환이 아니라 그냥 연결이 끊긴 것
            return None

    def _monitor_for_switch(self, internal_stop_event, new_target_queue):
        """
        백그라운드에서 새로운 차량을 감시하고, 찾으면 큐에 넣고 스레드를 종료합니다.
        """
        print(f"[Monitor] Started monitoring (current: {self.current_plate}).")
        while not self.stop_event.is_set() and not internal_stop_event.is_set():
            frame = self.picam2.capture_array()
            new_plate, new_info = scan_frame_for_plate(frame, get_hotspot_info_by_plate)

            if new_plate and new_plate != self.current_plate:
                print(f"[Monitor] New vehicle {new_plate} detected! Triggering switch.")
                # 새로운 목표 정보를 큐에 넣음
                new_target_queue.put((new_plate, new_info))
                # 내부 스레드들(자신과 리시버)에 중지 신호
                internal_stop_event.set()
                break # 감시 종료
            
            time.sleep(2)
        print("[Monitor] Monitoring stopped.")

