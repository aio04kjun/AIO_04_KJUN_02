"""
[5차시] Checkpointer put()에 Vector DB 자동 색인(Dual-Write) 통합
=================================================================
학습 목표:
1. 그래프 노드 코드를 수정하지 않고, 커스텀 Checkpointer의 put() 내부에서
   SQLite(Session 메모리)와 ChromaDB(Vector 장기 메모리)에 동시 저장(Dual-Write)한다.
2. 메시지 ID 기반 영구 중복 방지(Chroma.get(ids=...))와 짧은 노이즈 메시지 필터링을 구현한다.
3. delete_thread(..., delete_vectors=True/False) 옵션으로 세션 삭제 시 벡터 데이터
   유지 또는 동시 삭제 정책을 제어한다.

실행 환경: Windows + VS Code + .venv + Python 3.13
실행 방법:
  - 일반 실행:
      python session_05_hybrid_checkpointer_write.py
  - SQLite + ChromaDB 모두 초기화 후 실행:
      python session_05_hybrid_checkpointer_write.py --reset
"""

from __future__ import annotations

import os
import shutil
import sqlite3
import sys
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from langchain_chroma import Chroma
from langchain_core.documents import Document
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langchain_core.runnables import RunnableConfig
from langchain_openai import ChatOpenAI, OpenAIEmbeddings
from langgraph.checkpoint.base import (
    ChannelVersions,
    Checkpoint,
    CheckpointMetadata,
    SerializerProtocol,
)
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, MessagesState, StateGraph


# =============================================================================
# 1. 경로 설정 및 환경 변수 검증
# =============================================================================
SCRIPT_DIR = Path(__file__).resolve().parent
SQLITE_PATH = SCRIPT_DIR / "session_05_checkpoints.sqlite"
CHROMA_DIR = SCRIPT_DIR / "session_05_chroma_db"
COLLECTION_NAME = "hybrid_checkpointer_memory"


def load_and_validate_env() -> None:
    """현재 스크립트와 같은 폴더의 .env 파일을 로드하고 OpenAI API 키를 검증합니다."""
    env_path = Path(__file__).with_name(".env")
    load_dotenv(dotenv_path=env_path, override=True)

    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key or api_key.startswith("sk-your-"):
        print("[오류] OPENAI_API_KEY가 설정되지 않았습니다.")
        print(f"       다음 경로에 .env 파일을 만들고 실제 키를 입력해 주세요: {env_path}")
        sys.exit(1)


def reset_storage(sqlite_path: Path, chroma_dir: Path) -> None:
    """SQLite 파일(-wal, -shm 포함)과 ChromaDB 폴더를 모두 초기화합니다."""
    for suffix in ("", "-wal", "-shm"):
        target = Path(f"{sqlite_path}{suffix}")
        if target.exists():
            target.unlink()
    if chroma_dir.exists():
        shutil.rmtree(chroma_dir)
    print(f"[초기화 완료] {sqlite_path.name} 및 {chroma_dir.name} 삭제 완료")


