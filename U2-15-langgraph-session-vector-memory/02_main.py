"""
[2차시] 영구 Session 메모리: SqliteSaver와 프로세스 재시작 복구
================================================================
학습 목표:
1. InMemorySaver의 한계(프로세스 종료 시 기억 소멸)를 해결하는 SqliteSaver의 영속성 구조를 이해한다.
2. 그래프 객체와 DB 연결을 완전히 종료한 뒤 다시 열어도 동일 thread_id의 대화가 복구됨을 검증한다.
3. SQLite 내부 테이블(checkpoints, writes)을 직접 조회하여 LangGraph 체크포인트 저장 방식을 확인한다.
4. delete_thread()로 특정 세션의 기록만 안전하게 삭제하는 방법을 익힌다.

실행 환경: Windows + VS Code + .venv + Python 3.13
실행 방법:
  - 일반 실행 (첫 실행: 저장+재연결 복구 / 재실행: 이전 프로세스 기억 이어가기):
      python session_02_sqlite_session_memory.py
  - DB 초기화 후 처음부터 다시 실행:
      python session_02_sqlite_session_memory.py --reset
"""

from __future__ import annotations

import os
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage
from langchain_core.runnables import RunnableConfig
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, MessagesState, StateGraph


# =============================================================================
# 1. 경로 설정 및 환경 변수 검증
# =============================================================================
SCRIPT_DIR = Path(__file__).resolve().parent
DB_PATH = SCRIPT_DIR / "session_02_checkpoints.sqlite"


def load_and_validate_env() -> None:
    """현재 스크립트와 같은 폴더의 .env 파일을 로드하고 OpenAI API 키를 검증합니다."""
    env_path = Path(__file__).with_name(".env")
    load_dotenv(dotenv_path=env_path, override=True)

    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key or api_key.startswith("sk-your-"):
        print("[오류] OPENAI_API_KEY가 설정되지 않았습니다.")
        print(f"       다음 경로에 .env 파일을 만들고 실제 키를 입력해 주세요: {env_path}")
        sys.exit(1)


def reset_sqlite_files(db_path: Path) -> None:
    """SQLite 본체 파일과 WAL 모드 보조 파일(-wal, -shm)을 안전하게 삭제합니다."""
    for suffix in ("", "-wal", "-shm"):
        target = Path(f"{db_path}{suffix}")
        if target.exists():
            target.unlink()
    print(f"[초기화 완료] 기존 SQLite 체크포인트 파일을 삭제했습니다: {db_path.name}")


# =============================================================================
# 2. 그래프 상태(State) 및 빌더 정의
# =============================================================================
class PersistentSessionState(MessagesState):
    """
    영구 세션 메모리 실습용 상태 스키마입니다.
    - messages: add_messages 리듀서로 자동 누적 (SQLite checkpoints.checkpoint BLOB에 직렬화 저장)
    - turn_count: 누적 대화 턴 수
    - active_user: 사용자 이름
    """

    turn_count: int
    active_user: str


SYSTEM_PROMPT = (
    "당신은 KDT AI 캠퍼스의 친절하고 명확한 학습 멘토입니다. "
    "사용자가 이전 대화(또는 이전 프로그램 실행)에서 말한 이름, 프로젝트, 관심 분야를 "
    "정확히 기억하여 2~3문장 이내로 간결하게 한국어로 답변하세요."
)


def compile_graph_with_checkpointer(checkpointer: SqliteSaver) -> Any:
    """전달받은 SqliteSaver 체크포인터를 연결해 2-노드 그래프를 컴파일합니다."""
    llm = ChatOpenAI(model="gpt-4o-mini", temperature=0.2)

    def preprocess_node(state: PersistentSessionState) -> dict[str, Any]:
        return {"turn_count": state.get("turn_count", 0) + 1}

    def chat_node(state: PersistentSessionState) -> dict[str, Any]:
        prompt_messages: list[BaseMessage] = [
            SystemMessage(content=SYSTEM_PROMPT),
            *state["messages"],
        ]
        response = llm.invoke(prompt_messages)
        return {"messages": [response]}

    builder = StateGraph(PersistentSessionState)
    builder.add_node("preprocess", preprocess_node)
    builder.add_node("chat", chat_node)
    builder.add_edge(START, "preprocess")
    builder.add_edge("preprocess", "chat")
    builder.add_edge("chat", END)
    return builder.compile(checkpointer=checkpointer)


