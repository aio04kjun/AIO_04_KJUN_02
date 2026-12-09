"""
[3차시] 구조화 피드백 로그 수집 모듈(JSONL & SQLite) 통합
=========================================================
학습 목표:
1. 브라우저 새로고침(F5) 시 사라지는 Session State의 한계를 해결하기 위해
   단일 파일 내부에 FeedbackLogger 클래스를 통합한다.
2. 사용자 피드백(세션ID, 모델, 페르소나, 질문, 답변, 응답시간, 평점, 사유, 코멘트)을
   UTF-8 JSONL 파일과 SQLite 데이터베이스에 동시 영구 저장한다.
3. SQLite PRIMARY KEY(msg_id) 기반 UPSERT(INSERT OR REPLACE)로 중복 기록을 방지하고,
   사이드바에서 누적 영구 로그를 실시간 확인한다.

실행 환경: Windows + VS Code + .venv + Python 3.13
실행 방법: streamlit run 03_main.py
"""

from __future__ import annotations

import json
import os
import sqlite3
import time
import uuid
from collections.abc import Iterator
from contextlib import closing
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import streamlit as st
from dotenv import load_dotenv
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI


# =============================================================================
# 1. 페이지 기본 설정 및 로그 파일 경로
# =============================================================================
st.set_page_config(
    page_title="KDT AI 챗봇 - 피드백 로그 수집 (3차시)",
    page_icon="🗂️",
    layout="centered",
)

SCRIPT_DIR = Path(__file__).resolve().parent
LOG_DIR = SCRIPT_DIR / "feedback_logs"
JSONL_PATH = LOG_DIR / "feedback_events.jsonl"
SQLITE_PATH = LOG_DIR / "feedback_events.sqlite"


# =============================================================================
# 2. 구조화 피드백 로그 수집 모듈 (단일 파일 내부 클래스)
# =============================================================================
@dataclass(frozen=True)
class FeedbackLogEntry:
    """운영 분석 및 추후 모델 평가/개선에 활용할 표준 피드백 로그 스키마"""

    msg_id: str
    session_id: str
    created_at_utc: str
    model_name: str
    persona: str
    user_prompt: str
    assistant_response: str
    latency_sec: float
    rating: int            # 1 = 좋아요(👍), 0 = 싫어요(👎)
    reason: str            # 부정 피드백 카테고리 (좋아요 시 "")
    comment: str           # 자유 의견 (선택)


class FeedbackLogger:
    """
    UTF-8 JSONL(텍스트 백업/데이터셋용)과 SQLite(조회/집계용)에
    피드백 로그를 안전하게 영구 기록하는 경량 로거 클래스입니다.
    """

    def __init__(self, jsonl_path: Path, sqlite_path: Path) -> None:
        self.jsonl_path = jsonl_path
        self.sqlite_path = sqlite_path
        self.jsonl_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_sqlite()

    def _init_sqlite(self) -> None:
        """SQLite 테이블이 없으면 생성합니다 (멱등 실행)."""
        with closing(sqlite3.connect(str(self.sqlite_path))) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS feedback_logs (
                    msg_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    created_at_utc TEXT NOT NULL,
                    model_name TEXT NOT NULL,
                    persona TEXT NOT NULL,
                    user_prompt TEXT NOT NULL,
                    assistant_response TEXT NOT NULL,
                    latency_sec REAL NOT NULL,
                    rating INTEGER NOT NULL,
                    reason TEXT NOT NULL DEFAULT '',
                    comment TEXT NOT NULL DEFAULT ''
                );
                """
            )
            conn.commit()

    def save(self, entry: FeedbackLogEntry) -> None:
        """피드백 1건을 SQLite(중복 방지 UPSERT)와 UTF-8 JSONL에 동시 기록합니다."""
        # 1) SQLite 저장 (msg_id 기준 중복 방지)
        with closing(sqlite3.connect(str(self.sqlite_path))) as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO feedback_logs (
                    msg_id, session_id, created_at_utc, model_name, persona,
                    user_prompt, assistant_response, latency_sec, rating, reason, comment
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    entry.msg_id,
                    entry.session_id,
                    entry.created_at_utc,
                    entry.model_name,
                    entry.persona,
                    entry.user_prompt,
                    entry.assistant_response,
                    entry.latency_sec,
                    entry.rating,
                    entry.reason,
                    entry.comment,
                ),
            )
            conn.commit()

        # 2) UTF-8 JSONL 추가 기록 (Windows cp949 한글 깨짐 방지를 위해 encoding='utf-8' 필수)
        json_line = json.dumps(asdict(entry), ensure_ascii=False)
        with self.jsonl_path.open("a", encoding="utf-8") as fp:
            fp.write(json_line + "\n")

    def get_summary(self) -> dict[str, Any]:
        """SQLite에 영구 누적된 전체 피드백 통계를 반환합니다."""
        with closing(sqlite3.connect(str(self.sqlite_path))) as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT
                    COUNT(*) AS total_cnt,
                    COALESCE(SUM(CASE WHEN rating = 1 THEN 1 ELSE 0 END), 0) AS likes,
                    COALESCE(SUM(CASE WHEN rating = 0 THEN 1 ELSE 0 END), 0) AS dislikes,
                    COALESCE(AVG(latency_sec), 0.0) AS avg_latency
                FROM feedback_logs;
                """
            )
            total_cnt, likes, dislikes, avg_latency = cur.fetchone()
        return {
            "total": int(total_cnt),
            "likes": int(likes),
            "dislikes": int(dislikes),
            "avg_latency": round(float(avg_latency), 2),
        }

    def fetch_recent(self, limit: int = 5) -> list[dict[str, Any]]:
        """최근 저장된 피드백 로그를 최신순으로 반환합니다."""
        with closing(sqlite3.connect(str(self.sqlite_path))) as conn:
            conn.row_factory = sqlite3.Row
            cur = conn.cursor()
            cur.execute(
                """
                SELECT msg_id, created_at_utc, model_name, rating, reason, comment, user_prompt
                FROM feedback_logs
                ORDER BY created_at_utc DESC
                LIMIT ?;
                """,
                (limit,),
            )
            return [dict(row) for row in cur.fetchall()]


