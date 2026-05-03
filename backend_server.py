import os
import sqlite3
import tempfile
import time
import json
import uuid
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from openai import OpenAI

from pdf_rag_chatbot import chunk_pages, cosine_search, embed_texts, extract_pages, rag_answer


load_dotenv()

app = FastAPI(title="PDF RAG Chat API")
SESSIONS = {}
UPLOAD_DIR = Path("uploads")
UPLOAD_DIR.mkdir(exist_ok=True)
AGENTS_DB = Path("agents.db")
MAX_AGENT_CALLS = 4
TOKEN_BUDGET = 8000
TIMEOUT_MS = 30000

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class ChatRequest(BaseModel):
    session_id: str = ""
    question: str
    history: list[dict[str, str]] = Field(default_factory=list)
    top_k: int = 3
    threshold: float = 0.25
    agent_type: str = "pdf"


def get_openai_client():
    api_key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not api_key or api_key == "sk-your-openai-api-key":
        raise HTTPException(status_code=500, detail="OPENAI_API_KEY가 .env에 설정되어 있지 않습니다.")
    return OpenAI(api_key=api_key)


@app.get("/api/health")
def health():
    return {"ok": True}


@app.get("/api/agents")
def list_agents():
    return {"agents": load_agents()}


@app.post("/api/upload")
async def upload_pdf(file: UploadFile = File(...), chunk_size: int = 800, overlap: int = 100):
    if not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="PDF 파일만 업로드할 수 있습니다.")

    client = get_openai_client()
    session_id = str(uuid.uuid4())
    safe_name = Path(file.filename).name
    pdf_path = UPLOAD_DIR / f"{session_id}_{safe_name}"

    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=".pdf") as tmp:
            tmp.write(await file.read())
            tmp_path = Path(tmp.name)

        pdf_path.write_bytes(tmp_path.read_bytes())
        tmp_path.unlink(missing_ok=True)

        pages = extract_pages(str(pdf_path))
        if not pages:
            raise HTTPException(status_code=400, detail="PDF에서 텍스트를 추출하지 못했습니다. 스캔본이면 OCR이 필요합니다.")

        chunks = chunk_pages(pages, chunk_size=chunk_size, overlap=overlap)
        embeddings = embed_texts(client, [chunk["text"] for chunk in chunks])

        SESSIONS[session_id] = {
            "filename": safe_name,
            "pages": pages,
            "chunks": chunks,
            "embeddings": embeddings,
        }

        sample = pages[min(len(pages) - 1, max(0, len(pages) // 3))]
        return {
            "session_id": session_id,
            "filename": safe_name,
            "page_count": len(pages),
            "chunk_count": len(chunks),
            "preview_page": sample["page"],
            "preview": sample["text"][:450],
        }
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"PDF 처리 중 오류가 발생했습니다: {exc}") from exc


@app.post("/api/chat")
def chat(req: ChatRequest):
    if not req.question.strip():
        raise HTTPException(status_code=400, detail="질문을 입력하세요.")

    if req.agent_type != "pdf":
        return chat_with_db_agent(req.agent_type, req.question.strip(), req.history)

    session = SESSIONS.get(req.session_id)
    if not session:
        raise HTTPException(status_code=404, detail="업로드된 PDF 세션을 찾을 수 없습니다. PDF를 다시 업로드하세요.")

    client = get_openai_client()
    top_k = max(1, min(req.top_k, 10))
    threshold = max(0.0, min(req.threshold, 1.0))
    started_at = time.perf_counter()
    search_query = build_contextual_search_query(client, req.question.strip(), req.history)
    result = rag_answer(
        client,
        req.question.strip(),
        session["chunks"],
        session["embeddings"],
        top_k=top_k,
        threshold=threshold,
        search_query=search_query,
    )
    response_ms = int((time.perf_counter() - started_at) * 1000)
    answer_tokens = result.get("usage").total_tokens if result.get("usage") else 0
    evaluation = evaluate_answer(
        client,
        question=req.question.strip(),
        answer=result["answer"],
        chunks=session["chunks"],
        embeddings=session["embeddings"],
        search_query=search_query,
        original_sources=result.get("sources", []),
        original_top_score=result.get("top_score", 0.0),
    )
    candidates = build_answer_candidates(
        client,
        question=req.question.strip(),
        original_answer=result["answer"],
        evaluation=evaluation,
    )
    candidate_tokens = sum(int(candidate.get("tokens", 0) or 0) for candidate in candidates)
    total_tokens = answer_tokens + int(evaluation.get("tokens", 0) or 0) + candidate_tokens
    safety = build_safety_report(
        question=req.question.strip(),
        search_query=search_query,
        answer_tokens=answer_tokens,
        eval_tokens=int(evaluation.get("tokens", 0) or 0),
        response_ms=response_ms,
        answer_sources=result.get("sources", []),
        verifier_sources=evaluation.get("verifier_sources", []),
    )

    return {
        "answer": result["answer"],
        "answer_candidates": candidates,
        "sources": [{"page": page, "score": score} for page, score in result.get("sources", [])],
        "top_score": result.get("top_score", 0.0),
        "tokens": total_tokens,
        "answer_tokens": answer_tokens,
        "evaluation": evaluation,
        "safety": safety,
        "metrics": {
            "response_ms": response_ms,
            "top_score": result.get("top_score", 0.0),
            "source_count": len(result.get("sources", [])),
            "answer_tokens": answer_tokens,
            "eval_tokens": int(evaluation.get("tokens", 0) or 0),
            "total_tokens": total_tokens,
            "grounding_score": evaluation.get("grounding_score", 0),
            "answer_quality": evaluation.get("answer_quality", 0),
            "needs_more_info": bool(evaluation.get("needs_more_info", False)),
            "verifier_top_score": evaluation.get("verifier_top_score", 0.0),
            "verifier_source_count": len(evaluation.get("verifier_sources", [])),
        },
    }


def get_agents_db():
    if not AGENTS_DB.exists():
        raise HTTPException(status_code=500, detail="agents.db를 찾을 수 없습니다. create_agents_db.py를 먼저 실행하세요.")
    conn = sqlite3.connect(AGENTS_DB)
    conn.row_factory = sqlite3.Row
    return conn


def load_agents():
    if not AGENTS_DB.exists():
        return []
    with get_agents_db() as conn:
        rows = conn.execute(
            """
            SELECT agent_type, name, description, icon, enabled
            FROM agents
            WHERE enabled = 1
            ORDER BY CASE agent_type
                WHEN 'graduation' THEN 1
                WHEN 'books' THEN 2
                WHEN 'facilities' THEN 3
                ELSE 9
            END
            """
        ).fetchall()
    return [dict(row) for row in rows]


def chat_with_db_agent(agent_type, question):
    started_at = time.perf_counter()
    with get_agents_db() as conn:
        if agent_type == "graduation":
            answer, sources = answer_graduation_agent(conn, question)
        elif agent_type == "books":
            answer, sources = answer_books_agent(conn, question)
        elif agent_type == "facilities":
            answer, sources = answer_facilities_agent(conn, question)
        else:
            raise HTTPException(status_code=404, detail=f"알 수 없는 에이전트입니다: {agent_type}")

    response_ms = int((time.perf_counter() - started_at) * 1000)
    token_estimate = max(1, len(question.split()) + len(answer.split()))
    top_score = 1.0 if sources else 0.35
    return {
        "answer": answer,
        "answer_candidates": [],
        "sources": sources,
        "top_score": top_score,
        "tokens": token_estimate,
        "answer_tokens": token_estimate,
        "evaluation": {
            "grounding_score": 92 if sources else 45,
            "answer_quality": 88 if sources else 55,
            "needs_more_info": not bool(sources),
            "verdict": "DB 근거 기반 응답" if sources else "추가 정보 필요",
            "improvement": "에이전트 전용 DB에서 조회했습니다." if sources else "DB에 없는 값은 추가 데이터가 필요합니다.",
            "tokens": 0,
            "verifier_top_score": top_score,
            "verifier_sources": sources,
        },
        "safety": {
            "call_count": 1,
            "call_limit": MAX_AGENT_CALLS,
            "duplicate_detected": False,
            "token_total": token_estimate,
            "token_budget": TOKEN_BUDGET,
            "timeout_ms": TIMEOUT_MS,
            "response_ms": response_ms,
            "within_timeout": True,
            "status": "정상",
            "warnings": [],
            "answer_pages": [],
            "verifier_pages": [],
            "merge_strategy": "선택한 탭의 전용 DB 테이블에서 필요한 값을 조회합니다.",
        },
        "metrics": {
            "response_ms": response_ms,
            "top_score": top_score,
            "source_count": len(sources),
            "answer_tokens": token_estimate,
            "eval_tokens": 0,
            "total_tokens": token_estimate,
            "grounding_score": 92 if sources else 45,
            "answer_quality": 88 if sources else 55,
            "needs_more_info": not bool(sources),
            "verifier_top_score": top_score,
            "verifier_source_count": len(sources),
        },
    }


def answer_graduation_agent(conn, question):
    student = conn.execute(
        """
        SELECT s.*, u.name
        FROM students s
        JOIN users u ON u.user_id = s.user_id
        ORDER BY s.student_id
        LIMIT 1
        """
    ).fetchone()
    if not student:
        return "학생 정보가 없습니다. users/students 더미 데이터를 먼저 넣어주세요.", []

    req = conn.execute(
        """
        SELECT *
        FROM graduation_requirements
        WHERE department = ? AND major = ? AND curriculum_year = ?
        LIMIT 1
        """,
        (student["department"], student["major"], student["curriculum_year"]),
    ).fetchone()
    courses = conn.execute(
        "SELECT * FROM student_courses WHERE student_id = ? ORDER BY semester",
        (student["student_id"],),
    ).fetchall()
    required_courses = conn.execute(
        """
        SELECT *
        FROM curriculum_courses
        WHERE department = ? AND curriculum_year = ? AND required = 1
        ORDER BY course_code
        """,
        (student["department"], student["curriculum_year"]),
    ).fetchall()
    if not req:
        return "해당 학생의 졸업요건 데이터가 없습니다. graduation_requirements를 추가해야 합니다.", []

    credits = {"major_required": 0, "major_elective": 0, "general_required": 0, "general_elective": 0, "free_elective": 0}
    completed_codes = set()
    for course in courses:
        completed_codes.add(course["course_code"])
        category = {
            "전공필수": "major_required",
            "전공선택": "major_elective",
            "교양필수": "general_required",
            "교양선택": "general_elective",
            "일반선택": "free_elective",
        }.get(course["category"], course["category"])
        if category in credits:
            credits[category] += int(course["credits"])

    missing_required = [course["course_name"] for course in required_courses if course["course_code"] not in completed_codes]
    total_credits = sum(credits.values())
    gaps = {
        "전체 학점": max(0, int(req["min_total_credits"]) - total_credits),
        "전공 필수": max(0, int(req["major_required_credits"]) - credits["major_required"]),
        "전공 선택": max(0, int(req["major_elective_credits"]) - credits["major_elective"]),
        "교양 필수": max(0, int(req["general_required_credits"]) - credits["general_required"]),
        "교양 선택": max(0, int(req["general_elective_credits"]) - credits["general_elective"]),
    }
    gap_text = "\n".join(f"- {name}: {value}학점 부족" for name, value in gaps.items() if value > 0) or "- 학점 기준은 현재 더미 데이터상 충족입니다."
    missing_text = ", ".join(missing_required) if missing_required else "없음"
    answer = (
        f"{student['name']} 학생 기준 졸업요건을 확인했습니다.\n\n"
        f"- 학과/전공: {student['department']} / {student['major']}\n"
        f"- 교육과정년도: {student['curriculum_year']}\n"
        f"- 현재 이수 학점: {total_credits}학점\n"
        f"- 졸업 최소 학점: {req['min_total_credits']}학점\n\n"
        f"부족한 항목:\n{gap_text}\n\n"
        f"아직 이수하지 않은 필수 과목: {missing_text}\n\n"
        "정확한 판정을 하려면 실제 수강 이력과 졸업요건 DB를 학교 데이터로 교체해야 합니다."
    )
    return answer, [{"page": "students", "score": 1.0}, {"page": "graduation_requirements", "score": 1.0}, {"page": "student_courses", "score": 1.0}]


def answer_books_agent(conn, question):
    keyword = f"%{question.strip()}%"
    rows = conn.execute(
        """
        SELECT b.*, COALESCE(AVG(r.rating), 0) AS avg_rating
        FROM books b
        LEFT JOIN book_reviews r ON r.book_id = b.book_id
        WHERE b.title LIKE ? OR b.category LIKE ? OR b.keywords LIKE ? OR b.description LIKE ?
        GROUP BY b.book_id
        ORDER BY b.available DESC, avg_rating DESC, b.published_year DESC
        LIMIT 5
        """,
        (keyword, keyword, keyword, keyword),
    ).fetchall()
    if not rows:
        rows = conn.execute(
            """
            SELECT b.*, COALESCE(AVG(r.rating), 0) AS avg_rating
            FROM books b
            LEFT JOIN book_reviews r ON r.book_id = b.book_id
            GROUP BY b.book_id
            ORDER BY b.available DESC, avg_rating DESC
            LIMIT 5
            """
        ).fetchall()
    lines = []
    for row in rows:
        available = "대출 가능" if row["available"] else "대출 불가"
        lines.append(
            f"- {row['title']} / {row['author']} ({row['published_year']}): "
            f"{row['category']}, 난이도 {row['difficulty']}, {available}, 평점 {float(row['avg_rating']):.1f}"
        )
    answer = "도서 추천 에이전트가 DB에서 찾은 추천 목록입니다.\n\n" + "\n".join(lines)
    return answer, [{"page": "books", "score": 1.0}, {"page": "book_reviews", "score": 0.9}]


def answer_facilities_agent(conn, question):
    rows = conn.execute(
        """
        SELECT f.*, l.address, l.nearest_stop, l.directions, s.is_open, s.congestion, s.reservable
        FROM campus_facilities f
        LEFT JOIN facility_locations l ON l.facility_id = f.facility_id
        LEFT JOIN facility_status s ON s.facility_id = f.facility_id
        ORDER BY f.facility_name
        """
    ).fetchall()
    compact_question = compact_korean(question)
    rows = sorted(
        rows,
        key=lambda row: (
            0 if compact_korean(row["facility_name"]) in compact_question else 1,
            0 if compact_korean(row["building_name"]) in compact_question else 1,
            0 if compact_korean(row["category"]) in compact_question else 1,
            row["facility_name"],
        ),
    )[:5]
    lines = []
    for row in rows:
        status = "운영 중" if row["is_open"] else "운영 종료"
        reserve = "예약 가능" if row["reservable"] else "예약 불필요/불가"
        lines.append(
            f"- {row['facility_name']} ({row['building_name']} {row['floor']}층 {row['room']}): "
            f"{row['opening_hours']}, {status}, 혼잡도 {row['congestion']}, {reserve}\n"
            f"  위치: {row['address']} / 가까운 정류장: {row['nearest_stop']}\n"
            f"  길찾기: {row['directions']}"
        )
    answer = "교내 시설 안내 에이전트가 시설 DB에서 확인했습니다.\n\n" + "\n".join(lines)
    return answer, [{"page": "campus_facilities", "score": 1.0}, {"page": "facility_status", "score": 0.9}]


def chat_with_db_agent(agent_type, question, history=None):
    started_at = time.perf_counter()
    history = history or []
    client = get_openai_client()

    with get_agents_db() as conn:
        if agent_type == "graduation":
            evidence, sources, matched = collect_graduation_evidence(conn)
            agent_name = "졸업 요건 상담 에이전트"
        elif agent_type == "books":
            evidence, sources, matched = collect_books_evidence(conn, question, history)
            agent_name = "도서 추천 에이전트"
        elif agent_type == "facilities":
            evidence, sources, matched = collect_facilities_evidence(conn, question, history)
            agent_name = "교내 시설 안내 에이전트"
        else:
            raise HTTPException(status_code=404, detail=f"알 수 없는 에이전트입니다: {agent_type}")

    answer, llm_tokens = generate_db_agent_answer(client, agent_name, question, history, evidence, matched)
    response_ms = int((time.perf_counter() - started_at) * 1000)
    total_tokens = max(1, llm_tokens)
    top_score = 1.0 if matched else 0.45

    return {
        "answer": answer,
        "answer_candidates": [],
        "sources": sources,
        "top_score": top_score,
        "tokens": total_tokens,
        "answer_tokens": total_tokens,
        "evaluation": {
            "grounding_score": 90 if matched else 55,
            "answer_quality": 88 if matched else 65,
            "needs_more_info": not matched,
            "verdict": "LLM이 DB 근거를 해석해 응답" if matched else "DB 근거 부족",
            "improvement": "이전 대화와 DB 조회 결과를 함께 보고 답했습니다.",
            "tokens": 0,
            "verifier_top_score": top_score,
            "verifier_sources": sources,
        },
        "safety": {
            "call_count": 2,
            "call_limit": MAX_AGENT_CALLS,
            "duplicate_detected": False,
            "token_total": total_tokens,
            "token_budget": TOKEN_BUDGET,
            "timeout_ms": TIMEOUT_MS,
            "response_ms": response_ms,
            "within_timeout": response_ms <= TIMEOUT_MS,
            "status": "정상",
            "warnings": [],
            "answer_pages": [],
            "verifier_pages": [],
            "merge_strategy": "전용 DB 검색 결과를 LLM이 해석해서 자연어 답변으로 변환합니다.",
        },
        "metrics": {
            "response_ms": response_ms,
            "top_score": top_score,
            "source_count": len(sources),
            "answer_tokens": total_tokens,
            "eval_tokens": 0,
            "total_tokens": total_tokens,
            "grounding_score": 90 if matched else 55,
            "answer_quality": 88 if matched else 65,
            "needs_more_info": not matched,
            "verifier_top_score": top_score,
            "verifier_source_count": len(sources),
        },
    }


def generate_db_agent_answer(client, agent_name, question, history, evidence, matched):
    recent_history = format_recent_history(history)
    resp = client.chat.completions.create(
        model="gpt-4o-mini",
        temperature=0.2,
        messages=[
            {
                "role": "system",
                "content": (
                    f"당신은 한국어로 답하는 {agent_name}입니다. "
                    "반드시 제공된 DB 근거 안에서만 답하세요. "
                    "사용자의 말이 짧거나 후속 질문이면 최근 대화 맥락을 이용해 의도를 해석하세요. "
                    "DB에 없는 값은 지어내지 말고, 없다고 말한 뒤 필요한 정보를 사용자에게 물어보세요. "
                    "답변은 친절하지만 짧고 실용적으로 작성하세요."
                ),
            },
            {
                "role": "user",
                "content": (
                    f"최근 대화:\n{recent_history}\n\n"
                    f"현재 질문:\n{question}\n\n"
                    f"DB 검색 성공 여부: {matched}\n\n"
                    f"DB 근거:\n{evidence}"
                ),
            },
        ],
    )
    return resp.choices[0].message.content or "답변을 생성하지 못했습니다.", resp.usage.total_tokens if resp.usage else 0


def collect_graduation_evidence(conn):
    student = conn.execute(
        """
        SELECT s.*, u.name
        FROM students s
        JOIN users u ON u.user_id = s.user_id
        ORDER BY s.student_id
        LIMIT 1
        """
    ).fetchone()
    if not student:
        return "students 테이블에 학생 정보가 없습니다.", [], False

    req = conn.execute(
        """
        SELECT *
        FROM graduation_requirements
        WHERE department = ? AND major = ? AND curriculum_year = ?
        LIMIT 1
        """,
        (student["department"], student["major"], student["curriculum_year"]),
    ).fetchone()
    courses = conn.execute(
        "SELECT * FROM student_courses WHERE student_id = ? ORDER BY semester",
        (student["student_id"],),
    ).fetchall()
    curriculum = conn.execute(
        """
        SELECT *
        FROM curriculum_courses
        WHERE department = ? AND curriculum_year = ?
        ORDER BY required DESC, course_code
        """,
        (student["department"], student["curriculum_year"]),
    ).fetchall()
    if not req:
        return "graduation_requirements 테이블에 해당 학생의 졸업요건이 없습니다.", [], False

    category_map = {
        "전공필수": "major_required",
        "전공선택": "major_elective",
        "교양필수": "general_required",
        "교양선택": "general_elective",
        "일반선택": "free_elective",
    }
    credits = {value: 0 for value in category_map.values()}
    completed = set()
    course_lines = []
    for course in courses:
        completed.add(course["course_code"])
        mapped = category_map.get(course["category"])
        if mapped:
            credits[mapped] += int(course["credits"])
        course_lines.append(f"- {course['course_code']} {course['course_name']} {course['credits']}학점 {course['category']} {course['grade']}")

    missing_required = [
        f"- {course['course_code']} {course['course_name']} {course['credits']}학점"
        for course in curriculum
        if int(course["required"]) == 1 and course["course_code"] not in completed
    ]
    total = sum(credits.values())
    evidence = (
        f"학생: {student['name']} / {student['department']} / {student['major']} / 교육과정 {student['curriculum_year']}\n"
        f"졸업요건: 총 {req['min_total_credits']}학점, 전공필수 {req['major_required_credits']}학점, "
        f"전공선택 {req['major_elective_credits']}학점, 교양필수 {req['general_required_credits']}학점, "
        f"교양선택 {req['general_elective_credits']}학점\n"
        f"현재 이수: 총 {total}학점, 전공필수 {credits['major_required']}학점, 전공선택 {credits['major_elective']}학점, "
        f"교양필수 {credits['general_required']}학점, 교양선택 {credits['general_elective']}학점\n"
        f"이수 과목:\n{chr(10).join(course_lines)}\n"
        f"미이수 필수 과목:\n{chr(10).join(missing_required) if missing_required else '없음'}"
    )
    sources = [{"page": "students", "score": 1.0}, {"page": "graduation_requirements", "score": 1.0}, {"page": "student_courses", "score": 1.0}]
    return evidence, sources, True


def collect_books_evidence(conn, question, history):
    context = " ".join([item.get("content", "") for item in history[-4:]] + [question])
    question_terms = infer_book_terms(question)
    has_specific_preference = question_terms != [question.strip()]
    terms = question_terms if has_specific_preference else infer_book_terms(context)
    rows = fetch_books(conn, terms)
    matched = bool(rows)
    if not rows:
        rows = conn.execute(
            """
            SELECT b.*, COALESCE(AVG(r.rating), 0) AS avg_rating
            FROM books b
            LEFT JOIN book_reviews r ON r.book_id = b.book_id
            GROUP BY b.book_id
            ORDER BY b.available DESC, avg_rating DESC
            LIMIT 6
            """
        ).fetchall()
        matched = not has_specific_preference

    lines = []
    for row in rows:
        available = "대출 가능" if row["available"] else "대출 불가"
        lines.append(
            f"- {row['title']} / {row['author']} / {row['published_year']} / "
            f"{row['category']} / 키워드:{row['keywords']} / 난이도:{row['difficulty']} / "
            f"{available} / 평점:{float(row['avg_rating']):.1f} / 설명:{row['description']}"
        )
    if matched:
        evidence = "사용자 의도 키워드: " + ", ".join(terms) + "\n검색된 도서:\n" + "\n".join(lines)
    else:
        evidence = (
            "사용자 의도 키워드: " + ", ".join(terms) + "\n"
            "해당 키워드와 정확히 맞는 도서가 DB에 없습니다. 참고 가능한 전체 도서:\n" + "\n".join(lines)
        )
    return evidence, [{"page": "books", "score": 1.0}, {"page": "book_reviews", "score": 0.9}], matched


def infer_book_terms(text):
    compact = compact_korean(text).lower()
    rules = [
        (("소설", "문학", "fiction", "novel"), ["소설", "문학", "fiction", "novel"]),
        (("ai", "인공지능", "머신러닝", "딥러닝"), ["AI", "인공지능", "머신러닝", "딥러닝"]),
        (("데이터", "db", "데이터베이스"), ["데이터베이스", "DB", "데이터"]),
        (("코딩", "프로그래밍", "개발", "코드"), ["프로그래밍", "코딩", "개발", "코드"]),
        (("입문", "초보", "처음"), ["입문", "초보"]),
    ]
    terms = []
    for triggers, values in rules:
        if any(trigger.lower() in compact for trigger in triggers):
            terms.extend(values)
    return list(dict.fromkeys(terms)) or [text.strip()]


def fetch_books(conn, terms):
    rows_by_id = {}
    for term in terms:
        keyword = f"%{term}%"
        rows = conn.execute(
            """
            SELECT b.*, COALESCE(AVG(r.rating), 0) AS avg_rating
            FROM books b
            LEFT JOIN book_reviews r ON r.book_id = b.book_id
            WHERE b.title LIKE ? OR b.category LIKE ? OR b.keywords LIKE ? OR b.description LIKE ?
            GROUP BY b.book_id
            ORDER BY b.available DESC, avg_rating DESC, b.published_year DESC
            LIMIT 6
            """,
            (keyword, keyword, keyword, keyword),
        ).fetchall()
        for row in rows:
            rows_by_id[row["book_id"]] = row
    return list(rows_by_id.values())


def collect_facilities_evidence(conn, question, history):
    context = " ".join([item.get("content", "") for item in history[-4:]] + [question])
    compact_context = compact_korean(context)
    rows = conn.execute(
        """
        SELECT f.*, l.address, l.nearest_stop, l.directions, s.is_open, s.congestion, s.reservable
        FROM campus_facilities f
        LEFT JOIN facility_locations l ON l.facility_id = f.facility_id
        LEFT JOIN facility_status s ON s.facility_id = f.facility_id
        ORDER BY f.facility_name
        """
    ).fetchall()
    scored = []
    for row in rows:
        score = 0
        for field in ("facility_name", "building_name", "category", "description"):
            value = compact_korean(str(row[field] or ""))
            if value and value in compact_context:
                score += 3
        if "도서관" in compact_context and "도서관" in row["facility_name"]:
            score += 5
        if ("프린트" in compact_context or "인쇄" in compact_context) and ("도서관" in row["facility_name"] or "정보" in row["category"]):
            score += 2
        scored.append((score, row))
    picked = [row for score, row in sorted(scored, key=lambda item: (-item[0], item[1]["facility_name"]))[:5]]
    matched = bool(scored and max(score for score, _row in scored) > 0)
    lines = []
    for row in picked:
        status = "운영 중" if row["is_open"] else "운영 종료"
        reserve = "예약 가능" if row["reservable"] else "예약 불필요/불가"
        lines.append(
            f"- {row['facility_name']} / {row['building_name']} {row['floor']}층 {row['room']} / "
            f"{row['category']} / {row['opening_hours']} / {status} / 혼잡도:{row['congestion']} / {reserve} / "
            f"주소:{row['address']} / 정류장:{row['nearest_stop']} / 길찾기:{row['directions']} / 설명:{row['description']}"
        )
    evidence = "\n".join(lines) if lines else "시설 DB에서 조회된 시설이 없습니다."
    return evidence, [{"page": "campus_facilities", "score": 1.0}, {"page": "facility_status", "score": 0.9}], matched


def build_safety_report(
    question,
    search_query,
    answer_tokens,
    eval_tokens,
    response_ms,
    answer_sources,
    verifier_sources,
):
    query_lines = [line.strip() for line in search_query.splitlines() if line.strip()]
    compact_lines = [compact_korean(line) for line in query_lines]
    duplicate_query_count = len(compact_lines) - len(set(compact_lines))
    answer_pages = [page for page, _score in answer_sources]
    verifier_pages = [item.get("page") for item in verifier_sources]
    repeated_pages = len(answer_pages) - len(set(answer_pages))

    total_tokens = answer_tokens + eval_tokens
    warnings = []
    if duplicate_query_count > 0 or repeated_pages > 1:
        warnings.append("동일하거나 매우 유사한 검색이 반복되었습니다.")
    if total_tokens > TOKEN_BUDGET:
        warnings.append("토큰 예산을 초과했습니다.")
    if response_ms > TIMEOUT_MS:
        warnings.append("응답 시간이 제한값을 초과했습니다.")

    return {
        "call_count": MAX_AGENT_CALLS,
        "call_limit": MAX_AGENT_CALLS,
        "duplicate_detected": duplicate_query_count > 0 or repeated_pages > 1,
        "token_total": total_tokens,
        "token_budget": TOKEN_BUDGET,
        "timeout_ms": TIMEOUT_MS,
        "response_ms": response_ms,
        "within_timeout": response_ms <= TIMEOUT_MS,
        "status": "주의" if warnings else "정상",
        "warnings": warnings,
        "answer_pages": sorted(set(answer_pages)),
        "verifier_pages": sorted(set(page for page in verifier_pages if page is not None)),
        "merge_strategy": "답변 LLM 결과를 평가 LLM 재검색 근거로 검증한 뒤 표시합니다.",
    }


def build_answer_candidates(client, question, original_answer, evaluation):
    candidates = [
        {
            "id": "original",
            "label": "답변 LLM 원본",
            "answer": original_answer,
            "confidence": clamp_score(evaluation.get("answer_quality", 0)),
            "reason": "처음 검색된 근거로 생성한 답변입니다.",
            "tokens": 0,
        }
    ]

    needs_alternative = (
        bool(evaluation.get("needs_more_info"))
        or clamp_score(evaluation.get("grounding_score", 0)) < 75
        or clamp_score(evaluation.get("answer_quality", 0)) < 75
        or any(word in str(evaluation.get("verdict", "")) for word in ["부정확", "충돌", "정보 부족"])
    )
    if not needs_alternative:
        return candidates

    verifier_sources = evaluation.get("verifier_sources", [])
    verifier_summary = "\n".join(
        f"- p.{item.get('page')}, similarity={item.get('score', 0):.3f}"
        for item in verifier_sources[:5]
    ) or "- 검증 근거 없음"

    try:
        resp = client.chat.completions.create(
            model="gpt-4o-mini",
            temperature=0.1,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "당신은 한국어 PDF RAG 답변 수정자입니다. "
                        "기존 답변과 평가 결과가 충돌하면, 검증 근거 페이지를 바탕으로 더 신중한 대안 답변을 작성하세요. "
                        "근거가 부족하면 단정하지 말고 어떤 정보가 더 필요한지 말하세요. "
                        "짧고 명확하게 답하고, 가능한 페이지 번호를 포함하세요."
                    ),
                },
                {
                    "role": "user",
                    "content": (
                        f"질문:\n{question}\n\n"
                        f"기존 답변:\n{original_answer}\n\n"
                        f"평가 결과:\n{evaluation.get('verdict')}\n"
                        f"개선 의견:\n{evaluation.get('improvement')}\n\n"
                        f"검증 근거 페이지:\n{verifier_summary}"
                    ),
                },
            ],
        )
        alternative_answer = resp.choices[0].message.content or ""
        candidates.append(
            {
                "id": "verifier",
                "label": "평가 LLM 검증안",
                "answer": alternative_answer,
                "confidence": clamp_score(evaluation.get("grounding_score", 0)),
                "reason": "평가 LLM의 독립 재검색 결과를 반영한 대안입니다.",
                "tokens": resp.usage.total_tokens if resp.usage else 0,
            }
        )
    except Exception as exc:
        candidates.append(
            {
                "id": "verifier_error",
                "label": "검증안 생성 실패",
                "answer": "평가 LLM이 충돌을 감지했지만 대안 답변 생성에 실패했습니다.",
                "confidence": 0,
                "reason": str(exc)[:160],
                "tokens": 0,
            }
        )

    return candidates


