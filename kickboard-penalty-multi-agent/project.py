"""
공유 전동킥보드 반납 페널티 이의제기 인지감성 멀티 에이전트 (project.py)

LangGraph 상태 그래프 구성 (논문 그림 2, 그림 3):
  1. emotion_router_node    : 감정 4단계(분노·억울함·불안·중립) 및 강도 추정
  2. rag_worker_node        : 약관·GPS/통신 오류 면제 규정 검색 (rag_tools.py)
  3. mcp_worker_node        : 이용 ID별 GPS 오차·통신 로그·페널티 조회 (mcp_server.py)
  4. decision_branch_node   : 관리자 승인 대기(Human-in-the-Loop) / 전담 상담원 이관 / 일반 안내 분기
  5. response_node          : 감정 맞춤형 인지감성 최종 응답 생성

실행 방법:
  - 논문 표 4 검증 시나리오 일괄 데모: python project.py --demo
  - 대화형 테스트:                   python project.py --ride-id RIDE-1001
"""

import argparse
from typing import Any, Dict, List, TypedDict

from langgraph.graph import END, START, StateGraph

import config
import mcp_server
import rag_tools


# =========================================================================
# 1. LangGraph 공유 상태(State) 정의
# =========================================================================
class AppealAgentState(TypedDict, total=False):
    ride_id: str
    user_message: str
    emotion_label: str       # 분노 | 억울함 | 불안 | 중립
    emotion_intensity: str   # high | medium | low
    rag_results: List[Dict[str, str]]
    mcp_log: Dict[str, Any]
    decision_type: str       # APPROVAL_PENDING | ESCALATE_COUNSELOR | POLICY_GUIDE
    action_record: Dict[str, Any]
    final_response: str


# =========================================================================
# 2. LangGraph 노드 정의
# =========================================================================
def emotion_router_node(state: AppealAgentState) -> AppealAgentState:
    """사용자 발화에서 감정 상태(분노·억울함·불안·중립)와 강도를 추정한다."""
    msg = state["user_message"]

    anger_words = ["화가", "짜증", "최악", "말이 되", "어이없", "환불해", "신고", "또 페널티", "열받"]
    unfair_words = ["억울", "정상 주차", "제대로", "부당", "왜 나", "오류인데", "분명히"]
    anxiety_words = ["당황", "불안", "계속 나오", "안 꺼", "걱정", "어떡하", "큰일"]

    anger_hits = sum(1 for w in anger_words if w in msg)
    unfair_hits = sum(1 for w in unfair_words if w in msg)
    anxiety_hits = sum(1 for w in anxiety_words if w in msg)
    exclamation_boost = msg.count("!") >= 1

    if anger_hits > 0:
        label = "분노"
        intensity = "high" if (anger_hits >= 2 or exclamation_boost) else "medium"
    elif unfair_hits > 0:
        label = "억울함"
        intensity = "high" if (unfair_hits >= 2 or exclamation_boost) else "medium"
    elif anxiety_hits > 0:
        label = "불안"
        intensity = "medium"
    else:
        label = "중립"
        intensity = "low"

    return {
        "emotion_label": label,
        "emotion_intensity": intensity,
    }


def rag_worker_node(state: AppealAgentState) -> AppealAgentState:
    """문서 워커(RAG): 사용자 발화와 관련된 약관 및 면제 규정을 검색한다."""
    results = rag_tools.search_policy_docs(state["user_message"], top_k=2)
    return {"rag_results": results}


def mcp_worker_node(state: AppealAgentState) -> AppealAgentState:
    """시스템 워커(MCP): 이용 ID의 반납 GPS 오차·통신 오류·페널티 로그를 조회한다."""
    log = mcp_server.get_ride_penalty_log(state["ride_id"])
    return {"mcp_log": log}