# =============================================================================
# 2. Dual-Write 하이브리드 체크포인터: SqliteSaver + ChromaDB 자동 색인
# =============================================================================
class HybridWriteCheckpointer(SqliteSaver):
    """
    SQLite(단기 세션 스냅샷)와 ChromaDB(장기 의미 벡터)를 하나의 Checkpointer로 통합합니다.

    [Write-Through / Dual-Write 흐름]
    1. super().put(...)으로 SQLite에 세션 스냅샷을 먼저 영구 저장합니다.
    2. 'messages' 채널이 변경된 Super-step에서만 새 메시지를 추출합니다.
    3. 짧은 추임새(min_content_length 미만)를 걸러내고, 중복 ID가 아닌 메시지만
       ChromaDB에 자동 임베딩·저장합니다.
    """

    def __init__(
        self,
        conn: sqlite3.Connection,
        vector_store: Chroma,
        *,
        serde: SerializerProtocol | None = None,
        min_content_length: int = 8,
        verbose: bool = True,
    ) -> None:
        super().__init__(conn=conn, serde=serde)
        self.vector_store = vector_store
        self.min_content_length = min_content_length
        self.verbose = verbose
        self._indexed_ids_cache: set[str] = set()

    @classmethod
    @contextmanager
    def open_hybrid(
        cls,
        sqlite_path: Path,
        chroma_dir: Path,
        *,
        min_content_length: int = 8,
        verbose: bool = True,
    ) -> Iterator[HybridWriteCheckpointer]:
        """SQLite와 ChromaDB를 함께 초기화하고 안전하게 닫는 컨텍스트 매니저"""
        embeddings = OpenAIEmbeddings(model="text-embedding-3-small")
        vector_store = Chroma(
            collection_name=COLLECTION_NAME,
            embedding_function=embeddings,
            persist_directory=str(chroma_dir),
            collection_metadata={"hnsw:space": "cosine"},
        )
        with closing(sqlite3.connect(str(sqlite_path), check_same_thread=False)) as conn:
            saver = cls(
                conn=conn,
                vector_store=vector_store,
                min_content_length=min_content_length,
                verbose=verbose,
            )
            saver.setup()
            yield saver

    def put(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        # 1단계: Session 메모리(SQLite) 저장 (원본 체크포인트)
        saved_config = super().put(config, checkpoint, metadata, new_versions)

        # 2단계: 'messages' 채널이 변경된 경우에만 Vector DB(ChromaDB) 자동 색인
        if "messages" in new_versions:
            configurable = config.get("configurable", {})
            thread_id = str(configurable.get("thread_id", "unknown-thread"))
            user_id = str(configurable.get("user_id", "anonymous"))
            step = int(metadata.get("step", -1))
            checkpoint_id = str(checkpoint["id"])
            messages = checkpoint.get("channel_values", {}).get("messages", [])

            self._index_new_messages(
                user_id=user_id,
                thread_id=thread_id,
                checkpoint_id=checkpoint_id,
                step=step,
                messages=messages,
            )

        return saved_config

    def _index_new_messages(
        self,
        *,
        user_id: str,
        thread_id: str,
        checkpoint_id: str,
        step: int,
        messages: list[Any],
    ) -> None:
        """새로 추가된 의미 있는 메시지만 골라 ChromaDB에 중복 없이 저장합니다."""
        candidates: list[tuple[str, Document]] = []
        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

        for msg in messages:
            # HumanMessage / AIMessage만 장기 기억 대상으로 색인
            if not isinstance(msg, (HumanMessage, AIMessage)):
                continue

            msg_id = str(msg.id or "").strip()
            if not msg_id or msg_id in self._indexed_ids_cache:
                continue

            content = str(msg.content).strip()
            if len(content) < self.min_content_length:
                self._indexed_ids_cache.add(msg_id)
                if self.verbose:
                    print(
                        f"  [Dual-Write 스킵] 짧은 노이즈 필터링 "
                        f"(len={len(content)} < {self.min_content_length}): \"{content}\""
                    )
                continue

            doc = Document(
                page_content=content,
                metadata={
                    "user_id": user_id,
                    "thread_id": thread_id,
                    "checkpoint_id": checkpoint_id,
                    "role": msg.type,
                    "step": step,
                    "created_at": now_iso,
                },
            )
            candidates.append((msg_id, doc))

        if not candidates:
            return

        # 영구 저장소(ChromaDB) 기준 중복 ID 2차 확인 (재시작 시에도 중복 방지)
        candidate_ids = [cid for cid, _ in candidates]
        existing_in_db = set(self.vector_store.get(ids=candidate_ids).get("ids", []))

        docs_to_add: list[Document] = []
        ids_to_add: list[str] = []
        for cid, doc in candidates:
            self._indexed_ids_cache.add(cid)
            if cid not in existing_in_db:
                ids_to_add.append(cid)
                docs_to_add.append(doc)

        if docs_to_add:
            self.vector_store.add_documents(documents=docs_to_add, ids=ids_to_add)
            if self.verbose:
                for cid, doc in zip(ids_to_add, docs_to_add):
                    preview = doc.page_content.replace("\n", " ")[:48]
                    print(
                        f"  [Dual-Write 색인] role={doc.metadata['role']:<5} | "
                        f"user={user_id} | id={cid[:10]} | \"{preview}...\""
                    )

    def delete_thread(self, thread_id: str, *, delete_vectors: bool = False) -> None:
        """
        세션 삭제 정책 제어:
        - delete_vectors=False (기본): SQLite 단기 세션만 삭제하고 장기 벡터 기억은 보존
        - delete_vectors=True        : 해당 thread_id에서 색인된 ChromaDB 벡터까지 동시 삭제
        """
        super().delete_thread(thread_id)
        if delete_vectors:
            matched = self.vector_store.get(where={"thread_id": thread_id})
            matched_ids: list[str] = matched.get("ids", [])
            if matched_ids:
                self.vector_store.delete(ids=matched_ids)
                for mid in matched_ids:
                    self._indexed_ids_cache.discard(mid)
                if self.verbose:
                    print(
                        f"  [삭제 연동] thread_id='{thread_id}'의 SQLite + "
                        f"ChromaDB 벡터 {len(matched_ids)}건을 함께 삭제했습니다."
                    )


# =============================================================================
# 3. 순수 비즈니스 로직 그래프 (Vector DB 코드가 전혀 없음!)
# =============================================================================
class CleanAgentState(MessagesState):
    turn_count: int


SYSTEM_PROMPT = (
    "당신은 KDT AI 캠퍼스의 친절한 AI 멘토입니다. "
    "사용자의 말에 2문장 이내로 명확하게 한국어로 답변하세요."
)


def compile_clean_graph(checkpointer: HybridWriteCheckpointer) -> Any:
    """
    그래프 노드에는 SQLite나 ChromaDB 관련 코드가 단 한 줄도 없습니다.
    체크포인터를 교체하는 것만으로 Dual-Write 장기 기억 색인이 자동 활성화됩니다.
    """
    llm = ChatOpenAI(model="gpt-4o-mini", temperature=0.2)

    def preprocess_node(state: CleanAgentState) -> dict[str, Any]:
        return {"turn_count": state.get("turn_count", 0) + 1}

    def chat_node(state: CleanAgentState) -> dict[str, Any]:
        prompt_messages: list[BaseMessage] = [
            SystemMessage(content=SYSTEM_PROMPT),
            *state["messages"],
        ]
        response = llm.invoke(prompt_messages)
        return {"messages": [response]}

    builder = StateGraph(CleanAgentState)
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
        reset_storage(SQLITE_PATH, CHROMA_DIR)

    session_a = "session-kim-A"
    config_a: RunnableConfig = {
        "configurable": {
            "thread_id": session_a,
            "user_id": "kim",
        }
    }

    with HybridWriteCheckpointer.open_hybrid(
        SQLITE_PATH,
        CHROMA_DIR,
        min_content_length=8,
        verbose=True,
    ) as checkpointer:
        # 깔끔한 재현을 위해 데모 세션 A의 기존 기록을 SQLite+Vector 모두 초기화
        checkpointer.delete_thread(session_a, delete_vectors=True)
        graph = compile_clean_graph(checkpointer)

        # ---------------------------------------------------------------------
        # 실험 1: 일반 대화만 실행해도 put()이 자동으로 ChromaDB에 동시 색인
        # ---------------------------------------------------------------------
        print("\n" + "=" * 86)
        print("[실험 1] 그래프 실행만으로 SQLite + ChromaDB 자동 동시 저장(Dual-Write)")
        print("=" * 86)
        prompts = [
            "안녕하세요! 제 이름은 김지훈이고, 사내 HR 규정 질의응답 에이전트를 구축 중입니다.",
            "백엔드는 Python 3.13과 LangGraph를 쓰고, 장기 기억은 ChromaDB로 통합할 계획이에요.",
            "네",  # 8자 미만 짧은 추임새 -> 노이즈 필터링으로 ChromaDB 색인 스킵 확인
        ]
        for idx, text in enumerate(prompts, start=1):
            print(f"\n[세션 A - 턴 {idx}] 사용자: {text}")
            result = graph.invoke({"messages": [HumanMessage(content=text)]}, config=config_a)
            print(f"[세션 A - 턴 {idx}] AI    : {result['messages'][-1].content}")

        # ---------------------------------------------------------------------
        # 실험 2: ChromaDB에 자동 적재된 문서와 메타데이터 직접 확인
        # ---------------------------------------------------------------------
        print("\n" + "=" * 86)
        print("[실험 2] ChromaDB에 자동 색인된 장기 기억 목록 확인 (user_id='kim')")
        print("=" * 86)
        stored = checkpointer.vector_store.get(where={"user_id": "kim"})
        stored_ids = stored.get("ids", [])
        stored_docs = stored.get("documents", [])
        stored_metas = stored.get("metadatas", [])
        print(f"- 총 자동 색인 건수: {len(stored_ids)}건 (짧은 입력 '네'는 자동 제외됨)")
        for idx, (doc_text, meta) in enumerate(zip(stored_docs, stored_metas), start=1):
            preview = str(doc_text).replace("\n", " ")[:54]
            print(
                f"  {idx}. [role={meta.get('role'):<5} | thread={meta.get('thread_id')} | "
                f"step={meta.get('step')}] {preview}"
            )

        # ---------------------------------------------------------------------
        # 실험 3: 자동 색인된 기억을 의미 검색으로 즉시 조회 (max_distance=0.80)
        # ---------------------------------------------------------------------
        print("\n" + "=" * 86)
        print("[실험 3] 자동 색인된 기억 의미 검색 테스트 (max_distance=0.80)")
        print("=" * 86)
        query = "김지훈이 만드는 에이전트 주제와 사용하는 기술 스택이 뭐야?"
        raw_hits = checkpointer.vector_store.similarity_search_with_score(
            query=query,
            k=3,
            filter={"user_id": "kim"},
        )
        filtered_hits = [(doc, dist) for doc, dist in raw_hits if dist <= 0.80]
        print(f"질의: \"{query}\"")
        for rank, (doc, dist) in enumerate(filtered_hits, start=1):
            print(
                f"  {rank}. [유사도 {1.0 - dist:.3f} | 거리 {dist:.3f} | role={doc.metadata.get('role')}] "
                f"{doc.page_content[:60]}"
            )

        # ---------------------------------------------------------------------
        # 실험 4: 임시 세션 삭제 시 SQLite + ChromaDB 동시 삭제 연동 확인
        # ---------------------------------------------------------------------
        print("\n" + "=" * 86)
        print("[실험 4] delete_thread(..., delete_vectors=True) 양방향 삭제 검증")
        print("=" * 86)
        temp_cfg: RunnableConfig = {
            "configurable": {"thread_id": "session-temp-del", "user_id": "temp"}
        }
        graph.invoke(
            {"messages": [HumanMessage(content="임시 테스트 세션의 삭제 연동 확인용 메시지입니다.")]},
            config=temp_cfg,
        )
        before_cnt = len(checkpointer.vector_store.get(where={"thread_id": "session-temp-del"}).get("ids", []))
        print(f"- 삭제 전 'session-temp-del' 벡터 수: {before_cnt}건")
        checkpointer.delete_thread("session-temp-del", delete_vectors=True)
        after_cnt = len(checkpointer.vector_store.get(where={"thread_id": "session-temp-del"}).get("ids", []))
        print(f"- 삭제 후 'session-temp-del' 벡터 수: {after_cnt}건")

    print("\n[핵심 정리 -> 6차시 연결]")
    print("  이제 그래프를 실행하기만 해도 Checkpointer가 SQLite와 ChromaDB에 자동으로 동시 저장합니다.")    
    print("  단기 세션 기억 + 장기 벡터 기억을 결합하는 읽기 파이프라인을 완성합니다!")


if __name__ == "__main__":
    main()