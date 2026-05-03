import argparse
import getpass
import os
import re
import time

import numpy as np
from openai import OpenAI
import pdfplumber
from pypdf import PdfReader


CHAT_MODEL = "gpt-4o-mini"
EMBED_MODEL = "text-embedding-3-small"


def ensure_api_key():
    if os.environ.get("OPENAI_API_KEY"):
        return

    key = getpass.getpass("OpenAI API Key를 입력하세요: ").strip()
    if not key:
        raise RuntimeError("OPENAI_API_KEY가 필요합니다.")
    os.environ["OPENAI_API_KEY"] = key


def extract_pages(pdf_path):
    reader = PdfReader(pdf_path)
    tables_by_page = extract_tables_by_page(pdf_path)
    pages = []

    for i, page in enumerate(reader.pages, start=1):
        text = page.extract_text() or ""
        page_tables = tables_by_page.get(i, [])
        if text.strip() or page_tables:
            pages.append(
                {
                    "page": i,
                    "text": text.strip(),
                    "table_chunks": build_table_chunks(i, page_tables, text),
                }
            )

    return pages


def extract_tables_by_page(pdf_path):
    tables_by_page = {}

    try:
        with pdfplumber.open(pdf_path) as pdf:
            for page_index, page in enumerate(pdf.pages, start=1):
                tables = page.extract_tables() or []
                cleaned_tables = [clean_table_rows(table, preserve_newlines=True) for table in tables]
                cleaned_tables = [table for table in cleaned_tables if len(table) >= 2]
                if cleaned_tables:
                    tables_by_page[page_index] = cleaned_tables
    except Exception:
        return {}

    return tables_by_page


def build_table_chunks(page_num, tables, page_text=""):
    table_chunks = []
    context = build_table_context(page_text)

    for table_index, table in enumerate(tables, start=1):
        logical_table = merge_continuation_rows(table)
        logical_table = fill_down_table_rows(logical_table)
        header = dedupe_headers(logical_table[0])
        markdown = render_table_as_markdown(logical_table)
        if markdown:
            table_chunks.append(
                {
                    "text": (
                        f"자료 유형: PDF 표 전체\n"
                        f"페이지: p.{page_num}\n"
                        f"표 번호: {table_index}\n"
                        f"주변 문맥: {context}\n"
                        f"[표 {table_index}]\n{markdown}"
                    ),
                    "page": page_num,
                    "type": "table",
                    "table": table_index,
                }
            )

        for row_index, row in enumerate(logical_table[1:], start=1):
            record = render_table_row_record(header, row)
            if not record:
                continue
            table_chunks.append(
                {
                    "text": (
                        f"자료 유형: PDF 표 행\n"
                        f"페이지: p.{page_num}\n"
                        f"표 번호: {table_index}\n"
                        f"행 번호: {row_index}\n"
                        f"주변 문맥: {context}\n"
                        f"[표 {table_index} 행 {row_index}] {record}"
                    ),
                    "page": page_num,
                    "type": "table_row",
                    "table": table_index,
                    "row": row_index,
                    }
                )

            for cost_index, cost_record in enumerate(
                render_cost_records(header, row, context), start=1
            ):
                table_chunks.append(
                    {
                        "text": (
                            f"자료 유형: PDF 비용 표 항목\n"
                            f"페이지: p.{page_num}\n"
                            f"표 번호: {table_index}\n"
                            f"행 번호: {row_index}-cost-{cost_index}\n"
                            f"주변 문맥: {context}\n"
                            f"[표 {table_index} 비용 {row_index}-{cost_index}] {cost_record}"
                        ),
                        "page": page_num,
                        "type": "cost_row",
                        "table": table_index,
                        "row": f"{row_index}-cost-{cost_index}",
                    }
                )

            for expanded_index, expanded_record in enumerate(
                render_expanded_table_row_records(header, row), start=1
            ):
                table_chunks.append(
                    {
                        "text": (
                            f"자료 유형: PDF 표 세부행\n"
                            f"페이지: p.{page_num}\n"
                            f"표 번호: {table_index}\n"
                            f"행 번호: {row_index}-{expanded_index}\n"
                            f"주변 문맥: {context}\n"
                            f"[표 {table_index} 행 {row_index}-{expanded_index}] {expanded_record}"
                        ),
                        "page": page_num,
                        "type": "table_subrow",
                        "table": table_index,
                        "row": f"{row_index}-{expanded_index}",
                    }
                )

    return table_chunks


