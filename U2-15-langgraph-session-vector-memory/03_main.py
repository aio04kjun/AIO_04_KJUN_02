"""
[3차시] Vector DB(ChromaDB) 기반 의미론적 장기 메모리 구현
==========================================================
학습 목표:
1. Session 메모리(thread_id 범위)의 한계(세션 간 단절, 토큰 폭증)를 이해한다.
2. OpenAIEmbeddings + langchain_chroma.Chroma로 대화 기억을 로컬 디스크에 영구 임베딩 저장한다.
3. similarity_search_with_score()와 메타데이터 필터(user_id)로 사용자별 장기 기억을 안전하게 격리 검색한다.
4. 완전히 새로운 세션(thread_id)에서도 Vector DB 장기 기억을 회상해 답변하는 LangGraph 파이프라인을 구현한다.

실행 환경: Windows + VS Code + .venv + Python 3.13
실행 방법:
  - 일반 실행:
      python 03_main.py
  - ChromaDB 초기화 후 처음부터 다시 실행:
      python 03_main.py --reset
"""

from __future__ import annotations

import os
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from langchain_chroma import Chroma
from langchain_core.documents import Document
from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage
from langchain_core.runnables import RunnableConfig
from langchain_openai import ChatOpenAI, OpenAIEmbeddings
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, MessagesState, StateGraph


# =============================================================================
# 1. 경로 설정 및 환경 변수 검증
# =============================================================================
SCRIPT_DIR = Path(__file__).resolve().parent
CHROMA_DIR = SCRIPT_DIR / "session_03_chroma_db"
COLLECTION_NAME = "kdt_long_term_memory"


def load_and_validate_env() -> None:
    """현재 스크립트와 같은 폴더의 .env 파일을 로드하고 OpenAI API 키를 검증합니다."""
    env_path = Path(__file__).with_name(".env")
    load_dotenv(dotenv_path=env_path, override=True)

    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key or api_key.startswith("sk-your-"):
        print("[오류] OPENAI_API_KEY가 설정되지 않았습니다.")
        print(f"       다음 경로에 .env 파일을 만들고 실제 키를 입력해 주세요: {env_path}")
        sys.exit(1)


def reset_chroma_dir(chroma_dir: Path) -> None:
    """ChromaDB 인스턴스를 열기 전에 로컬 영구 저장 폴더를 삭제합니다."""
    if chroma_dir.exists():
        shutil.rmtree(chroma_dir)
        print(f"[초기화 완료] 기존 ChromaDB 폴더를 삭제했습니다: {chroma_dir.name}")


# =============================================================================
# 2. ChromaDB 장기 메모리 초기화 및 멱등 적재(Seed) 함수
# =============================================================================
def create_vector_store(chroma_dir: Path) -> Chroma:
    """OpenAI 임베딩과 코사인 거리 기반의 영구 ChromaDB 인스턴스를 생성합니다."""
    embeddings = OpenAIEmbeddings(model="text-embedding-3-small")
    return Chroma(
        collection_name=COLLECTION_NAME,
        embedding_function=embeddings,
        persist_directory=str(chroma_dir),
        collection_metadata={"hnsw:space": "cosine"},
    )


