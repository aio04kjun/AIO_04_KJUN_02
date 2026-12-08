"""
[3차시] 피드백 누적과 자기 수정(Self-Reflection) 프롬프트 설계
==============================================================
학습 목표:
1. 단순 재시도(Blind Retry)와 피드백 기반 자기 수정(Self-Reflection)의 차이를 이해한다.
2. Annotated[list[...], operator.add] 리듀서를 사용해 매 회차의 평가 이력(score, feedback)을
   State에 자동 누적한다.
3. 이전 초안(draft)과 심판의 구체적 수정 지침(feedback_history)을 생성 노드에 재주입해
   회차별로 실제 점수와 품질이 상승하는 궤적을 확인한다.

실행 환경: Windows + VS Code + .venv + Python 3.13
실행 방법: python judge_03_feedback_driven_revision.py
"""

from __future__ import annotations

import operator
import os
import sys
from pathlib import Path
from typing import Annotated, Any, Literal, TypedDict

from dotenv import load_dotenv
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field


# =============================================================================
# 1. 환경 변수 로드 및 검증
# =============================================================================
def load_and_validate_env() -> None:
    """현재 스크립트와 같은 폴더의 .env 파일을 로드하고 OpenAI API 키를 검증합니다."""
    env_path = Path(__file__).with_name(".env")
    load_dotenv(dotenv_path=env_path, override=True)

    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key or api_key.startswith("sk-your-"):
        print("[오류] OPENAI_API_KEY가 설정되지 않았습니다.")
        print(f"       다음 경로에 .env 파일을 만들고 실제 키를 입력해 주세요: {env_path}")
        sys.exit(1)


# =============================================================================
# 2. 구조화 Judge 스키마 및 누적 이력 State 정의
# =============================================================================
PASS_THRESHOLD = 9


class ReflectionJudgeVerdict(BaseModel):
    """수정 지침(actionable_feedback)을 구체적으로 제공하는 심판 결과"""

    score: int = Field(..., ge=1, le=10, description="1~10점 종합 품질 점수")
    passed: bool = Field(..., description="9점 이상이고 모든 필수 조건을 충족하면 True")
    missing_items: list[str] = Field(
        ...,
        description="누락되거나 미흡한 필수 조건 목록 (모두 충족 시 빈 리스트)",
    )
    actionable_feedback: str = Field(
        ...,
        description="이전 초안에서 무엇을 유지하고 무엇을 추가/수정해야 하는지 구체적 지침",
    )


class ReflectionRecord(TypedDict):
    attempt: int
    score: int
    passed: bool
    missing_count: int
    feedback: str


class SelfReflectionState(TypedDict):
    """
    feedback_history와 eval_records에 operator.add 리듀서를 적용해
    노드가 새 항목 1개짜리 리스트만 반환해도 기존 이력 뒤에 자동 누적됩니다.
    """

    task: str
    draft: str
    attempt: int
    max_retries: int
    score: int
    passed: bool
    feedback_history: Annotated[list[str], operator.add]
    eval_records: Annotated[list[ReflectionRecord], operator.add]


# =============================================================================
# 3. Self-Reflection 순환 그래프 구현
# =============================================================================
JUDGE_SYSTEM_PROMPT = f"""당신은 깐깐한 기술 문서 편집장(LLM-as-a-Judge)입니다.
[작성 과제]의 모든 필수 조건이 [현재 초안]에 빠짐없이 반영되었는지 검증하세요.

[채점 기준]
- 필수 조건 4개 중 1개라도 빠지거나 피상적이면 반드시 7점 이하, passed=False로 판정하세요.
- 4개 조건을 모두 구체적으로 충족하고 초보자도 이해하기 쉬울 때만 {PASS_THRESHOLD}점 이상, passed=True로 판정하세요.
- actionable_feedback에는 '기존 초안의 좋은 부분은 유지하고, 누락된 ○○을 구체적으로 추가하라' 형태로 작성하세요."""