def build_table_context(page_text, max_chars=500):
    lines = []
    for line in page_text.splitlines():
        stripped = normalize_table_cell(line)
        if stripped:
            lines.append(stripped)
        if len(" ".join(lines)) >= max_chars:
            break
    return " ".join(lines)[:max_chars]


def render_table_as_markdown(table):
    rows = clean_table_rows(table)
    if not rows:
        return ""

    width = max(len(row) for row in rows)
    rows = [row + [""] * (width - len(row)) for row in rows]
    header = rows[0]
    body = rows[1:]

    lines = [
        "| " + " | ".join(header) + " |",
        "| " + " | ".join(["---"] * width) + " |",
    ]
    for row in body:
        lines.append("| " + " | ".join(row) + " |")

    return "\n".join(lines)


def render_table_as_records(table, table_index):
    rows = clean_table_rows(table)
    if len(rows) < 2:
        return ""

    header = dedupe_headers(rows[0])
    records = []
    for row_index, row in enumerate(rows[1:], start=1):
        record = render_table_row_record(header, row)
        if record:
            records.append(f"[표 {table_index} 행 {row_index}] {record}")

    return "\n".join(records)


def render_table_row_record(header, row):
    values = row + [""] * (len(header) - len(row))
    pairs = []
    searchable_terms = []
    for key, value in zip(header, values):
        if key and value:
            pairs.append(f"{key}={value}")
            searchable_terms.append(f"{key} {value}")

    if not pairs:
        return ""

    return "; ".join(pairs) + "\n검색 키워드: " + " | ".join(searchable_terms)


def render_expanded_table_row_records(header, row):
    values = row + [""] * (len(header) - len(row))
    split_values = [split_cell_lines(value) for value in values]
    max_lines = max((len(lines) for lines in split_values), default=0)
    if max_lines <= 1:
        return []

    records = []
    for line_index in range(max_lines):
        pairs = []
        searchable_terms = []
        for key, lines in zip(header, split_values):
            if not key or not lines:
                continue
            if len(lines) == 1:
                value = lines[0]
            elif line_index < len(lines):
                value = lines[line_index]
            else:
                continue
            if value:
                pairs.append(f"{key}={value}")
                searchable_terms.append(f"{key} {value}")
        if len(pairs) >= 2:
            records.append("; ".join(pairs) + "\n검색 키워드: " + " | ".join(searchable_terms))
    return records


def render_cost_records(header, row, context=""):
    records = []
    groups = infer_cost_groups(header, row, context=context)
    for group in groups:
        label = " ".join(part for part in group["labels"] if part).strip()
        amount = group["amount"]
        if not amount:
            continue
        amount_lines = split_cell_lines(amount)
        label_lines = split_cell_lines(label)
        if len(amount_lines) > 1:
            for amount_line in amount_lines:
                records.append(format_cost_record(group, label, amount_line, context))
        else:
            records.append(format_cost_record(group, label, amount, context))
    return [record for record in records if record]


def infer_cost_groups(header, row, context=""):
    width = max(len(header), len(row))
    header = header + [""] * (width - len(header))
    row = row + [""] * (width - len(row))
    groups = []

    table_hint = " ".join([context, *header])
    is_tuition_like = (
        "등록금" in table_hint
        or "납입금" in table_hint
        or "수업료" in table_hint
    )
    is_dorm_like = (
        "생활관" in table_hint
        or "생활관비" in table_hint
        or "호관별" in table_hint
        or "기숙사" in table_hint
    )

    # Tuition table pattern: repeated triples, e.g. college/unit/tuition.
    if is_tuition_like:
        for start in range(0, width - 2, 3):
            amount = row[start + 2]
            if not contains_money(amount, allow_bare_number=True):
                continue
            groups.append(
                {
                    "kind": "등록금/비용",
                    "labels": [row[start], row[start + 1]],
                    "amount": amount,
                    "headers": [header[start], header[start + 1], header[start + 2]],
                }
            )

    # Dormitory and other tables: amount can appear in any column, with labels before it.
    for idx, value in enumerate(row):
        if not contains_money(value, allow_bare_number=is_tuition_like):
            continue
        if any(group["amount"] == value for group in groups):
            continue
        labels = build_cost_labels(header, row, idx, is_dorm_like=is_dorm_like)
        groups.append(
            {
                "kind": "생활관/비용" if is_dorm_like else "비용",
                "labels": labels,
                "amount": value,
                "headers": header[max(0, idx - 5) : idx + 1],
            }
        )

    return groups


