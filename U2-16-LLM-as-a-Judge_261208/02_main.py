"""
[2차시] LangGraph 순환 그래프(Cyclic Graph)와 조건부 분기
=========================================================
학습 목표:
1. StateGraph와 add_conditional_edges()를 사용해 generate -> judge -> generate로
   되돌아가는 순환 그래프(Cyclic Graph)를 구현한다.
2. Judge의 판정(passed)과 최대 재시도 횟수(max_retries)를 조합해 무한 루프를
   방지하는 안전한 라우팅 함수를 작성한다.
3. 그래프 구조(Mermaid 텍스트)를 출력하고, 실제 실행에서 1회차 FAIL -> 2회차 PASS로
   순환 재시도가 동작하는 과정을 확인한다.

실행 환경: Windows + VS Code + .venv + Python 3.13
실행 방법: python judge_02_basic_reflection_loop.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any, Literal, TypedDict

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
# 2. Judge 출력 스키마(Pydantic v2) 및 LangGraph 상태(State) 정의
# =============================================================================
PASS_THRESHOLD = 8


class BasicJudgeVerdict(BaseModel):
    """순환 분기 결정에 사용할 구조화 심판 결과"""

    score: int = Field(..., ge=1, le=10, description="1~10점 종합 품질 점수")
    passed: bool = Field(..., description="8점 이상이고 필수 조건을 모두 충족하면 True")
    reason: str = Field(..., description="합격 또는 불합격 판정의 핵심 사유 (한국어 1~2문장)")


class ReflectionLoopState(TypedDict):
    """순환 그래프 전체를 흐르는 공유 상태"""

    task: str
    draft: str
    score: int
    passed: bool
    reason: str
    attempt: int
    max_retries: int


# =============================================================================
# 3. 순환 그래프 조립: START -> generate -> judge -> (retry | finish)
# =============================================================================
JUDGE_SYSTEM_PROMPT = f"""당신은 엄격한 AI 품질 심판관입니다.
[질문 및 필수 조건]과 [초안]을 비교하여 1~10점으로 채점하세요.
- 필수 조건(일상 비유 1개, 3단계 번호 목록, 실무 주의점 1개)이 하나라도 빠지면
  반드시 6점 이하, passed=False로 판정하세요.