def build_self_reflection_graph() -> Any:
    generator_llm = ChatOpenAI(model="gpt-4o-mini", temperature=0.5)
    judge_llm = ChatOpenAI(model="gpt-4o-mini", temperature=0.0).with_structured_output(
        ReflectionJudgeVerdict,
        method="json_schema",
    )

    def generate_or_revise_node(state: SelfReflectionState) -> dict[str, Any]:
        """
        [노드 1] 1회차는 초안 작성, 2회차부터는 '이전 초안 + 누적 피드백'을 반영해 자기 수정!
        """
        next_attempt = state.get("attempt", 0) + 1
        feedback_list = state.get("feedback_history", [])

        if next_attempt == 1:
            print(f"\n[Node: generate_or_revise] {next_attempt}회차 최초 초안 작성 중...")
            # 교육용: 1회차에는 개념 정의만 3문장 이내로 쓰게 유도해
            # 2회차 피드백 반영 수정의 효과를 확실히 관찰합니다.
            prompt_messages = [
                SystemMessage(
                    content=(
                        "당신은 AI 입문 강사입니다. "
                        "우선 개념의 핵심 정의만 3문장 이내로 간단히 초안을 작성하세요."
                    )
                ),
                HumanMessage(content=state["task"]),
            ]
        else:
            print(f"\n[Node: generate_or_revise] {next_attempt}회차 피드백 반영 자기 수정(Revision) 중...")
            formatted_feedback = "\n".join(
                f"- ({idx}회차 피드백) {fb}" for idx, fb in enumerate(feedback_list, start=1)
            )
            revision_prompt = (
                f"[원래 작성 과제]\n{state['task']}\n\n"
                f"[직전 초안]\n{state['draft']}\n\n"
                f"[심판관 누적 피드백]\n{formatted_feedback}\n\n"
                "위 심판관 피드백의 지적 사항을 빠짐없이 반영하여 초안을 전면 개선해 주세요."
            )
            prompt_messages = [
                SystemMessage(
                    content=(
                        "당신은 피드백을 정확히 반영해 글을 개선하는 KDT AI 캠퍼스 전문 강사입니다. "
                        "심판관이 지적한 누락 항목을 모두 채워 완성도 높은 한국어 답변을 작성하세요."
                    )
                ),
                HumanMessage(content=revision_prompt),
            ]

        response = generator_llm.invoke(prompt_messages)
        new_draft = str(response.content).strip()
        return {"draft": new_draft, "attempt": next_attempt}

    def judge_node(state: SelfReflectionState) -> dict[str, Any]:
        """[노드 2] 초안 채점 및 피드백/이력 누적"""
        attempt = state["attempt"]
        print(f"[Node: judge]              {attempt}회차 초안 채점 중...")
        eval_prompt = f"[작성 과제]\n{state['task']}\n\n[현재 초안]\n{state['draft']}"
        verdict = judge_llm.invoke(
            [
                SystemMessage(content=JUDGE_SYSTEM_PROMPT),
                HumanMessage(content=eval_prompt),
            ]
        )
        if not isinstance(verdict, ReflectionJudgeVerdict):
            raise TypeError(f"예상치 못한 Judge 반환 타입: {type(verdict)}")

        is_passed = bool(
            verdict.passed and verdict.score >= PASS_THRESHOLD and len(verdict.missing_items) == 0
        )
        status = "PASS" if is_passed else "FAIL"
        print(
            f"  -> 점수: {verdict.score}/10 [{status}] | 누락 항목: {len(verdict.missing_items)}개"
        )
        print(f"  -> 피드백: {verdict.actionable_feedback}")

        record: ReflectionRecord = {
            "attempt": attempt,
            "score": verdict.score,
            "passed": is_passed,
            "missing_count": len(verdict.missing_items),
            "feedback": verdict.actionable_feedback,
        }
        return {
            "score": verdict.score,
            "passed": is_passed,
            "feedback_history": [verdict.actionable_feedback],
            "eval_records": [record],
        }

    def route_after_judge(state: SelfReflectionState) -> Literal["revise", "finish"]:
        if state["passed"]:
            return "finish"
        if state["attempt"] >= state["max_retries"]:
            return "finish"
        return "revise"

    builder = StateGraph(SelfReflectionState)
    builder.add_node("generate_or_revise", generate_or_revise_node)
    builder.add_node("judge", judge_node)

    builder.add_edge(START, "generate_or_revise")
    builder.add_edge("generate_or_revise", "judge")
    builder.add_conditional_edges(
        "judge",
        route_after_judge,
        {
            "revise": "generate_or_revise",
            "finish": END,
        },
    )
    return builder.compile()


# =============================================================================
# 4. 메인 실습 실행 및 회차별 개선 궤적 리포트 출력
# =============================================================================
def main() -> None:
    load_and_validate_env()
    graph = build_self_reflection_graph()

    task = (
        "비전문가 직장인에게 'AI 에이전트의 Self-Reflection(자기 반성) 루프'를 설명하는 안내문을 작성하세요.\n"
        "필수 조건 (4가지 모두 필수):\n"
        "1) 일상적인 직장 업무 비유(예: 보고서 검토)를 1가지 포함할 것\n"
        "2) '초안 작성 -> 자체 채점 -> 피드백 반영 수정' 3단계를 번호 목록으로 설명할 것\n"
        "3) 구체적인 수치 예시(예: 합격 기준 9점, 최대 3회 재시도)를 본문에 포함할 것\n"
        "4) 마지막 줄에 '한 줄 요약:'으로 시작하는 핵심 요약 문장을 넣을 것"
    )

    print("=" * 86)
    print("[3차시] 피드백 기반 자기 수정(Self-Reflection) 루프 실행")
    print("=" * 86)

    final_state = graph.invoke(
        {
            "task": task,
            "draft": "",
            "attempt": 0,
            "max_retries": 3,
            "score": 0,
            "passed": False,
            "feedback_history": [],
            "eval_records": [],
        },
        config={"recursion_limit": 20},
    )

    # 회차별 점수 변화 표 출력
    print("\n" + "=" * 86)
    print("[회차별 자기 수정(Self-Reflection) 개선 궤적]")
    print("=" * 86)
    print(f"{'회차':<6} | {'점수':<7} | {'판정':<6} | {'누락 수':<8} | {'심판 피드백 요약'}")
    print("-" * 86)
    for rec in final_state["eval_records"]:
        verdict_str = "PASS" if rec["passed"] else "FAIL"
        fb_preview = rec["feedback"].replace("\n", " ")[:46]
        print(
            f"{rec['attempt']:<6} | {rec['score']:>2}/10  | {verdict_str:<6} | "
            f"{rec['missing_count']}개     | {fb_preview}"
        )
    print("-" * 86)

    print("\n[최종 승인된 개선 응답]")
    print(final_state["draft"])


if __name__ == "__main__":
    main()