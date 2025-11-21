import socket
import pickle
import queue
import time

def start_receiver(frame_sink, stop_event):
    """
    UDP 기반 영상 수신 루프.
    - frame_sink: Queue 객체 또는 put 함수 (v2v_logic에서 전달)
    - stop_event: threading.Event
    전략:
      1) 소켓 버퍼에서 마지막 패킷만 디코드 → 누적 지연 제거
      2) Queue 타입이면 오래된 항목 제거 / 함수 타입이면 바로 전달
      3) OCR 스캔 루프와 완전 호환
    """
    udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    udp.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4 * 1024 * 1024)
    udp.bind(('0.0.0.0', 8485))
    udp.settimeout(0.005)

    is_queue = isinstance(frame_sink, queue.Queue)
    print("[UDP] Waiting for video frames...")

    while not stop_event.is_set():
        try:
            # 최소 한 개 수신
            data, _ = udp.recvfrom(65536)
            latest = data

            # 버퍼 비우기 (가장 최근 프레임만)
            while True:
                try:
                    data, _ = udp.recvfrom(65536)
                    latest = data
                except socket.timeout:
                    break

            try:
                frame = pickle.loads(latest)
            except Exception:
                continue

            if is_queue:
                # Queue 모드: 오래된 프레임 삭제 후 추가
                try:
                    while not frame_sink.empty():
                        frame_sink.get_nowait()
                    frame_sink.put_nowait(frame)
                except queue.Full:
                    pass
            else:
                # 함수 콜백 모드
                try:
                    frame_sink(frame)
                except Exception as e:
                    print(f"[UDP] Frame sink error: {e}")

        except socket.timeout:
            time.sleep(0.001)
            continue
        except Exception as e:
            print(f"[UDP] Receiver error: {e}")
            break

    udp.close()
    print("[UDP] Receiver socket closed.")
