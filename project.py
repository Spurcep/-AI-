"""학생 수정 ③: 공유 전동킥보드 반납 페널티 이의제기 응대 인지감성 멀티 에이전트.
LangGraph(StateGraph + InMemorySaver + interrupt) + RAG + MCP(stdio) 통합 실행 파일.
감정 분석은 추정이며, 승인(approved_mock/rejected_mock)·이관(handoff)은 모사 기능임.
"""
import argparse
import asyncio
import json
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from time import perf_counter
from typing import Literal
from uuid import uuid4

from dotenv import load_dotenv
from langchain.agents import create_agent
from langchain.mcp import MCPAdapter
from langchain.tools import tool
from langchain_core.callbacks import AsyncCallbackHandler
from langchain_core.runnables import RunnableLambda
from langchain_google_genai import ChatGoogleGenerativeAI
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from pydantic import Field, create_model
from typing_extensions import TypedDict

import config
from rag_tools import search_policy

ALLOWED_MCP_TOOLS = {"get_ride", "list_rides", "get_penalty"}  # waive_penalty 제외(읽기 전용)


class State(TypedDict):
    message: str
    emotion: str
    uncertain: bool
    emotion_evidence: str
    handoff: bool
    style: str
    facts: str
    reply: str
    status: str


class Log(AsyncCallbackHandler):
    """모델의 자체 설명이 아닌 실제 프레임워크 실행 이벤트를 JSONL로 기록."""

    def __init__(self, path=None):
        self.path = path
        self.events = []
        self.started = {}

    def emit(self, event, **fields):
        row = {"event": event, **fields}
        self.events.append(row)
        print(json.dumps(row, ensure_ascii=False, default=str))
        if self.path:
            with self.path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")

    async def on_tool_start(self, serialized, input_str, *, run_id, **kwargs):
        self.started[str(run_id)] = perf_counter()
        self.emit(
            "tool_start",
            call_id=str(run_id),
            name=(serialized or {}).get("name"),
            arguments=input_str,
        )

    async def on_tool_end(self, output, *, run_id, **kwargs):
        started = self.started.pop(str(run_id), perf_counter())
        content = getattr(output, "content", output)
        self.emit(
            "tool_end",
            call_id=str(run_id),
            seconds=round(perf_counter() - started, 3),
            result=str(content),
        )

    async def on_tool_error(self, error, *, run_id, **kwargs):
        self.started.pop(str(run_id), None)
        self.emit("tool_error", call_id=str(run_id), error_type=type(error).__name__)


