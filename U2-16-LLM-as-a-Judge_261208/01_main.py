"""
[1차시] LLM-as-a-Judge 기초와 구조화 평가(Structured Output)
============================================================
학습 목표:
1. LLM 출력을 자유 텍스트가 아닌 Pydantic v2 스키마(점수, 합격 여부, 구체적 피드백)로
   강제하는 with_structured_output()의 원리를 이해한다.
2. 생성 모델(Generator, temperature=0.7)과 심판 모델(Judge, temperature=0.0)의
   역할 분리 이유를 익힌다.
3. 부실한 초안과 우수한 초안을 동일 루브릭으로 채점해, 다음 2차시 순환 그래프의
   조건부 분기(PASS / RETRY) 판단 근거가 어떻게 만들어지는지 확인한다.

실행 환경: Windows + VS Code + .venv + Python 3.13
실행 방법: python judge_01_structured_evaluator.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field


# =============================================================================
# 1. 환경 변수 로드 및 검증 (Windows + VS Code 안전 패턴)
# =============================================================================
def load_and_validate_env() -> None:
    """현재 스크립트와 같은 폴더의 .env 파일을 로드하고 OpenAI API 키를 검증합니다."""
    env_path = Path(__file__).with_name(".env")
    load_dotenv(dotenv_path=env_path, override=True)

    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key or api_key.startswith("sk-your-"):
        print("[오류] OPENAI_API_KEY가 설정되지 않았습니다.")
        print(f"       다음 경로에 .env 파일을 만들고 실제 키를 입력해 주세요: {env_path}")
        print("       예시) OPENAI_API_KEY=sk-proj-...")
        sys.exit(1)


# =============================================================================
# 2. 심판(Judge) 출력 스키마 정의 (Pydantic v2)
# =============================================================================
PASS_THRESHOLD = 8


class JudgeVerdict(BaseModel):
    """
    LLM-as-a-Judge가 반드시 반환해야 하는 구조화 채점표입니다.
    자유 문장 대신 이 스키마를 강제하면 코드에서 verdict.passed / verdict.score로
    안정적인 조건 분기(재시도 여부 결정)를 수행할 수 있습니다.
    """

    score: int = Field(
        ...,
        ge=1,
        le=10,
        description="요구사항 충족도를 기준으로 매긴 1~10점 정수 점수",
    )
    passed: bool = Field(
        ...,
        description="점수가 8점 이상이고 모든 필수 조건을 충족하면 True, 아니면 False",
    )
    strengths: list[str] = Field(
        ...,
        description="응답에서 잘 작성된 점 1~2가지",
    )
    weaknesses: list[str] = Field(
        ...,
        description="누락되었거나 개선이 필요한 점 1~2가지 (없으면 빈 리스트)",
    )
    improvement_feedback: str = Field(
        ...,
        description="재작성 에이전트가 바로 반영할 수 있는 구체적이고 실행 가능한 수정 지침",
    )


# =============================================================================
# 3. 생성기(Generator) & 심판기(Judge) 함수 정의
# =============================================================================
JUDGE_SYSTEM_PROMPT = f"""당신은 엄격하고 공정한 AI 응답 품질 심판관(LLM-as-a-Judge)입니다.
사용자의 [질문 및 필수 조건]과 에이전트가 작성한 [초안 응답]을 비교하여 채점하세요.

[채점 루브릭 (총 10점)]
1. 정확성 (4점): 개념 설명에 사실 오류가 없는가?
2. 필수 조건 충족 (4점): 질문에서 요구한 항목(비유, 단계 수, 주의점 등)을 빠짐없이 포함했는가?
3. 전달력 (2점): 비전문가도 한눈에 이해할 수 있게 구조화되어 있는가?

