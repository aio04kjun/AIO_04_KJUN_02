# PostgresSaver 체크포인트 기반 Multi-Tool 에이전트 상태 저장
# 도구 호출하는 에이전트 HumanMessage -> AIMessage(tool_calls)->ToolMessage->AIMessage(final)
# PostgresSaver를 사용하면 configuable={'thread_id':...} 단위로 에이전트의 전체 상태와 도구 실행 결과를 PostgreSQL 체크포인트
# 테이블에 자동 저장

import os
from typing import Annotated, TypedDict
from dotenv import load_dotenv
from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage
from langchain_core.tools import tool
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.prebuilt import ToolNode, tools_condition

load_dotenv(".env", override=True)
POSTGRES_URI = os.getenv("POSTGRES_URI", "postgresql://postgres:postgres@localhost:5432/ai_memory_db")


class AgentState(TypedDict):
    messages: Annotated[list[BaseMessage], add_messages]


@tool
def check_course_schedule(topic: str) -> dict:
    """강의 주제(topic)의 차시 번호와 실습 난이도를 조회합니다."""
    catalog = {
        "embedding": {"session": "7차시", "difficulty": "중급", "prereq": "Python NumPy"},
        "postgres": {"session": "8차시", "difficulty": "중상급", "prereq": "SQL 기초"},
        "mcp": {"session": "6차시", "difficulty": "중급", "prereq": "FastAPI"},
    }
    for key, val in catalog.items():
        if key in topic.lower():
            return {"found": True, "topic": key, **val}
    return {"found": False, "message": "해당 주제를 찾을 수 없습니다."}


def run_checkpointed_agent() -> None:
    tools = [check_course_schedule]
    llm = ChatOpenAI(
        model=os.getenv("OPENAI_LLM_MODEL", "gpt-4o-mini"),
        temperature=0,
        api_key=os.getenv("OPENAI_API_KEY"),
    ).bind_tools(tools)

    def agent_node(state: AgentState) -> dict:
        sys_msg = SystemMessage(content="강의 안내 도우미입니다. 필요 시 check_course_schedule 도구를 호출하세요.")
        response = llm.invoke([sys_msg, *state["messages"]])
        return {"messages": [response]}

    builder = StateGraph(AgentState)
    builder.add_node("agent", agent_node)
    builder.add_node("tools", ToolNode(tools))
    builder.add_edge(START, "agent")
    builder.add_conditional_edges("agent", tools_condition)
    builder.add_edge("tools", "agent")

    # PostgresSaver 컨텍스트 매니저로 체크포인트 테이블 자동 생성 및 연결
    with PostgresSaver.from_conn_string(POSTGRES_URI) as checkpointer:
        checkpointer.setup()
        graph = builder.compile(checkpointer=checkpointer)

        thread_config = {"configurable": {"thread_id": "thread-campus-user-77"}}

        # 1차 호출: 도구 호출 + 결과 상태 DB 저장
        out1 = graph.invoke(
            {"messages": [HumanMessage(content="postgres 강의가 몇 차시고 선수 과목이 뭔지 확인해줘.")]},
            config=thread_config,
        )
        print("[1차 호출 응답]:", out1["messages"][-1].content)

        # 2차 호출: 동일 thread_id로 재접속 -> DB 체크포인트에서 이전 도구 결과까지 자동 복원
        out2 = graph.invoke(
            {"messages": [HumanMessage(content="방금 조회한 과목의 난이도랑 선수 과목 다시 한 줄로 요약해줘.")]},
            config=thread_config,
        )
        print("\n[2차 호출 응답 (DB 체크포인트 복원)]:", out2["messages"][-1].content)


if __name__ == "__main__":
    run_checkpointed_agent()