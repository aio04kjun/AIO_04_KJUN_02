from typing import NotRequired, TypedDict

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph

from course_settings import build_model, course_tracing


class State(TypedDict):
    question: str
    answer: NotRequired[str]


def normalize(state: State) -> dict[str, str]:
    return {"question": " ".join(state["question"].split())}


@course_tracing()
def main():
    model = build_model()

    def answer_question(state: State) -> dict[str, str]:
        reply = model.invoke([
            SystemMessage(content=(
                "StateGraph는 상태 스키마, 노드, 실행 순서를 정의하는 LangGraph 빌더입니다. "
                "이 설명을 바탕으로 한국어 한 문장으로 답하세요."
            )),
            HumanMessage(content=state["question"]),
        ])
        return {"answer": reply.text}

    builder = StateGraph(State)
    builder.add_node("normalize", normalize)
    builder.add_node("answer_question", answer_question)
    builder.add_edge(START, "normalize")
    builder.add_edge("normalize", "answer_question")
    builder.add_edge("answer_question", END)

    graph = builder.compile()
    result = graph.invoke({"question": "  StateGraph는   어떤 역할을 하나요?  "})
    print("정리한 질문:", repr(result["question"]),  result["question"])
    print("답변:", result["answer"])


if __name__ == "__main__":
    main()
