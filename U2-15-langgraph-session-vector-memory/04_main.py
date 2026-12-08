"""
[4차시] BaseCheckpointSaver 내부 해부와 커스텀 체크포인터 훅(Hook)
==================================================================
학습 목표:
1. LangGraph Checkpointer의 핵심 메서드(get_tuple, put, put_writes, list)가
   그래프 실행(Super-step) 중 어떤 순서로 호출되는지 실시간 추적한다.
2. SqliteSaver를 상속한 커스텀 체크포인터(ObservableSqliteSaver)를 작성한다.
3. put() 내부에서 new_versions와 메시지 ID를 검사해 '방금 추가된 새 메시지'만
   정확히 가로채는(Hook) 구조를 구현한다. (5차시 ChromaDB 자동 색인의 직전 단계)

실행 환경: Windows + VS Code + .venv + Python 3.13
실행 방법:
  - 일반 실행:
      python session_04_custom_checkpointer_anatomy.py
  - SQLite DB 초기화 후 실행:
      python session_04_custom_checkpointer_anatomy.py --reset
"""

from __future__ import annotations

import os
import sqlite3
import sys
from collections import Counter
from collections.abc import Iterator, Sequence
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage
from langchain_core.runnables import RunnableConfig
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.base import (
    ChannelVersions,
    Checkpoint,
    CheckpointMetadata,
    CheckpointTuple,
    SerializerProtocol,
)
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, MessagesState, StateGraph


# =============================================================================
# 1. 경로 설정 및 환경 변수 검증
# =============================================================================
SCRIPT_DIR = Path(__file__).resolve().parent
DB_PATH = SCRIPT_DIR / "session_04_checkpoints.sqlite"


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
    """SQLite 본체 파일과 WAL 모드 보조 파일(-wal, -shm)을 삭제합니다."""
    for suffix in ("", "-wal", "-shm"):
        target = Path(f"{db_path}{suffix}")
        if target.exists():
            target.unlink()
    print(f"[초기화 완료] 기존 SQLite 파일을 삭제했습니다: {db_path.name}")