# =============================================================================
# 3. 환경 변수 로드, 프리셋, 세션 상태 초기화
# =============================================================================
def get_openai_api_key() -> str:
    env_path = Path(__file__).with_name(".env")
    load_dotenv(dotenv_path=env_path, override=True)

    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        try:
            api_key = str(st.secrets.get("OPENAI_API_KEY", "")).strip()
        except Exception:
            api_key = ""
    return api_key


PERSONA_PROMPTS: dict[str, str] = {
    "KDT AI 학습 멘토": (
        "당신은 KDT AI 캠퍼스의 친절하고 명확한 AI 강사입니다. "
        "비전문가도 이해하기 쉽게 핵심 개념을 예시와 함께 한국어로 설명하세요."
    ),
    "고객 상담 어시스턴트": (
        "당신은 정중하고 정확한 온라인 서비스 고객 상담원입니다. "
        "핵심 해결 절차를 번호 목록으로 알기 쉽게 안내하세요."
    ),
}

NEGATIVE_REASONS: list[str] = [
    "정보가 부정확하거나 사실과 다름",
    "질문 의도를 제대로 파악하지 못함",
    "설명이 너무 어렵거나 장황함",
    "원하는 형식(예시/목록 등)이 빠짐",
    "기타",
]


def init_session_state() -> None:
    if "session_id" not in st.session_state:
        st.session_state.session_id = f"sess-{uuid.uuid4().hex[:8]}"

    if "messages" not in st.session_state:
        st.session_state.messages = [
            {
                "msg_id": "welcome",
                "role": "assistant",
                "content": (
                    "안녕하세요! 3차시 영구 피드백 로그 수집 챗봇입니다. "
                    "답변에 👍/👎 평가를 남기면 로컬 `feedback_logs/` 폴더의 JSONL과 SQLite에 자동 저장됩니다."
                ),
                "latency_sec": None,
                "user_prompt": None,
                "model_name": None,
                "persona": None,
                "feedback_score": None,
                "feedback_reason": None,
                "feedback_comment": None,
                "feedback_submitted": False,
            }
        ]


# =============================================================================
# 4. 피드백 저장 연동 콜백 및 UI 렌더링
# =============================================================================
def find_message_by_id(msg_id: str) -> dict[str, Any] | None:
    for msg in st.session_state.messages:
        if msg["msg_id"] == msg_id:
            return msg
    return None