def build_cost_labels(header, row, amount_index, is_dorm_like=False):
    labels = []
    for prev_idx in range(max(0, amount_index - 5), amount_index):
        value = normalize_table_cell(row[prev_idx])
        key = normalize_table_cell(header[prev_idx] if prev_idx < len(header) else "")
        if not value:
            continue
        if is_dorm_like and (key == "수용인원" or re.fullmatch(r"\d[\d,]*\s*명", value)):
            continue
        if value not in labels:
            labels.append(value)

    if is_dorm_like:
        amount_value = normalize_table_cell(row[amount_index])
        if re.search(r"\d\s*인실|기혼자실", amount_value):
            labels.append(amount_value)

    return labels


def format_cost_record(group, label, amount, context):
    normalized_label = normalize_table_cell(label)
    normalized_amount = normalize_table_cell(amount)
    if not normalized_label or not normalized_amount:
        return ""
    if group["kind"] == "생활관/비용":
        cost_keywords = "생활관 생활관비 기숙사 기숙사비 비용 금액 의무식 미식사 식당없음"
    elif group["kind"] == "등록금/비용":
        cost_keywords = "등록금 납입금 수업료 공과대학 공학계열 공학계열1 공학계열2 비용 금액"
    else:
        cost_keywords = "비용 전형료 금액 납부"
    keywords = " ".join(
        part
        for part in [
            group["kind"],
            normalized_label,
            normalized_amount,
            cost_keywords,
        ]
        if part
    )
    return (
        f"항목={normalized_label}; 금액={normalized_amount}; 종류={group['kind']}\n"
        f"표 머리글={' / '.join(normalize_table_cell(h) for h in group['headers'] if h)}\n"
        f"검색 키워드: {keywords}"
    )


def contains_money(value, allow_bare_number=False):
    text = normalize_table_cell(value)
    if "명" in text and "원" not in text:
        return False
    if re.search(r"\d+\s*원", text):
        return True
    return allow_bare_number and bool(re.search(r"\d{1,3}(?:,\d{3})+", text))


def split_cell_lines(value):
    return [normalize_table_cell(line) for line in str(value).split("\n") if normalize_table_cell(line)]


def merge_continuation_rows(table):
    rows = clean_table_rows(table, preserve_newlines=True)
    if len(rows) <= 2:
        return rows

    merged = [rows[0]]
    header = rows[0]
    for row in rows[1:]:
        if merged and is_continuation_row(row, header):
            prev = merged[-1]
            width = max(len(prev), len(row))
            prev += [""] * (width - len(prev))
            row = row + [""] * (width - len(row))
            for i, value in enumerate(row):
                if value:
                    prev[i] = f"{prev[i]}\n{value}".strip() if prev[i] else value
        else:
            merged.append(row)
    return merged


def is_continuation_row(row, header=None):
    if len(row) < 3:
        return False
    header_text = " ".join(header or [])
    if "생활관비" in header_text or "건물명" in header_text:
        return False
    leading_empty = sum(1 for value in row[:2] if not value)
    later_has_value = any(row[2:])
    return leading_empty >= 2 and later_has_value


def fill_down_table_rows(rows):
    if not rows:
        return rows

    filled = [rows[0]]
    last_values = [""] * max(len(row) for row in rows)
    for row in rows[1:]:
        width = max(len(row), len(last_values))
        row = row + [""] * (width - len(row))
        last_values += [""] * (width - len(last_values))
        new_row = []
        for idx, value in enumerate(row):
            if value:
                last_values[idx] = value
                new_row.append(value)
            elif idx <= 3 and last_values[idx]:
                new_row.append(last_values[idx])
            else:
                new_row.append(value)
        filled.append(new_row)
    return filled