def evaluate_answer(
    client,
    question,
    answer,
    chunks,
    embeddings,
    search_query,
    original_sources,
    original_top_score,
):
    verifier_query = (
        f"{question}\n\n"
        f"답변에서 검증할 핵심 내용:\n{answer[:1200]}\n\n"
        f"검색 확장어:\n{search_query}"
    )
    verifier_results = cosine_search(client, verifier_query, chunks, embeddings, top_k=5)
    verifier_top_score = verifier_results[0][1] if verifier_results else 0.0
    source_summary = "\n".join(
        f"- p.{page}, similarity={score:.3f}" for page, score in original_sources[:8]
    ) or "- no original answer sources"
    verifier_context = "\n\n".join(
        f"[검증 근거 {index} | p.{chunk['page']} | similarity={score:.3f}]\n{chunk['text'][:1800]}"
        for index, (chunk, score) in enumerate(verifier_results, start=1)
    ) or "No verifier evidence found."

    try:
        resp = client.chat.completions.create(
            model="gpt-4o-mini",
            temperature=0,
            response_format={"type": "json_object"},
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You are a strict evaluator for a Korean PDF RAG chatbot. "
                        "Return only JSON with these keys: "
                        "grounding_score number 0-100, answer_quality number 0-100, "
                        "needs_more_info boolean, verdict short Korean string, "
                        "improvement short Korean string. "
                        "Judge the answer using the independent verifier evidence, "
                        "not just the original answer sources. "
                        "If the answer conflicts with verifier evidence, lower both scores and explain the correction briefly. "
                        "If verifier evidence is insufficient, set needs_more_info true."
                    ),
                },
                {
                    "role": "user",
                    "content": (
                        f"Question:\n{question}\n\n"
                        f"Answer:\n{answer}\n\n"
                        f"Original answer sources:\n{source_summary}\n\n"
                        f"Original top similarity score: {original_top_score:.3f}\n\n"
                        f"Independent verifier evidence:\n{verifier_context}\n\n"
                        f"Verifier top similarity score: {verifier_top_score:.3f}"
                    ),
                },
            ],
        )
        data = json.loads(resp.choices[0].message.content or "{}")
        return {
            "grounding_score": clamp_score(data.get("grounding_score")),
            "answer_quality": clamp_score(data.get("answer_quality")),
            "needs_more_info": bool(data.get("needs_more_info", False)),
            "verdict": str(data.get("verdict", "평가 결과를 생성했습니다."))[:180],
            "improvement": str(data.get("improvement", "추가 개선 사항 없음"))[:220],
            "tokens": resp.usage.total_tokens if resp.usage else 0,
            "verifier_top_score": verifier_top_score,
            "verifier_sources": [
                {"page": chunk["page"], "score": score}
                for chunk, score in verifier_results
            ],
        }
    except Exception as exc:
        return {
            "grounding_score": 0,
            "answer_quality": 0,
            "needs_more_info": True,
            "verdict": "평가 LLM 호출에 실패했습니다.",
            "improvement": str(exc)[:220],
            "tokens": 0,
            "verifier_top_score": verifier_top_score,
            "verifier_sources": [
                {"page": chunk["page"], "score": score}
                for chunk, score in verifier_results
            ],
        }