[합격 기준]
- score가 {PASS_THRESHOLD}점 이상이고 필수 조건 누락이 없을 때만 passed=True로 판정하세요.
- passed=False인 경우, improvement_feedback에 '무엇을 어떻게 고쳐야 하는지' 구체적으로 적으세요.
- 모든 텍스트는 한국어로 작성하세요."""


def evaluate_draft(
    judge_llm: ChatOpenAI,
    user_task: str,
    draft_answer: str,
) -> JudgeVerdict:
    """
    OpenAI 네이티브 Structured Output(method='json_schema')을 사용해
    초안 응답을 JudgeVerdict 객체로 채점합니다.
    """
    structured_judge = judge_llm.with_structured_output(
        JudgeVerdict,
        method="json_schema",
    )
    eval_prompt = (
        f"[질문 및 필수 조건]\n{user_task}\n\n"
        f"[초안 응답]\n{draft_answer}"
    )
    result = structured_judge.invoke(
        [
            SystemMessage(content=JUDGE_SYSTEM_PROMPT),
            HumanMessage(content=eval_prompt),
        ]
    )
    if not isinstance(result, JudgeVerdict):
        raise TypeError(f"예상치 못한 Judge 반환 타입: {type(result)}")

    # 코드 레벨 안전장치: LLM이 점수만 7점으로 주고 passed=True로 잘못 표시하는 경우 보정
    if result.score < PASS_THRESHOLD and result.passed:
        result = result.model_copy(update={"passed": False})

    return result


def print_verdict(title: str, verdict: JudgeVerdict) -> None:
    """채점 결과를 사람이 읽기 쉬운 리포트 형태로 출력합니다."""
    status_label = "PASS (최종 승인 -> 종료)" if verdict.passed else "FAIL (재시도 루프 진입)"
    print("\n" + "=" * 82)
    print(f"[심판 결과] {title}")
    print("=" * 82)
    print(f"- 종합 점수 : {verdict.score} / 10 (합격 기준: {PASS_THRESHOLD}점 이상)")
    print(f"- 분기 판정 : {status_label}")
    print(f"- 잘된 점   : {', '.join(verdict.strengths) if verdict.strengths else '(없음)'}")
    print(f"- 부족한 점 : {', '.join(verdict.weaknesses) if verdict.weaknesses else '(없음)'}")
    print(f"- 수정 지침 : {verdict.improvement_feedback}")


# =============================================================================
# 4. 메인 실습 시나리오
# =============================================================================
def main() -> None:
    load_and_validate_env()

    # 생성기(약간의 창의성 허용) vs 심판기(일관된 채점을 위해 temperature=0.0 고정)
    generator_llm = ChatOpenAI(model="gpt-4o-mini", temperature=0.7)
    judge_llm = ChatOpenAI(model="gpt-4o-mini", temperature=0.0)

    user_task = (
        "비전문가에게 RAG(검색 증강 생성)의 원리를 설명해 주세요.\n"
        "필수 조건:\n"
        "1) 일상생활 비유를 1가지 반드시 포함할 것\n"
        "2) 동작 과정을 3단계 번호 목록으로 정리할 것\n"
        "3) 실무 적용 시 주의할 점 1가지를 마지막에 덧붙일 것"
    )

    # -------------------------------------------------------------------------
    # 실험 1: 부실한 초안 vs 우수한 초안 비교 채점 (Judge 변별력 확인)
    # -------------------------------------------------------------------------
    weak_draft = (
        "RAG는 Retrieval-Augmented Generation의 약자로, "
        "벡터 DB에서 문서를 찾아 LLM에 넣어주는 기술입니다. 환각을 줄여줍니다."
    )
    strong_draft = (
        "RAG는 시험장에 '오픈북 참고서'를 들고 들어가는 것과 같습니다.\n"
        "1. 질문 분석 및 검색: 사용자의 질문을 벡터로 변환해 사내 문서 DB에서 관련 문단만 찾아옵니다.\n"
        "2. 프롬프트 결합: 찾아온 근거 문단과 사용자 질문을 하나로 묶어 LLM에 전달합니다.\n"
        "3. 근거 기반 답변 생성: LLM이 추측 대신 전달받은 참고서 내용을 바탕으로 답변을 작성합니다.\n"
        "실무 주의점: 검색 단계에서 엉뚱한 문서가 뽑히면 답변도 틀어지므로, 문서 분할(Chunking) 품질 관리가 필수입니다."
    )

    print("\n[실험 1] 동일 루브릭으로 '부실한 초안' vs '우수한 초안' 채점 비교")
    weak_verdict = evaluate_draft(judge_llm, user_task, weak_draft)
    print_verdict("케이스 A - 필수 조건이 누락된 부실한 초안", weak_verdict)

    strong_verdict = evaluate_draft(judge_llm, user_task, strong_draft)
    print_verdict("케이스 B - 모든 필수 조건을 충족한 초안", strong_verdict)

    # -------------------------------------------------------------------------
    # 실험 2: Generator LLM이 실제로 생성한 초안을 Judge가 평가하고 분기 결정
    # -------------------------------------------------------------------------
    print("\n\n[실험 2] 실시간 초안 생성 -> LLM-as-a-Judge 채점 -> 코드 분기 테스트")
    print("-" * 82)
    gen_response = generator_llm.invoke(
        [
            SystemMessage(content="당신은 친절한 AI 강사입니다. 한국어로 답변하세요."),
            HumanMessage(content=user_task),
        ]
    )
    live_draft = str(gen_response.content)
    print(f"[생성된 초안]\n{live_draft}")

    live_verdict = evaluate_draft(judge_llm, user_task, live_draft)
    print_verdict("케이스 C - 실시간 생성 초안 채점 결과", live_verdict)

    # -------------------------------------------------------------------------
    # 실험 3: LangGraph State로 넘길 수 있는 JSON 직렬화 구조 확인
    # -------------------------------------------------------------------------
    print("\n\n[실험 3] Pydantic v2 구조화 출력(JSON) 확인 -> 2차시 그래프 State 연결용")
    print("-" * 82)
    print(live_verdict.model_dump_json(indent=2))

    print("\n[핵심 정리 -> 2차시 연결]")
    print("  1. 이제 Judge가 점수(score), 합격 여부(passed), 수정 지침(improvement_feedback)을")
    print("     정확한 파이썬 객체(JudgeVerdict)로 반환합니다.")
    print("  2. 다음 2차시에서는 이 passed 값을 LangGraph의 조건부 엣지(add_conditional_edges)에 연결해")
    print("     불합격 시 자동으로 재시도하는 순환 그래프(Cyclic Graph)를 구현합니다!")


if __name__ == "__main__":
    main()