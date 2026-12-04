import sys

from langchain_core.messages import HumanMessage, ToolMessage

from course_settings import build_model, course_tracing
from lesson_06_tool_loop import build_agent, lookup_course_faq


@course_tracing()
def main():
    graph = build_agent(build_model(), [lookup_course_faq])
    if sys.argv[1:] == ["--diagram"]:
        print(graph.get_graph().draw_mermaid())
        return

    question = sys.argv[1] if len(sys.argv) > 1 else "실습 자료는 어디서 받나요?"
    inputs = {"messages": [HumanMessage(content=question)]}

    for part in graph.stream(inputs, stream_mode="updates", version="v2"):
        for node_name, update in part["data"].items():
            print("실행 노드:", node_name)
            if "tool_rounds" in update:
                print("  도구 요청 라운드:", update["tool_rounds"])
            for message in update.get("messages", []):
                if isinstance(message, ToolMessage):
                    print(f"  도구 결과 [{message.name}]: {message.text}")
                elif message.tool_calls:
                    print("  도구 요청:", [call["name"] for call in message.tool_calls])
                else:
                    print("  답변:", message.text)


if __name__ == "__main__":
    main()
