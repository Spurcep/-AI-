# 공유 전동킥보드 반납 페널티 이의제기 응대 인지감성 멀티 에이전트

한신대학교 AI·SW대학 「인지감성 AI 에이전트」 기말 프로젝트 저장소입니다.  
수업 제공 뼈대 코드(`ch9_starter`)를 기반으로 **LangGraph + RAG + MCP**를 결합하여, 공유 전동킥보드 이용자의 주차 위반 페널티 및 미반납 초과 요금 이의제기를 응대하는 멀티 에이전트 프로토타입을 구현했습니다.

## 1. 해결하려는 문제
- 공유 전동킥보드 이용자는 정상 구역에 주차하고도 GPS 오차로 구역 외 페널티·견인료를 청구받거나, 앱·통신 오류로 반납 처리가 지연돼 초과 요금이 쌓이는 문제를 겪습니다.
- 이를 정확히 안내하려면 **약관·감면 조항(문서)**과 **개인별 주행·페널티 이력(시스템)**을 함께 확인해야 하며, 억울함·불안 같은 이용자 감정 상태에 맞춰 안내 순서와 어조를 조절해야 합니다.
- 동시에 교통사고·상해·법적 분쟁 문의를 자동 응답으로 처리하거나 에이전트가 임의로 페널티를 취소하는 위험을 막아야 합니다.

## 2. 시스템 구조

```mermaid
flowchart TD
    U[사용자 입력] --> A[analyze: 감정·불확실·사고/분쟁 이관 추정]
    A -->|handoff=True| H[handoff: 자동 안내 보류 및 상태 기록]
    A -->|handoff=False| R[research: 조사 감독 supervisor]
    R --> P[ask_policy_agent: 문서 워커]
    P --> T[search_policy]
    T --> V[조항 단위 분할·임베딩·벡터 검색]
    V --> P
    P --> R
    R --> S[ask_system_agent: 시스템 워커]
    S --> C[MCPAdapter stdio 클라이언트]
    C --> M[mcp_server.py: get_ride / list_rides / get_penalty]
    M --> C
    C --> S
    S --> R
    R --> W[write: 조사 근거 facts + 별도 응대 지침 style]
    A -. State emotion·uncertain·style .-> W
    W --> Q[approve: interrupt 담당자 검토]
    Q -->|모사 approve| O[approved_mock]
    Q -->|모사 reject| X[rejected_mock]
```

> `waive_penalty` 도구는 오작동 방지를 위해 에이전트 허용 목록(`ALLOWED_MCP_TOOLS`)에서 제외하고 `test_server.py` 단독 규칙 검증용으로만 유지합니다.

### 파일 구성
| 파일 | 역할 |
| --- | --- |
| `config.py` | 서비스 설정, 워커 역할·호출 기준, 감정별 `STYLE_RULES`, `UNCERTAIN_STYLE`, `HANDOFF_RULE`, 테스트 예문(`CASES`) |
| `mcp_server.py` | 가상 주행(`RIDES`)·페널티(`PENALTIES`) MCP 서버 (`get_ride`, `list_rides`, `get_penalty`, 서버 시험용 `waive_penalty`) |
| `rag_tools.py` | `data/kickboard_penalty_policy.txt` 조항 단위 분할(`split_articles`) 및 `search_policy` RAG 도구 |
| `project.py` | LangGraph `StateGraph`, `InMemorySaver`, `interrupt()` 검토, 오케스트레이터-워커 통합 실행 및 JSONL 로깅 |
| `data/kickboard_penalty_policy.txt` | 공유 전동킥보드 주차·반납·감면·이관 가상 약관 문서(3장 7조항) |
| `test_server.py` | API 키 없이 실제 MCP `stdio` 연결 및 기한·감면 규칙 경계 시험 |
| `test_graph.py` | API 키 없이 LangGraph 상태 전달·`interrupt()` 페이로드·승인/거절·사고 이관 경로 시험 |

## 3. 실행 환경 및 준비 방법

- **Python 버전:** Python 3.12 권장
- **주요 패키지:** `requirements.txt` 참고 (`langchain[mcp]==1.4.5`, `langgraph==1.2.15`, `fastmcp==4.1.0`, `langchain-google-genai==4.4.2` 등)

