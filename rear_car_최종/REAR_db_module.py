# db_module.py
#--- 코드역할 : DB연결 + 차량 번호로 hotspot 주소 조회
#--- 실행환경 : PC  *MariaDB만 접근 가능하면 됨됨
import mysql.connector

def connect_db():
    return mysql.connector.connect(
        host='localhost',
        user='root',
        password='raspberry',
        database='v2v_db',
        charset='utf8mb4',
        collation='utf8mb4_general_ci'
    )

def get_hotspot_info_by_plate(plate_number: str):
    conn = connect_db()
    cursor = conn.cursor()
    cursor.execute("SELECT hotspot_ssid, pw FROM vehicle_info WHERE plate_number = %s", (plate_number,))
    result = cursor.fetchone()
    cursor.close()
    conn.close()
    if result:
        return {"ssid": result[0], "pw": result[1]}
    else:
        return None


def insert_vehicle(plate_number: str, hotspot_ssid: str):
    from datetime import datetime
    conn = connect_db()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO vehicle_info (plate_number, hotspot_ssid, registered_at)
        VALUES (%s, %s, %s)
    """, (plate_number, hotspot_ssid, datetime.now()))
    conn.commit()
    cursor.close()
    conn.close()
