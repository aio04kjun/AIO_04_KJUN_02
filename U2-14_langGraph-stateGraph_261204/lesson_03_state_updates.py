from typing import NotRequired, TypedDict

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph

from course_settings import build_model, course_tracing


class State(TypedDict):
    question: str
    clean_question: NotRequired[str]
    answer: NotRequired[str]
    status: NotRequired[str]


def normalize(state: State) -> dict[str, str]:
    return {"clean_question": " ".join(state["question"].split()), "status": "ready"}


@course_tracing()
def main():
    model = build_model()

    def answer_question(state: State) -> dict[str, str]:
        reply = model.invoke([
            SystemMessage(content=(
                "LangGraph의 노드는 상태를 읽고 갱신하는 작업이고 엣지는 다음 노드의 실행 흐름입니다. "
                "이 설명을 바탕으로 한국어 한 문장으로 답하세요."
            )),
            HumanMessage(content=state["clean_question"]),
        ])
        return {"answer": reply.text, "status": "answered"}

    builder = StateGraph(State)
    builder.add_node("normalize", normalize)
    builder.add_node("answer_question", answer_question)
    builder.add_edge(START, "normalize")
    builder.add_edge("normalize", "answer_question")
    builder.add_edge("answer_question", END)

    graph = builder.compile()
    result = graph.invoke({"question": "  Node와   Edge의 차이는 무엇인가요?  "})
    for key, value in result.items():
        print(f"{key} = {value!r}")


if __name__ == "__main__":
    main()