def persist_message_feedback(logger: FeedbackLogger, msg: dict[str, Any]) -> None:
    """메시지 딕셔너리를 FeedbackLogEntry로 변환해 디스크에 영구 저장합니다."""
    entry = FeedbackLogEntry(
        msg_id=str(msg["msg_id"]),
        session_id=str(st.session_state.session_id),
        created_at_utc=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        model_name=str(msg.get("model_name") or "unknown"),
        persona=str(msg.get("persona") or "unknown"),
        user_prompt=str(msg.get("user_prompt") or ""),
        assistant_response=str(msg.get("content") or ""),
        latency_sec=float(msg.get("latency_sec") or 0.0),
        rating=int(msg["feedback_score"]),
        reason=str(msg.get("feedback_reason") or ""),
        comment=str(msg.get("feedback_comment") or ""),
    )
    logger.save(entry)


def on_thumbs_selected(msg_id: str) -> None:
    selected = st.session_state.get(f"fb_{msg_id}")
    target = find_message_by_id(msg_id)
    if target is None or selected is None:
        return

    target["feedback_score"] = int(selected)
    if selected == 1:
        target["feedback_reason"] = ""
        target["feedback_comment"] = ""
        target["feedback_submitted"] = True
        logger = FeedbackLogger(JSONL_PATH, SQLITE_PATH)
        persist_message_feedback(logger, target)
        st.toast("👍 긍정 피드백이 JSONL/SQLite에 영구 저장되었습니다!")
    else:
        target["feedback_submitted"] = False
        st.toast("👎 아래 사유를 제출하면 영구 로그에 기록됩니다.")


def render_feedback_controls(logger: FeedbackLogger, msg: dict[str, Any]) -> None:
    msg_id = msg["msg_id"]
    if msg_id == "welcome":
        return

    score = msg.get("feedback_score")
    submitted = bool(msg.get("feedback_submitted", False))

    st.feedback(
        "thumbs",
        key=f"fb_{msg_id}",
        disabled=score is not None,
        on_change=on_thumbs_selected,
        args=[msg_id],
    )

    if score == 1 and submitted:
        st.caption("✅ 영구 로그 저장 완료: 👍 도움이 되었어요")
    elif score == 0 and not submitted:
        with st.form(key=f"neg_form_{msg_id}"):
            st.markdown("**어떤 점이 아쉬웠나요?**")
            reason = st.selectbox("주요 사유", options=NEGATIVE_REASONS, key=f"reason_{msg_id}")
            comment = st.text_input(
                "추가 의견 (선택)",
                placeholder="예: 용어 설명이 조금 더 쉬웠으면 좋겠어요.",
                key=f"comment_{msg_id}",
            )
            if st.form_submit_button("부정 피드백 로그 저장"):
                msg["feedback_reason"] = reason
                msg["feedback_comment"] = comment.strip()
                msg["feedback_submitted"] = True
                persist_message_feedback(logger, msg)
                st.toast("🗂️ 부정 피드백이 JSONL/SQLite에 영구 저장되었습니다!")
                st.rerun()
    elif score == 0 and submitted:
        detail = msg.get("feedback_reason", "-")
        extra = f" · \"{msg['feedback_comment']}\"" if msg.get("feedback_comment") else ""
        st.caption(f"✅ 영구 로그 저장 완료: 👎 개선 필요 ({detail}{extra})")


# =============================================================================
# 5. LangChain 스트리밍 응답 생성기
# =============================================================================
def build_langchain_messages(system_prompt: str, history: list[dict[str, Any]]) -> list[BaseMessage]:
    lc_messages: list[BaseMessage] = [SystemMessage(content=system_prompt)]
    for item in history:
        if item["role"] == "user":
            lc_messages.append(HumanMessage(content=str(item["content"])))
        elif item["role"] == "assistant" and item["msg_id"] != "welcome":
            lc_messages.append(AIMessage(content=str(item["content"])))
    return lc_messages


def stream_llm_reply(
    api_key: str,
    model_name: str,
    temperature: float,
    lc_messages: list[BaseMessage],
) -> Iterator[str]:
    llm = ChatOpenAI(model=model_name, temperature=temperature, api_key=api_key)
    for chunk in llm.stream(lc_messages):
        if chunk.content:
            yield str(chunk.content)