def seed_long_term_memories(vector_store: Chroma) -> int:
    """
    과거 여러 세션(session-day1, session-day2)에서 축적된 장기 기억 샘플을 적재합니다.
    이미 존재하는 ID는 건너뛰어 스크립트를 여러 번 실행해도 중복 저장되지 않습니다.
    """
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    memory_records: list[tuple[str, Document]] = [
        (
            "mem-kim-01",
            Document(
                page_content="사용자 이름은 김지훈이며, KDT AI 캠퍼스에서 고객 상담용 LangGraph 에이전트를 개발 중이다.",
                metadata={
                    "user_id": "kim",
                    "source_thread_id": "session-day1",
                    "category": "profile",
                    "created_at": now_iso,
                },
            ),
        ),
        (
            "mem-kim-02",
            Document(
                page_content="김지훈은 로컬 개발 환경에서 SQLite 체크포인터와 ChromaDB 벡터 저장소를 결합해 사용할 계획이다.",
                metadata={
                    "user_id": "kim",
                    "source_thread_id": "session-day1",
                    "category": "architecture",
                    "created_at": now_iso,
                },
            ),
        ),
        (
            "mem-kim-03",
            Document(
                page_content="김지훈은 금융 규정 FAQ 문서를 검색할 때 답변을 3줄 이내 핵심 불릿으로 받는 것을 선호한다.",
                metadata={
                    "user_id": "kim",
                    "source_thread_id": "session-day2",
                    "category": "preference",
                    "created_at": now_iso,
                },
            ),
        ),
        (
            "mem-kim-04",
            Document(
                page_content="RAG를 개발할때  ChromaDB를 선호하고 LangGraphy 방식으로 개발을 하고 있다",
                metadata={
                    "user_id": "kim",
                    "source_thread_id": "session-day3",
                    "category": "preference",
                    "created_at": now_iso,
                },
            ),
        ),
        (
            "mem-lee-01",
            Document(
                page_content="사용자 이름은 이서연이며, 제조 설비 이상 탐지용 시계열 예측 모델을 파이썬으로 구축 중이다.",
                metadata={
                    "user_id": "lee",
                    "source_thread_id": "session-day1",
                    "category": "profile",
                    "created_at": now_iso,
                },
            ),
        ),
        (
            "mem-lee-02",
            Document(
                page_content="이서연은 데이터 저장소로 PostgreSQL과 타임스케일 기반 아키텍처를 검토하고 있다.",
                metadata={
                    "user_id": "lee",
                    "source_thread_id": "session-day2",
                    "category": "architecture",
                    "created_at": now_iso,
                },
            ),
        ),
    ]

    all_ids = [rec_id for rec_id, _ in memory_records]
    existing_data = vector_store.get(ids=all_ids)
    existing_ids = set(existing_data.get("ids", []))

    new_docs: list[Document] = []
    new_ids: list[str] = []
    for rec_id, doc in memory_records:
        if rec_id not in existing_ids:
            new_ids.append(rec_id)
            new_docs.append(doc)

    if new_docs:
        vector_store.add_documents(documents=new_docs, ids=new_ids)
    return len(new_docs)


def search_user_memories(
    vector_store: Chroma,
    user_id: str,
    query: str,
    k: int = 3,
    max_distance: float = 0.7,
) -> list[tuple[Document, float]]:
    """
    특정 user_id 메타데이터로 필터링한 뒤 코사인 거리 기준 유사 기억을 반환합니다.
    - Chroma의 cosine distance는 0에 가까울수록 의미가 유사합니다(유사도 ≈ 1 - distance).
    """
    raw_results = vector_store.similarity_search_with_score(
        query=query,
        k=k,
        filter={"user_id": user_id},
    )    
    return [(doc, score) for doc, score in raw_results if score <= max_distance]


# =============================================================================
# 3. Vector DB 장기 기억을 조회해 답변하는 LangGraph 구성 (노드 기반 기본형)
# =============================================================================
class LongTermMemoryState(MessagesState):
    """단기 세션 메시지 + 현재 사용자 ID + 검색된 장기 기억 텍스트를 담는 상태"""

    user_id: str
    recalled_memories: list[str]


def build_long_term_memory_graph(vector_store: Chroma) -> Any:
    """
    [노드 1: retrieve_memory] ChromaDB에서 현재 질문과 관련된 장기 기억 검색
    [노드 2: chat]            검색된 장기 기억을 SystemMessage에 주입해 LLM 응답 생성
    """
    llm = ChatOpenAI(model="gpt-4o-mini", temperature=0.2)

    def retrieve_memory_node(state: LongTermMemoryState) -> dict[str, Any]:
        last_user_msg = str(state["messages"][-1].content)
        user_id = state["user_id"]

        matches = search_user_memories(
            vector_store=vector_store,
            user_id=user_id,
            query=last_user_msg,
            k=3,
        )
        recalled = [
            f"[출처:{doc.metadata.get('source_thread_id', '-')}, 유사도:{1.0 - dist:.2f}] {doc.page_content}"
            for doc, dist in matches
        ]        
        return {"recalled_memories": recalled}

    def chat_node(state: LongTermMemoryState) -> dict[str, Any]:
        recalled = state.get("recalled_memories", [])
        memory_block = "\n".join(f"- {item}" for item in recalled) if recalled else "- (관련 장기 기억 없음)"

        system_instruction = (
            "당신은 KDT AI 캠퍼스의 AI 학습 멘토입니다.\n"
            "아래 [장기 기억]은 사용자의 과거 다른 세션에서 검색된 정보입니다.\n"
            "장기 기억에 근거해 자연스럽고 정확하게 한국어로 답변하세요.\n\n"
            f"[장기 기억]\n{memory_block}"
        )
        prompt_messages: list[BaseMessage] = [
            SystemMessage(content=system_instruction),
            *state["messages"],
        ]
        response = llm.invoke(prompt_messages)
        return {"messages": [response]}

    builder = StateGraph(LongTermMemoryState)
    builder.add_node("retrieve_memory", retrieve_memory_node)
    builder.add_node("chat", chat_node)
    builder.add_edge(START, "retrieve_memory")
    builder.add_edge("retrieve_memory", "chat")
    builder.add_edge("chat", END)

    return builder.compile(checkpointer=InMemorySaver())


