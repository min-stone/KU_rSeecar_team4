# wifi_connect.py
# 역할: SSID 및 비밀번호 기반 Wi-Fi 연결 시도 (NetworkManager 기반)
# 실행환경: Raspberry Pi (NetworkManager 활성화되어 있어야 함)

import os

def connect_to_hotspot(ssid: str, password: str = None):
    ssid = ssid.strip()
    password = password.strip() if password else ""

    print("Connecting to Wi-Fi...")
    print(f"  SSID    : {ssid}")
    print(f"  Password: {password if password else '(None)'}")

    if password:
        cmd = f'nmcli device wifi connect "{ssid}" password "{password}"'
    else:
        cmd = f'nmcli device wifi connect "{ssid}"'

    print("Running:", cmd)
    result = os.system(cmd)

    return result == 0
