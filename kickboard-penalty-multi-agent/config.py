"""
공유 전동킥보드 반납 페널티 이의제기 멀티 에이전트 환경 설정 (config.py)

- `.env` 파일에서 API 키 및 모델 설정을 로드합니다.
- 실제 운영사 결제망·DB가 아닌 로컬 모사(simulation) 데이터 경로를 관리합니다.
"""

import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

# LLM 설정 (API 키가 비어 있으면 로컬 규칙 기반 시뮬레이션 응답 모드로 동작)
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "").strip()
LLM_MODEL = os.getenv("LLM_MODEL", "gpt-4o-mini")

# 로컬 데이터 경로 (RAG 약관 문서 및 MCP 모사 DB)
DATA_DIR = BASE_DIR / "data"
POLICY_DOC_PATH = DATA_DIR / "policy_docs.md"
MOCK_RIDES_PATH = DATA_DIR / "mock_rides.json"

# 판정 임계값 설정
GPS_WAIVER_THRESHOLD_M = float(os.getenv("GPS_WAIVER_THRESHOLD_M", "5.0"))

# 감정 4단계 정의 (분노·억울함·불안·중립)
EMOTION_LABELS = ("분노", "억울함", "불안", "중립")
