# ocr_module.py
import cv2
import numpy as np
import pytesseract
import time
from picamera2 import Picamera2

# --- 전역 변수 및 상수 (기존과 동일) ---
_picam2 = None 
SHARPEN_KERNEL = np.array([[0, -1, 0], [-1, 5, -1], [0, -1, 0]], np.float32)
CHAR_MAP = {"I": "1", "l": "1", "|": "1", "!": "1", "T": "1"}

# --- 이미지 처리 함수들 (기존과 동일) ---
def simple_threshold(img):
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    blur = cv2.GaussianBlur(gray, (5,5), 0)
    _, th = cv2.threshold(blur, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
    return th

def detect_plate_contour(th):
    cnts, _ = cv2.findContours(th, cv2.RETR_TREE, cv2.CHAIN_APPROX_SIMPLE)
    for c in sorted(cnts, key=cv2.contourArea, reverse=True)[:10]:
        peri = cv2.arcLength(c, True)
        approx = cv2.approxPolyDP(c, 0.018 * peri, True)
        if len(approx) == 4:
            x, y, w, h = cv2.boundingRect(approx)
            if 3.5 < w/h < 6.5 and w*h > 2000:
                return approx, (x, y, w, h)
    return None, None

def run_ocr(image) -> str:
    img = cv2.filter2D(image, -1, SHARPEN_KERNEL)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    _, th = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    raw = pytesseract.image_to_string(th, lang='kor', config='--oem 3 --psm 7').strip()
    filtered = ''.join(CHAR_MAP.get(c, c) for c in raw if ('가' <= c <= '힣') or c.isdigit())
    idxs = [i for i, c in enumerate(filtered) if '가' <= c <= '힣']
    if len(idxs) == 1:
        i = idxs[0]
        pre, post = filtered[:i], filtered[i+1:]
        if pre.isdigit() and len(pre) in (2, 3) and post.isdigit() and len(post) == 4:
            return filtered
    return ""

def _init_camera():
    # 이 함수는 이제 통합 앱에서 직접 카메라를 관리하므로 사용되지 않습니다.
    # 하지만 혹시 모르니 남겨둡니다.
    global _picam2
    if _picam2 is None:
        _picam2 = Picamera2()
        cfg = _picam2.create_preview_configuration(main={"format": "XRGB8888", "size": (640, 480)})
        _picam2.configure(cfg)
        _picam2.start()
        time.sleep(1)
    return _picam2

# --- 핵심 변경: 프레임 단위 스캔 함수 ---
def scan_frame_for_plate(frame, db_lookup_func):
    """
    한 장의 프레임을 입력받아 등록된 번호판이 있는지 스캔합니다.
    화면을 띄우지 않으며, 블로킹되지 않습니다.
    인식 성공 시 (plate, info) 반환, 실패 시 (None, None) 반환.
    """
    th = simple_threshold(frame)
    approx, bbox = detect_plate_contour(th)

    if approx is not None:
        x, y, w, h = bbox
        # OCR은 RGB 프레임을 사용해야 정확도가 높습니다.
        # Picamera2의 'XRGB8888' 포맷은 OpenCV에서는 BGR로 읽힐 수 있으므로 변환이 필요할 수 있습니다.
        # main 앱에서 capture_array("main")을 RGB로 사용하므로 여기서는 변환이 필요 없습니다.
        roi = frame[y:y+h, x:x+w]
        plate = run_ocr(roi)
        if plate:
            info = db_lookup_func(plate)
            if info:
                # 등록된 번호판을 찾았을 때만 반환
                return plate, info
    return None, None

