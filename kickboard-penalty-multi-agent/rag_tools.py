"""
문서 워커 (RAG · rag_tools.py)

- 공유 전동킥보드 반납 구역 기준, GPS·통신 오류 면제 조항, 이의제기·승인·이관 규정을 검색합니다.
- 정책 문서(data/policy_docs.md)를 조항 단위로 분할하여 관련성 높은 조항과 출처(조항명·버전)를 반환합니다.
"""

from pathlib import Path
import re
from typing import Dict, List

import config


def load_policy_sections(doc_path: Path = config.POLICY_DOC_PATH) -> List[Dict[str, str]]:
    """약관 마크다운 문서를 '## ' 헤딩(조항) 단위로 분할한다."""
    text = doc_path.read_text(encoding="utf-8")
    version_match = re.search(r"문서 버전:\s*(.+)", text)
    version = version_match.group(1).strip() if version_match else "v1.0"

    raw_sections = re.split(r"\n(?=##\s+)", text)
    sections: List[Dict[str, str]] = []
    for chunk in raw_sections:
        chunk = chunk.strip()
        if not chunk.startswith("## "):
            continue
        lines = chunk.splitlines()
        title = lines[0].replace("## ", "").strip()
        body = "\n".join(lines[1:]).strip()
        sections.append({"title": title, "body": body, "version": version})
    return sections


def search_policy_docs(query: str, top_k: int = 2) -> List[Dict[str, str]]:
    """사용자 질의 및 시스템 이슈 키워드와 가장 관련 높은 약관 조항을 검색한다."""
    sections = load_policy_sections()
    query_lower = query.lower()

    # 도메인 핵심 키워드 가중치 매핑
    keyword_groups = [
        ("gps", ["gps", "위치", "좌표", "오차", "구역", "다중경로", "면제"]),
        ("network", ["통신", "네트워크", "끊김", "지연", "미완료", "종료", "업로드", "환불"]),
        ("penalty", ["페널티", "견인", "금지", "과금", "위약금", "반납"]),
        ("approval", ["승인", "취소", "환불", "이의제기", "감면"]),
        ("escalation", ["상담원", "이관", "모호", "경계", "사진", "흐림", "항의"]),
    ]

    scored: List[tuple[int, Dict[str, str]]] = []
    for sec in sections:
        haystack = f"{sec['title']} {sec['body']}".lower()
        score = 0

        # 쿼리 토큰 직접 매칭
        for token in re.findall(r"[가-힣a-z0-9]+", query_lower):
            if len(token) >= 2 and token in haystack:
                score += 2

        # 도메인 연관 키워드 매칭
        for _, words in keyword_groups:
            if any(w in query_lower for w in words) and any(w in haystack for w in words):
                score += 3

        scored.append((score, sec))

    scored.sort(key=lambda item: item[0], reverse=True)
    top_results = [sec for score, sec in scored[:top_k] if score > 0]
    if not top_results and sections:
        return sections[:top_k]
    return top_results


def format_rag_evidence(results: List[Dict[str, str]]) -> str:
    """검색된 약관 조항을 프롬프트 및 응답용 근거 텍스트로 포맷팅한다."""
    lines = []
    for sec in results:
        lines.append(f"- [{sec['title']} ({sec['version']})] {sec['body']}")
    return "\n".join(lines)