def ask_agent(graph: Any, thread_id: str, active_user: str, user_text: str) -> str:
    """지정된 thread_id로 질문을 전달하고 AI 응답 텍스트를 반환합니다."""
    config: RunnableConfig = {"configurable": {"thread_id": thread_id}}
    result = graph.invoke(
        {
            "messages": [HumanMessage(content=user_text)],
            "active_user": active_user,
        },
        config=config,
    )
    return str(result["messages"][-1].content)


# =============================================================================
# 3. SQLite 내부 테이블(checkpoints, writes) 직접 조회 유틸리티
# =============================================================================
def inspect_sqlite_tables(db_path: Path) -> None:
    """표준 sqlite3 모듈로 LangGraph가 생성한 내부 테이블과 최근 레코드를 조회합니다."""
    print("\n" + "=" * 82)
    print(f"[SQLite 내부 테이블 해부] 파일: {db_path.name}")
    print("=" * 82)

    with closing(sqlite3.connect(str(db_path))) as conn:
        cur = conn.cursor()

        # 1) 생성된 테이블 목록과 행 개수 확인
        cur.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name;")
        tables = [row[0] for row in cur.fetchall()]
        print(f"- 생성된 테이블 목록: {', '.join(tables)}")

        for table_name in tables:
            cur.execute(f"SELECT COUNT(*) FROM {table_name};")
            row_count = cur.fetchone()[0]
            print(f"  · {table_name:<12}: 총 {row_count}행 저장됨")

        # 2) thread_id별 체크포인트 개수 요약
        cur.execute(
            """
            SELECT thread_id, COUNT(*) AS cnt
            FROM checkpoints
            GROUP BY thread_id
            ORDER BY thread_id;
            """
        )
        thread_rows = cur.fetchall()
        print("\n- thread_id별 저장된 체크포인트 수:")
        for tid, cnt in thread_rows:
            print(f"  · {tid:<22}: {cnt}개 스냅샷")

        # 3) 최근 checkpoints 레코드 6건 미리보기
        cur.execute(
            """
            SELECT thread_id, checkpoint_id, parent_checkpoint_id, type, LENGTH(checkpoint)
            FROM checkpoints
            ORDER BY rowid DESC
            LIMIT 6;
            """
        )
        recent_rows = cur.fetchall()
        print("\n- 최근 checkpoints 레코드 6건 (최신순):")
        print("-" * 82)
        print(
            f"{'thread_id':<20} | {'checkpoint_id(12)':<17} | "
            f"{'parent_id(12)':<13} | {'type':<7} | {'BLOB(bytes)'}"
        )
        print("-" * 82)
        for tid, ckpt_id, parent_id, ser_type, blob_size in recent_rows:
            short_ckpt = str(ckpt_id)[:12]
            short_parent = str(parent_id)[:12] if parent_id else "(root)"
            print(
                f"{str(tid):<20} | {short_ckpt:<17} | "
                f"{short_parent:<13} | {str(ser_type):<7} | {blob_size}"
            )
        print("-" * 82)


