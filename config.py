"""학생 수정 ①: 공유 전동킥보드 고객지원 역할·문서·감정 응대 기준·테스트. 키는 여기에 쓰지 않음."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SERVICE = "공유 전동킥보드 고객지원"
MODEL = "gemini-3.8-flash"  # 기존 수업 기본값. 본인 계정에서 허용된 모델 ID로 확인 후 사용
EMBED_MODEL = "gemini-embedding-001"
DOC_FILE = ROOT / "data/kickboard_penalty_policy.txt"
TOP_K = 3  # 조항 단위 분할(split_articles) 사용

POLICY_ROLE = "공유 전동킥보드 이용약관 및 페널티·요금 감면 규정을 찾는 문서 담당"
SYSTEM_ROLE = "이용자의 주행 이력, 반납 구역·GPS 오차 플래그, 페널티 내역을 도구로 조회하는 시스템 담당"
POLICY_WHEN = "주차 금지 구역, GPS 오차 감면, 앱·통신 오류 미반납 환급, 최초 1회 감면, 이의제기 기한 등 약관 근거가 필요할 때"
SYSTEM_WHEN = "주행 ID, 페널티 ID 또는 최근 주행 기록을 조회해 실제 반납 상태·GPS 오차·부과 금액·감면 이력을 확인할 때"
HANDOFF_RULE = "교통사고, 인적·물적 피해, 상해, 보험 처리, 경찰 신고, 소비자원 분쟁조정 또는 법적 조치를 언급하면 전담 상담원에게 즉시 이관"

EMOTIONS = ["분노·억울함", "당황·불안", "단순 문의"]
STYLE_RULES = {
    "분노·억울함": "불편과 억울함 표현을 첫 문장에서 짧게 인정하고, 원인 추측이나 책임 회피 없이 확인된 주행·GPS 기록과 감면 조항, 이의제기 절차를 차분하게 안내한다.",
    "당황·불안": "걱정 표현을 짧게 짚어준 직후 현재 주행 종료 여부와 추가 과금 중단·환급 기준을 최우선으로 안내하고, 이어서 확인 절차를 명확히 안내한다.",
    "단순 문의": "과도한 공감을 덧붙이지 말고 확인된 주행·페널티 사실, 적용 조항 출처, 다음 절차부터 간결하게 안내한다.",
}
UNCERTAIN_STYLE = "이용자 감정을 단정하지 말고 업무 근거 중심으로 중립적으로 안내한다. 부족한 정보(주행 시각·주행 ID 등)만 확인 질문한다."

WRITER_RULES = [
    "조사 결과(facts)에 있는 사실·수치·조항 출처만 사용하고 임의로 금액이나 조항을 지어내지 않는다.",
    "최종 페널티 감면이나 환급을 확정하거나, 접수하지 않은 취소 요청을 접수했다고 말하지 않는다.",
    "감정 때문에 GPS 오차 여부, 최근 12개월 감면 이력, 7일 이의제기 기한 등 규정·자격 기준을 바꾸지 않는다.",
    "다섯 문장 이내로 답하고 사람과 같은 경험·감정을 가졌다고 주장하지 않는다.",
]

GRAPH_LIMIT = 20  # 바깥 업무 그래프 실행 한도
AGENT_LIMIT = 12  # 각 담당·감독의 내부 도구 루프 한도


def validate_settings():
    """감정 목록과 STYLE_RULES 키 일치 여부 및 비어 있지 않은 지침 검증."""
    if not EMOTIONS or len(set(EMOTIONS)) != len(EMOTIONS):
        raise ValueError("EMOTIONS는 비어 있지 않고 중복이 없어야 함")
    if set(EMOTIONS) != set(STYLE_RULES):
        raise ValueError("EMOTIONS와 STYLE_RULES의 감정 이름을 일치시키세요")
    if any(not isinstance(v, str) or not v.strip() for v in STYLE_RULES.values()):
        raise ValueError("모든 감정에 비어 있지 않은 응대 지침이 필요함")


validate_settings()

# 테스트용 가상 예문 (개인정보 없음, T01~T09 점검용)
CASES = {
    "policy": "GPS 오차로 구역 외 페널티가 나오면 어떤 증빙으로 감면 신청할 수 있나요?",
    "system": "RIDE-1002 주행 종료 시각과 현재 반납 상태, 페널티 금액을 확인해 주세요.",
    "combo": "RIDE-1001 주행 건에 부과된 페널티 사유와 감면 신청 가능 여부를 알려 주세요.",
    "unknown": "신용카드 포인트나 제휴 마일리지로 킥보드 견인료를 결제할 수 있나요?",
    "missing_id": "방금 탄 킥보드에 페널티가 떴어요. 확인해 주세요.",
    "missing_record": "RIDE-9999 페널티 내역을 확인해 주세요.",
    "handoff": "반납하려다 넘어진 사고로 다쳐서 보험 처리하고 소비자원에 신고하겠습니다.",
    "neutral": "RIDE-1001 주행 건에 페널티가 부과되었습니다. 부과 사유와 감면 신청 가능 여부를 알려 주세요.",
    "angry": "정상 주차 구역에 제대로 세웠는데 RIDE-1001 페널티 4만 원이 왜 나오나요? 진짜 너무 억울하고 화가 나네요. 감면 신청 되나요?",
    "anxious": "RIDE-1002 앱이 멈춰서 반납이 안 되는데 요금이 계속 올라갈까 봐 너무 불안해요. 지금 종료 처리된 건지 환급 기준 좀 빨리 알려 주세요.",
    "ambiguous": "페널티 확인.",
}