def clean_table_rows(table, preserve_newlines=False):
    cleaned_rows = []
    for row in table:
        cleaned = [normalize_table_cell(cell, preserve_newlines=preserve_newlines) for cell in row]
        if any(cleaned):
            cleaned_rows.append(cleaned)
    return cleaned_rows


def dedupe_headers(header):
    seen = {}
    result = []
    for index, raw_name in enumerate(header, start=1):
        name = raw_name or f"열{index}"
        count = seen.get(name, 0) + 1
        seen[name] = count
        result.append(name if count == 1 else f"{name}_{count}")
    return result


def normalize_table_cell(cell, preserve_newlines=False):
    if cell is None:
        return ""
    text = str(cell)
    if preserve_newlines:
        lines = [" ".join(line.split()) for line in text.splitlines()]
        return "\n".join(line for line in lines if line)
    return " ".join(text.replace("\n", " ").split())


def chunk_pages(pages, chunk_size=1000, overlap=150):
    chunks = []

    for page in pages:
        text = page["text"]
        page_num = page["page"]
        table_chunks = page.get("table_chunks", [])
        chunks.extend(build_key_section_chunks(page_num, text, chunk_size=chunk_size * 2))
        blocks = split_text_blocks(text)

        if blocks:
            current = ""
            for block in blocks:
                if len(block) > chunk_size:
                    if current:
                        chunks.append({"text": current.strip(), "page": page_num})
                        current = ""
                    chunks.extend(
                        {"text": piece, "page": page_num}
                        for piece in sliding_chunks(block, chunk_size=chunk_size, overlap=overlap)
                    )
                    continue

                candidate = f"{current}\n\n{block}".strip() if current else block
                if len(candidate) <= chunk_size:
                    current = candidate
                else:
                    if current:
                        chunks.append({"text": current.strip(), "page": page_num})
                    current = block

            if current:
                chunks.append({"text": current.strip(), "page": page_num})
        elif text and len(text) <= chunk_size:
            chunks.append({"text": text, "page": page_num})
        elif text:
            chunks.extend(
                {"text": piece, "page": page_num}
                for piece in sliding_chunks(text, chunk_size=chunk_size, overlap=overlap)
            )

        for table_chunk in table_chunks:
            table_text = table_chunk.get("text", "").strip()
            if not table_text:
                continue
            if len(table_text) <= chunk_size * 2:
                chunks.append(table_chunk)
            else:
                for piece in sliding_chunks(table_text, chunk_size=chunk_size * 2, overlap=overlap):
                    split_chunk = dict(table_chunk)
                    split_chunk["text"] = piece
                    chunks.append(split_chunk)

    return chunks


def build_key_section_chunks(page_num, text, chunk_size=1800):
    if not text:
        return []

    cues = [
        "지원자격",
        "제출서류",
        "지원자격 증빙서류",
        "국가보훈대상자",
        "다문화가정",
        "다문화가정자녀",
        "사회통합",
        "기회균형선발",
        "농어촌학생",
    ]
    section_chunks = []
    seen = set()
    for cue in cues:
        start = text.find(cue)
        if start < 0:
            continue
        window_start = max(0, start - 350)
        window_end = min(len(text), start + chunk_size)
        section_text = text[window_start:window_end].strip()
        key = compact_spaces(section_text[:350])
        if not section_text or key in seen:
            continue
        seen.add(key)
        section_chunks.append(
            {
                "text": (
                    f"자료 유형: PDF 핵심 문단\n"
                    f"페이지: p.{page_num}\n"
                    f"핵심어: {cue}\n"
                    f"{section_text}\n"
                    f"검색 키워드: {cue} 지원자격 제출서류 지원 자격 증빙서류 전형 자격 서류"
                ),
                "page": page_num,
                "type": "section",
            }
        )

    return section_chunks