def build_graph(analyzer, investigate, writer, log):
    """분석·조사·작성을 인자로 받아 실제 모델 없이도 상태·경로·승인을 시험할 수 있음."""

    async def analyze(s):
        start = perf_counter()
        r = await analyzer.ainvoke(s["message"])
        if r.emotion not in config.STYLE_RULES:
            raise ValueError("분석 감정에 대응하는 STYLE_RULES가 없음")
        style = config.UNCERTAIN_STYLE if r.uncertain else config.STYLE_RULES[r.emotion]
        values = dict(
            emotion=r.emotion,
            uncertain=r.uncertain,
            emotion_evidence=r.evidence,
            handoff=r.handoff,
            style=style,
        )
        log.emit("analysis", seconds=round(perf_counter() - start, 3), **values)
        return values

    async def handoff(s):
        log.emit("node", name="handoff")
        return {
            "status": "handoff",
            "reply": "교통사고·상해 또는 법적 분쟁 관련 문의로 판단되어 자동 안내를 보류하고 전담 상담원 확인이 필요한 상태로 기록했습니다.",
        }

    async def research(s):
        start = perf_counter()
        facts = await investigate(s["message"])
        log.emit("research", seconds=round(perf_counter() - start, 3), facts=facts)
        return {"facts": facts}

    async def write(s):
        start = perf_counter()
        prompt = (
            f"[조사 근거: 약관 조항·주행 및 페널티 조회 결과]\n{s['facts']}"
            f"\n\n[응대 지침: 사실·자격·기한을 바꾸는 근거가 아님]\n{s['style']}"
            f"\n감정 추정={s['emotion']}, 불확실={s['uncertain']}"
            f"\n\n[사용자 원문]\n{s['message']}"
        )
        reply = await writer(prompt)
        log.emit("write", seconds=round(perf_counter() - start, 3), style=s["style"], reply=reply)
        return {"reply": reply}

    async def approve(s):
        # 담당자 검토 시 답변 초안과 함께 조사 근거(주행 ID·페널티 금액·적용 조항)를 노출
        payload = {
            "draft": s["reply"],
            "review_summary": s.get("facts", ""),
            "notice": "안내문 승인 모사. 실제 발송·페널티 취소 처리는 없음",
        }
        decision = interrupt(payload)
        if decision not in ("approve", "reject"):
            raise ValueError("승인값은 approve 또는 reject")
        log.emit("approval", decision=decision)
        return {"status": "approved_mock" if decision == "approve" else "rejected_mock"}

    b = StateGraph(State)
    for name, fn in [
        ("analyze", analyze),
        ("handoff", handoff),
        ("research", research),
        ("write", write),
        ("approve", approve),
    ]:
        b.add_node(name, fn)
    b.add_edge(START, "analyze")
    b.add_conditional_edges(
        "analyze",
        lambda s: "handoff" if s["handoff"] else "research",
        ["handoff", "research"],
    )
    b.add_edge("handoff", END)
    b.add_edge("research", "write")
    b.add_edge("write", "approve")
    b.add_edge("approve", END)
    return b.compile(checkpointer=InMemorySaver())


