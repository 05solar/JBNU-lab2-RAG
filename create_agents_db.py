import argparse
import json
import os
import sqlite3
from datetime import datetime


NOW = "2026-05-03T11:00:00+09:00"


AGENTS = [
    (
        "graduation",
        "graduation",
        "졸업 요건 상담",
        "학적 DB + 학칙 문서 검색을 결합해 개인 맞춤 졸업 요건을 분석합니다.",
        "🎓",
        1,
    ),
    (
        "books",
        "books",
        "도서 추천 에이전트",
        "도서 DB + 리뷰 + 대출 이력을 활용해 취향 기반 도서를 추천합니다.",
        "📚",
        1,
    ),
    (
        "facilities",
        "facilities",
        "교내 시설 안내",
        "위치 DB + FAQ 문서를 결합해 교내 시설 위치와 이용 정보를 안내합니다.",
        "🏫",
        1,
    ),
]


USERS = [
    (
        "u001",
        "김전북",
        "202312345",
        "공과대학",
        "컴퓨터인공지능학부",
        2023,
        3,
        "전주캠퍼스",
        "재학생",
    ),
    (
        "u002",
        "이새내기",
        "202612001",
        "인문대학",
        "국어국문학과",
        2026,
        1,
        "전주캠퍼스",
        "신입생",
    ),
]


STUDENTS = [
    ("s001", "u001", "202312345", "컴퓨터인공지능학부", "인공지능전공", 2023, 2023, 3, 5),
    ("s002", "u002", "202612001", "국어국문학과", "국어국문학전공", 2026, 2026, 1, 1),
]


GRADUATION_REQUIREMENTS = [
    (
        "gr001",
        "컴퓨터인공지능학부",
        "인공지능전공",
        2023,
        130,
        21,
        45,
        15,
        24,
        25,
        1,
        0,
        1,
    ),
    (
        "gr002",
        "국어국문학과",
        "국어국문학전공",
        2026,
        130,
        18,
        42,
        18,
        24,
        28,
        1,
        0,
        0,
    ),
]


STUDENT_COURSES = [
    ("s001", "CSE1001", "컴퓨터프로그래밍기초", "2023-1", 3, "A0", "전공필수", 0),
    ("s001", "CSE1002", "자료구조", "2023-2", 3, "B+", "전공필수", 0),
    ("s001", "CSE2001", "알고리즘", "2024-1", 3, "B0", "전공필수", 0),
    ("s001", "CSE2101", "인공지능개론", "2024-2", 3, "A+", "전공선택", 0),
    ("s001", "CSE2201", "데이터베이스", "2024-2", 3, "A0", "전공선택", 0),
    ("s001", "GEN1001", "글쓰기", "2023-1", 3, "A0", "교양필수", 0),
    ("s001", "GEN1002", "영어", "2023-1", 3, "B+", "교양필수", 0),
    ("s001", "GEN2001", "인문학의이해", "2024-1", 3, "A0", "교양선택", 0),
    ("s001", "GEN2002", "창업과진로", "2024-2", 2, "P", "교양선택", 0),
]


CURRICULUM_COURSES = [
    ("CSE1001", "컴퓨터프로그래밍기초", 3, "전공필수", 1, 1, 1, "컴퓨터인공지능학부", 2023),
    ("CSE1002", "자료구조", 3, "전공필수", 1, 1, 2, "컴퓨터인공지능학부", 2023),
    ("CSE2001", "알고리즘", 3, "전공필수", 1, 2, 1, "컴퓨터인공지능학부", 2023),
    ("CSE2002", "운영체제", 3, "전공필수", 1, 2, 2, "컴퓨터인공지능학부", 2023),
    ("CSE3001", "컴퓨터네트워크", 3, "전공필수", 1, 3, 1, "컴퓨터인공지능학부", 2023),
    ("CSE3101", "머신러닝", 3, "전공선택", 0, 3, 1, "컴퓨터인공지능학부", 2023),
    ("CSE3201", "딥러닝", 3, "전공선택", 0, 3, 2, "컴퓨터인공지능학부", 2023),
    ("GEN1001", "글쓰기", 3, "교양필수", 1, 1, 1, "전체", 2023),
    ("GEN1002", "영어", 3, "교양필수", 1, 1, 1, "전체", 2023),
]