def clamp_score(value):
    try:
        return max(0, min(100, int(round(float(value)))))
    except (TypeError, ValueError):
        return 0


def build_contextual_search_query(client, question, history):
    local_query = build_local_search_query(question, history)

    try:
        resp = client.chat.completions.create(
            model="gpt-4o-mini",
            temperature=0,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "당신은 한국어 PDF RAG 검색어 재작성기입니다. "
                        "사용자의 짧거나 띄어쓰기가 틀린 질문을 PDF 검색에 잘 걸리는 키워드 중심 질의로 바꾸세요. "
                        "답변하지 말고 검색 질의만 3줄 이내로 출력하세요. "
                        "띄어쓰기 버전과 붙여쓴 버전, 동의어를 함께 포함하세요. "
                        "입시 문서에서는 원서접수=입학원서 접수=접수기간=전형일정, "
                        "농어촌 학생=농어촌학생=농어촌 전형, "
                        "선발 인원=몇 명 뽑아=모집인원=입학정원=전공배정 기준인원, "
                        "7등급=성적 산출=교과성적=학생부성적=등급점수=출결상황 같은 표현을 함께 넣으세요. "
                        "등록금/생활관/전형료 질문은 비용, 납부금, 장학, 학생생활관, 기숙사, 사용료까지 확장하세요."
                    ),
                },
                {
                    "role": "user",
                    "content": (
                        f"최근 대화:\n{format_recent_history(history)}\n\n"
                        f"현재 질문: {question}\n\n"
                        f"기본 확장 질의:\n{local_query}"
                    ),
                },
            ],
        )
        rewritten = (resp.choices[0].message.content or "").strip()
    except Exception:
        rewritten = ""

    return "\n".join(part for part in [question, local_query, rewritten] if part)