# =============================================================================
# 2. 커스텀 체크포인터: SqliteSaver 상속 + 생명주기 훅(Hook) 구현
# =============================================================================
class ObservableSqliteSaver(SqliteSaver):
    """
    SqliteSaver의 모든 영구 저장 기능을 그대로 유지하면서,
    체크포인터 핵심 메서드 호출 시점을 관찰하고 새 메시지를 가로채는(Hook) 커스텀 체크포인터입니다.

    - 5차시에서는 이 클래스의 `_capture_new_messages()` 훅 안에 ChromaDB 저장 로직을 연결합니다.
    """

    def __init__(
        self,
        conn: sqlite3.Connection,
        *,
        serde: SerializerProtocol | None = None,
        verbose: bool = True,
    ) -> None:
        super().__init__(conn=conn, serde=serde)
        self.verbose = verbose
        self.call_log: list[dict[str, Any]] = []
        self._captured_msg_ids: set[str] = set()
        self.captured_vector_candidates: list[dict[str, Any]] = []

    @classmethod
    @contextmanager
    def open_db(cls, db_path: Path, *, verbose: bool = True) -> Iterator[ObservableSqliteSaver]:
        """Windows 환경에서 SQLite 연결을 안전하게 열고 닫는 전용 컨텍스트 매니저"""
        with closing(sqlite3.connect(str(db_path), check_same_thread=False)) as conn:
            saver = cls(conn=conn, verbose=verbose)
            saver.setup()
            yield saver

    def _log(self, method: str, detail: str) -> None:
        self.call_log.append({"method": method, "detail": detail})
        if self.verbose:
            print(f"  [Hook:{method:<10}] {detail}")

    def get_tuple(self, config: RunnableConfig) -> CheckpointTuple | None:
        thread_id = config.get("configurable", {}).get("thread_id", "-")
        result = super().get_tuple(config)
        status = (
            f"복원 성공(ckpt={result.checkpoint['id'][:10]})"
            if result is not None
            else "이전 기록 없음(신규 세션)"
        )
        self._log("get_tuple", f"thread_id={thread_id} -> {status}")
        return result

    def put_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        channels = [channel for channel, _ in writes]
        self._log("put_writes", f"task={task_id[:8]} | 기록 채널={channels}")
        super().put_writes(config, writes, task_id, task_path)

    def put(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        # 1) 기본 SQLite 세션 스냅샷 저장을 먼저 수행
        saved_config = super().put(config, checkpoint, metadata, new_versions)

        # 2) 어떤 Super-step에서 어떤 채널이 변경되었는지 관찰
        configurable = config.get("configurable", {})
        thread_id = str(configurable.get("thread_id", "-"))
        user_id = str(configurable.get("user_id", "anonymous"))
        source = metadata.get("source", "-")
        step = metadata.get("step", "-")
        changed_channels = list(new_versions.keys())

        self._log(
            "put",
            f"step={step:<2} | source={source:<5} | 변경 채널={changed_channels}",
        )

        # 3) 핵심 훅: 'messages' 채널이 실제로 변경된 Super-step에서만 새 메시지 추출
        if "messages" in new_versions:
            self._capture_new_messages(
                user_id=user_id,
                thread_id=thread_id,
                checkpoint_id=str(checkpoint["id"]),
                messages=checkpoint.get("channel_values", {}).get("messages", []),
            )

        return saved_config

    def _capture_new_messages(
        self,
        user_id: str,
        thread_id: str,
        checkpoint_id: str,
        messages: list[Any],
    ) -> None:
        """
        누적된 messages 리스트 중 아직 처리하지 않은(msg.id 기준) 새 메시지만 골라냅니다.
        -> 5차시에서 이 자리에 ChromaDB.add_documents()가 들어갑니다.
        """
        for msg in messages:
            if not isinstance(msg, BaseMessage):
                continue
            msg_id = str(msg.id or "")
            if not msg_id or msg_id in self._captured_msg_ids:
                continue

            self._captured_msg_ids.add(msg_id)
            preview = str(msg.content).replace("\n", " ")[:45]
            candidate = {
                "msg_id": msg_id,
                "user_id": user_id,
                "thread_id": thread_id,
                "checkpoint_id": checkpoint_id[:12],
                "role": msg.type,
                "content": str(msg.content),
            }
            self.captured_vector_candidates.append(candidate)
            if self.verbose:
                print(
                    f"    └─ [Vector 색인 후보 포착] role={msg.type:<5} | "
                    f"user={user_id} | id={msg_id[:10]} | \"{preview}...\""
                )

    def list(
        self,
        config: RunnableConfig | None,
        *,
        filter: dict[str, Any] | None = None,
        before: RunnableConfig | None = None,
        limit: int | None = None,
    ) -> Iterator[CheckpointTuple]:
        thread_id = config.get("configurable", {}).get("thread_id", "*") if config else "*"
        self._log("list", f"thread_id={thread_id} 이력 조회")
        yield from super().list(config, filter=filter, before=before, limit=limit)


# =============================================================================
# 3. 순수 비즈니스 로직 그래프 (메모리 저장 코드가 전혀 없음에 주목!)
# =============================================================================
class AnatomyState(MessagesState):
    turn_count: int


SYSTEM_PROMPT = (
    "당신은 KDT AI 캠퍼스의 친절한 AI 멘토입니다. "
    "사용자의 질문에 2문장 이내로 간결하게 한국어로 답변하세요."
)


def compile_graph(checkpointer: ObservableSqliteSaver) -> Any:
    """
    노드 내부에는 DB나 Vector DB 저장 코드가 전혀 없습니다.
    모든 상태 저장과 새 메시지 감지는 Checkpointer가 자동으로 처리합니다.
    """
    llm = ChatOpenAI(model="gpt-4o-mini", temperature=0.2)

    def preprocess_node(state: AnatomyState) -> dict[str, Any]:
        # 여기서는 'turn_count'만 바꾸므로 put()에서 'messages'가 new_versions에 포함되지 않습니다!
        return {"turn_count": state.get("turn_count", 0) + 1}

    def chat_node(state: AnatomyState) -> dict[str, Any]:
        prompt_messages: list[BaseMessage] = [
            SystemMessage(content=SYSTEM_PROMPT),
            *state["messages"],
        ]
        response = llm.invoke(prompt_messages)
        return {"messages": [response]}

    builder = StateGraph(AnatomyState)
    builder.add_node("preprocess", preprocess_node)
    builder.add_node("chat", chat_node)
    builder.add_edge(START, "preprocess")
    builder.add_edge("preprocess", "chat")
    builder.add_edge("chat", END)
    return builder.compile(checkpointer=checkpointer)


# =============================================================================
# 4. 메인 실습 시나리오
# =============================================================================
def main() -> None:
    load_and_validate_env()

    if "--reset" in sys.argv:
        reset_sqlite_files(DB_PATH)

    # 매 실행마다 생명주기 추적이 깔끔하게 보이도록 데모 스레드 초기화
    demo_thread_id = "session-anatomy-01"
    config: RunnableConfig = {
        "configurable": {
            "thread_id": demo_thread_id,
            "user_id": "kim",
        }
    }

    with ObservableSqliteSaver.open_db(DB_PATH, verbose=True) as checkpointer:
        checkpointer.delete_thread(demo_thread_id)
        graph = compile_graph(checkpointer)

        # ---------------------------------------------------------------------
        # 실험 1: 첫 번째 턴 실행 시 Checkpointer 내부 메서드 호출 순서 추적
        # ---------------------------------------------------------------------
        print("\n" + "=" * 86)
        print("[실험 1] 1턴 실행 시 Checkpointer 메서드 호출 순서 실시간 해부")
        print("=" * 86)
        q1 = "안녕하세요! 저는 김지훈이고, LangGraph Checkpointer 내부 구조를 공부 중입니다."
        print(f"사용자 입력: {q1}\n")
        res1 = graph.invoke({"messages": [HumanMessage(content=q1)]}, config=config)
        print(f"\nAI 응답: {res1['messages'][-1].content}")

        # ---------------------------------------------------------------------
        # 실험 2: 두 번째 턴 실행 시 기존 상태 복원 + 변경 채널(new_versions) 감지 확인
        # ---------------------------------------------------------------------
        print("\n" + "=" * 86)
        print("[실험 2] 2턴 실행 시 복원(get_tuple) 및 새 메시지만 중복 없이 포착되는지 확인")
        print("=" * 86)
        q2 = "다음 시간에는 이 훅(Hook)에 ChromaDB 자동 색인을 붙일 예정이에요."
        print(f"사용자 입력: {q2}\n")
        res2 = graph.invoke({"messages": [HumanMessage(content=q2)]}, config=config)
        print(f"\nAI 응답: {res2['messages'][-1].content}")

        # ---------------------------------------------------------------------
        # 실험 3: 호출 통계 및 5차시 ChromaDB 자동 색인 대상 목록 출력
        # ---------------------------------------------------------------------
        print("\n" + "=" * 86)
        print("[실험 3] Checkpointer 호출 통계 및 Vector DB 색인 후보 요약")
        print("=" * 86)

        counts = Counter(entry["method"] for entry in checkpointer.call_log)
        print("- 메서드별 총 호출 횟수:")
        for method_name, cnt in counts.items():
            print(f"  · {method_name:<12}: {cnt}회")

        print(f"\n- put() 훅이 중복 없이 포착한 새 메시지 총 {len(checkpointer.captured_vector_candidates)}건:")
        print("-" * 86)
        print(f"{'No':<4} | {'Role':<6} | {'User':<6} | {'Ckpt ID(12)':<13} | {'내용 미리보기'}")
        print("-" * 86)
        for idx, item in enumerate(checkpointer.captured_vector_candidates, start=1):
            preview = item["content"].replace("\n", " ")[:44]
            print(
                f"{idx:<4} | {item['role']:<6} | {item['user_id']:<6} | "
                f"{item['checkpoint_id']:<13} | {preview}"
            )
        print("-" * 86)

    print("\n[핵심 정리 -> 5차시 연결]")
    print("  1. preprocess 노드 실행 시에는 new_versions에 'turn_count'만 있어 불필요한 메시지 처리를 건너뛰었습니다.")
    print("  2. input/chat 단계에서만 새 메시지(총 4건: 질문 2 + 답변 2)가 정확히 1번씩 포착되었습니다.")
    print("  3. 다음 5차시에서는 이 _capture_new_messages() 자리에 ChromaDB 저장(Dual-Write)을 통합합니다!")


if __name__ == "__main__":
    main()