BOOKS = [
    (
        "b001",
        "혼자 공부하는 머신러닝+딥러닝",
        "박해선",
        "한빛미디어",
        2023,
        "9791169210287",
        "AI/머신러닝",
        "머신러닝,딥러닝,파이썬,입문",
        "파이썬 기반 머신러닝과 딥러닝 입문서",
        "입문",
        "중앙도서관",
        1,
    ),
    (
        "b002",
        "밑바닥부터 시작하는 딥러닝",
        "사이토 고키",
        "한빛미디어",
        2022,
        "9788968484636",
        "AI/딥러닝",
        "딥러닝,신경망,수식,구현",
        "신경망을 직접 구현하며 이해하는 딥러닝 기본서",
        "중급",
        "공대분관",
        1,
    ),
    (
        "b003",
        "클린 코드",
        "로버트 C. 마틴",
        "인사이트",
        2013,
        "9788966260959",
        "프로그래밍",
        "소프트웨어공학,코드품질,리팩터링",
        "좋은 코드 작성 원칙과 사례를 다루는 개발 필독서",
        "중급",
        "중앙도서관",
        0,
    ),
    (
        "b004",
        "데이터베이스 개론",
        "김연희",
        "한빛아카데미",
        2024,
        "9791156646329",
        "데이터베이스",
        "SQL,관계형DB,정규화",
        "데이터베이스 기초 이론과 SQL 실습서",
        "입문",
        "공대분관",
        1,
    ),
]


BOOK_REVIEWS = [
    ("r001", "b001", "u001", 5, "AI 입문자가 따라가기 좋고 코드 예제가 많습니다.", "2026-03-12"),
    ("r002", "b002", "u001", 4, "수식이 있지만 구현 중심이라 이해에 도움이 됩니다.", "2026-03-20"),
    ("r003", "b003", "u001", 5, "팀 프로젝트 전에 읽으면 코드 리뷰에 도움이 됩니다.", "2026-04-01"),
]


USER_INTERESTS = [
    ("u001", "인공지능", "전공서,실습서", "입문~중급", "머신러닝 딥러닝 파이썬"),
    ("u002", "문학", "소설,비평", "입문", "한국문학 글쓰기"),
]


LOAN_HISTORY = [
    ("u001", "b001", "2026-03-01", "2026-03-15", 1),
    ("u001", "b004", "2026-04-05", None, 0),
    ("u002", "b003", "2026-04-10", "2026-04-20", 0),
]


CAMPUS_FACILITIES = [
    (
        "f001",
        "중앙도서관",
        "중앙도서관",
        "전주캠퍼스",
        "1~5층",
        "",
        "도서관",
        "09:00~22:00",
        "063-270-3465",
        "자료 열람, 대출, 스터디룸, 전자자료 이용 가능",
    ),
    (
        "f002",
        "학생식당",
        "후생관",
        "전주캠퍼스",
        "1층",
        "101",
        "식당",
        "11:00~14:00, 17:00~19:00",
        "063-270-0001",
        "점심과 저녁 식사를 제공하는 교내 식당",
    ),
    (
        "f003",
        "프린트실",
        "제1학생회관",
        "전주캠퍼스",
        "2층",
        "204",
        "편의시설",
        "09:00~18:00",
        "063-270-0002",
        "흑백/컬러 출력과 스캔 이용 가능",
    ),
    (
        "f004",
        "보건진료소",
        "진수당",
        "전주캠퍼스",
        "1층",
        "105",
        "의료",
        "09:00~18:00",
        "063-270-3521",
        "간단한 진료, 응급 처치, 건강 상담 제공",
    ),
]


FACILITY_LOCATIONS = [
    ("f001", 35.8461, 127.1298, "전북 전주시 덕진구 백제대로 567 중앙도서관", "중앙도서관 정류장", "정문에서 직진 후 본관 오른쪽"),
    ("f002", 35.8453, 127.1305, "전북 전주시 덕진구 백제대로 567 후생관", "후생관 정류장", "중앙도서관에서 학생회관 방향 도보 3분"),
    ("f003", 35.8448, 127.1310, "전북 전주시 덕진구 백제대로 567 제1학생회관", "학생회관 정류장", "후생관 옆 건물 2층"),
    ("f004", 35.8467, 127.1289, "전북 전주시 덕진구 백제대로 567 진수당", "진수당 정류장", "본관 뒤편 진수당 1층"),
]


