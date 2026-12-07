"""학생 수정 ②: 공유 전동킥보드 약관·감면 규정 조항 단위 RAG 검색 도구."""
from functools import lru_cache
from pathlib import Path
import re

from dotenv import load_dotenv
from langchain.tools import tool
from langchain_community.document_loaders import PyMuPDFLoader, TextLoader
from langchain_core.documents import Document
from langchain_core.vectorstores import InMemoryVectorStore
from langchain_google_genai import GoogleGenerativeAIEmbeddings

import config


def split_articles(docs):
    """조항 번호(1.1 등)부터 다음 조항 전까지 보존. 페이지 경계도 이어 붙임."""
    text = ""
    spans = []
    for d in docs:
        start = len(text)
        text += d.page_content + "\n"
        spans.append((start, len(text), d.metadata))
    starts = list(re.finditer(r"(?m)^\s*(\d+\.\d+)\s+", text))
    if not starts:
        raise ValueError("조항 번호를 찾지 못함. '1.1 조항 이름: 내용' 형식으로 문서를 작성하세요.")
    result = []
    for i, m in enumerate(starts):
        end = starts[i + 1].start() if i + 1 < len(starts) else len(text)
        content = text[m.start():end].strip()
        content = re.split(r"(?m)^제\d+장\s", content)[0].strip()
        meta = next(dict(md) for a, b, md in spans if a <= m.start() < b)
        meta["article"] = m.group(1)
        result.append(Document(page_content=content, metadata=meta))
    return result


@lru_cache(maxsize=1)
def build_store():
    load_dotenv(config.ROOT / ".env")
    path = str(config.DOC_FILE)
    docs = (
        PyMuPDFLoader(path).load()
        if Path(path).suffix.lower() == ".pdf"
        else TextLoader(path, encoding="utf-8").load()
    )
    if not docs or not any(d.page_content.strip() for d in docs):
        raise ValueError("문서 내용이 비어 있음. 문서 파일 경로와 내용을 확인하세요.")
    chunks = split_articles(docs)
    return InMemoryVectorStore.from_documents(
        chunks, embedding=GoogleGenerativeAIEmbeddings(model=config.EMBED_MODEL)
    )


@tool
def search_policy(query: str) -> str:
    """공유 전동킥보드 이용약관 및 페널티 감면 규정(주차 금지 구역, GPS 오차 증빙, 통신 오류 미반납 환급, 최초 1회 감면, 이의제기 기한, 사고·분쟁 이관 기준)을 조항 단위로 검색한다."""
    found = build_store().similarity_search(query, k=config.TOP_K)
    parts = []
    for d in found:
        name = Path(d.metadata.get("source", str(config.DOC_FILE))).stem
        article = d.metadata.get("article", "")
        page = f" {d.metadata['page'] + 1}쪽" if "page" in d.metadata else ""
        ref = f"{name} 제{article}조{page}" if article else f"{name}{page}"
        parts.append(f"[{ref}] {d.page_content}")
    return "\n\n".join(parts) or "검색 결과 없음"