# =============================================================================
# 4. 메인 실습 시나리오
# =============================================================================
def main() -> None:
    load_and_validate_env()

    if "--reset" in sys.argv:
        reset_sqlite_files(DB_PATH)

    thread_id = "session-kim-persist"
    config: RunnableConfig = {"configurable": {"thread_id": thread_id}}

    # -------------------------------------------------------------------------
    # 실험 1: 이전 실행 기록 확인 후, 첫 실행이면 1~2턴 저장하고 연결 완전 종료
    # -------------------------------------------------------------------------
    with SqliteSaver.from_conn_string(str(DB_PATH)) as checkpointer:
        checkpointer.setup()
        graph = compile_graph_with_checkpointer(checkpointer)

        existing_state = graph.get_state(config)
        existing_turn = existing_state.values.get("turn_count", 0) if existing_state.values else 0

        if existing_turn == 0:
            print("\n[실험 1] 첫 실행: SQLite에 2턴 대화를 저장한 뒤 그래프와 DB 연결을 종료합니다.")
            print("-" * 82)
            first_prompts = [
                "안녕하세요! 제 이름은 김지훈이고, 이번 프로젝트에서 고객 상담용 LangGraph 에이전트를 설계 중입니다.",
                "데이터베이스는 로컬 테스트용으로 SQLite와 ChromaDB를 결합해 볼 계획이에요.",
            ]
            for idx, prompt in enumerate(first_prompts, start=1):
                print(f"\n[세션 1회차 - 턴 {idx}] 사용자: {prompt}")
                reply = ask_agent(graph, thread_id=thread_id, active_user="김지훈", user_text=prompt)
                print(f"[세션 1회차 - 턴 {idx}] AI    : {reply}")
        else:
            print(
                f"\n[재실행 감지!] 디스크({DB_PATH.name})에서 이전 실행의 기억을 복원했습니다 "
                f"(기존 누적 턴: {existing_turn}턴)."
            )
            print("-" * 82)

    # 여기서 with 블록이 끝나면서 SQLite 연결과 그래프 객체가 완전히 소멸합니다.
    print("\n>>> [연결 종료] 기존 그래프 객체와 SQLite 연결을 완전히 닫았습니다.")

    # -------------------------------------------------------------------------
    # 실험 2: 완전히 새로운 SqliteSaver 연결로 그래프를 재컴파일해 기억 복구 검증
    # -------------------------------------------------------------------------
    print("\n[실험 2] 새 프로세스/연결 시뮬레이션: 동일 thread_id로 이전 대화 이어가기")
    print("-" * 82)

    with SqliteSaver.from_conn_string(str(DB_PATH)) as new_checkpointer:
        new_graph = compile_graph_with_checkpointer(new_checkpointer)

        followup_prompt = "제가 아까 말씀드린 제 이름, 프로젝트 주제, 그리고 사용할 DB 조합을 다시 알려주세요."
        print(f"\n[새 연결 후 질문] 사용자: {followup_prompt}")
        recovered_reply = ask_agent(
            new_graph,
            thread_id=thread_id,
            active_user="김지훈",
            user_text=followup_prompt,
        )
        print(f"[새 연결 후 응답] AI    : {recovered_reply}")

        final_state = new_graph.get_state(config)
        print(
            f"\n[복구 확인] 현재 누적 turn_count = {final_state.values.get('turn_count', 0)}, "
            f"누적 메시지 수 = {len(final_state.values.get('messages', []))}개"
        )

        # ---------------------------------------------------------------------
        # 실험 3: 임시 세션(session-temp) 생성 후 delete_thread()로 삭제 검증
        # ---------------------------------------------------------------------
        print("\n\n[실험 3] 임시 세션 생성 및 delete_thread() 삭제 테스트")
        print("-" * 82)
        temp_tid = "session-temp"
        ask_agent(new_graph, thread_id=temp_tid, active_user="임시사용자", user_text="테스트 세션입니다.")
        temp_before = len(list(new_graph.get_state_history({"configurable": {"thread_id": temp_tid}})))
        print(f"- 삭제 전 '{temp_tid}' 스냅샷 수: {temp_before}개")

        new_checkpointer.delete_thread(temp_tid)
        temp_after = len(list(new_graph.get_state_history({"configurable": {"thread_id": temp_tid}})))
        print(f"- delete_thread() 호출 후 '{temp_tid}' 스냅샷 수: {temp_after}개")

    # -------------------------------------------------------------------------
    # 실험 4: SQLite 파일 내부 테이블(checkpoints, writes) 직접 조회
    # -------------------------------------------------------------------------
    inspect_sqlite_tables(DB_PATH)

    print("\n[실습 팁]")
    print("  1. 이 스크립트를 한 번 더 실행해 보세요: 프로세스를 껐다 켜도 이전 턴이 유지됩니다.")
    print("  2. 처음부터 깨끗하게 다시 실행하려면 '--reset' 옵션을 붙여 실행하세요.")
    print("  3. 하지만 다른 thread_id(새 채팅방)에서는 김지훈의 기억을 아직 찾을 수 없습니다.")
    print("     -> 다음 3차시에서 Vector DB(ChromaDB)로 세션 경계를 넘는 장기 메모리를 구현합니다!")


if __name__ == "__main__":
    main()