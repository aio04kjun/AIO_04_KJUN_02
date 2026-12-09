"""
[4차시] 다중 루브릭(Multi-Rubric) 가중치 채점 심판 구현
=======================================================
학습 목표:
1. 단일 점수(1~10점) 평가의 모호함을 해결하기 위해 4개 세부 기준
   (정확성·완성도·전달력·형식 준수)으로 분해된 Multi-Rubric Judge를 설계한다.
2. LLM에게 산술 평균을 맡기지 않고, 파이썬 코드에서 가중 평균(Weighted Score)과
   핵심 항목 과락(Critical Fail: 정확성 7점 미만 시 무조건 불합격)을 결정적으로 계산한다.
3. 가장 점수가 낮은 취약 항목(weakest criterion)을 자동 식별해 재작성 프롬프트에
   집중 보완 지침으로 전달하는 순환 그래프를 구현한다.

실행 환경: Windows + VS Code + .venv + Python 3.13
실행 방법: python judge_04_multi_rubric_judge.py
"""

from __future__ import annotations
from unicodedata import east_asian_width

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
# 2. 다중 루브릭(Multi-Rubric) 스키마 및 가중치/과락 정책 정의
# =============================================================================
RUBRIC_WEIGHTS: dict[str, float] = {
    "accuracy": 0.35,           # 정확성 (35%) - 핵심 과락 대상
    "completeness": 0.30,       # 요구사항 완성도 (30%)
    "clarity": 0.20,            # 비전문가 전달력 (20%)
    "format_compliance": 0.15,  # 형식 준수 (15%)
}
RUBRIC_LABELS_KO: dict[str, str] = {
    "accuracy": "정확성(35%)",
    "completeness": "완성도(30%)",
    "clarity": "전달력(20%)",
    "format_compliance": "형식준수(15%)",
}
WEIGHTED_PASS_THRESHOLD = 8.5
CRITICAL_ACCURACY_MIN = 7  # 정확성이 7점 미만이면 총점이 높아도 무조건 과락(Critical Fail)


class CriterionScore(BaseModel):
    """개별 채점 항목의 점수와 근거"""

    score: int = Field(..., ge=1, le=10, description="해당 항목의 1~10점 정수 점수")
    comment: str = Field(..., description="점수 부여 근거 또는 보완할 점 (한국어 1문장)")


class MultiRubricVerdict(BaseModel):
    """4개 세부 루브릭을 독립 채점하는 심판 결과 (총점은 파이썬 코드가 계산)"""

    accuracy: CriterionScore = Field(..., description="사실 정확성과 개념 오류 여부")
    completeness: CriterionScore = Field(..., description="질문의 필수 요구사항 충족 정도")
    clarity: CriterionScore = Field(..., description="비전문가가 이해하기 쉬운 설명과 비유")
    format_compliance: CriterionScore = Field(..., description="요구된 출력 형식(목록, 요약 등) 준수")
    priority_fix: str = Field(..., description="가장 시급히 고쳐야 할 개선 지침 1~2문장")


class RubricAttemptLog(TypedDict):
    attempt: int
    accuracy: int
    completeness: int
    clarity: int
    format_compliance: int
    weighted_score: float
    critical_fail: bool
    passed: bool
    weakest_key: str


class MultiRubricState(TypedDict):
    task: str
    draft: str
    attempt: int
    max_retries: int
    weighted_score: float
    passed: bool
    weakest_focus: str
    feedback_history: Annotated[list[str], operator.add]
    attempt_logs: Annotated[list[RubricAttemptLog], operator.add]


# =============================================================================
# 3. 파이썬 결정적 가중치 합산 및 과락 판정 함수 (LLM 산수 오류 방지)
# =============================================================================
def compute_weighted_decision(verdict: MultiRubricVerdict) -> dict[str, Any]:
    """
    LLM이 매긴 4개 세부 점수를 파이썬 코드로 정확히 가중 합산하고,
    과락(Critical Fail) 여부와 가장 취약한 항목을 도출합니다.
    """
    scores = {
        "accuracy": verdict.accuracy.score,
        "completeness": verdict.completeness.score,
        "clarity": verdict.clarity.score,
        "format_compliance": verdict.format_compliance.score,
    }
    weighted_score = round(
        sum(scores[key] * RUBRIC_WEIGHTS[key] for key in RUBRIC_WEIGHTS),
        2,
    )
    critical_fail = scores["accuracy"] < CRITICAL_ACCURACY_MIN
    passed = (weighted_score >= WEIGHTED_PASS_THRESHOLD) and (not critical_fail)
    weakest_key = min(scores, key=lambda k: scores[k])

    return {
        "scores": scores,
        "weighted_score": weighted_score,
        "critical_fail": critical_fail,
        "passed": passed,
        "weakest_key": weakest_key,
    }