# =============================================================================
# 6. 메인 UI 렌더링
# =============================================================================
def main() -> None:
    init_session_state()
    logger = FeedbackLogger(JSONL_PATH, SQLITE_PATH)

    st.title("🗂️ KDT AI 챗봇 + 영구 로그 수집 (3차시)")
    st.caption("단일 파일 내부 FeedbackLogger · UTF-8 JSONL + SQLite 동시 영구 저장")

    api_key = get_openai_api_key()
    if not api_key or api_key.startswith("sk-your-"):
        env_path = Path(__file__).with_name(".env")
        st.error(f"OPENAI_API_KEY가 필요합니다. `{env_path}`에 `.env` 파일을 생성해 주세요.")
        st.stop()

    # -------------------------------------------------------------------------
    # 사이드바: 설정 + 디스크 영구 누적 통계 + 최근 로그 미리보기
    # -------------------------------------------------------------------------
    with st.sidebar:
        st.header("⚙️ 챗봇 설정")
        selected_persona = st.selectbox("AI 역할", options=list(PERSONA_PROMPTS.keys()), index=0)
        model_name = st.selectbox("모델 선택", options=["gpt-4o-mini", "gpt-4.1-mini"], index=0)
        temperature = st.slider("창의성 (Temperature)", 0.0, 1.0, 0.3, 0.1)

        st.subheader("💾 디스크 영구 누적 통계")
        summary = logger.get_summary()
        sat_text = (
            f"{(summary['likes'] / summary['total'] * 100):.0f}%"
            if summary["total"] > 0
            else "-"
        )
        c1, c2 = st.columns(2)
        c1.metric("누적 평가 수", f"{summary['total']}건")
        c2.metric("누적 만족도", sat_text)
        c3, c4 = st.columns(2)
        c3.metric("👍 / 👎", f"{summary['likes']} / {summary['dislikes']}")
        c4.metric("평균 응답시간", f"{summary['avg_latency']}초")

        with st.expander("최근 저장된 로그 5건 보기"):
            recent_logs = logger.fetch_recent(limit=5)
            if not recent_logs:
                st.caption("아직 저장된 피드백 로그가 없습니다.")
            for row in recent_logs:
                icon = "👍" if row["rating"] == 1 else "👎"
                q_preview = str(row["user_prompt"]).replace("\n", " ")[:24]
                reason_txt = f" ({row['reason']})" if row["reason"] else ""
                st.markdown(f"- {icon} **{q_preview}**{reason_txt}")

        st.caption(f"저장 경로: `{LOG_DIR.name}/`")
        if st.button("🗑️ 현재 대화 화면만 초기화", width="stretch"):
            st.session_state.clear()
            st.rerun()

    # -------------------------------------------------------------------------
    # 대화 내역 + 피드백 위젯 렌더링
    # -------------------------------------------------------------------------
    for msg in st.session_state.messages:
        with st.chat_message(msg["role"]):
            st.markdown(msg["content"])
            if msg["role"] == "assistant":
                if msg.get("latency_sec") is not None:
                    st.caption(
                        f"응답 ID: `{msg['msg_id']}` · 모델: `{msg.get('model_name')}` · "
                        f"소요 시간: {msg['latency_sec']:.2f}초"
                    )
                render_feedback_controls(logger, msg)

    # -------------------------------------------------------------------------
    # 사용자 입력 처리 및 스트리밍 응답
    # -------------------------------------------------------------------------
    if prompt := st.chat_input("질문을 입력하세요..."):
        st.session_state.messages.append(
            {
                "msg_id": f"msg-{uuid.uuid4().hex[:8]}",
                "role": "user",
                "content": prompt,
                "latency_sec": None,
            }
        )
        with st.chat_message("user"):
            st.markdown(prompt)

        lc_messages = build_langchain_messages(
            system_prompt=PERSONA_PROMPTS[selected_persona],
            history=st.session_state.messages,
        )
        with st.chat_message("assistant"):
            start_time = time.perf_counter()
            full_reply = str(
                st.write_stream(
                    stream_llm_reply(
                        api_key=api_key,
                        model_name=model_name,
                        temperature=temperature,
                        lc_messages=lc_messages,
                    )
                )
            )
            elapsed_sec = round(time.perf_counter() - start_time, 2)

        st.session_state.messages.append(
            {
                "msg_id": f"msg-{uuid.uuid4().hex[:8]}",
                "role": "assistant",
                "content": full_reply,
                "latency_sec": elapsed_sec,
                "user_prompt": prompt,
                "model_name": model_name,
                "persona": selected_persona,
                "feedback_score": None,
                "feedback_reason": None,
                "feedback_comment": None,
                "feedback_submitted": False,
            }
        )
        st.rerun()


if __name__ == "__main__":
    main()