FACILITY_FAQ = [
    ("faq001", "f001", "도서 대출은 몇 권까지 가능한가요?", "학부생은 보통 10권까지 대출 가능하며 기간은 14일입니다.", "도서관"),
    ("faq002", "f001", "스터디룸 예약은 어떻게 하나요?", "도서관 홈페이지에서 로그인 후 스터디룸 예약 메뉴를 이용합니다.", "도서관"),
    ("faq003", "f002", "학생식당 저녁도 운영하나요?", "학기 중 평일 17:00~19:00에 저녁 운영합니다.", "식당"),
    ("faq004", "f003", "프린트는 카드 결제 가능한가요?", "프린트실 키오스크에서 카드 결제와 모바일 결제를 지원합니다.", "편의시설"),
    ("faq005", "f004", "보건진료소에서 상비약을 받을 수 있나요?", "간단한 증상 상담 후 상비약 제공이 가능합니다.", "의료"),
]


FACILITY_STATUS = [
    ("f001", 1, "보통", 1, NOW),
    ("f002", 1, "혼잡", 0, NOW),
    ("f003", 1, "여유", 0, NOW),
    ("f004", 1, "여유", 1, NOW),
]


DOCUMENTS = [
    ("d001", "2023 컴퓨터인공지능학부 졸업요건", "graduation", "docs/graduation_2023.pdf", "pdf", NOW),
    ("d002", "도서관 이용 FAQ", "books", "docs/library_faq.pdf", "pdf", NOW),
    ("d003", "교내 시설 이용 안내", "facilities", "docs/facilities_faq.pdf", "pdf", NOW),
]


DOCUMENT_CHUNKS = [
    (
        "dc001",
        "d001",
        "graduation",
        1,
        "컴퓨터인공지능학부 2023 교육과정 졸업 최소 학점은 130학점이며 전공필수 21학점, 전공선택 45학점 이상을 이수해야 한다.",
        None,
        "policy",
        {"department": "컴퓨터인공지능학부", "year": 2023},
    ),
    (
        "dc002",
        "d002",
        "books",
        3,
        "AI 입문자는 파이썬 기초와 머신러닝 실습서부터 시작하는 것을 권장한다. 대출 가능 여부와 리뷰 평점을 함께 고려한다.",
        None,
        "guide",
        {"topic": "AI 도서 추천"},
    ),
    (
        "dc003",
        "d003",
        "facilities",
        2,
        "중앙도서관은 전주캠퍼스 중심부에 있으며 자료 열람, 대출, 스터디룸 예약을 제공한다.",
        None,
        "faq",
        {"facility_id": "f001"},
    ),
]


AGENT_SESSIONS = [
    ("sess001", "u001", "graduation", "2026-05-03T10:00:00+09:00", "2026-05-03T10:05:00+09:00"),
    ("sess002", "u001", "books", "2026-05-03T10:10:00+09:00", "2026-05-03T10:12:00+09:00"),
    ("sess003", "u001", "facilities", "2026-05-03T10:20:00+09:00", "2026-05-03T10:22:00+09:00"),
]


AGENT_MESSAGES = [
    (
        "msg001",
        "sess001",
        "graduation",
        "user",
        "나 졸업하려면 뭐 부족해?",
        json.dumps([], ensure_ascii=False),
        json.dumps({}, ensure_ascii=False),
        "2026-05-03T10:00:05+09:00",
    ),
    (
        "msg002",
        "sess001",
        "graduation",
        "assistant",
        "현재 더미 데이터 기준으로 전공필수와 전공선택 학점이 부족합니다.",
        json.dumps([{"table": "graduation_requirements", "id": "gr001"}], ensure_ascii=False),
        json.dumps({"latency_ms": 830, "tokens": 420}, ensure_ascii=False),
        "2026-05-03T10:00:12+09:00",
    ),
]


