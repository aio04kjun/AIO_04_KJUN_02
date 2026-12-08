"""
[1차시] LangGraph State와 Checkpointer 핵심 원리
================================================
학습 목표:
1. LLM이 기본적으로 이전 대화를 기억하지 못하는 이유(Stateless)를 이해한다.
2. StateGraph, MessagesState, InMemorySaver를 결합해 세션(thread_id)별 대화 상태를 유지한다.
3. get_state()와 get_state_history()로 매 Super-step마다 저장되는 체크포인트 스냅샷 구조를 확인한다.

실행 환경: Windows + VS Code + .venv + Python 3.13
실행 방법: python session_01_checkpointer_basics.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage
from langchain_core.runnables import RunnableConfig
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, MessagesState, StateGraph


# =============================================================================
# 1. 환경 변수 로드 및 검증 (Windows + VS Code 안전 패턴)
# =============================================================================
def load_and_validate_env() -> None:
    """현재 스크립트와 같은 폴더의 .env 파일을 우선 로드하고 API 키를 검증합니다."""
    env_path = Path(__file__).with_name(".env")
    load_dotenv(dotenv_path=env_path, override=True)

    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key or api_key.startswith("sk-your-"):
        print("[오류] OPENAI_API_KEY가 설정되지 않았습니다.")
        print(f"       다음 경로에 .env 파일을 만들고 실제 키를 입력해 주세요: {env_path}")
        print("       예시) OPENAI_API_KEY=sk-proj-...")
        sys.exit(1)


# =============================================================================
# 2. 그래프 상태(State) 정의
# =============================================================================
class SessionAgentState(MessagesState):
    """
    MessagesState를 상속한 커스텀 상태 스키마입니다.

    - messages (상속됨): add_messages 리듀서가 자동 적용되어 기존 대화 뒤에 새 메시지가 누적됩니다.
    - turn_count: 일반 정수 필드로, 노드가 반환한 최신 값으로 덮어쓰기(Overwrite)됩니다.
    - active_user: 현재 세션을 사용 중인 사용자 식별 라벨입니다.
    """

    turn_count: int
    active_user: str


# =============================================================================
# 3. 그래프 노드(Node) 정의
# =============================================================================
SYSTEM_PROMPT = (
    "당신은 KDT AI 캠퍼스의 친절하고 명확한 학습 멘토입니다. "
    "사용자가 이전 대화에서 말한 이름, 관심 분야, 학습 목표를 정확히 기억하여 "
    "2~3문장 이내로 간결하게 한국어로 답변하세요."
)


def build_agent_graph() -> Any:
    """
    2개 노드(preprocess -> chat)와 InMemorySaver 체크포인터를 결합한
    LangGraph 실행 그래프를 생성합니다.
    """
    llm = ChatOpenAI(model="gpt-4o-mini", temperature=0.2)

    def preprocess_node(state: SessionAgentState) -> dict[str, Any]:
        """
        [노드 1] 전처리 노드
        - 대화 턴(turn_count)을 1 증가시킵니다.
        - 노드가 2단계로 분리되어 있으므로 Checkpointer가 Super-step별로
          스냅샷을 어떻게 쌓는지 get_state_history()에서 명확히 관찰할 수 있습니다.
        """
        current_turn = state.get("turn_count", 0)
        return {"turn_count": current_turn + 1}

    def chat_node(state: SessionAgentState) -> dict[str, Any]:
        """
        [노드 2] LLM 응답 생성 노드
        - Checkpointer가 복원해 준 누적 messages 전체에 SystemMessage를 붙여 호출합니다.
        - 반환한 [response]는 add_messages 리듀서에 의해 기존 messages 리스트 뒤에 자동 추가됩니다.
        """
        prompt_messages: list[BaseMessage] = [
            SystemMessage(content=SYSTEM_PROMPT),
            *state["messages"],
        ]
        response = llm.invoke(prompt_messages)
        return {"messages": [response]}

    # 그래프 조립: START -> preprocess -> chat -> END
    builder = StateGraph(SessionAgentState)
    builder.add_node("preprocess", preprocess_node)
    builder.add_node("chat", chat_node)
    builder.add_edge(START, "preprocess")
    builder.add_edge("preprocess", "chat")
    builder.add_edge("chat", END)

    # 단기 세션 메모리용 InMemorySaver 연결 (프로세스 종료 시 메모리 초기화)
    checkpointer = InMemorySaver()
    return builder.compile(checkpointer=checkpointer)


# =============================================================================
# 4. 대화 실행 및 체크포인트 스냅샷 검사 유틸리티 (단일 파일 내부 함수)
# =============================================================================
def ask_agent(graph: Any, thread_id: str, active_user: str, user_text: str) -> str:
    """지정된 thread_id 세션으로 사용자 메시지를 보내고 AI 응답 텍스트를 반환합니다."""
    config: RunnableConfig = {"configurable": {"thread_id": thread_id}}
    result = graph.invoke(
        {
            "messages": [HumanMessage(content=user_text)],
            "active_user": active_user,
        },
        config=config,
    )
    last_message = result["messages"][-1]
    return str(last_message.content)


def inspect_checkpoint_history(graph: Any, thread_id: str) -> None:
    """특정 thread_id에 저장된 현재 상태와 전체 체크포인트 스냅샷 이력을 출력합니다."""
    config: RunnableConfig = {"configurable": {"thread_id": thread_id}}

    current_snapshot = graph.get_state(config)
    current_values = current_snapshot.values
    current_messages: list[BaseMessage] = current_values.get("messages", [])

    print("\n" + "=" * 78)
    print(f"[체크포인트 상태 해부] thread_id = '{thread_id}'")
    print("=" * 78)
    print(f"- 현재 사용자(active_user) : {current_values.get('active_user', '-')}")
    print(f"- 누적 대화 턴(turn_count) : {current_values.get('turn_count', 0)}")
    print(f"- 누적 메시지 수           : {len(current_messages)}개")
    print(f"- 다음 실행 예정 노드(next): {current_snapshot.next or '(완료)'}")

    history = list(graph.get_state_history(config))
    print(f"\n[스냅샷 이력] 총 {len(history)}개 체크포인트 (최신순)")
    print("-" * 78)
    print(f"{'Step':<6} | {'Source':<8} | {'Turn':<5} | {'Msgs':<5} | {'Next Node':<14} | {'Checkpoint ID (앞 12자)'}")
    print("-" * 78)

    for snap in history:
        meta = snap.metadata or {}
        step = meta.get("step", "-")
        source = meta.get("source", "-")
        vals = snap.values or {}
        turn = vals.get("turn_count", 0)
        msg_count = len(vals.get("messages", []))
        next_nodes = ",".join(snap.next) if snap.next else "END"
        ckpt_id = str(snap.config.get("configurable", {}).get("checkpoint_id", "-"))[:12]
        print(f"{str(step):<6} | {str(source):<8} | {str(turn):<5} | {str(msg_count):<5} | {next_nodes:<14} | {ckpt_id}")

    print("-" * 78)


# =============================================================================
# 5. 메인 실습 시나리오 실행
# =============================================================================
def main() -> None:
    load_and_validate_env()
    graph = build_agent_graph()

    # -------------------------------------------------------------------------
    # 실험 1: 동일 thread_id('session-kim')에서 3턴 연속 대화하며 세션 기억 확인
    # -------------------------------------------------------------------------
    print("\n[실험 1] 동일 세션(session-kim) 멀티턴 대화 기억 테스트")
    print("-" * 78)
    kim_turns = [
        "안녕하세요! 제 이름은 김지훈이고, 요즘 LangGraph로 사내 챗봇을 만들고 있어요.",
        "저는 특히 금융 규정 문서를 검색하는 RAG 기능에 관심이 많습니다.",
        "방금 제가 말씀드린 제 이름과 관심 분야를 한 문장으로 요약해 주실래요?",
    ]
    for idx, prompt in enumerate(kim_turns, start=1):
        print(f"\n[김지훈 - 턴 {idx}] 사용자: {prompt}")
        reply = ask_agent(graph, thread_id="session-kim", active_user="김지훈", user_text=prompt)
        print(f"[김지훈 - 턴 {idx}] AI    : {reply}")

    # -------------------------------------------------------------------------
    # 실험 2: 다른 thread_id('session-lee')로 전환해 세션 격리(Isolation) 확인
    # -------------------------------------------------------------------------
    print("\n\n[실험 2] 다른 세션(session-lee) 격리 테스트")
    print("-" * 78)
    lee_prompt = "제 이름과 제가 만들고 있는 프로젝트가 뭔지 기억하시나요?"
    print(f"\n[이서연 - 턴 1] 사용자: {lee_prompt}")
    lee_reply = ask_agent(graph, thread_id="session-lee", active_user="이서연", user_text=lee_prompt)
    print(f"[이서연 - 턴 1] AI    : {lee_reply}")

    # -------------------------------------------------------------------------
    # 실험 3: Checkpointer 내부 스냅샷(StateSnapshot) 이력 직접 확인
    # -------------------------------------------------------------------------
    inspect_checkpoint_history(graph, thread_id="session-kim")
    inspect_checkpoint_history(graph, thread_id="session-lee")

    # -------------------------------------------------------------------------
    # [선택 실습] 직접 대화형 테스트 (엔터만 누르면 즉시 종료)
    # -------------------------------------------------------------------------
    print("\n[안내] 위 실험은 InMemorySaver를 사용하므로 프로그램 종료 시 모든 기억이 사라집니다.")
    print("       다음 2차시에서는 SqliteSaver로 파일에 영구 저장하는 구조를 구현합니다.")
    choice = input("\n'session-kim' 세션에 이어서 직접 질문해 보시겠습니까? (y/N): ").strip().lower()
    if choice == "y":
        print("대화를 종료하려면 'exit' 또는 'quit'을 입력하세요.")
        while True:
            user_input = input("\n[김지훈] > ").strip()
            if not user_input or user_input.lower() in {"exit", "quit"}:
                print("실습을 종료합니다.")
                break
            answer = ask_agent(graph, thread_id="session-kim", active_user="김지훈", user_text=user_input)
            print(f"[AI]    > {answer}")


if __name__ == "__main__":
    main()