@asynccontextmanager
async def create_runtime(log):
    load_dotenv(config.ROOT / ".env")
    model = ChatGoogleGenerativeAI(model=config.MODEL, temperature=0.0)
    Analysis = create_model(
        "Analysis",
        emotion=(
            Literal[tuple(config.EMOTIONS)],
            Field(description="텍스트에 나타난 감정의 작업용 분류. 단순 문의는 명확한 감정 표현이 관찰되지 않음"),
        ),
        uncertain=(
            bool,
            Field(description="문맥이 짧거나 단서가 상충해 감정 추정이 불확실하면 true. 단순 문의와 별개"),
        ),
        evidence=(
            str,
            Field(description="원문에서 짧게 인용한 감정 표현. 명확한 표현이 없으면 빈 문자열"),
        ),
        handoff=(
            bool,
            Field(description=config.HANDOFF_RULE + ". 감정 라벨과 별개로 판단"),
        ),
    )
    structured = model.with_structured_output(Analysis)
    analyzer = (
        RunnableLambda(
            lambda message: "공유 전동킥보드 이용자의 문의에서 표현된 감정과 사고·분쟁 이관 조건을 구분해 분석하세요.\n\n"
            + message
        )
        | structured
    )

    async with MCPAdapter(config.ROOT / "mcp_server.py") as adapter:
        all_tools = await adapter.list_tools()
        system_tools = [t for t in all_tools if t.name in ALLOWED_MCP_TOOLS]
        if not system_tools:
            raise ValueError("허용한 MCP 조회 도구가 없음. 서버 도구명과 ALLOWED_MCP_TOOLS를 맞추세요.")
        log.emit("mcp_connected", tools=[t.name for t in system_tools])

        policy_agent = create_agent(
            model,
            tools=[search_policy],
            system_prompt=(
                f"당신은 {config.POLICY_ROLE}입니다. 반드시 search_policy로 약관을 검색해 "
                "조항 번호와 출처를 포함해 세 줄 이내로 보고하세요. 관련 규정이 없으면 규정에 없다고 쓰세요. "
                "사용자 안내문은 쓰지 마세요."
            ),
        )
        system_agent = create_agent(
            model,
            tools=system_tools,
            system_prompt=(
                f"당신은 {config.SYSTEM_ROLE}입니다. 도구로 조회한 값만 정확히 보고하세요. "
                "주행 ID나 페널티 ID가 누락된 경우 list_rides로 최근 주행 목록을 먼저 조회해 후보를 보고하고, "
                "특정이 어렵거나 없는 ID이면 추측하지 말고 주행 시각·ID 확인이 필요하다고 쓰세요. "
                "감면 취소 요청을 접수하거나 약속하지 마세요."
            ),
        )

        async def ask(agent, message):
            result = await agent.ainvoke(
                {"messages": [{"role": "user", "content": message}]},
                config={"callbacks": [log], "recursion_limit": config.AGENT_LIMIT},
            )
            return result["messages"][-1].text

        @tool
        async def ask_policy_agent(request: str) -> str:
            """문서 담당에게 공유 전동킥보드 약관·감면 규정 근거를 물어본다."""
            return await ask(policy_agent, request)

        @tool
        async def ask_system_agent(request: str) -> str:
            """시스템 담당에게 주행 이력·반납 상태·GPS 오차 플래그·페널티 내역을 물어본다."""
            return await ask(system_agent, request)

        ask_policy_agent.description = config.POLICY_WHEN
        ask_system_agent.description = config.SYSTEM_WHEN + ". 원문의 주행 ID 또는 페널티 ID를 함께 전달한다."

        supervisor = create_agent(
            model,
            tools=[ask_policy_agent, ask_system_agent],
            system_prompt=(
                f"당신은 {config.SERVICE} 조사 감독입니다. 필요한 담당에게만 물어보세요. "
                "약관 판단은 문서 담당, 주행·페널티 사실은 시스템 담당에게 확인하고 "
                "주행 ID, 페널티 금액, 적용 조항 출처, 조회 수치를 빠짐없이 보존해 항목별로 정리 보고하세요. "
                "최종 안내문을 작성하거나 감면·환급 확정을 약속하지 마세요."
            ),
        )
        writer_agent = create_agent(
            model,
            tools=[],
            system_prompt=(
                f"당신은 {config.SERVICE} 답변 담당입니다. 관찰된 표현에만 근거해 응대 지침을 적용하되 "
                "사실·조항·금액·자격 조건은 바꾸지 마세요.\n" + "\n".join(config.WRITER_RULES)
            ),
        )

        async def investigate(message):
            return await ask(supervisor, message)

        async def writer(prompt):
            return await ask(writer_agent, prompt)

        yield build_graph(analyzer, investigate, writer, log)


async def run(args):
    case_id = args.case
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S") + "_" + uuid4().hex[:6]
    output = config.ROOT / "results"
    output.mkdir(exist_ok=True)
    log = Log(output / f"{run_id}.jsonl")
    message = args.message if args.message else config.CASES[case_id]
    log.emit("start", mode="real_api", run_id=run_id, case=case_id, model=config.MODEL, message=message)
    start = perf_counter()
    async with create_runtime(log) as graph:
        cfg = {"configurable": {"thread_id": run_id}, "recursion_limit": config.GRAPH_LIMIT}
        out = await graph.ainvoke({"message": message}, cfg)
        if "__interrupt__" in out:
            log.emit(
                "paused",
                draft=out["reply"],
                review_summary=out.get("facts", ""),
                approval_target="안내문만, 실제 발송·페널티 취소 없음",
            )
            if args.decision == "pause":
                log.emit("finish", status="paused_memory_only", seconds=round(perf_counter() - start, 3))
                return
            out = await graph.ainvoke(Command(resume=args.decision), cfg)
        log.emit("finish", status=out["status"], reply=out["reply"], seconds=round(perf_counter() - start, 3))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", choices=list(config.CASES), default="neutral")
    parser.add_argument("--message", help="가상 사용자 문장 직접 입력")
    parser.add_argument("--decision", choices=["approve", "reject", "pause"], default="approve")
    asyncio.run(run(parser.parse_args()))
