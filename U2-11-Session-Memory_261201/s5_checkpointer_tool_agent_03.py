# 도구호출(Tool Calling)과 조건부 엣지(tool_condition)
# LLM에이전트가 도구를 호출해야 하는지 판단하고 분기하는 표준 패턴
# LLM의 마지막 메세지에 도구 호출 요청이 있으면 tools 노드로 가고, 없으면 종료

from typing import Annotated
from operator import add
from typing_extensions import TypedDict

from langchain_core.messages import AIMessage, HumanMessage, BaseMessage
from langgraph.graph import StateGraph, START, END
from langgraph.prebuilt import ToolNode, tools_condition


# 1. State 정의: 메시지 목록 누적 (Annotated + add)
class AgentState(TypedDict):
    messages: Annotated[list[BaseMessage], add]


# 2. 실행할 도구 함수 정의 및 ToolNode 생성
def get_weather(city: str) -> str:
    """지정된 도시의 현재 날씨를 조회합니다."""
    return f"{city}의 현재 날씨는 맑음(20도)입니다."


tool_node = ToolNode([get_weather])


# 3. 목업 LLM 노드 정의
def mock_llm_node(state: AgentState):
    last_msg = state["messages"][-1]

    # 도구 실행 결과(ToolMessage)를 수신한 경우: 최종 답변 생성 후 종료
    if last_msg.__class__.__name__ == "ToolMessage":
        ai_msg = AIMessage(content=f"도구 실행 결과: {last_msg.content}")
        return {"messages": [ai_msg]}

    # 사용자 질문에 '날씨'가 포함된 경우: 도구 호출(tool_calls) 발생
    if "날씨" in getattr(last_msg, "content", ""):
        ai_msg = AIMessage(
            content="",
            tool_calls=[
                {
                    "name": "get_weather",
                    "args": {"city": "서울"},
                    "id": "call_12345",
                }
            ],
        )
    else:
        ai_msg = AIMessage(content="날씨와 무관한 일반 질문에 대한 답변입니다.")

    return {"messages": [ai_msg]}


# 4. 그래프 빌드 및 엣지 연결
workflow = StateGraph(AgentState)

workflow.add_node("agent", mock_llm_node)
workflow.add_node("tools", tool_node)

# START -> agent
workflow.add_edge(START, "agent")

# agent 실행 후: tools_condition 판별 (tool_calls 유무에 따라 tools 또는 END로 분기)
workflow.add_conditional_edges(
    "agent",
    tools_condition,
    {
        "tools": "tools",
        "__end__": END,
    },
)

# tools 실행 완료 후 -> 다시 agent로 순환
workflow.add_edge("tools", "agent")

app = workflow.compile()


# 5. 실행 테스트
if __name__ == "__main__":
    inputs = {"messages": [HumanMessage(content="서울 날씨 알려줘")]}
    result = app.invoke(inputs)

    print("=== 전체 메시지 실행 내역 ===")
    for msg in result["messages"]:
        msg_type = msg.__class__.__name__
        print(f"\n[{msg_type}]")
        if getattr(msg, "tool_calls", None):
            print(f"Tool Calls: {msg.tool_calls}")
        else:
            print(f"Content: {msg.content}")