# =============================================================================
# 4. 다중 루브릭 Self-Reflection 순환 그래프 구성
# =============================================================================
JUDGE_SYSTEM_PROMPT = """당신은 KDT AI 캠퍼스의 엄격한 다중 루브릭 심판관입니다.
[작성 과제]와 [현재 초안]을 비교하여 4개 항목(accuracy, completeness, clarity, format_compliance)을
각각 1~10점으로 독립 채점하세요.
- 항목마다 감정 없이 객관적으로 채점하고, 누락된 요구사항이나 형식 위반은 해당 항목에서 6점 이하로 감점하세요.
- 개념에 사실 오류가 있으면 accuracy를 반드시 6점 이하로 채점하세요.
- 모든 코멘트는 한국어로 간결하게 작성하세요."""


def build_multi_rubric_graph() -> Any:
    generator_llm = ChatOpenAI(model="gpt-4o-mini", temperature=0.5)
    judge_llm = ChatOpenAI(model="gpt-4o-mini", temperature=0.0).with_structured_output(
        MultiRubricVerdict,
        method="json_schema",
    )

    def generate_or_revise_node(state: MultiRubricState) -> dict[str, Any]:
        next_attempt = state.get("attempt", 0) + 1
        if next_attempt == 1:
            print(f"\n[Node: generate_or_revise] {next_attempt}회차 초안 작성 중...")
            # 교육용: 1회차는 형식(번호 목록, 요약)을 무시한 줄글로만 쓰게 유도해
            # format_compliance / completeness 감점 및 집중 수정 루프를 확인합니다.
            messages = [
                SystemMessage(
                    content=(
                        "당신은 설명을 줄글로만 간단히 적는 어시스턴트입니다. "
                        "번호 목록이나 요약 라벨 없이 평문 2문장으로만 답하세요."
                    )
                ),
                HumanMessage(content=state["task"]),
            ]
        else:
            print(
                f"\n[Node: generate_or_revise] {next_attempt}회차 집중 보완 중 "
                f"(최우선 보완 영역: {state['weakest_focus']})..."
            )
            recent_feedback = "\n".join(f"- {fb}" for fb in state.get("feedback_history", []))
            revision_prompt = (
                f"[작성 과제]\n{state['task']}\n\n"
                f"[직전 초안]\n{state['draft']}\n\n"
                f"[가장 점수가 낮았던 취약 항목]\n{state['weakest_focus']}\n\n"
                f"[심판관 피드백 이력]\n{recent_feedback}\n\n"
                "위 취약 항목과 피드백을 최우선으로 보완하여 완성도 높은 한국어 답변을 재작성하세요."
            )
            messages = [
                SystemMessage(
                    content=(
                        "당신은 다중 평가 루브릭을 완벽히 충족하도록 글을 고치는 전문 기술 강사입니다. "
                        "정확성, 완성도, 전달력, 형식 준수 4가지를 모두 만족시키세요."
                    )
                ),
                HumanMessage(content=revision_prompt),
            ]

        response = generator_llm.invoke(messages)
        return {"draft": str(response.content).strip(), "attempt": next_attempt}

    def multi_rubric_judge_node(state: MultiRubricState) -> dict[str, Any]:
        attempt = state["attempt"]
        print(f"[Node: multi_rubric_judge] {attempt}회차 4개 루브릭 채점 중...")
        eval_prompt = f"[작성 과제]\n{state['task']}\n\n[현재 초안]\n{state['draft']}"
        verdict = judge_llm.invoke(
            [
                SystemMessage(content=JUDGE_SYSTEM_PROMPT),
                HumanMessage(content=eval_prompt),
            ]
        )
        if not isinstance(verdict, MultiRubricVerdict):
            raise TypeError(f"예상치 못한 Judge 반환 타입: {type(verdict)}")

        decision = compute_weighted_decision(verdict)
        scores = decision["scores"]
        w_score = decision["weighted_score"]
        c_fail = decision["critical_fail"]
        passed = decision["passed"]
        weakest_key = decision["weakest_key"]
        weakest_label = RUBRIC_LABELS_KO[weakest_key]

        status = "PASS" if passed else ("CRITICAL FAIL(정확성 과락)" if c_fail else "FAIL")
        print(
            f"  -> 세부 점수: 정확성={scores['accuracy']} | 완성도={scores['completeness']} | "
            f"전달력={scores['clarity']} | 형식={scores['format_compliance']}"
        )
        print(
            f"  -> 가중 총점: {w_score:.2f}/10.00 (기준 {WEIGHTED_PASS_THRESHOLD}) -> [{status}] | "
            f"최약점: {weakest_label}"
        )

        weakest_comment = getattr(verdict, weakest_key).comment
        combined_feedback = (
            f"[{attempt}회차 | 가중총점 {w_score:.2f}] 최약점={weakest_label}({weakest_comment}) / "
            f"우선수정: {verdict.priority_fix}"
        )

        log_entry: RubricAttemptLog = {
            "attempt": attempt,
            "accuracy": scores["accuracy"],
            "completeness": scores["completeness"],
            "clarity": scores["clarity"],
            "format_compliance": scores["format_compliance"],
            "weighted_score": w_score,
            "critical_fail": c_fail,
            "passed": passed,
            "weakest_key": weakest_label,
        }
        return {
            "weighted_score": w_score,
            "passed": passed,
            "weakest_focus": f"{weakest_label} - {weakest_comment}",
            "feedback_history": [combined_feedback],
            "attempt_logs": [log_entry],
        }

    def route_after_judge(state: MultiRubricState) -> Literal["revise", "finish"]:
        if state["passed"]:
            return "finish"
        if state["attempt"] >= state["max_retries"]:
            return "finish"
        return "revise"

    builder = StateGraph(MultiRubricState)
    builder.add_node("generate_or_revise", generate_or_revise_node)
    builder.add_node("multi_rubric_judge", multi_rubric_judge_node)

    builder.add_edge(START, "generate_or_revise")
    builder.add_edge("generate_or_revise", "multi_rubric_judge")
    builder.add_conditional_edges(
        "multi_rubric_judge",
        route_after_judge,
        {
            "revise": "generate_or_revise",
            "finish": END,
        },
    )
    return builder.compile()