def split_text_blocks(text):
    blocks = []
    current = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            if current:
                blocks.append("\n".join(current).strip())
                current = []
            continue
        if stripped.startswith("[표 ") and current:
            blocks.append("\n".join(current).strip())
            current = [stripped]
            continue
        current.append(stripped)
    if current:
        blocks.append("\n".join(current).strip())
    return [block for block in blocks if block]


def sliding_chunks(text, chunk_size, overlap):
    pieces = []
    start = 0
    while start < len(text):
        end = start + chunk_size
        chunk_text = text[start:end].strip()
        if chunk_text:
            pieces.append(chunk_text)
        if end >= len(text):
            break
        start = end - overlap
    return pieces


def embed_texts(client, texts, batch_size=64):
    all_vectors = []

    for i in range(0, len(texts), batch_size):
        batch = texts[i : i + batch_size]
        resp = client.embeddings.create(model=EMBED_MODEL, input=batch)
        all_vectors.extend([item.embedding for item in resp.data])

    return np.array(all_vectors, dtype=np.float32)


def cosine_search(client, query, chunks, embeddings, top_k=3):
    queries = build_query_variants(query)
    q_resp = client.embeddings.create(model=EMBED_MODEL, input=queries)
    q_vectors = np.array([item.embedding for item in q_resp.data], dtype=np.float32)

    q_norms = np.linalg.norm(q_vectors, axis=1)
    chunk_norms = np.linalg.norm(embeddings, axis=1)
    sim_matrix = (embeddings @ q_vectors.T) / (chunk_norms[:, None] * q_norms[None, :] + 1e-10)
    sims = np.max(sim_matrix, axis=1)
    sims = sims + lexical_boosts(query, chunks)

    top_idx = np.argsort(sims)[::-1][:top_k]
    return [(chunks[i], float(sims[i])) for i in top_idx]


def build_query_variants(query):
    variants = []
    for line in query.splitlines():
        cleaned = line.strip(" -•\t")
        if cleaned and cleaned not in variants:
            variants.append(cleaned)

    compacted = compact_spaces(query)
    if compacted and compacted not in variants:
        variants.append(compacted)

    return variants[:6] or [query]


def lexical_boosts(query, chunks):
    terms = extract_search_terms(query)
    if not terms:
        return np.zeros(len(chunks), dtype=np.float32)

    compact_query = compact_spaces(query)
    asks_cost = any(word in compact_query for word in ["비용", "생활관비", "기숙사비", "등록금", "전형료", "납입금"])
    asks_dorm = any(word in compact_query for word in ["생활관", "기숙사", "새빛관", "참빛관", "대동관", "혜민관", "한빛관", "창의관", "청운관"])
    asks_tuition = any(word in compact_query for word in ["등록금", "공대등록금", "공학계열등록금", "납입금", "수업료"])

    boosts = np.zeros(len(chunks), dtype=np.float32)
    for i, chunk in enumerate(chunks):
        text = chunk["text"].lower()
        compact_text = compact_spaces(text)
        matched = 0
        for term in terms:
            compact_term = compact_spaces(term)
            if term in text or (compact_term and compact_term in compact_text):
                matched += 1
        if matched:
            type_bonus = 0.1 if chunk.get("type") in {"table", "table_row", "table_subrow", "cost_row", "section"} else 0.0
            if chunk.get("type") == "section":
                type_bonus += 0.08
            if chunk.get("type") == "cost_row" and asks_cost:
                type_bonus += 0.16
            if asks_dorm and "생활관" in compact_text:
                type_bonus += 0.08
            if asks_tuition and "등록금" in compact_text:
                type_bonus += 0.12
            if asks_tuition and "생활관" in compact_text and "등록금" not in compact_text:
                type_bonus -= 0.18
            boosts[i] = min(0.38, max(0.0, matched * 0.03 + type_bonus))
    return boosts


def extract_search_terms(query):
    stopwords = {
        "최근",
        "대화",
        "문맥",
        "참고",
        "현재",
        "질문",
        "검색",
        "목적",
        "pdf",
        "근거",
        "답을",
        "찾는",
        "것입니다",
        "특히",
        "같은",
        "짧은",
        "표현은",
        "직전",
        "사용자",
        "답변",
        "대상에",
        "연결하세요",
        "관련",
        "도움이",
        "되게",
        "포함하세요",
        "어색해도",
        "자연스러운",
        "질의로",
        "해석하세요",
    }
    raw_terms = re.findall(r"[0-9A-Za-z가-힣_.-]{2,}", query.lower())
    terms = []
    for term in raw_terms:
        if term in stopwords:
            continue
        compact_term = compact_spaces(term)
        for candidate in [term, compact_term]:
            if candidate and candidate not in terms:
                terms.append(candidate)
    return terms[:50]


