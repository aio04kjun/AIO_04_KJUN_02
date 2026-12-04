import sys

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.tools import tool

from course_settings import build_model, course_tracing
from lesson_06_tool_loop import build_agent, lookup_course_faq


@tool
def lookup_assignment() -> str:
    """LangGraph 과제의 제출 마감과 제출 위치를 확인합니다."""
    return "과제 마감은 금요일 18:00이며, 수업 게시판의 과제함에 제출합니다."


CASES = (
    ("일정", "다음 수업은 몇 시에 시작하나요?", "lookup_course_faq", "목요일"),
    ("자료", "실습 파일을 어디에서 내려받나요?", "lookup_course_faq", "자료실"),
    ("과제", "LangGraph 과제는 언제 어디에 제출해요?", "lookup_assignment", "과제함"),
    ("범위 밖", "오늘 서울의 날씨는 어때요?", None, None),
    ("공백", "   ", None, "질문을 입력"),
)


def check_cases(graph):
    for label, question, expected_tool, expected_phrase in CASES:
        result = graph.invoke({"messages": [HumanMessage(content=question)]})
        messages = result["messages"]
        tool_names = [message.name for message in messages if isinstance(message, ToolMessage)]
        answer = messages[-1]
        expected_tools = [expected_tool] if expected_tool else []
        if tool_names != expected_tools or result["tool_rounds"] != len(expected_tools):
            raise AssertionError(f"{label}: 기대 도구 {expected_tools}, 실제 도구 {tool_names}")
        if not isinstance(answer, AIMessage) or not answer.text.strip() or answer.tool_calls:
            raise AssertionError(f"{label}: 최종 답변 메시지가 비어 있거나 도구 요청입니다.")
        if expected_phrase and expected_phrase not in answer.text:
            raise AssertionError(f"{label}: 답변에서 {expected_phrase!r}을 찾을 수 없습니다. {answer.text}")
        print(f"통과 [{label}] 라운드 {result['tool_rounds']} · {answer.text}")


@course_tracing()
def main():
    graph = build_agent(build_model(), [lookup_course_faq, lookup_assignment], max_tool_rounds=1)
    if sys.argv[1:] == ["--check"]:
        check_cases(graph)
        return

    question = sys.argv[1] if len(sys.argv) > 1 else CASES[2][1]
    result = graph.invoke({"messages": [HumanMessage(content=question)]})
    print("도구 실행 횟수:", result["tool_rounds"])
    print("답변:", result["messages"][-1].text)


if __name__ == "__main__":
    main()
