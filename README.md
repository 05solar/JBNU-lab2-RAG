![프로젝트 화면](./docs/assets/readme-preview.png)

# PDF RAG 멀티 에이전트 챗봇

PDF 문서 기반 RAG 챗봇에 에이전트 탭을 추가한 실습 프로젝트입니다.  
사용자는 PDF를 업로드해 문서 내용을 질문할 수 있고, 별도 DB 기반 에이전트로 졸업 요건 상담, 도서 추천, 교내 시설 안내도 사용할 수 있습니다.

## 주요 기능

- PDF 업로드 및 문서 인덱싱
- PDF 기반 질의응답
- Top K, Threshold 검색 설정 조정
- 답변 LLM + 평가 LLM 결과 표시
- LLM 효율 그래프 표시
- 충돌 답변 후보 비교 UI
- 에이전트 탭 전환
- SQLite 기반 도서/졸업/시설 DB 조회

## 에이전트 탭

- `PDF RAG`: 업로드한 PDF 문서 기반 질의응답
- `졸업 요건 상담`: 학생 정보, 수강 이력, 졸업 요건 DB 기반 상담
- `도서 추천 에이전트`: 도서 목록, 리뷰, 대출 가능 여부 기반 추천
- `교내 시설 안내`: 시설 위치, 운영시간, 혼잡도, FAQ 기반 안내

## 실행 방법

### 1. 패키지 설치

```powershell
& "$env:LOCALAPPDATA\Python\pythoncore-3.12-64\python.exe" -m pip install -r requirements.txt
npm install
```

### 2. OpenAI API Key 설정

프로젝트 루트의 `.env` 파일에 API 키를 넣습니다.

```env
OPENAI_API_KEY=sk-your-real-api-key
```

### 3. 백엔드 실행

```powershell
& "$env:LOCALAPPDATA\Python\pythoncore-3.12-64\python.exe" -m uvicorn backend_server:app --reload --host 127.0.0.1 --port 8000
```

### 4. 프론트엔드 실행

다른 터미널에서 실행합니다.

```powershell
npm run dev
```

브라우저에서 접속합니다.

```text
http://127.0.0.1:5173
```

## DB 관련 명령어

기본 에이전트 DB 생성:

```powershell
& "$env:LOCALAPPDATA\Python\pythoncore-3.12-64\python.exe" .\create_agents_db.py
```

실제 도서 데이터 추가:

```powershell
& "$env:LOCALAPPDATA\Python\pythoncore-3.12-64\python.exe" .\seed_real_books_db.py
```

도서 DB를 200건, 리뷰를 50개로 확장:

```powershell
& "$env:LOCALAPPDATA\Python\pythoncore-3.12-64\python.exe" .\expand_books_to_200.py
```

## 주요 파일

- `src/App.jsx`: React 프론트엔드 화면
- `src/App.css`: 프론트엔드 스타일
- `backend_server.py`: FastAPI 백엔드
- `pdf_rag_chatbot.py`: PDF 추출, 청킹, 임베딩, RAG 답변 로직
- `agents.db`: 졸업/도서/시설 에이전트용 SQLite DB
- `create_agents_db.py`: 기본 에이전트 DB 생성 스크립트
- `seed_real_books_db.py`: 실제 도서 데이터 추가 스크립트
- `expand_books_to_200.py`: 도서 200건/리뷰 50개 확장 스크립트

## 빌드 확인

```powershell
node .\node_modules\vite\bin\vite.js build --minify=false --emptyOutDir=false
```
