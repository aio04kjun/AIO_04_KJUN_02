from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.graph import END, START, MessagesState, StateGraph

from course_settings import build_model, course_tracing


def request_revision(state: MessagesState):
    return {"messages": [HumanMessage(content="방금 답변에 아주 짧은 예를 하나 덧붙여 주세요.")]}


@course_tracing()
def main():
    model = build_model()
    instruction = SystemMessage(content=(
        "LangGraph Python 강사입니다. 상태는 노드가 읽고 갱신하는 공유 데이터입니다. "
        "이 정의를 바탕으로 한국어로 간결히 설명하세요."
    ))

    def respond(state: MessagesState):
        reply = model.invoke([instruction, *state["messages"]])
        return {"messages": [reply]}

    builder = StateGraph(MessagesState)
    builder.add_node("draft", respond)
    builder.add_node("request_revision", request_revision)
    builder.add_node("revise", respond)
    builder.add_edge(START, "draft")
    builder.add_edge("draft", "request_revision")
    builder.add_edge("request_revision", "revise")
    builder.add_edge("revise", END)

    graph = builder.compile()
    result = graph.invoke({"messages": [HumanMessage(content="LangGraph 상태의 역할을 알려 주세요.")]})
    for message in result["messages"]:
        print(f"[{message.type}] {message.text}")
    print("메시지 수:", len(result["messages"]))


if __name__ == "__main__":
    main()
