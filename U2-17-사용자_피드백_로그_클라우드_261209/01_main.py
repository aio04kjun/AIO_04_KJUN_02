# 스트림잇은 사용자가 입력을 할때 마다 전체코드가 다시 실행된다
# 정보를 일반 리스트에 저장--> 사용자 입력시 마다 초기화 --> st.sessin_state 에 저장
# st.chat.message st.chat_input, st.write_stream

"""
[1차시] Streamlit 챗봇 기본 골격과 실시간 스트리밍 응답
=======================================================
학습 목표:
1. Streamlit의 Rerun(재실행) 동작 원리와 st.session_state로 대화 기록을 유지하는 이유를 이해한다.
2. st.chat_message, st.chat_input, st.write_stream을 결합해 실시간 타자기 효과 챗봇을 구현한다.
3. 2~3차시 피드백 수집 로그 확장을 고려해 메시지별 고유 ID(msg_id)와 응답 시간(latency_sec)을
   함께 기록하는 데이터 구조를 설계한다.

실행 환경: Windows + VS Code + .venv + Python 3.13
실행 방법: streamlit run 01_main.py
"""

from __future__ import annotations

import os
import time
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import streamlit as st
from dotenv import load_dotenv
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI


# =============================================================================
# 1. 페이지 기본 설정 (반드시 Streamlit 코드 최상단에서 1회 호출)
# =============================================================================
st.set_page_config(
    page_title="KDT AI 캠퍼스 챗봇 (1차시)",
    page_icon="🤖",
    layout="centered",
)


# =============================================================================
# 2. 환경 변수(.env) 및 API 키 검증 함수
# =============================================================================
def get_openai_api_key() -> str:
    """
    로컬 실행(.env)과 추후 클라우드 배포(st.secrets)를 모두 고려해 API 키를 안전하게 읽습니다.
    """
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
# 3. 페르소나 프리셋 및 세션 상태 초기화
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
    "파이썬 코드 리뷰어": (
        "당신은 실무 파이썬 3.13 시니어 개발자입니다. "
        "초보자가 이해할 수 있게 가독성과 버그 예방 포인트를 친절히 설명하세요."
    ),
}


def init_session_state() -> None:
    """
    Streamlit은 버튼을 누르거나 입력할 때마다 스크립트 전체를 위에서 아래로 다시 실행(Rerun)합니다.
    따라서 일반 파이썬 리스트는 매번 초기화되며, 반드시 st.session_state에 상태를 저장해야 합니다.
    """
    if "session_id" not in st.session_state:
        st.session_state.session_id = f"sess-{uuid.uuid4().hex[:8]}"

    if "messages" not in st.session_state:
        st.session_state.messages = [
            {
                "msg_id": f"msg-{uuid.uuid4().hex[:8]}",
                "role": "assistant",
                "content": "안녕하세요! KDT AI 캠퍼스 1차시 스트리밍 챗봇입니다. 궁금한 점을 입력해 보세요.",
                "latency_sec": None,
            }
        ]


# =============================================================================
# 4. LangChain ChatOpenAI 스트리밍 응답 생성기
# =============================================================================
def build_langchain_messages(
    system_prompt: str,
    history: list[dict[str, Any]],
) -> list[BaseMessage]:
    """st.session_state.messages를 LangChain 메시지 객체 리스트로 변환합니다."""
    lc_messages: list[BaseMessage] = [SystemMessage(content=system_prompt)]
    for item in history:
        if item["role"] == "user":
            lc_messages.append(HumanMessage(content=str(item["content"])))
        elif item["role"] == "assistant":
            lc_messages.append(AIMessage(content=str(item["content"])))
    return lc_messages


def stream_llm_reply(
    api_key: str,
    model_name: str,
    temperature: float,
    lc_messages: list[BaseMessage],
) -> Iterator[str]:
    """LLM 토큰 청크를 하나씩 yield하여 st.write_stream()에 실시간 출력합니다."""
    llm = ChatOpenAI(
        model=model_name,
        temperature=temperature,
        api_key=api_key,
    )
    for chunk in llm.stream(lc_messages):
        if chunk.content:
            yield str(chunk.content)


