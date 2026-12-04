import sys
from typing import Literal, NotRequired

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_core.tools import BaseTool, tool
from langchain_openai import ChatOpenAI
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition

from course_settings import build_model, course_tracing
from lesson_04_conditional_edges import FAQ


class AgentState(MessagesState):
    tool_rounds: NotRequired[int]


@tool
def lookup_course_faq(topic: Literal["schedule", "materials"]) -> str:
    """수업 날짜·시간(schedule) 또는 실습 자료의 위치(materials)를 확인합니다."""
    return FAQ[topic]


GUIDANCE = (
    "당신은 LangGraph 수업 안내 도우미입니다. 항상 한국어로 짧게 답하세요. "
    "일정, 자료, 과제 등 수업 운영 사실을 묻는 경우 해당 도구를 반드시 호출하세요. "
    "이미 현재 질문에 답하는 도구 결과를 받았다면 그 내용으로 답하고 같은 도구를 또 호출하지 마세요. "
    "질문이 여러 가지라면 각 주제의 결과를 차례로 조회하세요. "
    "사용할 수 있는 도구의 범위를 벗어난 질문에는 안내 가능한 수업 항목을 물어보세요. "
    "답변에 필요한 사실을 확인하지 못한 경우 확인할 수 없다고 안내하고 임의의 사실을 만들지 마세요."
)


def build_agent(model: ChatOpenAI, tools: list[BaseTool], max_tool_rounds: int = 2):
    if max_tool_rounds < 1:
        raise ValueError("max_tool_rounds는 1 이상이어야 합니다.")

    model_with_tools = model.bind_tools(tools, strict=True, parallel_tool_calls=False)
    instruction = SystemMessage(content=GUIDANCE)

    def initialize(state: AgentState):
        return {"tool_rounds": 0}

    def check_question(state: AgentState) -> Literal["model", "ask_question"]:
        if state["messages"][-1].text.strip():
            return "model"
        return "ask_question"

    def ask_question(state: AgentState):
        return {"messages": [AIMessage(content="무엇이 궁금한지 질문을 입력해 주세요.")]}

    def call_model(state: AgentState):
        reply = model_with_tools.invoke([instruction, *state["messages"]])
        return {
            "messages": [reply],
            "tool_rounds": state["tool_rounds"] + int(bool(reply.tool_calls)),
        }

    def after_tools(state: AgentState) -> Literal["model", "finalize"]:
        if state["tool_rounds"] >= max_tool_rounds:
            return "finalize"
        return "model"

    def finalize(state: AgentState):
        final_instruction = SystemMessage(content=(
            "수업 안내 도우미로서 이미 받은 도구 결과에 근거해 한국어로 답하세요. "
            "조회하지 못한 부분은 확인하지 못했다고 알려 주세요."
        ))
        reply = model.invoke([final_instruction, *state["messages"]])
        return {"messages": [reply]}

    builder = StateGraph(AgentState)
    builder.add_node("initialize", initialize)
    builder.add_node("ask_question", ask_question)
    builder.add_node("model", call_model)
    builder.add_node("tools", ToolNode(tools))
    builder.add_node("finalize", finalize)
    builder.add_edge(START, "initialize")
    builder.add_conditional_edges("initialize", check_question)
    builder.add_conditional_edges("model", tools_condition, {"tools": "tools", END: END})
    builder.add_conditional_edges("tools", after_tools)
    builder.add_edge("ask_question", END)
    builder.add_edge("finalize", END)
    return builder.compile()


@course_tracing()
def main():
    graph = build_agent(build_model(), [lookup_course_faq])
    question = sys.argv[1] if len(sys.argv) > 1 else "다음 수업은 몇 시에 시작하나요?"
    result = graph.invoke({"messages": [HumanMessage(content=question)]})
    print("도구 실행 횟수:", result["tool_rounds"])
    print("답변:", result["messages"][-1].text)


if __name__ == "__main__":
    main()