SCHEMA = [
    """
    CREATE TABLE IF NOT EXISTS users (
        user_id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        student_no TEXT,
        college TEXT,
        department TEXT,
        admission_year INTEGER,
        grade INTEGER,
        campus TEXT,
        user_type TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS agents (
        agent_id TEXT PRIMARY KEY,
        agent_type TEXT NOT NULL UNIQUE,
        name TEXT NOT NULL,
        description TEXT,
        icon TEXT,
        enabled INTEGER NOT NULL DEFAULT 1
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS agent_sessions (
        session_id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL,
        agent_type TEXT NOT NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        FOREIGN KEY (user_id) REFERENCES users(user_id),
        FOREIGN KEY (agent_type) REFERENCES agents(agent_type)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS agent_messages (
        message_id TEXT PRIMARY KEY,
        session_id TEXT NOT NULL,
        agent_type TEXT NOT NULL,
        role TEXT NOT NULL,
        content TEXT NOT NULL,
        sources TEXT,
        metrics TEXT,
        created_at TEXT NOT NULL,
        FOREIGN KEY (session_id) REFERENCES agent_sessions(session_id),
        FOREIGN KEY (agent_type) REFERENCES agents(agent_type)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS documents (
        document_id TEXT PRIMARY KEY,
        title TEXT NOT NULL,
        category TEXT,
        file_path TEXT,
        source_type TEXT,
        uploaded_at TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS document_chunks (
        chunk_id TEXT PRIMARY KEY,
        document_id TEXT NOT NULL,
        agent_type TEXT NOT NULL,
        page INTEGER,
        text TEXT NOT NULL,
        embedding_id TEXT,
        chunk_type TEXT,
        metadata TEXT,
        FOREIGN KEY (document_id) REFERENCES documents(document_id),
        FOREIGN KEY (agent_type) REFERENCES agents(agent_type)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS students (
        student_id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL,
        student_no TEXT,
        department TEXT,
        major TEXT,
        admission_year INTEGER,
        curriculum_year INTEGER,
        current_grade INTEGER,
        completed_semester INTEGER,
        FOREIGN KEY (user_id) REFERENCES users(user_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS graduation_requirements (
        requirement_id TEXT PRIMARY KEY,
        department TEXT NOT NULL,
        major TEXT,
        curriculum_year INTEGER NOT NULL,
        min_total_credits INTEGER,
        major_required_credits INTEGER,
        major_elective_credits INTEGER,
        general_required_credits INTEGER,
        general_elective_credits INTEGER,
        free_elective_credits INTEGER,
        thesis_required INTEGER,
        graduation_exam_required INTEGER,
        foreign_language_required INTEGER
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS student_courses (
        student_id TEXT NOT NULL,
        course_code TEXT NOT NULL,
        course_name TEXT NOT NULL,
        semester TEXT,
        credits INTEGER,
        grade TEXT,
        category TEXT,
        retaken INTEGER DEFAULT 0,
        FOREIGN KEY (student_id) REFERENCES students(student_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS curriculum_courses (
        course_code TEXT NOT NULL,
        course_name TEXT NOT NULL,
        credits INTEGER,
        category TEXT,
        required INTEGER,
        open_grade INTEGER,
        open_semester INTEGER,
        department TEXT,
        curriculum_year INTEGER,
        PRIMARY KEY (course_code, department, curriculum_year)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS books (
        book_id TEXT PRIMARY KEY,
        title TEXT NOT NULL,
        author TEXT,
        publisher TEXT,
        published_year INTEGER,
        isbn TEXT,
        category TEXT,
        keywords TEXT,
        description TEXT,
        difficulty TEXT,
        library TEXT,
        available INTEGER
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS book_reviews (
        review_id TEXT PRIMARY KEY,
        book_id TEXT NOT NULL,
        user_id TEXT,
        rating INTEGER,
        content TEXT,
        created_at TEXT,
        FOREIGN KEY (book_id) REFERENCES books(book_id),
        FOREIGN KEY (user_id) REFERENCES users(user_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS user_interests (
        user_id TEXT PRIMARY KEY,
        interests TEXT,
        preferred_genres TEXT,
        preferred_difficulty TEXT,
        recent_keywords TEXT,
        FOREIGN KEY (user_id) REFERENCES users(user_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS loan_history (
        user_id TEXT NOT NULL,
        book_id TEXT NOT NULL,
        loan_date TEXT,
        return_date TEXT,
        extended INTEGER DEFAULT 0,
        FOREIGN KEY (user_id) REFERENCES users(user_id),
        FOREIGN KEY (book_id) REFERENCES books(book_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS campus_facilities (
        facility_id TEXT PRIMARY KEY,
        facility_name TEXT NOT NULL,
        building_name TEXT,
        campus TEXT,
        floor TEXT,
        room TEXT,
        category TEXT,
        opening_hours TEXT,
        phone TEXT,
        description TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS facility_locations (
        facility_id TEXT PRIMARY KEY,
        latitude REAL,
        longitude REAL,
        address TEXT,
        nearest_stop TEXT,
        directions TEXT,
        FOREIGN KEY (facility_id) REFERENCES campus_facilities(facility_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS facility_faq (
        faq_id TEXT PRIMARY KEY,
        facility_id TEXT NOT NULL,
        question TEXT NOT NULL,
        answer TEXT NOT NULL,
        category TEXT,
        FOREIGN KEY (facility_id) REFERENCES campus_facilities(facility_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS facility_status (
        facility_id TEXT PRIMARY KEY,
        is_open INTEGER,
        congestion TEXT,
        reservable INTEGER,
        updated_at TEXT,
        FOREIGN KEY (facility_id) REFERENCES campus_facilities(facility_id)
    )
    """,
]