# =============================================================================
# 4. 메인 실습 시나리오
# =============================================================================
def main() -> None:
    load_and_validate_env()

    if "--reset" in sys.argv:
        reset_chroma_dir(CHROMA_DIR)

    vector_store = create_vector_store(CHROMA_DIR)

    # -------------------------------------------------------------------------
    # 실험 1: 장기 기억 적재 (멱등성 확인)
    # -------------------------------------------------------------------------
    print("\n[실험 1] ChromaDB 장기 기억 적재 및 영구 저장 확인")
    print("-" * 82)
    added_count = seed_long_term_memories(vector_store)
    total_count = len(vector_store.get().get("ids", []))
    print(f"- 저장 폴더       : {CHROMA_DIR.name}")
    print(f"- 이번 실행 신규  : {added_count}건 (중복 ID는 자동 건너뜀)")
    print(f"- 전체 저장 건수  : {total_count}건")

    # -------------------------------------------------------------------------
    # 실험 2 & 3: 의미 기반 검색 + user_id 메타데이터 격리 검증
    # -------------------------------------------------------------------------
    print("\n\n[실험 2 & 3] 의미 검색 및 user_id 메타데이터 격리 테스트")
    print("-" * 82)
    test_query = "우리 프로젝트에서 어떤 데이터베이스를 쓰기로 했었지?"
    print(f"공통 질의: \"{test_query}\"")

    for uid, label in (("kim", "김지훈"), ("lee", "이서연")):
        print(f"\n▶ filter={{'user_id': '{uid}'}} ({label}) 검색 결과:")
        hits = search_user_memories(vector_store, user_id=uid, query=test_query, k=2)
        if not hits:
            print("  (임계값 이내 검색 결과 없음)")
            continue
        for rank, (doc, dist) in enumerate(hits, start=1):
            sim = 1.0 - dist
            src = doc.metadata.get("source_thread_id", "-")
            print(f"  {rank}. [유사도 {sim:.3f} | 거리 {dist:.3f} | 출처 {src}] {doc.page_content}")

    # -------------------------------------------------------------------------
    # 실험 4: 완전히 새로운 세션(session-day3)에서 과거 세션(day1/day2) 기억 회상
    # -------------------------------------------------------------------------
    print("\n\n[실험 4] 새 채팅방(session-day3)에서 과거 세션 장기 기억 자동 회상")
    print("-" * 82)
    graph = build_long_term_memory_graph(vector_store)

    new_session_config: RunnableConfig = {"configurable": {"thread_id": "session-day3"}}
    user_question = "오늘 새 채팅방을 열었어요. 제가 진행 중인 프로젝트와 DB 구성, 선호하는 답변 형식을 알려주세요."

    print(f"[김지훈 - 새 세션 session-day3] 사용자: {user_question}")
    result = graph.invoke(
        {
            "messages": [HumanMessage(content=user_question)],
            "user_id": "kim",
        },
        config=new_session_config,
    )

    print("\n[검색되어 프롬프트에 주입된 장기 기억]")
    for item in result.get("recalled_memories", []):
        print(f"  · {item}")

    print(f"\n[김지훈 - 새 세션 session-day3] AI:\n{result['messages'][-1].content}")

    print("\n" + "=" * 82)
    print("[핵심 문제 제기 -> 4~6차시 연결]")
    print("  지금은 그래프 노드(retrieve_memory_node)가 ChromaDB를 직접 호출했습니다.")
    print("  다음 4차시부터는 LangGraph Checkpointer(BaseCheckpointSaver) 내부를 해부하여,")
    print("  Session 메모리(SQLite)와 Vector DB(ChromaDB)를 Checkpointer 로직 자체에 통합합니다!")
    print("=" * 82)


if __name__ == "__main__":
    main()