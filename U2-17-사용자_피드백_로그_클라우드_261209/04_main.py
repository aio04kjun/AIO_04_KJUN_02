"""
[4차시] 실시간 피드백 분석 대시보드와 CSV 로그 다운로드
=======================================================
학습 목표:
1. st.tabs()로 '사용자 채팅 화면'과 '운영자 피드백 분석 대시보드'를 단일 앱에 통합한다.
2. SQLite 영구 로그를 pandas DataFrame으로 불러와 만족도 KPI, 부정 사유 막대 차트,
   평점/모델별 필터링 테이블을 실시간 시각화한다.
3. Windows Excel에서도 한글이 깨지지 않는 UTF-8-SIG(BOM) CSV 다운로드와
   JSONL 원본 로그 다운로드 기능을 구현한다.

실행 환경: Windows + VS Code + .venv + Python 3.13
실행 방법: streamlit run 04_main.py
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

import pandas as pd
import streamlit as st
from dotenv import load_dotenv
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI


# =============================================================================
# 1. 페이지 기본 설정 (대시보드 표 가독성을 위해 wide 레이아웃 사용)
# =============================================================================
st.set_page_config(
    page_title="KDT AI 챗봇 - 피드백 분석 대시보드 (4차시)",
    page_icon="📊",
    layout="wide",
)

SCRIPT_DIR = Path(__file__).resolve().parent
LOG_DIR = SCRIPT_DIR / "feedback_logs"
JSONL_PATH = LOG_DIR / "feedback_events.jsonl"
SQLITE_PATH = LOG_DIR / "feedback_events.sqlite"


# =============================================================================
# 2. 구조화 피드백 로그 수집 및 조회 모듈 (단일 파일 내부 클래스)
# =============================================================================
@dataclass(frozen=True)
class FeedbackLogEntry:
    msg_id: str
    session_id: str
    created_at_utc: str
    model_name: str
    persona: str
    user_prompt: str
    assistant_response: str
    latency_sec: float
    rating: int            # 1=좋아요, 0=싫어요
    reason: str
    comment: str


class FeedbackLogger:
    """SQLite + UTF-8 JSONL 영구 저장 및 대시보드 분석용 DataFrame 조회기"""

    def __init__(self, jsonl_path: Path, sqlite_path: Path) -> None:
        self.jsonl_path = jsonl_path
        self.sqlite_path = sqlite_path
        self.jsonl_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_sqlite()

    def _init_sqlite(self) -> None:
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

        json_line = json.dumps(asdict(entry), ensure_ascii=False)
        with self.jsonl_path.open("a", encoding="utf-8") as fp:
            fp.write(json_line + "\n")

    def load_dataframe(self) -> pd.DataFrame:
        """SQLite의 전체 피드백 로그를 최신순 pandas DataFrame으로 반환합니다."""
        with closing(sqlite3.connect(str(self.sqlite_path))) as conn:
            df = pd.read_sql_query(
                """
                SELECT
                    created_at_utc,
                    session_id,
                    msg_id,
                    model_name,
                    persona,
                    rating,
                    reason,
                    comment,
                    latency_sec,
                    user_prompt,
                    assistant_response
                FROM feedback_logs
                ORDER BY created_at_utc DESC;
                """,
                conn,
            )
        return df

    def export_jsonl_bytes(self) -> bytes:
        """JSONL 원본 파일 내용을 UTF-8 바이트로 반환합니다."""
        if not self.jsonl_path.exists():
            return b""
        return self.jsonl_path.read_text(encoding="utf-8").encode("utf-8")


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
                    "안녕하세요! 4차시 챗봇 & 피드백 분석 대시보드입니다. "
                    "대화를 나누고 👍/👎 평가를 남긴 뒤 상단 [📊 피드백 운영 대시보드] 탭을 확인해 보세요."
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
# 4. 피드백 콜백 및 위젯 렌더링
# =============================================================================
def find_message_by_id(msg_id: str) -> dict[str, Any] | None:
    for msg in st.session_state.messages:
        if msg["msg_id"] == msg_id:
            return msg
    return None


def persist_message_feedback(logger: FeedbackLogger, msg: dict[str, Any]) -> None:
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
        persist_message_feedback(FeedbackLogger(JSONL_PATH, SQLITE_PATH), target)
        st.toast("👍 긍정 피드백이 저장되었습니다. 대시보드에서 바로 확인할 수 있습니다!")
    else:
        target["feedback_submitted"] = False
        st.toast("👎 아래 사유를 제출하면 대시보드에 즉시 반영됩니다.")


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
        st.caption("✅ 저장 완료: 👍 도움이 되었어요")
    elif score == 0 and not submitted:
        with st.form(key=f"neg_form_{msg_id}"):
            reason = st.selectbox("주요 사유", options=NEGATIVE_REASONS, key=f"reason_{msg_id}")
            comment = st.text_input("추가 의견 (선택)", key=f"comment_{msg_id}")
            if st.form_submit_button("부정 피드백 저장"):
                msg["feedback_reason"] = reason
                msg["feedback_comment"] = comment.strip()
                msg["feedback_submitted"] = True
                persist_message_feedback(logger, msg)
                st.toast("🗂️ 부정 피드백이 저장되었습니다!")
                st.rerun()
    elif score == 0 and submitted:
        detail = msg.get("feedback_reason", "-")
        extra = f" · \"{msg['feedback_comment']}\"" if msg.get("feedback_comment") else ""
        st.caption(f"✅ 저장 완료: 👎 개선 필요 ({detail}{extra})")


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
# 6. 운영 대시보드 탭 렌더링 함수
# =============================================================================
def render_analytics_dashboard(logger: FeedbackLogger) -> None:
    st.subheader("📊 실시간 피드백 운영 분석 대시보드")
    df = logger.load_dataframe()

    if df.empty:
        st.info("아직 수집된 피드백 로그가 없습니다. [💬 AI 챗봇] 탭에서 대화를 나누고 👍/👎 평가를 남겨보세요.")
        return

    # 1) 상단 KPI 요약 지표
    total_cnt = len(df)
    likes_cnt = int((df["rating"] == 1).sum())
    dislikes_cnt = int((df["rating"] == 0).sum())
    satisfaction_rate = (likes_cnt / total_cnt * 100.0) if total_cnt > 0 else 0.0
    avg_latency = float(df["latency_sec"].mean())

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("전체 평가 건수", f"{total_cnt}건")
    k2.metric("전체 만족도", f"{satisfaction_rate:.1f}%")
    k3.metric("부정 피드백(👎)", f"{dislikes_cnt}건")
    k4.metric("평균 응답시간", f"{avg_latency:.2f}초")

    # 2) 부정 피드백 사유 분포 & 모델별 평가 건수 시각화
    chart_col1, chart_col2 = st.columns(2)

    with chart_col1:
        st.markdown("#### 👎 부정 피드백 주요 사유 분포")
        neg_df = df[df["rating"] == 0]
        if neg_df.empty:
            st.caption("아직 부정 피드백이 없습니다.")
        else:
            reason_counts = neg_df["reason"].replace("", "(사유 미입력)").value_counts()
            st.bar_chart(reason_counts)

    with chart_col2:
        st.markdown("#### 🤖 모델별 평가 건수")
        model_counts = df["model_name"].value_counts()
        st.bar_chart(model_counts)

    # 3) 필터링 컨트롤 + 상세 로그 테이블
    st.markdown("#### 🔍 피드백 상세 로그 조회")
    f1, f2 = st.columns(2)
    rating_filter = f1.selectbox("평가 필터", options=["전체", "👍 긍정만", "👎 부정만"], index=0)
    model_options = ["전체"] + sorted(df["model_name"].dropna().unique().tolist())
    model_filter = f2.selectbox("모델 필터", options=model_options, index=0)

    filtered_df = df.copy()
    if rating_filter == "👍 긍정만":
        filtered_df = filtered_df[filtered_df["rating"] == 1]
    elif rating_filter == "👎 부정만":
        filtered_df = filtered_df[filtered_df["rating"] == 0]

    if model_filter != "전체":
        filtered_df = filtered_df[filtered_df["model_name"] == model_filter]

    display_df = filtered_df.copy()
    display_df["평점"] = display_df["rating"].map({1: "👍 긍정", 0: "👎 부정"})
    display_cols = [
        "created_at_utc",
        "평점",
        "model_name",
        "persona",
        "latency_sec",
        "reason",
        "comment",
        "user_prompt",
        "assistant_response",
    ]
    st.dataframe(display_df[display_cols], width="stretch", hide_index=True)

    # 4) CSV (Windows Excel 한글 호환 UTF-8-SIG) & JSONL 다운로드
    st.markdown("#### ⬇️ 로그 데이터 내보내기")
    dl1, dl2 = st.columns(2)
    timestamp_tag = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")

    csv_bytes = filtered_df.to_csv(index=False).encode("utf-8-sig")
    dl1.download_button(
        label="📥 필터링된 로그 CSV 다운로드 (Excel 한글 호환)",
        data=csv_bytes,
        file_name=f"feedback_logs_{timestamp_tag}.csv",
        mime="text/csv",
        width="stretch",
    )

    jsonl_bytes = logger.export_jsonl_bytes()
    dl2.download_button(
        label="📥 전체 원본 JSONL 다운로드",
        data=jsonl_bytes,
        file_name=f"feedback_events_{timestamp_tag}.jsonl",
        mime="application/x-ndjson",
        width="stretch",
    )


# =============================================================================
# 7. 메인 앱 진입점
# =============================================================================
def main() -> None:
    init_session_state()
    logger = FeedbackLogger(JSONL_PATH, SQLITE_PATH)

    st.title("📊 KDT AI 챗봇 & 피드백 분석 대시보드 (4차시)")
    st.caption("st.tabs 화면 분리 · 부정 사유 시각화 · Windows Excel 한글 호환 CSV 다운로드")

    api_key = get_openai_api_key()
    if not api_key or api_key.startswith("sk-your-"):
        env_path = Path(__file__).with_name(".env")
        st.error(f"OPENAI_API_KEY가 필요합니다. `{env_path}`에 `.env` 파일을 생성해 주세요.")
        st.stop()

    with st.sidebar:
        st.header("⚙️ 챗봇 설정")
        selected_persona = st.selectbox("AI 역할", options=list(PERSONA_PROMPTS.keys()), index=0)
        model_name = st.selectbox("모델 선택", options=["gpt-4o-mini", "gpt-4.1-mini"], index=0)
        temperature = st.slider("창의성 (Temperature)", 0.0, 1.0, 0.3, 0.1)

        if st.button("🗑️ 현재 대화 화면 초기화", width="stretch"):
            st.session_state.clear()
            st.rerun()

    tab_chat, tab_dashboard = st.tabs(["💬 AI 챗봇", "📊 피드백 운영 대시보드"])

    with tab_chat:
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

    with tab_dashboard:
        render_analytics_dashboard(logger)


if __name__ == "__main__":
    main()