### 1) 가상환경 생성 및 패키지 설치 (프로젝트 루트 폴더에서 실행)
```bash
py -3.12 -m venv .venv
.\.venv\Scripts\activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

### 2) API 키 설정 (`.env` 파일은 절대 GitHub에 업로드하지 않음)
`.env.example`을 복사해 `.env` 파일을 만든 뒤 본인 Gemini API 키를 입력합니다.
```bash
copy .env.example .env
```
> **모델 확인:** `config.py`의 `MODEL` 기본값은 수업 교안 값(`gemini-3.8-flash`)입니다. 본인 계정에서 사용 가능한 모델 ID가 다를 경우 `config.py`의 `MODEL` 값을 수정해 실행하세요.

## 4. 테스트 및 실행 방법

### 1) API 키 없이 단위 시험 먼저 실행
```bash
python test_server.py
python test_graph.py
```
- `test_server.py`: 실제 `MCPAdapter(stdio)`로 `mcp_server.py`에 연결해 주행·페널티 조회, 타인/없는 ID 차단, `waive_penalty`의 7일 기한·감면 이력 경계값 5건을 검증합니다.
- `test_graph.py`: 모의 응답을 주입해 `State` 전달, `approve` 검토 페이로드 노출, 승인/거절 재개, `handoff=True` 시 조사·작성 미실행을 검증합니다.

### 2) 실제 모델 연동 실행 (사례별 1건씩 실행)
```bash
# 문서 단독 / 시스템 단독 / 복합 조회
python project.py --case policy
python project.py --case system
python project.py --case combo

# 감정 표현 비교 (같은 주행 RIDE-1001 기준 중립 vs 분노·억울함, 미반납 불안, 모호 단문)
python project.py --case neutral
python project.py --case angry
python project.py --case anxious
python project.py --case ambiguous

# 승인 거절 모사 / 사고·분쟁 즉시 이관 / ID 누락·없는 ID / 약관 미기재
python project.py --case neutral --decision reject
python project.py --case handoff
python project.py --case missing_id
python project.py --case missing_record
python project.py --case unknown
```
- 실행 로그는 터미널과 `results/<run_id>.jsonl`에 저장됩니다.
- **시스템 정보 변경 실험:** `mcp_server.py`의 `RIDE-1001`에서 `gps_error_flag`를 `False`로, `PEN-2001`의 `prior_waiver_12m`을 `1`로 바꾼 뒤 `python project.py --case combo`를 다시 실행해 감면 안내 결론이 바뀌는지 확인할 수 있습니다(실험 후 원래 값으로 복원).

## 5. 가상 데이터 출처 및 실제 구현 / 모사 경계

- **가상 데이터:** `data/kickboard_penalty_policy.txt`와 `mcp_server.py`의 주행·페널티 데이터는 서울시 즉시견인 기준 및 공유 전동킥보드 분쟁 유형을 참고해 직접 작성한 가상 데이터이며, 실제 개인정보나 사업자 내부 DB는 포함하지 않습니다.
- **실제 구현 기능:** 조항 단위 RAG 벡터 검색(`InMemoryVectorStore`), `MCPAdapter(stdio)` 프로토콜 기반 도구 호출, LangGraph `StateGraph` 조건부 분기 및 `interrupt()` 일시정지·재개, 프레임워크 콜백 기반 JSONL 로그 기록.
- **모사(Mock) 기능 및 한계:**
  - `approve` 단계의 승인/거절(`approved_mock`, `rejected_mock`)은 CLI 인자로 주입하는 모사이며 실제 문자·푸시·이메일 발송이나 페널티 취소 처리는 없습니다.
  - `handoff` 단계는 자동 안내를 보류하고 상태만 기록하며 실제 상담원 티켓 전송은 구현하지 않았습니다.
  - `InMemorySaver`와 `InMemoryVectorStore`를 사용하므로 프로세스 종료 시 상태와 인덱스가 소멸합니다.
  - `SESSION_USER = "user_001"`은 가상 로그인 고정값이며 실제 인증 시스템이 아닙니다.
  - 감정 분석 결과는 텍스트 단서 기반 추정이며, `write` 노드는 원문도 함께 입력받으므로 로그만으로 응대 개선의 인과관계를 단독 증명하지 않습니다.