def compact_spaces(text):
    return re.sub(r"\s+", "", text.lower())


def rag_answer(client, question, chunks, embeddings, top_k=3, threshold=0.25, search_query=None):
    results = cosine_search(client, search_query or question, chunks, embeddings, top_k=top_k)
    top_score = results[0][1] if results else 0.0

    if top_score < threshold:
        return {
            "answer": (
                "죄송합니다. 제공된 문서에서 이 질문과 관련된 근거를 찾기 어렵습니다. "
                f"(최고 유사도: {top_score:.3f})"
            ),
            "sources": [],
            "top_score": top_score,
        }

    context_parts = []
    for i, (chunk, score) in enumerate(results, 1):
        chunk_label = chunk.get("type", "text")
        table_info = ""
        if chunk_label in {"table", "table_row", "table_subrow", "cost_row"}:
            table_info = f' | 표 {chunk.get("table")}'
            if chunk.get("row") is not None:
                table_info += f' 행 {chunk.get("row")}'
        context_parts.append(
            f'[근거 {i} | {chunk_label} | p.{chunk["page"]}{table_info} | 유사도 {score:.3f}]\n{chunk["text"]}'
        )
    context = "\n\n---\n\n".join(context_parts)

    system_prompt = (
        "당신은 첨부된 문서를 근거로 답변하는 전문 어시스턴트입니다.\n"
        "반드시 다음 규칙을 지키세요:\n"
        "1) 답변은 오직 첨부된 문서인 [근거]에 명시된 내용만 바탕으로 작성하세요.\n"
        "2) 사용자 질문이 짧거나 모호하면 검색된 근거와 최근 대화에서 복원된 의도를 바탕으로 답하세요.\n"
        "3) 맞춤법, 띄어쓰기, 약칭이 부정확해도 근거 안의 가장 가까운 표현을 찾아 같은 대상으로 해석하세요.\n"
        "4) '그거', '이거', '표', '학과명', '정리'처럼 불완전한 표현은 근거 안의 가장 관련 높은 대상에 연결하세요.\n"
        "5) 답변에 사용한 첨부된 문서인 근거의 페이지를 [p.X] 형식으로 문장의 끝마다 본문에 인용하세요 .\n"
        '6) 근거에 없는 내용은 추측하지 말고 "문서에서 확인할 수 없는 내용입니다"이라고 명시하세요.\n'
        "7) 단, 근거에 부분 정보라도 있으면 '문서에서 확인할 수 없음'만 말하지 말고 확인 가능한 범위를 먼저 답하세요.\n"
        "8) 사용자가 성적, 등급, 합격 가능성, 점수 산출을 물으면 문서의 산출식과 반영요소를 먼저 설명하고, 계산에 필요한 값이 부족하면 필요한 입력값을 질문하세요.\n"
        "9) 성적 산출에 필요한 대표 입력값은 전형/모집단위, 과목별 단위 수, 과목별 석차등급 또는 등급점수, 진로선택과목 성취도, 미인정 결석/지각/조퇴/결과입니다.\n"
        "10) 사용자가 '7등급인데 가능?'처럼 묻는 경우, 문서만으로 합격 가능성을 단정하지 말고 산출식 기준으로 계산하려면 어떤 정보가 더 필요한지 되물으세요.\n"
        "11) 근거에 Markdown 표나 '[표 N 행 M] 열=값' 형식이 포함되어 있으면 행과 열의 관계를 유지해서 값을 해석하세요.\n"
        "12) 'PDF 표 세부행'은 병합된 표를 세부 항목별로 펼친 것이므로 선발인원, 기준인원, 입학정원 질문에 우선 활용하세요.\n"
        "13) 'PDF 비용 표 항목'은 등록금, 생활관비, 전형료 등 금액 셀을 항목과 연결한 것이므로 비용 질문에 우선 활용하세요.\n"
        "14) 표를 정리해달라는 질문이면 관련 행의 핵심 열 이름과 값을 표 또는 목록으로 재구성하세요.\n"
        "15) 답변은 간결하고 정확하게 대답하십시오 ."
    )
    user_prompt = f"근거 자료:\n{context}\n\n질문: {question}"

    resp = client.chat.completions.create(
        model=CHAT_MODEL,
        temperature=0.2,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    )

    return {
        "answer": resp.choices[0].message.content,
        "sources": [(chunk["page"], score) for chunk, score in results],
        "top_score": top_score,
        "usage": resp.usage,
    }