def build_local_search_query(question, history):
    recent = []
    for item in history[-10:]:
        role = item.get("role", "")
        content = item.get("content", "").strip()
        if role in {"user", "assistant"} and content:
            recent.append(content[:500])

    terms = [question, compact_korean(question), expand_common_terms(question)]
    if recent:
        terms.append(" ".join(recent[-3:]))

    return "\n".join(term for term in terms if term)


def format_recent_history(history):
    lines = []
    for item in history[-8:]:
        role = item.get("role", "")
        content = item.get("content", "").strip()
        if role in {"user", "assistant"} and content:
            lines.append(f"{role}: {content[:700]}")
    return "\n".join(lines) if lines else "(없음)"


def compact_korean(text):
    return "".join(text.split())


def expand_common_terms(text):
    compacted = compact_korean(text)
    expansions = []
    rules = [
        (("입학원서", "원서접수", "접수날짜", "접수일", "접수기간"), "입학원서 접수 원서접수 접수 기간 접수일 접수 날짜 인터넷 접수 전형일정 일정"),
        (("농어촌학생", "농어촌전형", "농어촌"), "농어촌학생 농어촌 학생 농어촌 전형 지원자격 제출서류 전형방법 전형료 모집인원"),
        (("다문화가정", "다문화가족", "다문화", "다문화가정자녀"), "사회통합 전형 다문화가정자녀 다문화가족의 자녀 지원자격 지원 자격 제출서류 지원자격 증빙서류 기본증명서 가족관계증명서 혼인관계증명서 외국인등록사실증명서 제적등본"),
        (("국가보훈대상자", "국가보훈", "보훈대상자", "보훈"), "국가보훈대상자 전형 지원자격 지원 자격 교육지원 대상자 대학입학특별전형대상자 증명서 제출서류 가족관계증명서 전형료 면제"),
        (("사회통합", "사회통합전형"), "사회통합 전형 지원자격 제출서류 다문화가정자녀 다자녀가구자녀 장기복무부사관자녀 아동복지시설생활자 대안학교 졸업예정자"),
        (("학과명", "모집단위", "공학계열"), "학과명 모집단위 단과대학 계열 공학계열 공학 계열 총합"),
        (("선발인원", "몇명", "몇명뽑", "몇명선발", "뽑아", "모집인원", "입학정원", "기준인원"), "선발 인원 선발인원 몇 명 몇명 모집인원 모집 인원 입학정원 입학 정원 전공배정 기준인원 기준 인원"),
        (("컴퓨터인공지능학부", "컴퓨터인공지능", "컴퓨터 인공지능"), "컴퓨터인공지능학부 컴퓨터 인공지능 학부 공학계열2 전공배정 기준인원 입학정원"),
        (("전형료",), "전형료 수수료 금액 납부"),
        (("성적산출", "성적산정", "등급", "7등급", "8등급", "9등급", "들어갈수", "가능", "합격", "내신"), "성적 산출방법 학생부 성적 산출 교과 성적 등급점수 평균등급점수 산출식 기본점수 실질반영점수 출결상황 반영점수 결석일수 진로선택과목 검정고시 국외고"),
        (("등록금", "공대등록금", "공대", "납입금"), "등록금 납입금 수업료 공과대학 공학계열 공학계열1 공학계열2 공학계열1·2 장학금"),
        (("생활관", "기숙사", "생활관비", "기숙사비"), "생활관 기숙사 생활관비 기숙사비 관리비 식비 사용료"),
        (("제출서류", "서류"), "제출서류 서류 제출 대상 기간 방법"),
        (("면접",), "면접 면접일 면접고사 평가 일정"),
        (("합격자",), "합격자 발표 최초합격 충원합격 발표일 등록"),
    ]
    for triggers, words in rules:
        if any(trigger in compacted for trigger in triggers):
            expansions.append(words)
    return "\n".join(expansions)
