"""
[2차시] 응답별 사용자 피드백 UI(st.feedback)와 상태 동기화
===========================================================
학습 목표:
1. Streamlit 기본 위젯 st.feedback("thumbs")의 반환값(0=싫어요, 1=좋아요, None=미선택)과
   on_change 콜백 동작 원리를 이해한다.
2. 메시지별 고유 msg_id를 위젯 key로 바인딩해 Rerun 시에도 중복 키 오류나
   상태 유실 없이 피드백을 동기화한다.
3. 싫어요(0) 클릭 시 사유 카테고리 + 상세 코멘트를 수집하는 조건부 입력 폼을 구현한다.
   (다음 3차시에서 이 구조화 데이터를 JSONL/SQLite 영구 로그로 저장합니다.)

실행 환경: Windows + VS Code + .venv + Python 3.13
실행 방법: streamlit run 02_main.py
"""

from __future__ import annotations

import os
import time
import uuid
from collections.abc import Iterator
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import streamlit as st
from dotenv import load_dotenv
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI


# =============================================================================
# 1. 페이지 기본 설정
# =============================================================================
st.set_page_config(
    page_title="KDT AI 챗봇 - 피드백 UI (2차시)",
    page_icon="👍",
    layout="centered",
)


# =============================================================================
# 2. 환경 변수(.env) 및 API 키 로드
# =============================================================================
def get_openai_api_key() -> str:
    """로컬 .env 우선 로드 후 클라우드 st.secrets 폴백으로 API 키를 반환합니다."""
    env_path = Path(__file__).with_name(".env")
    load_dotenv(dotenv_path=env_path, override=True)

    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        try:
            api_key = str(st.secrets.get("OPENAI_API_KEY", "")).strip()
        except Exception:
            api_key = ""
    return api_key


# =============================================================================
# 3. 페르소나 및 피드백 사유 프리셋
# =============================================================================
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
    """대화 기록과 피드백 요약 상태를 초기화합니다."""
    if "session_id" not in st.session_state:
        st.session_state.session_id = f"sess-{uuid.uuid4().hex[:8]}"

    if "messages" not in st.session_state:
        st.session_state.messages = [
            {
                "msg_id": "welcome",
                "role": "assistant",
                "content": (
                    "안녕하세요! 2차시 피드백 수집 챗봇입니다. "
                    "질문을 입력하시면 각 답변 아래에 좋아요(👍)/싫어요(👎) 평가 버튼이 표시됩니다."
                ),
                "latency_sec": None,
                "user_prompt": None,
                "feedback_score": None,   # 1=좋아요, 0=싫어요, None=미평가
                "feedback_reason": None,
                "feedback_comment": None,
                "feedback_submitted": False,
                "feedback_at": None,
            }
        ]


# =============================================================================
# 4. 피드백 콜백 및 헬퍼 함수
# =============================================================================
def find_message_by_id(msg_id: str) -> dict[str, Any] | None:
    """msg_id로 st.session_state.messages 내부의 대상 메시지 딕셔너리를 찾습니다."""
    for msg in st.session_state.messages:
        if msg["msg_id"] == msg_id:
            return msg
    return None


