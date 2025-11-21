import socket
import pickle

def start_receiver(frame_callback, stop_event):
    """
    UDP-based frame receiver that can be stopped gracefully.
    - frame_callback: A function to handle the received numpy array frame.
    - stop_event: A threading.Event to signal when to stop the loop.
    """
    udp_socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    # Increase the receive buffer size to reduce the chance of packet loss
    udp_socket.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4 * 1024 * 1024)
    udp_socket.bind(('0.0.0.0', 8485))
    # Set a timeout on the socket to make it non-blocking
    udp_socket.settimeout(1.0) 

    print("[UDP] Waiting for video frames...")

    while not stop_event.is_set():
        try:
            data, addr = udp_socket.recvfrom(65536) # Max UDP datagram size
            try:
                frame = pickle.loads(data)
                frame_callback(frame)
            except Exception as e:
                print(f"Frame decode error: {e}")
        except socket.timeout:
            # A timeout is expected and normal. It allows the loop to check the stop_event.
            continue
        except Exception as e:
            print(f"Receiver error: {e}")
            break
            
    udp_socket.close()
    print("[UDP] Receiver socket closed.")





