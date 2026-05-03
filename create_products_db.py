import os
import sqlite3


SEED_DATA = [
    (1, "맥북 프로 16인치 M3", "노트북", 3290000, 12, "애플 M3 Pro 칩 탑재, 18GB 통합 메모리, 512GB SSD"),
    (2, "LG 그램 17인치", "노트북", 1890000, 25, "17인치 대화면, 1.35kg 초경량, 인텔 코어 i7 13세대"),
    (3, "갤럭시북4 프로", "노트북", 2150000, 8, "인텔 울트라9, OLED 디스플레이, S펜 호환"),
    (4, "아이패드 프로 13인치", "태블릿", 1750000, 30, "M4 칩, 미니 LED 디스플레이, 애플펜슬 프로 호환"),
    (5, "갤럭시 탭 S10", "태블릿", 980000, 0, "AMOLED 디스플레이, S펜 기본 제공, 2K 해상도"),
    (6, "아이폰 16 Pro", "스마트폰", 1550000, 18, "A18 Pro 칩, 티타늄 프레임, 5배 망원 카메라"),
    (7, "갤럭시 S25 울트라", "스마트폰", 1690000, 22, "스냅드래곤 8 Gen 4, 200MP 카메라, S펜 내장"),
    (8, "에어팟 프로 2", "오디오", 359000, 50, "액티브 노이즈 캔슬링, USB-C 충전, 공간 음향"),
    (9, "소니 WH-1000XM5", "오디오", 549000, 15, "업계 최고 노이즈 캔슬링, 30시간 재생"),
    (10, "버즈 프로 3", "오디오", 329000, 40, "24비트 무손실 오디오, IPX7 방수"),
    (11, "애플워치 시리즈 10", "웨어러블", 599000, 5, "항상 켜져 있는 디스플레이, 혈중 산소 측정"),
    (12, "갤럭시 워치 7", "웨어러블", 429000, 35, "체성분 측정, 슬립 코칭, 60시간 배터리"),
    (13, "닌텐도 스위치 OLED", "게임기", 415000, 60, "7인치 OLED 디스플레이, 64GB 내장 저장공간"),
    (14, "플레이스테이션 5 Pro", "게임기", 869000, 3, "8K 출력 지원, 2TB SSD, AI 업스케일링"),
    (15, "키크론 K6 키보드", "주변기기", 159000, 80, "무선 기계식, 핫스왑 지원, 70% 컴팩트 배열"),
    (16, "로지텍 MX Master 3S", "주변기기", 149000, 45, "무소음 클릭, 8000 DPI, 멀티 디바이스 연결"),
    (17, "LG 울트라기어 27GR95", "모니터", 899000, 10, "27인치 4K OLED, 240Hz, 0.03ms 응답"),
    (18, "삼성 오디세이 G9", "모니터", 1490000, 6, "49인치 듀얼 QHD, 240Hz, 1000R 곡률"),
    (19, "애플 스튜디오 디스플레이", "모니터", 1990000, 14, "27인치 5K, P3 광색역, 600 니트"),
    (20, "한컴 빈폴 백팩", "액세서리", 89000, 100, "15.6인치 노트북 수납, 발수 처리, USB 충전 포트"),
]


def create_db(db_path="products.db", reset=True):
    db_path = os.path.abspath(db_path)
    if reset and os.path.exists(db_path):
        os.remove(db_path)

    conn = sqlite3.connect(db_path)
    try:
        cur = conn.cursor()
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS products (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                category TEXT NOT NULL,
                price INTEGER NOT NULL,
                stock INTEGER NOT NULL,
                description TEXT
            )
            """
        )
        cur.execute("DELETE FROM products")
        cur.executemany("INSERT INTO products VALUES (?, ?, ?, ?, ?, ?)", SEED_DATA)
        conn.commit()

        count = cur.execute("SELECT COUNT(*) FROM products").fetchone()[0]
        by_category = cur.execute(
            "SELECT category, COUNT(*) FROM products GROUP BY category ORDER BY category"
        ).fetchall()
    finally:
        conn.close()

    return db_path, count, by_category


def main():
    db_path, count, by_category = create_db()
    print(f"DB 생성 완료: {db_path}")
    print(f"전체 상품 수: {count}")
    print("카테고리별:")
    for category, n in by_category:
        print(f"  - {category}: {n}개")


if __name__ == "__main__":
    main()
