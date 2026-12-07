"""학생 수정 ④: 공유 전동킥보드 가상 주행·페널티 MCP 서버.
직접 실행하지 않음. project.py 또는 test_server.py가 MCPAdapter(stdio)로 띄움.
조사 담당에는 읽기 전용 도구 3종(get_ride, list_rides, get_penalty)만 제공하며,
waive_penalty는 오작동 방지를 위해 서버 단독 시험용으로만 유지함.
"""
from datetime import date
from fastmcp import FastMCP

mcp = FastMCP("kickboard-penalty-support")

TODAY = "2026-10-17"  # 재현을 위한 가상 고정일
DISPUTE_DAYS = 7  # 약관 제2.4조(통지일로부터 7일 이내)와 일치
SESSION_USER = "user_001"  # 서버가 고정한 가상 로그인 사용자 (실제 인증 미구현)

# 가상 주행 이력 DB (실제 관제·GPS 서버 미연동, 개인정보 없음)
RIDES = {
    "RIDE-1001": {
        "user_id": "user_001",
        "started_at": "2026-10-14 08:15",
        "ended_at": "2026-10-14 08:29",
        "return_zone_match": False,
        "gps_error_flag": True,
        "return_status": "반납 완료",
    },
    "RIDE-1002": {
        "user_id": "user_001",
        "started_at": "2026-10-17 09:05",
        "ended_at": None,
        "return_zone_match": True,
        "gps_error_flag": False,
        "return_status": "미반납(통신 지연 확인)",
    },
    "RIDE-1003": {
        "user_id": "user_001",
        "started_at": "2026-10-05 18:10",
        "ended_at": "2026-10-05 18:22",
        "return_zone_match": False,
        "gps_error_flag": False,
        "return_status": "반납 완료",
    },
    "RIDE-2001": {
        "user_id": "user_002",
        "started_at": "2026-10-15 14:00",
        "ended_at": "2026-10-15 14:12",
        "return_zone_match": True,
        "gps_error_flag": False,
        "return_status": "반납 완료",
    },
}

# 가상 페널티 내역 DB
PENALTIES = {
    "PEN-2001": {
        "ride_id": "RIDE-1001",
        "user_id": "user_001",
        "reason_code": "OUT_OF_ZONE_TOW",
        "amount": 40000,
        "status": "부과 완료",
        "notified_at": "2026-10-14",
        "prior_waiver_12m": 0,
    },
    "PEN-2002": {
        "ride_id": "RIDE-1002",
        "user_id": "user_001",
        "reason_code": "UNRETURNED_OVERCHARGE",
        "amount": 12000,
        "status": "정산 보류(반납 확인 중)",
        "notified_at": "2026-10-17",
        "prior_waiver_12m": 0,
    },
    "PEN-2003": {
        "ride_id": "RIDE-1003",
        "user_id": "user_001",
        "reason_code": "OUT_OF_ZONE_TOW",
        "amount": 40000,
        "status": "부과 완료",
        "notified_at": "2026-10-05",
        "prior_waiver_12m": 1,
    },
}
WAIVER_REQUESTS = []  # 프로세스 종료 시 소멸. 실제 결제 취소·환급 없음


def lookup_ride(ride_id: str) -> dict:
    key = ride_id.strip().upper()
    ride = RIDES.get(key)
    if ride is None:
        return {"error": "없는 주행 ID", "ride_id": key}
    if ride["user_id"] != SESSION_USER:
        return {"error": "조회할 수 없는 주행 이력", "ride_id": key}
    return {"ride_id": key, **ride, "today": TODAY}


def lookup_penalty(identifier: str) -> dict:
    key = identifier.strip().upper()
    pen_id = key if key in PENALTIES else next(
        (pid for pid, p in PENALTIES.items() if p["ride_id"] == key), None
    )
    if pen_id is None:
        return {"error": "없는 페널티 또는 주행 ID", "query_id": key}
    pen = PENALTIES[pen_id]
    if pen["user_id"] != SESSION_USER:
        return {"error": "조회할 수 없는 페널티 내역", "penalty_id": pen_id}
    days = (
        (date.fromisoformat(TODAY) - date.fromisoformat(pen["notified_at"])).days
        if pen["notified_at"]
        else None
    )
    return {"penalty_id": pen_id, **pen, "today": TODAY, "days_since_notified": days}


@mcp.tool
def get_ride(ride_id: str) -> dict:
    """주행 ID(예: RIDE-1001)로 시작·종료 시각, 반납 구역 일치 여부, GPS 오차 플래그, 반납 상태를 조회한다."""
    return lookup_ride(ride_id)


@mcp.tool
def list_rides(user_id: str = SESSION_USER) -> list[dict]:
    """현재 세션 이용자의 최근 주행 목록(주행 ID, 시작·종료 시각, 반납 상태)을 조회한다. 주행 ID가 누락된 문의에서 후보를 확인할 때 사용한다."""
    if user_id.strip() != SESSION_USER:
        return []
    return [
        {
            "ride_id": rid,
            "started_at": r["started_at"],
            "ended_at": r["ended_at"],
            "return_status": r["return_status"],
        }
        for rid, r in RIDES.items()
        if r["user_id"] == SESSION_USER
    ]


@mcp.tool
def get_penalty(ride_or_penalty_id: str) -> dict:
    """주행 ID(예: RIDE-1001) 또는 페널티 ID(예: PEN-2001)로 페널티 코드, 금액, 상태, 최근 12개월 감면 이력, 통지 경과일(days_since_notified)을 조회한다. 날짜 계산은 서버가 수행한다."""
    return lookup_penalty(ride_or_penalty_id)


def waive_rules(penalty_id: str, reason: str) -> dict:
    """서버 단독 시험용 감면 접수 규칙 검사 함수. 실제 결제 취소나 환급은 수행하지 않음."""
    pen = lookup_penalty(penalty_id)
    if "error" in pen:
        return {"accepted": False, **pen}
    days = pen["days_since_notified"]
    if days is None or not 0 <= days <= DISPUTE_DAYS:
        return {"accepted": False, "note": "통지일로부터 7일 이내 이의제기 기한을 충족하지 않음"}
    if not reason.strip():
        return {"accepted": False, "note": "감면 신청 사유 필요"}
    ride = RIDES.get(pen["ride_id"], {})
    eligible = (
        ride.get("gps_error_flag") is True
        or pen["reason_code"] == "UNRETURNED_OVERCHARGE"
        or pen["prior_waiver_12m"] == 0
    )
    if not eligible:
        return {"accepted": False, "note": "GPS 오차·통신 오류 또는 최근 12개월 최초 1회 감면 요건을 충족하지 않음"}
    ticket = f"WV-{len(WAIVER_REQUESTS) + 1:04d}"
    WAIVER_REQUESTS.append({"ticket": ticket, "penalty_id": pen["penalty_id"], "reason": reason})
    return {"accepted": True, "ticket": ticket, "status": "승인 대기(가상)"}


@mcp.tool
def waive_penalty(penalty_id: str, reason: str) -> dict:
    """[에이전트 미제공 · 서버 단독 시험용] 가상 페널티 감면 요청을 승인 대기로 접수한다. 실제 결제 취소는 하지 않는다."""
    return waive_rules(penalty_id, reason)


if __name__ == "__main__":
    mcp.run(show_banner=False)