def on_thumbs_selected(msg_id: str) -> None:
    """
    st.feedback("thumbs") 클릭 직후 실행되는 콜백 함수입니다.
    - options="thumbs" 반환값: 1 = 좋아요(👍), 0 = 싫어요(👎), None = 미선택
    """
    widget_key = f"fb_{msg_id}"
    selected = st.session_state.get(widget_key)
    target = find_message_by_id(msg_id)
    if target is None or selected is None:
        return

    target["feedback_score"] = int(selected)
    target["feedback_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    if selected == 1:
        # 좋아요(1)는 추가 사유 입력 없이 즉시 완료 처리
        target["feedback_submitted"] = True
        st.toast("👍 긍정 피드백이 기록되었습니다. 감사합니다!")
    else:
        # 싫어요(0)는 아래 상세 사유 입력 폼을 열어 구체적 원인을 수집
        target["feedback_submitted"] = False
        st.toast("👎 아쉬웠던 이유를 아래에 남겨주시면 품질 개선에 큰 도움이 됩니다.")


def render_feedback_controls(msg: dict[str, Any]) -> None:
    """
    개별 AI 응답(초기 인사말 제외) 하단에 st.feedback 위젯과
    부정 피드백 사유 입력 폼을 렌더링합니다.
    """
    msg_id = msg["msg_id"]
    if msg_id == "welcome":
        return

    score = msg.get("feedback_score")
    submitted = bool(msg.get("feedback_submitted", False))

    # 1) 좋아요/싫어요 버튼 (한 번 선택하면 disabled=True로 재투표 방지)
    st.feedback(
        "thumbs",
        key=f"fb_{msg_id}",
        disabled=score is not None,
        on_change=on_thumbs_selected,
        args=[msg_id],
    )

    # 2) 평가 상태별 안내 UI
    if score == 1 and submitted:
        st.caption("✅ 평가 완료: 👍 도움이 되었어요")
    elif score == 0 and not submitted:
        # 싫어요(0) 클릭 시 상세 사유 수집 폼 표시
        with st.form(key=f"neg_form_{msg_id}"):
            st.markdown("**어떤 점이 아쉬웠나요?**")
            reason = st.selectbox(
                "주요 사유 선택",
                options=NEGATIVE_REASONS,
                key=f"reason_{msg_id}",
            )
            comment = st.text_input(
                "추가 의견 (선택 사항)",
                placeholder="예: 실제 코드 예시가 하나 더 있었으면 좋겠어요.",
                key=f"comment_{msg_id}",
            )
            if st.form_submit_button("부정 피드백 제출"):
                msg["feedback_reason"] = reason
                msg["feedback_comment"] = comment.strip()
                msg["feedback_submitted"] = True
                msg["feedback_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                st.toast("📝 상세 피드백이 세션에 기록되었습니다!")
                st.rerun()
    elif score == 0 and submitted:
        detail = msg.get("feedback_reason", "-")
        extra = f" · \"{msg['feedback_comment']}\"" if msg.get("feedback_comment") else ""
        st.caption(f"✅ 평가 완료: 👎 개선 필요 ({detail}{extra})")


# =============================================================================
# 5. LangChain 스트리밍 응답 생성기
# =============================================================================
def build_langchain_messages(
    system_prompt: str,
    history: list[dict[str, Any]],
) -> list[BaseMessage]:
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

    st.title("👍 KDT AI 챗봇 + 피드백 UI (2차시)")
    st.caption("st.feedback('thumbs') 콜백 동기화 · 부정 피드백 사유 수집 · 실시간 만족도 집계")

    api_key = get_openai_api_key()
    if not api_key or api_key.startswith("sk-your-"):
        env_path = Path(__file__).with_name(".env")
        st.error(f"OPENAI_API_KEY가 필요합니다. `{env_path}`에 `.env` 파일을 생성해 주세요.")
        st.stop()

    # -------------------------------------------------------------------------
    # 사이드바: 설정 + 실시간 피드백 요약 지표
    # -------------------------------------------------------------------------
    with st.sidebar:
        st.header("⚙️ 챗봇 설정")
        selected_persona = st.selectbox("AI 역할", options=list(PERSONA_PROMPTS.keys()), index=0)
        model_name = st.selectbox("모델 선택", options=["gpt-4o-mini", "gpt-4.1-mini"], index=0)
        temperature = st.slider("창의성 (Temperature)", 0.0, 1.0, 0.3, 0.1)

        st.subheader("📊 실시간 피드백 현황")
        assistant_msgs = [
            m for m in st.session_state.messages
            if m["role"] == "assistant" and m["msg_id"] != "welcome"
        ]
        likes = sum(1 for m in assistant_msgs if m.get("feedback_score") == 1)
        dislikes = sum(1 for m in assistant_msgs if m.get("feedback_score") == 0)
        total_rated = likes + dislikes
        satisfaction_pct = f"{(likes / total_rated * 100):.0f}%" if total_rated > 0 else "-"

        c1, c2, c3 = st.columns(3)
        c1.metric("👍 좋아요", likes)
        c2.metric("👎 싫어요", dislikes)
        c3.metric("만족도", satisfaction_pct)

        if st.button("🗑️ 대화 및 피드백 초기화", width="stretch"):
            st.session_state.clear()
            st.rerun()

    # -------------------------------------------------------------------------
    # 대화 내역 + 응답별 st.feedback 렌더링 (단일 경로로 통합)
    # -------------------------------------------------------------------------
    for msg in st.session_state.messages:
        with st.chat_message(msg["role"]):
            st.markdown(msg["content"])
            if msg["role"] == "assistant":
                if msg.get("latency_sec") is not None:
                    st.caption(f"응답 ID: `{msg['msg_id']}` · 소요 시간: {msg['latency_sec']:.2f}초")
                render_feedback_controls(msg)

    # -------------------------------------------------------------------------
    # 사용자 입력 처리 -> 스트리밍 완료 후 st.rerun()으로 피드백 위젯 즉시 표시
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
                "feedback_score": None,
                "feedback_reason": None,
                "feedback_comment": None,
                "feedback_submitted": False,
                "feedback_at": None,
            }
        )
        # 스트리밍 직후 Rerun을 호출해 방금 생성된 응답에도 st.feedback 위젯을 즉시 렌더링
        st.rerun()


if __name__ == "__main__":
    main()