# =============================================================================
# 5. 메인 실습 실행 및 다중 루브릭 점수표 출력
# =============================================================================
def main() -> None:
    load_and_validate_env()
    graph = build_multi_rubric_graph()

    task = (
        "비전문가에게 '프롬프트 인젝션(Prompt Injection) 공격과 기본 방어법'을 설명해 주세요.\n"
        "필수 조건:\n"
        "1) 일상생활 비유를 1가지 포함할 것\n"
        "2) 공격 원리와 방어 원칙을 각각 2가지씩 번호 목록(1., 2.)으로 구분해 정리할 것\n"
        "3) 마지막에 '핵심 요약:'으로 시작하는 1문장 결론을 포함할 것"
    )

    print("=" * 90)
    print("[4차시] 다중 루브릭(Multi-Rubric) 가중치 채점 및 취약 항목 집중 보완 실행")
    print("=" * 90)

    final_state = graph.invoke(
        {
            "task": task,
            "draft": "",
            "attempt": 0,
            "max_retries": 3,
            "weighted_score": 0.0,
            "passed": False,
            "weakest_focus": "",
            "feedback_history": [],
            "attempt_logs": [],
        },
        config={"recursion_limit": 20},
    )

    def table_row(*values):
        widths = (4, 9, 9, 9, 9, 8, 4)
        cells = []
        for value, width in zip(values, widths):
            text = str(value)
            wide_chars = sum(east_asian_width(c) in ("W", "F") for c in text)
            cells.append(text.ljust(width - wide_chars))
        return " | ".join([*cells, str(values[-1])])

    print("\n" + "=" * 90)
    print("[다중 루브릭 회차별 성적표]")
    print("=" * 90)  

    print(table_row("회차", "정확(35%)", "완성(30%)", "전달(20%)",
                    "형식(15%)", "가중총점", "판정", "최약점"))
    print("-" * 90)

    for row in final_state["attempt_logs"]:
        verdict = "PASS" if row["passed"] else ("과락" if row["critical_fail"] else "FAIL")
        print(table_row(
            row["attempt"], row["accuracy"], row["completeness"],
            row["clarity"], row["format_compliance"],
            f"{row['weighted_score']:.2f}", verdict, row["weakest_key"],
        ))
        
    # print("\n" + "=" * 90)
    # print("[다중 루브릭 회차별 성적표]")
    # print("=" * 90)
    # print(
    #     f"{'회차':<5} | {'정확(35%)':<9} | {'완성(30%)':<9} | {'전달(20%)':<9} | "
    #     f"{'형식(15%)':<9} | {'가중총점':<8} | {'판정':<6} | {'최약점'}"
    # )
    # print("-" * 90)
    # for row in final_state["attempt_logs"]:
    #     verdict_txt = "PASS" if row["passed"] else ("과락" if row["critical_fail"] else "FAIL")
    #     print(
    #         f"{row['attempt']:<5} | {row['accuracy']:<9} | {row['completeness']:<9} | "
    #         f"{row['clarity']:<9} | {row['format_compliance']:<9} | "
    #         f"{row['weighted_score']:<8.2f} | {verdict_txt:<6} | {row['weakest_key']}"
    #     )
    # print("-" * 90)

    print("\n[최종 승인 응답]")
    print(final_state["draft"])


if __name__ == "__main__":
    main()