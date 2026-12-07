"""
시스템 워커 (MCP · mcp_server.py)

- Model Context Protocol(MCP) 표준 도구 인터페이스로 로컬 모사 DB(data/mock_rides.json)를 조회합니다.
- 실제 운영사 결제망·실서버와 연동하지 않고, 모사(simulation) 환경에서 아래 도구를 제공합니다:
  1. get_ride_penalty_log(ride_id)          : 이용 ID별 반납 좌표 오차, 통신 단절, 사진·페널티 상태 조회
  2. create_waiver_approval_request(...)    : 페널티 취소·환불 관리자 승인 대기 요청 생성 (모사)
  3. create_counselor_escalation_ticket(...): 경계 사례·고강도 분노 시 전담 상담원 티켓 생성 (모사)

단독 MCP 서버로 실행:
    python mcp_server.py
"""

from datetime import datetime
import json
from typing import Any, Dict, List

import config

# 로컬 모사 승인 대기 큐 및 상담원 이관 티켓 저장소 (메모리 시뮬레이션)
_APPROVAL_QUEUE: List[Dict[str, Any]] = []
_ESCALATION_TICKETS: List[Dict[str, Any]] = []


def _load_mock_rides() -> Dict[str, Any]:
    return json.loads(config.MOCK_RIDES_PATH.read_text(encoding="utf-8"))


def get_ride_penalty_log(ride_id: str) -> Dict[str, Any]:
    """이용 ID의 반납 GPS 오차, 통신 오류 로그, 주차 사진 상태, 페널티 부과 내역을 조회한다."""
    rides = _load_mock_rides()
    record = rides.get(ride_id.upper())
    if not record:
        return {
            "found": False,
            "ride_id": ride_id,
            "error": f"이용 ID '{ride_id}'에 해당하는 반납 기록을 찾을 수 없습니다.",
        }
    return {"found": True, **record}


def create_waiver_approval_request(ride_id: str, reason: str, amount_krw: int) -> Dict[str, Any]:
    """페널티 감면·환불 요청을 관리자 승인 대기(Human-in-the-Loop) 상태로 등록한다 (모사)."""
    ticket_id = f"APR-{len(_APPROVAL_QUEUE) + 1:04d}"
    item = {
        "approval_id": ticket_id,
        "ride_id": ride_id,
        "requested_action": "PENALTY_WAIVER_AND_REFUND",
        "amount_krw": amount_krw,
        "reason": reason,
        "status": "PENDING_ADMIN_APPROVAL",
        "simulated": True,
        "created_at": datetime.now().isoformat(timespec="seconds"),
    }
    _APPROVAL_QUEUE.append(item)
    return item


def create_counselor_escalation_ticket(
    ride_id: str,
    emotion: str,
    summary: str,
) -> Dict[str, Any]:
    """경계 사례 또는 고강도 불만 건을 전담 상담원 이관 티켓으로 생성한다 (모사)."""
    ticket_id = f"ESC-{len(_ESCALATION_TICKETS) + 1:04d}"
    ticket = {
        "ticket_id": ticket_id,
        "ride_id": ride_id,
        "user_emotion": emotion,
        "summary": summary,
        "status": "ESCALATED_TO_COUNSELOR",
        "simulated": True,
        "created_at": datetime.now().isoformat(timespec="seconds"),
    }
    _ESCALATION_TICKETS.append(ticket)
    return ticket


def build_mcp_server():
    """FastMCP 기반 표준 MCP 서버 인스턴스를 생성한다."""
    from mcp.server.fastmcp import FastMCP

    mcp = FastMCP("kickboard-penalty-system-worker")
    mcp.tool()(get_ride_penalty_log)
    mcp.tool()(create_waiver_approval_request)
    mcp.tool()(create_counselor_escalation_ticket)
    return mcp


if __name__ == "__main__":
    server = build_mcp_server()
    server.run()