TABLES = [
    "agent_messages",
    "agent_sessions",
    "document_chunks",
    "documents",
    "facility_status",
    "facility_faq",
    "facility_locations",
    "campus_facilities",
    "loan_history",
    "user_interests",
    "book_reviews",
    "books",
    "curriculum_courses",
    "student_courses",
    "graduation_requirements",
    "students",
    "agents",
    "users",
]


def create_db(db_path="agents.db", reset=True):
    db_path = os.path.abspath(db_path)
    if reset and os.path.exists(db_path):
        os.remove(db_path)

    conn = sqlite3.connect(db_path)
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        cur = conn.cursor()
        for statement in SCHEMA:
            cur.execute(statement)

        for table in TABLES:
            cur.execute(f"DELETE FROM {table}")

        cur.executemany("INSERT INTO users VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", USERS)
        cur.executemany("INSERT INTO agents VALUES (?, ?, ?, ?, ?, ?)", AGENTS)
        cur.executemany("INSERT INTO students VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", STUDENTS)
        cur.executemany(
            "INSERT INTO graduation_requirements VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            GRADUATION_REQUIREMENTS,
        )
        cur.executemany("INSERT INTO student_courses VALUES (?, ?, ?, ?, ?, ?, ?, ?)", STUDENT_COURSES)
        cur.executemany("INSERT INTO curriculum_courses VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", CURRICULUM_COURSES)
        cur.executemany("INSERT INTO books VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", BOOKS)
        cur.executemany("INSERT INTO book_reviews VALUES (?, ?, ?, ?, ?, ?)", BOOK_REVIEWS)
        cur.executemany("INSERT INTO user_interests VALUES (?, ?, ?, ?, ?)", USER_INTERESTS)
        cur.executemany("INSERT INTO loan_history VALUES (?, ?, ?, ?, ?)", LOAN_HISTORY)
        cur.executemany("INSERT INTO campus_facilities VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", CAMPUS_FACILITIES)
        cur.executemany("INSERT INTO facility_locations VALUES (?, ?, ?, ?, ?, ?)", FACILITY_LOCATIONS)
        cur.executemany("INSERT INTO facility_faq VALUES (?, ?, ?, ?, ?)", FACILITY_FAQ)
        cur.executemany("INSERT INTO facility_status VALUES (?, ?, ?, ?, ?)", FACILITY_STATUS)
        cur.executemany("INSERT INTO documents VALUES (?, ?, ?, ?, ?, ?)", DOCUMENTS)
        cur.executemany(
            "INSERT INTO document_chunks VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    chunk_id,
                    document_id,
                    agent_type,
                    page,
                    text,
                    embedding_id,
                    chunk_type,
                    json.dumps(metadata, ensure_ascii=False),
                )
                for chunk_id, document_id, agent_type, page, text, embedding_id, chunk_type, metadata in DOCUMENT_CHUNKS
            ],
        )
        cur.executemany("INSERT INTO agent_sessions VALUES (?, ?, ?, ?, ?)", AGENT_SESSIONS)
        cur.executemany("INSERT INTO agent_messages VALUES (?, ?, ?, ?, ?, ?, ?, ?)", AGENT_MESSAGES)

        conn.commit()
        counts = {table: cur.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in reversed(TABLES)}
    finally:
        conn.close()

    return db_path, counts


def main():
    parser = argparse.ArgumentParser(description="Create multi-agent demo SQLite DB")
    parser.add_argument("--db", default="agents.db", help="Output SQLite DB path")
    parser.add_argument("--keep", action="store_true", help="Do not delete an existing DB first")
    args = parser.parse_args()

    db_path, counts = create_db(args.db, reset=not args.keep)
    print(f"DB 생성 완료: {db_path}")
    for table, count in counts.items():
        print(f"- {table}: {count}")


if __name__ == "__main__":
    main()
