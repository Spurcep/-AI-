"""실제 별도 MCP 서버(stdio) 연결 및 규칙 경계 시험. 모델·API 키·임베딩 미사용."""
import asyncio
import json
from pathlib import Path
from langchain.mcp import MCPAdapter


def unpack(result):
    if isinstance(result, dict):
        return result
    if isinstance(result, str):
        return json.loads(result)
    for block in result:
        if isinstance(block, dict) and block.get("type") == "text":
            return json.loads(block["text"])
    raise ValueError(f"도구 결과 형식 확인 필요: {type(result).__name__}")


async def main():
    async with MCPAdapter(Path(__file__).parent / "mcp_server.py") as adapter:
        tools = {t.name: t for t in await adapter.list_tools()}
        assert set(tools) == {"get_ride", "list_rides", "get_penalty", "waive_penalty"}

        ride = unpack(await tools["get_ride"].ainvoke({"ride_id": "RIDE-1001"}))
        assert ride["gps_error_flag"] is True and ride["return_zone_match"] is False
        assert "error" in unpack(await tools["get_ride"].ainvoke({"ride_id": "RIDE-2001"}))  # 타인 차단
        assert "error" in unpack(await tools["get_ride"].ainvoke({"ride_id": "RIDE-9999"}))  # 없는 ID

        listed = await tools["list_rides"].ainvoke({"user_id": "user_001"})
        assert "RIDE-1001" in str(listed) and "RIDE-2001" not in str(listed)

        pen = unpack(await tools["get_penalty"].ainvoke({"ride_or_penalty_id": "RIDE-1001"}))
        assert pen["penalty_id"] == "PEN-2001" and pen["amount"] == 40000 and pen["days_since_notified"] == 3

        # 서버 단독 시험용 waive_penalty 호출 검증
        ok = unpack(await tools["waive_penalty"].ainvoke({"penalty_id": "PEN-2001", "reason": "GPS 오차 확인"}))
        assert ok["accepted"] is True and ok["status"] == "승인 대기(가상)"
        assert unpack(await tools["waive_penalty"].ainvoke({"penalty_id": "PEN-2001", "reason": " "}))["accepted"] is False
        assert unpack(await tools["waive_penalty"].ainvoke({"penalty_id": "PEN-2003", "reason": "기한 초과"}))["accepted"] is False
        print("PASS: 실제 MCP 도구 목록·주행/페널티 조회·타인/없는 ID 차단·감면 규칙 검증")

    # 날짜·감면 자격 경계 조건은 서버 함수를 직접 시험
    import mcp_server as server
    cases = [
        ("2026-10-10", 0, False, True),   # 정확히 7일, 12개월 감면 이력 0회
        ("2026-10-09", 0, False, False),  # 8일 경과(기한 초과)
        ("2026-10-18", 0, False, False),  # 미래 통지일
        ("2026-10-15", 1, False, False),  # 기한 이내이나 GPS 오차 없고 감면 이력 1회 존재
        ("2026-10-15", 1, True, True),    # 감면 이력 1회여도 GPS 오차 플래그 True면 감면 대상
    ]
    try:
        for notified, prior, gps_err, expected in cases:
            server.RIDES["RIDE-TEST"] = {
                "user_id": server.SESSION_USER,
                "started_at": "2026-10-10 10:00",
                "ended_at": "2026-10-10 10:15",
                "return_zone_match": False,
                "gps_error_flag": gps_err,
                "return_status": "반납 완료",
            }
            server.PENALTIES["PEN-TEST"] = {
                "ride_id": "RIDE-TEST",
                "user_id": server.SESSION_USER,
                "reason_code": "OUT_OF_ZONE_TOW",
                "amount": 40000,
                "status": "부과 완료",
                "notified_at": notified,
                "prior_waiver_12m": prior,
            }
            assert server.waive_rules("PEN-TEST", "가상 테스트 사유")["accepted"] is expected
    finally:
        server.RIDES.pop("RIDE-TEST", None)
        server.PENALTIES.pop("PEN-TEST", None)
        server.WAIVER_REQUESTS.clear()
    print("PASS: 서버 규칙 단독 경계 시험 5건(7일·8일·미래·감면이력·GPS오차). 모델 시험 아님.")


if __name__ == "__main__":
    asyncio.run(main())