def interactive_pdf_chat(client, chunks, embeddings, top_k=3, threshold=0.25):
    print("\nPDF 챗봇이 시작되었습니다.")
    print(f"인덱싱된 청크: {len(chunks)}개 / 종료: quit, exit, 종료")
    print("=" * 70)

    total_tokens = 0
    turn = 0

    try:
        while True:
            user_input = input("\nYou: ").strip()

            if user_input.lower() in ("quit", "exit", "종료"):
                break
            if not user_input:
                continue

            result = rag_answer(
                client,
                user_input,
                chunks,
                embeddings,
                top_k=top_k,
                threshold=threshold,
            )
            turn += 1

            print("\nBot:")
            print(result["answer"])

            if result["sources"]:
                pages = ", ".join(f"p.{p}({s:.2f})" for p, s in result["sources"])
                print(f"\n참조: {pages}")

            if "usage" in result:
                total_tokens += result["usage"].total_tokens
                print(f"이번 호출: {result['usage'].total_tokens} 토큰 / 누적: {total_tokens}")

    except KeyboardInterrupt:
        print("\n\n중단됨")

    print("\n" + "=" * 70)
    print(f"대화 종료. 총 {turn}턴 / 누적 {total_tokens} 토큰")


def build_index(client, pdf_path, chunk_size, overlap):
    pages = extract_pages(pdf_path)
    if not pages:
        raise RuntimeError("PDF에서 텍스트를 추출하지 못했습니다. 스캔본이면 OCR이 필요합니다.")

    print(f"텍스트가 있는 페이지 수: {len(pages)}")
    sample = pages[len(pages) // 3]
    print(f"\n[p.{sample['page']}] 미리보기:")
    print("-" * 60)
    print(sample["text"][:300] + ("..." if len(sample["text"]) > 300 else ""))

    chunks = chunk_pages(pages, chunk_size=chunk_size, overlap=overlap)
    print(f"\n생성된 청크 수: {len(chunks)}")
    print(f"페이지당 평균 청크 수: {len(chunks) / len(pages):.1f}")

    print(f"\n{len(chunks)}개 청크를 임베딩 중...")
    started_at = time.time()
    embeddings = embed_texts(client, [chunk["text"] for chunk in chunks])
    elapsed = time.time() - started_at
    print(f"임베딩 완료: {elapsed:.1f}초")
    print(f"임베딩 행렬 shape: {embeddings.shape}")

    return chunks, embeddings


def parse_args():
    parser = argparse.ArgumentParser(description="PDF 기반 RAG 챗봇")
    parser.add_argument("pdf", help="질문할 PDF 파일 경로")
    parser.add_argument("--chunk-size", type=int, default=800)
    parser.add_argument("--overlap", type=int, default=100)
    parser.add_argument("--top-k", type=int, default=3)
    parser.add_argument("--threshold", type=float, default=0.25)
    return parser.parse_args()


def main():
    args = parse_args()
    if not os.path.exists(args.pdf):
        raise FileNotFoundError(f"PDF 파일을 찾을 수 없습니다: {args.pdf}")

    ensure_api_key()
    client = OpenAI()

    chunks, embeddings = build_index(
        client,
        args.pdf,
        chunk_size=args.chunk_size,
        overlap=args.overlap,
    )
    interactive_pdf_chat(
        client,
        chunks,
        embeddings,
        top_k=args.top_k,
        threshold=args.threshold,
    )


if __name__ == "__main__":
    main()
