# langGraph : LLM 흐름을 그래프구조(State, Node, Edge) 정의
# State(상태) : 그래프전체를 순환하면서 노드간에 공유되는 데이터 스키마 - pydantic
# Node : 특정 작업단위  state를 인자로 받아 로직을 수행한뒤 변경할 상태값을 딕셔너리 형태로 반환
# Edges : 노드간의 실행순서를 정함
    # 일반엣지(add_edge) : START 노드에서 첫 노드로 이동, 노드 A에서 B로 단방향 이동
    # 조건부엣지(add_contiditional_edge) : 특정 노드의 결과값이나 LLM판단여부에 따라서 
        # 다음 노드로 분기
# Checkpointer & ThreadID: 상태의 영속성담당.. 각 실행 스탭마다 상태 스냅샷을 저장해서 
    # 멀티턴 대화 유지나 장애 발생시 복구 가능

# 기본 그래프구조
from typing_extensions import TypedDict
from langgraph.graph import StateGraph, START,END

#1. State 정의 : 노드간 주고받는 데이터 규격
class SimpleState(TypedDict):
    text: str
    step_count : int

#2. 노드 함수 정의 : 상태를 받아 업ㄷ이트할 필드 반환
def step_one(state: SimpleState):
    print("--- 1단계 ---")
    return {
        'text':state["text"] + " ->1단계 완료",
        'step_count': state['step_count'] + 1
    }

def step_two(state: SimpleState):
    print("--- 2단계 ---")
    return {
        'text':state["text"] + " ->2단계 완료",
        'step_count': state['step_count'] + 1
    }

# 3 그래프 빌더 생성 및 노드/엣지 연결
builder = StateGraph(SimpleState)
builder.add_node('step_one',step_one)
builder.add_node('step_two',step_two)

builder.add_edge(START,"step_one")
builder.add_edge("step_one","step_two")
builder.add_edge("step_two",END)

# 4.빌더 컴파일 및 실행
graph =  builder.compile()
initial_input = {"text":"시작", "step_count":0}
result = graph.invoke(initial_input)

print(result)