- 모든 조건을 충실히 충족하고 점수가 {PASS_THRESHOLD}점 이상일 때만 passed=True로 판정하세요."""


def build_reflection_graph() -> Any:
    generator_llm = ChatOpenAI(model="gpt-4o-mini", temperature=0.7)
    judge_llm = ChatOpenAI(model="gpt-4o-mini", temperature=0.0).with_structured_output(
        BasicJudgeVerdict,
        method="json_schema",
    )

    def generate_node(state: ReflectionLoopState) -> dict[str, Any]:
        """
        [노드 1] 초안 생성 노드
        - 교육용 관찰 장치: 1회차 시도에서는 의도적으로 '1문장 요약'만 생성하게 하여
          Judge가 반드시 FAIL을 내리고 순환 재시도(2회차)가 발동되는 흐름을 확인합니다.
        """
        next_attempt = state.get("attempt", 0) + 1
        print(f"\n[Node: generate] {next_attempt}회차 초안 생성 중...")

        if next_attempt == 1:
            sys_prompt = (
                "당신은 매우 급하게 답하는 초보 어시스턴트입니다. "
                "모든조건을 무시하고  아주 짧게 30자 이내의 단답형으로 1개만 답변하세요 답변에는 어떠한 예시도 없고 오로지 설명하는 문장 한개만"
            )
        else:
            sys_prompt = (
                "당신은 KDT AI 캠퍼스의 친절하고 꼼꼼한 전문 강사입니다. "
                "질문에 적힌 모든 필수 조건을 빠짐없이 지켜 한국어로 정성스럽게 답변하세요."
            )

        response = generator_llm.invoke(
            [
                SystemMessage(content=sys_prompt),
                HumanMessage(content=state["task"]),
            ]
        )
        draft_text = str(response.content).strip()
        preview = draft_text.replace("\n", " ")
        print(f"  -> 생성된 초안 미리보기: \"{preview}\"")
        return {"draft": draft_text, "attempt": next_attempt}

    def judge_node(state: ReflectionLoopState) -> dict[str, Any]:
        """[노드 2] LLM-as-a-Judge 평가 노드"""
        print(f"[Node: judge]    {state['attempt']}회차 초안 채점 중...")
        eval_prompt = f"[질문 및 필수 조건]\n{state['task']}\n\n[초안]\n{state['draft']}"
        verdict = judge_llm.invoke(
            [
                SystemMessage(content=JUDGE_SYSTEM_PROMPT),
                HumanMessage(content=eval_prompt),
            ]
        )
        if not isinstance(verdict, BasicJudgeVerdict):
            raise TypeError(f"예상치 못한 Judge 반환 타입: {type(verdict)}")

        # 코드 레벨 합격 기준 안전장치
        is_passed = bool(verdict.passed and verdict.score >= PASS_THRESHOLD)
        tag = "PASS" if is_passed else "FAIL"
        print(f"  -> 채점 결과: {verdict.score}/10 [{tag}] | 사유: {verdict.reason}")
        return {
            "score": verdict.score,
            "passed": is_passed,
            "reason": verdict.reason,
        }

    def route_after_judge(state: ReflectionLoopState) -> Literal["retry", "finish"]:
        """
        [조건부 분기 함수]
        1) passed == True 이면 즉시 종료(finish -> END)
        2) attempt >= max_retries 이면 무한 루프 방지를 위해 강제 종료(finish -> END)
        3) 그 외에는 generate 노드로 되돌아가 재시도(retry -> generate)
        """
        if state["passed"]:
            print("  [Router] 합격 기준 충족 -> 그래프 종료(END)")
            return "finish"
        if state["attempt"] >= state["max_retries"]:
            print(f"  [Router] 최대 재시도 횟수({state['max_retries']}회) 도달 -> 안전 종료(END)")
            return "finish"
        print(f"  [Router] 불합격 -> 재시도 루프 진입 ({state['attempt'] + 1}회차로 이동)")
        return "retry"

    builder = StateGraph(ReflectionLoopState)
    builder.add_node("generate", generate_node)
    builder.add_node("judge", judge_node)

    builder.add_edge(START, "generate")
    builder.add_edge("generate", "judge")
    builder.add_conditional_edges(
        "judge",
        route_after_judge,
        {
            "retry": "generate",
            "finish": END,
        },
    )
    return builder.compile()


# =============================================================================
# 4. 메인 실습 실행
# =============================================================================
def main() -> None:
    load_and_validate_env()
    graph = build_reflection_graph()

    print("=" * 82)
    print("[2차시] LangGraph 순환 그래프 구조 (Mermaid)")
    print("=" * 82)
    print(graph.get_graph().draw_mermaid())

    task = (
        "비전문가에게 '벡터 데이터베이스(Vector DB)'가 일반 DB와 어떻게 다른지 설명해 주세요.\n"
        "필수 조건:\n"
        "1) 일상생활 비유를 1가지 포함할 것\n"
        "2) 핵심 동작 과정을 3단계 번호 목록으로 정리할 것\n"
        "3) 실무 도입 시 주의할 점 1가지를 마지막에 적을 것"
    )

    print("=" * 82)
    print("[실행 시작] 최대 3회 시도 허용 (recursion_limit=20 안전장치 포함)")
    print("=" * 82)

    final_state = graph.invoke(
        {
            "task": task,
            "draft": "",
            "score": 0,
            "passed": False,
            "reason": "",
            "attempt": 0,
            "max_retries": 3,
        },
        config={"recursion_limit": 20},
    )

    print("\n" + "=" * 82)
    print(f"[최종 완료] 총 시도: {final_state['attempt']}회 | 최종 점수: {final_state['score']}/10 | 합격: {final_state['passed']}")
    print("=" * 82)
    print(final_state["draft"])

    print("\n[핵심 정리 -> 3차시 연결]")
    print("  지금 2차시는 불합격 시 '다시 생성'만 했을 뿐, 심판의 구체적 감점 사유를 생성 노드에 넘기지 않았습니다.")
    print("  다음 3차시에서는 이전 초안과 심판의 피드백 이력을 프롬프트에 재주입하는 진짜 Self-Reflection을 구현합니다!")


if __name__ == "__main__":
    main()