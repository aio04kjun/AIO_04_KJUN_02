import sys
from typing import Literal, NotRequired, TypedDict

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel

from course_settings import build_model, course_tracing

Topic = Literal["schedule", "materials", "other"]
Route = Literal["schedule", "materials", "other", "empty"]
FAQ = {
    "schedule": "다음 수업은 목요일 오후 2시에 시작합니다.",
    "materials": "실습 자료는 수업 게시판의 자료실에서 내려받을 수 있습니다.",
}


class Classification(BaseModel):
    topic: Topic


class State(TypedDict):
    question: str
    topic: NotRequired[Route]
    answer: NotRequired[str]


def choose_route(state: State) -> Route:
    return state["topic"]


def show_faq(state: State) -> dict[str, str]:
    return {"answer": FAQ[state["topic"]]}


def ask_again(state: State) -> dict[str, str]:
    return {"answer": "수업 일정이나 실습 자료에 대해 질문해 주세요."}


@course_tracing()
def main():
    model = build_model()
    classifier = model.with_structured_output(Classification, method="json_schema", strict=True)

    def classify(state: State) -> dict[str, Route]:
        question = state["question"].strip()
        if not question:
            return {"topic": "empty"}

        result = classifier.invoke([
            SystemMessage(content="수업 시간·날짜는 schedule, 수업 자료는 materials, 그 외는 other로 분류하세요."),
            HumanMessage(content=question),
        ])
        return {"topic": result.topic}

    builder = StateGraph(State)
    builder.add_node("classify", classify)
    builder.add_node("show_faq", show_faq)
    builder.add_node("ask_again", ask_again)
    builder.add_edge(START, "classify")
    builder.add_conditional_edges("classify", choose_route, {
        "schedule": "show_faq",
        "materials": "show_faq",
        "other": "ask_again",
        "empty": "ask_again",
    })
    builder.add_edge("show_faq", END)
    builder.add_edge("ask_again", END)

    graph = builder.compile()
    question = sys.argv[1] if len(sys.argv) > 1 else "다음 수업 몇 시에 시작하나요?"
    result = graph.invoke({"question": question})
    print("분류:", result["topic"])
    print("답변:", result["answer"])


if __name__ == "__main__":
    main()
