# 공유 전동킥보드 반납 페널티 이의제기 응대를 위한 인지감성 멀티 에이전트

도심 GPS 다중경로 오차나 일시적 통신 장애로 억울하게 반납 페널티를 부과받은 공유 전동킥보드 이용자를 위해, **LangGraph · RAG · MCP** 기반의 사실 확인과 감정 맞춤형 응대, 관리자 승인 대기(Human-in-the-Loop) 및 상담원 이관을 통합한 인지감성 멀티 에이전트 프로젝트입니다.

- **저자**: 신현수 (한신대학교 IT영상콘텐츠학과, `spshin30@hs.ac.kr`), 최현범 (한신대학교 AI·SW대학, `chl917@hs.ac.kr`)
- **지도교수**: 최현범

---

## 1. 시스템 아키텍처

```
사용자 이의제기 발화 (상황 설명 + 감정 표현)
        │
        ▼
┌─────────────────────────────────────────────────────────────┐
│ LangGraph 상태 그래프 (project.py · config.py)              │
│                                                             │
│  1. 감정 추정 및 라우팅 노드 (분노 · 억울함 · 불안 · 중립)   │
│           │                                                 │
│           ├──► 2. 문서 워커 (RAG · rag_tools.py)            │
│           │       • 반납 약관, GPS·통신 오류 면제 규정 검색  │
│           │                                                 │
│           └──► 3. 시스템 워커 (MCP · mcp_server.py)         │
│                   • 이용 ID별 GPS 오차, 통신 단절, 사진 조회 │
│           │                                                 │
│           ▼                                                 │
│  4. 승인·이관 분기 노드 (모사 구현)                         │
│     • GPS/통신 오류 확인 ─► 관리자 승인 대기 (Human-in-Loop)│
│     • 경계 사례/고강도 분노 ─► 전담 상담원 티켓 이관         │
│           │                                                 │
│           ▼                                                 │
│  5. 인지감성 응답 생성 노드                                  │
│     • 감정별 공감·톤 제어 + RAG/MCP 근거 결합 + 확정 금지   │
└─────────────────────────────────────────────────────────────┘
```

---

## 2. 저장소 디렉터리 구조

```text
kickboard-penalty-multi-agent/
├── .gitignore
├── .env.example                 # OpenAI API 키 및 임계값 환경 변수 템플릿
├── requirements.txt             # LangGraph, LangChain, MCP, python-dotenv 의존성
├── README.md
├── config.py                    # 환경 설정, 데이터 경로, 임계값(GPS 5.0m) 관리
├── rag_tools.py                 # 문서 워커(RAG): 약관·면제 조항 검색 및 근거 포맷팅
├── mcp_server.py                # 시스템 워커(MCP): 모사 이용 로그 조회 및 승인·이관 도구
├── project.py                   # LangGraph 멀티 에이전트 워크플로우 및 시나리오 데모 CLI
└── data/
    ├── policy_docs.md           # 반납 구역·GPS/통신 면제·승인·이관 시뮬레이션 약관집
    └── mock_rides.json          # 모사 이용 기록 DB (RIDE-1001 ~ RIDE-1004)
```

> **보안 및 모사 범위 안내**
> - 실제 결제망·운영사 DB를 연동하지 않고 로컬 모사 데이터(`data/mock_rides.json`)로 승인·이관 절차를 시뮬레이션합니다.
> - 실제 API 키가 담긴 `.env` 파일은 `.gitignore`에 의해 GitHub에 절대 업로드되지 않습니다.

---

## 3. 설치 및 실행 방법

### 3.1 가상환경 구성 및 패키지 설치

```bash
python -m venv venv
# Windows:     .\venv\Scripts\activate
# macOS/Linux: source venv/bin/activate
pip install -r requirements.txt
```

### 3.2 환경 변수 설정 (선택 사항)

LLM 기반 자연어 응답을 사용하려면 `.env.example`을 `.env`로 복사한 뒤 `OPENAI_API_KEY`를 입력합니다. API 키를 설정하지 않아도 로컬 인지감성 템플릿 모드로 전체 워크플로우와 시나리오를 즉시 실행할 수 있습니다.

```bash
# Windows PowerShell
Copy-Item .env.example .env
```

### 3.3 실행 방법

1. **논문 표 4 검증 시나리오 4종 일괄 실행**:

```bash
python project.py --demo
```

2. **특정 모사 이용 ID로 대화형 테스트**:

```bash
python project.py --ride-id RIDE-1001
```

3. **MCP 시스템 워커 서버 단독 실행**:

```bash
python mcp_server.py
```

---

## 4. 모사 이용 ID 및 검증 시나리오 (논문 표 4 기준)

| 모사 이용 ID | 시스템 상태 (MCP 로그) | 예상 에이전트 분기 및 응대 |
| --- | --- | --- |
| `RIDE-1001` | GPS 오차 `12.4m`, 정상 주차 사진 업로드 | RAG 면제 조항 확인 → **관리자 승인 대기** 전환 (모사) |
| `RIDE-1002` | 반납 시점 통신 단절 및 사진 업로드 지연 | 통신 오류 인정 안내 → **관리자 승인 대기** 전환 (모사) |
| `RIDE-1003` | GPS 오차 `2.1m`, 즉시 견인 금지구역 반납 | 중립 문의 시 약관 근거 안내 / 고강도 분노 시 **전담 상담원 이관** |
| `RIDE-1004` | 구역 경계선 반납, 야간 사진 흐림(판독 불가) | 경계 사례 판정 → **전담 상담원 이관** 티켓 생성 (모사) |