# =============================================================================
# 5. 메인 UI 렌더링
# =============================================================================
def main() -> None:
    init_session_state()

    st.title("🤖 KDT AI 챗봇 서비스 (1차시)")
    st.caption("Streamlit Rerun 생명주기 · Session State 대화 유지 · 실시간 스트리밍 응답")

    # API 키 검증
    api_key = get_openai_api_key()
    if not api_key or api_key.startswith("sk-your-"):
        env_path = Path(__file__).with_name(".env")
        st.error(
            "OPENAI_API_KEY가 설정되지 않았습니다. "
            f"스크립트와 같은 폴더({env_path})에 `.env` 파일을 만들고 실제 API 키를 입력해 주세요."
        )
        st.code("OPENAI_API_KEY=sk-proj-여기에_실제_키를_입력하세요", language="bash")
        st.stop()

    # -------------------------------------------------------------------------
    # 사이드바: 모델 설정, 세션 지표, 대화 초기화
    # -------------------------------------------------------------------------
    with st.sidebar:
        st.header("⚙️ 챗봇 설정")
        selected_persona = st.selectbox(
            "AI 역할(페르소나)",
            options=list(PERSONA_PROMPTS.keys()),
            index=0,
        )
        model_name = st.selectbox(
            "모델 선택",
            options=["gpt-4o-mini", "gpt-4.1-mini"],
            index=0,
        )
        temperature = st.slider(
            "창의성 (Temperature)",
            min_value=0.0,
            max_value=1.0,
            value=0.3,
            step=0.1,
        )

        st.subheader("📊 현재 세션 상태")
        user_turns = sum(1 for m in st.session_state.messages if m["role"] == "user")
        st.text(f"Session ID: {st.session_state.session_id}")
        col1, col2 = st.columns(2)
        col1.metric("질문 턴 수", f"{user_turns}턴")
        col2.metric("누적 메시지", f"{len(st.session_state.messages)}개")

        if st.button("🗑️ 대화 초기화", width="stretch"):
            st.session_state.session_id = f"sess-{uuid.uuid4().hex[:8]}"
            st.session_state.messages = [
                {
                    "msg_id": f"msg-{uuid.uuid4().hex[:8]}",
                    "role": "assistant",
                    "content": "대화가 초기화되었습니다. 새로운 질문을 입력해 주세요!",
                    "latency_sec": None,
                }
            ]
            st.rerun()

    # -------------------------------------------------------------------------
    # 기존 대화 내역 렌더링 (Rerun 시 st.session_state에서 전체 복원)
    # -------------------------------------------------------------------------
    for msg in st.session_state.messages:
        with st.chat_message(msg["role"]):
            st.markdown(msg["content"])
            if msg["role"] == "assistant" and msg.get("latency_sec") is not None:
                st.caption(f"응답 ID: `{msg['msg_id']}` · 소요 시간: {msg['latency_sec']:.2f}초")

    # -------------------------------------------------------------------------
    # 사용자 입력 처리 및 실시간 스트리밍 응답 출력
    # -------------------------------------------------------------------------
    if prompt := st.chat_input("질문을 입력하세요..."):
        # 1) 사용자 메시지 기록 및 화면 표시
        user_msg = {
            "msg_id": f"msg-{uuid.uuid4().hex[:8]}",
            "role": "user",
            "content": prompt,
            "latency_sec": None,
        }
        st.session_state.messages.append(user_msg)
        with st.chat_message("user"):
            st.markdown(prompt)

        # 2) AI 스트리밍 응답 생성 및 응답 시간(latency) 측정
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
            assistant_msg_id = f"msg-{uuid.uuid4().hex[:8]}"
            st.caption(f"응답 ID: `{assistant_msg_id}` · 소요 시간: {elapsed_sec:.2f}초")

        # 3) AI 응답을 session_state에 저장 (다음 2차시에서 이 msg_id에 st.feedback 연결!)
        st.session_state.messages.append(
            {
                "msg_id": assistant_msg_id,
                "role": "assistant",
                "content": full_reply,
                "latency_sec": elapsed_sec,
            }
        )


if __name__ == "__main__":
    main()