def decision_branch_node(state: AppealAgentState) -> AppealAgentState:
    """조회된 시스템 로그와 감정 강도를 기반으로 승인 대기 또는 상담원 이관을 분기한다 (모사)."""
    log = state.get("mcp_log", {})
    emotion = state.get("emotion_label", "중립")
    intensity = state.get("emotion_intensity", "low")
    ride_id = state["ride_id"]

    if not log.get("found"):
        ticket = mcp_server.create_counselor_escalation_ticket(
            ride_id=ride_id,
            emotion=emotion,
            summary="이용 기록 미조회로 인한 상담원 수동 확인 요청",
        )
        return {"decision_type": "ESCALATE_COUNSELOR", "action_record": ticket}

    gps_error = float(log.get("gps_error_radius_m", 0.0))
    network_drop = bool(log.get("network_drop_detected", False))
    photo_status = log.get("parking_photo_status", "")
    amount_krw = int(log.get("penalty_amount_krw", 0))

    # 유형 A: GPS 오차(>= 5.0m) + 정상 주차 사진 OR 통신 단절 오류 확인 -> 관리자 승인 대기(Human-in-the-Loop)
    is_gps_waiver = (
        gps_error >= config.GPS_WAIVER_THRESHOLD_M
        and photo_status == "VALID_IN_DESIGNATED_AREA"
    )
    if is_gps_waiver or network_drop:
        reason = (
            f"도심 GPS 오차({gps_error}m) 및 정상 주차 사진 확인"
            if is_gps_waiver
            else "반납 시점 일시적 통신 단절 및 사진 업로드 지연 로그 확인"
        )
        approval = mcp_server.create_waiver_approval_request(
            ride_id=ride_id,
            reason=reason,
            amount_krw=amount_krw,
        )
        return {"decision_type": "APPROVAL_PENDING", "action_record": approval}

    # 유형 B-1: 경계 사례(사진 흐림/판독 모호) 또는 고강도 분노/억울함 -> 전담 상담원 이관
    is_ambiguous = photo_status == "BLURRY_UNVERIFIABLE"
    is_high_negative = emotion in ("분노", "억울함") and intensity == "high"
    if is_ambiguous or is_high_negative:
        summary = (
            "주차 사진 판독 불명확(경계 사례)에 따른 상담원 검토 요청"
            if is_ambiguous
            else f"고강도 {emotion} 표출 및 페널티 이의제기 건 전담 상담원 이관"
        )
        ticket = mcp_server.create_counselor_escalation_ticket(
            ride_id=ride_id,
            emotion=emotion,
            summary=summary,
        )
        return {"decision_type": "ESCALATE_COUNSELOR", "action_record": ticket}

    # 유형 B-2: 시스템 오류 없음 + 중립/일반 문의 -> 약관 근거 안내 및 추가 증빙 제출 안내
    return {
        "decision_type": "POLICY_GUIDE",
        "action_record": {
            "status": "POLICY_GUIDED",
            "simulated": True,
            "note": "자동 감면 요건 미충족 - 약관 근거 및 추가 증빙 안내",
        },
    }


