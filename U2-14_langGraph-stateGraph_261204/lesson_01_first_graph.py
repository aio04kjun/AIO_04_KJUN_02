from typing import NotRequired, TypedDict

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph

from course_settings import build_model, course_tracing


class State(TypedDict):
    question: str
    answer: NotRequired[str]


@course_tracing()
def main():
    model = build_model()

    def answer_question(state: State) -> dict[str, str]:
        reply = model.invoke([
            SystemMessage(content="Python 입문 강사입니다. 한국어 한 문장으로 답하세요."),
            HumanMessage(content=state["question"]),
        ])
        return {"answer": reply.text}

    builder = StateGraph(State)
    builder.add_node("answer_question", answer_question)
    builder.add_edge(START, "answer_question")
    builder.add_edge("answer_question", END)

    graph = builder.compile()
    result = graph.invoke({"question": "Python의 리스트는 무엇인가요?"})
    print("질문:", result["question"])
    print("답변:", result["answer"])


if __name__ == "__main__":
    main()
