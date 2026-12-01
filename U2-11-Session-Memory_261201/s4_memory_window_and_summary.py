# DB 원본 보존 vs LLM입력 압축 분리
# PostgreSQL chat_message_store : 모든 원문 메세지를 보관
# 대신 LLM 호출직전에는 1. chat_session.running_summary(과거 누적 요약) + 
# trim_message(최근 메세지) 만 조합해서 컨텍스트 길이제한과 토큰 비용을 제어

import os
import uuid
import psycopg
from dotenv import load_dotenv
from langchain_core.messages import HumanMessage, SystemMessage, trim_messages
from langchain_openai import ChatOpenAI
from langchain_postgres import PostgresChatMessageHistory

from s1_postgres_chema_setup import init_database_tables

load_dotenv(".env", override=True)
POSTGRES_URI = os.getenv("POSTGRES_URI", "postgresql://postgres:postgres@localhost:5432/ai_memory_db")


def update_running_summary(conn: psycopg.Connection, scoped_uuid: str, old_summary: str, messages: list) -> str:
    """오래된 대화 내용을 LLM으로 압축 요약해 chat_sessions.running_summary 컬럼에 갱신합니다."""
    llm = ChatOpenAI(
        model=os.getenv("OPENAI_LLM_MODEL", "gpt-4o-mini"),
        temperature=0,
        api_key=os.getenv("OPENAI_API_KEY"),
    )
    transcript = "\n".join(f"{m.type}: {m.content}" for m in messages[-8:])
    prompt = (
        f"기존 누적 요약:\n{old_summary or '(없음)'}\n\n"
        f"최근 대화 내역:\n{transcript}\n\n"
        "위 내용에서 사용자의 핵심 선호도, 제약 조건, 결정 사항만 3문장 이내 한국어로 통합 요약하세요."
    )
    new_summary = llm.invoke(prompt).content.strip()

    with conn.cursor() as cur:
        cur.execute(
            "UPDATE chat_sessions SET running_summary = %s, updated_at = NOW() WHERE session_id = %s;",
            (new_summary, scoped_uuid),
        )
    conn.commit()
    return new_summary


def chat_with_compacted_memory(user_id: str, session_id: str, user_input: str, keep_last_messages: int = 4) -> str:
    scoped_uuid = str(uuid.uuid5(uuid.NAMESPACE_DNS, f"{user_id}:{session_id}"))

    with psycopg.connect(POSTGRES_URI) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO chat_sessions (session_id, user_id)
                VALUES (%s, %s)
                ON CONFLICT (session_id) DO NOTHING;
                """,
                (scoped_uuid, user_id),
            )
            cur.execute("SELECT running_summary FROM chat_sessions WHERE session_id = %s;", (scoped_uuid,))
            row = cur.fetchone()
            running_summary = row[0] if row else ""
        conn.commit()

        history = PostgresChatMessageHistory("chat_message_store", scoped_uuid, sync_connection=conn)
        all_msgs = history.messages

        # DB에 6개 초과 메시지가 쌓이면 요약 갱신
        if len(all_msgs) > 6:
            running_summary = update_running_summary(conn, scoped_uuid, running_summary, all_msgs)

        # LLM에 넘길 최근 메시지만 슬라이딩 윈도우로 절단
        recent_msgs = trim_messages(
            all_msgs,
            max_tokens=keep_last_messages,
            strategy="last",
            token_counter=len,  # 메시지 개수 기준 최근 N개 유지
            start_on="human",
            allow_partial=False,
        )

        llm = ChatOpenAI(
            model=os.getenv("OPENAI_LLM_MODEL", "gpt-4o-mini"),
            temperature=0.2,
            api_key=os.getenv("OPENAI_API_KEY"),
        )
        system_msg = SystemMessage(
            content=(
                "당신은 장기 대화 요약을 활용하는 상담원입니다.\n"
                f"[과거 대화 요약]: {running_summary or '아직 요약된 이전 대화 없음'}"
            )
        )
        prompt_messages = [system_msg, *recent_msgs, HumanMessage(content=user_input)]
        ai_response = llm.invoke(prompt_messages).content

        # DB에는 전체 원문 이력 영구 적재
        history.add_user_message(user_input)
        history.add_ai_message(ai_response)
        return ai_response


if __name__ == "__main__":
    init_database_tables()
    uid, sid = "student_lee", "long_session_01"
    scoped = str(uuid.uuid5(uuid.NAMESPACE_DNS, f"{uid}:{sid}"))
    with psycopg.connect(POSTGRES_URI) as c:
        PostgresChatMessageHistory("chat_message_store", scoped, sync_connection=c).clear()

    turns = [
        "나는 매운 음식을 전혀 못 먹어.",
        "견과류 알레르기도 있어서 땅콩이나 아몬드는 피해야 해.",
        "오늘 점심은 강남역 근처에서 15,000원 이하로 먹고 싶어.",
        "조용히 대화할 수 있는 좌석이 있으면 좋겠어.",
        "지금까지 내가 말한 조건 전부 반영해서 점심 메뉴 2가지만 제안해줘.",
    ]
    for idx, t in enumerate(turns, start=1):
        ans = chat_with_compacted_memory(uid, sid, t, keep_last_messages=4)
        print(f"[Turn {idx}] 질문: {t}\n       응답: {ans}\n")