def _build_template_response(state: AppealAgentState) -> str:
    """API 키가 없는 로컬 시뮬레이션 환경에서 인지감성 응답을 생성한다."""
    emotion = state.get("emotion_label", "중립")
    log = state.get("mcp_log", {})
    decision = state.get("decision_type", "POLICY_GUIDE")
    action = state.get("action_record", {})
    rag_text = rag_tools.format_rag_evidence(state.get("rag_results", []))

    # 1) 감정 상태별 서두 공감·톤 제어 (과장된 사과 배제, 절제된 공감)
    opening_map = {
        "분노": "정상적으로 반납하셨는데 예상치 못한 페널티가 부과되어 많이 화가 나시고 불편하셨겠습니다. 먼저 해당 이용 기록을 바로 확인해 드렸습니다.",
        "억울함": "지정 구역에 반납하셨는데 페널티 알림을 받으셔서 억울하고 당황스러우셨겠습니다. 실제 반납 로그를 우선 확인했습니다.",
        "불안": "반납 처리가 정상적으로 끝나지 않아 추가 요금이 걱정되셨겠습니다. 통신 및 반납 기록을 즉시 확인했습니다.",
        "중립": "요청하신 반납 페널티 이의제기 건의 시스템 로그와 관련 약관을 확인해 안내드립니다.",
    }
    opening = opening_map.get(emotion, opening_map["중립"])

    # 2) MCP 사실 조회 요약
    if log.get("found"):
        fact_summary = (
            f"[시스템 조회 결과 - {log['ride_id']}]\n"
            f"- 반납 시각: {log['return_time']}\n"
            f"- GPS 오차 반경: {log['gps_error_radius_m']}m | 통신 단절 여부: {'확인됨' if log['network_drop_detected'] else '없음'}\n"
            f"- 주차 사진 상태: {log['parking_photo_status']} | 부과 페널티: {log['penalty_amount_krw']:,}원"
        )
    else:
        fact_summary = f"[시스템 조회 결과] {log.get('error', '기록을 찾을 수 없습니다.')}"

    # 3) 분기 결과 안내 (거짓 확정 금지, 모사 승인/이관 상태 명시)
    if decision == "APPROVAL_PENDING":
        next_step = (
            f"[처리 결과: 관리자 승인 대기 (모사)]\n"
            f"시스템 오류({action.get('reason')})가 확인되어 페널티 {action.get('amount_krw', 0):,}원 취소·환불 요청을 "
            f"관리자 최종 승인 대기 상태({action.get('approval_id')})로 접수했습니다. "
            "금전 환불은 관리자 승인 완료 후 최종 반영됩니다."
        )
    elif decision == "ESCALATE_COUNSELOR":
        next_step = (
            f"[처리 결과: 전담 상담원 이관 (모사)]\n"
            f"보다 정확한 검토와 안내를 위해 조회된 로그와 대화 맥락을 첨부하여 "
            f"전담 상담원 티켓({action.get('ticket_id')})으로 이관했습니다. "
            "추가 주차 사진이나 영수증이 있으시면 함께 제출해 주세요."
        )
    else:
        next_step = (
            "[처리 결과: 약관 근거 및 추가 증빙 안내]\n"
            "현재 시스템 로그상 GPS 오차(5m 미만) 및 통신 오류는 확인되지 않아 자동 감면 대상에 해당하지 않습니다. "
            "현장 사진 등 추가 증빙 자료가 있으시면 이의제기 메뉴를 통해 제출해 주시면 전담 상담원이 재검토해 드립니다."
        )

    return f"{opening}\n\n{fact_summary}\n\n[관련 약관 근거 (RAG)]\n{rag_text}\n\n{next_step}"


def response_node(state: AppealAgentState) -> AppealAgentState:
    """인지감성 응답 생성 노드 (OpenAI API 키 설정 시 LLM 생성, 미설정 시 로컬 템플릿)."""
    if not config.OPENAI_API_KEY:
        return {"final_response": _build_template_response(state)}

    try:
        from langchain_openai import ChatOpenAI

        llm = ChatOpenAI(model=config.LLM_MODEL, api_key=config.OPENAI_API_KEY, temperature=0.2)
        rag_text = rag_tools.format_rag_evidence(state.get("rag_results", []))
        prompt = (
            "당신은 공유 전동킥보드 반납 페널티 이의제기를 응대하는 인지감성 AI 상담 에이전트입니다.\n"
            "원칙:\n"
            "1. 감정 상태(분노/억울함/불안)가 높을수록 서두에 절제되고 진정성 있는 공감을 짧게 배치하세요.\n"
            "2. 중립 질문은 간결하고 명확하게 사실과 약관을 항목별로 안내하세요.\n"
            "3. RAG 약관 근거와 MCP 조회 결과를 사실 그대로 반영하고, 약관 외 약속이나 임의 환불 확정을 하지 마세요.\n"
            "4. 금전 변경(환불/감면)은 '관리자 승인 대기' 상태임을 명확히 안내하세요.\n\n"
            f"- 사용자 발화: {state['user_message']}\n"
            f"- 추정 감정: {state['emotion_label']} (강도: {state['emotion_intensity']})\n"
            f"- MCP 시스템 로그: {state['mcp_log']}\n"
            f"- RAG 약관 근거:\n{rag_text}\n"
            f"- 분기 결정: {state['decision_type']} / {state['action_record']}\n"
        )
        reply = llm.invoke(prompt)
        return {"final_response": str(reply.content)}
    except Exception as exc:
        print(f"[WARN] LLM 호출 실패({exc}) -> 로컬 인지감성 템플릿으로 대체합니다.")
        return {"final_response": _build_template_response(state)}


# =========================================================================
# 3. LangGraph 그래프 컴파일
# =========================================================================
def build_graph():
    graph = StateGraph(AppealAgentState)
    graph.add_node("emotion_router", emotion_router_node)
    graph.add_node("rag_worker", rag_worker_node)
    graph.add_node("mcp_worker", mcp_worker_node)
    graph.add_node("decision_branch", decision_branch_node)
    graph.add_node("response_generator", response_node)

    graph.add_edge(START, "emotion_router")
    graph.add_edge("emotion_router", "rag_worker")
    graph.add_edge("rag_worker", "mcp_worker")
    graph.add_edge("mcp_worker", "decision_branch")
    graph.add_edge("decision_branch", "response_generator")
    graph.add_edge("response_generator", END)

    return graph.compile()


def run_demo_scenarios() -> None:
    """논문 표 4의 4가지 검증 시나리오(시스템 상태 변화 + 감정 표현 비교)를 순차 실행한다."""
    app = build_graph()
    scenarios = [
        (
            "시나리오 1: 시스템 오류 로그 있음 (GPS 오차 12.4m + 억울함)",
            "RIDE-1001",
            "정상 주차했는데 GPS 오류로 견인 페널티가 나왔어요. 너무 억울합니다!",
        ),
        (
            "시나리오 2: 시스템 오류 로그 없음 (금지구역 반납 + 중립 질문)",
            "RIDE-1003",
            "반납 페널티가 왜 부과됐는지 확인해 주세요.",
        ),
        (
            "시나리오 3: 시스템 오류 로그 없음 + 고강도 분노 표현 추가 (상담원 이관)",
            "RIDE-1003",
            "정상 주차했는데 또 페널티라니 너무 화가 납니다! 당장 확인해 주세요!",
        ),
        (
            "시나리오 4: 통신 오류로 인한 반납 미완료 (불안 감정 + 승인 대기)",
            "RIDE-1002",
            "반납 완료를 눌렀는데 통신이 끊겨서 요금이 계속 나오는 것 같아 불안해요.",
        ),
    ]

    for title, ride_id, message in scenarios:
        print("=" * 78)
        print(f"[{title}]")
        print(f"입력(ride_id={ride_id}): {message}")
        print("-" * 78)
        result = app.invoke({"ride_id": ride_id, "user_message": message})
        print(
            f"감정 추정: {result['emotion_label']} ({result['emotion_intensity']}) | "
            f"분기 결과: {result['decision_type']}"
        )
        print("-" * 78)
        print(result["final_response"])
        print()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="공유 전동킥보드 반납 페널티 이의제기 인지감성 멀티 에이전트")
    parser.add_argument("--demo", action="store_true", help="논문 표 4 검증 시나리오 4종 일괄 실행")
    parser.add_argument("--ride-id", default="RIDE-1001", help="조회할 모사 이용 ID (RIDE-1001 ~ RIDE-1004)")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if args.demo:
        run_demo_scenarios()
        return

    app = build_graph()
    print(f"[Multi-Agent] 공유 전동킥보드 이의제기 응대 에이전트 (모사 이용 ID: {args.ride_id})")
    print("종료하려면 'exit' 또는 Ctrl+C를 입력하세요.\n")
    while True:
        try:
            user_input = input("사용자 > ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n종료합니다.")
            break
        if not user_input or user_input.lower() in ("exit", "quit"):
            break

        result = app.invoke({"ride_id": args.ride_id, "user_message": user_input})
        print(f"\n[감정: {result['emotion_label']}({result['emotion_intensity']}) | 분기: {result['decision_type']}]")
        print(result["final_response"])
        print()


if __name__ == "__main__":
    main()
