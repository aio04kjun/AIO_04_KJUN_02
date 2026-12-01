# 체크포인터 기반 멀티턴 대화 메모리
# 대화 내용이나 사용자 정보를 기억하도록 InMemorySaver 체크포인터와 thread_id를 적용

from typing import Dict, Any
from langgraph.graph import StateGraph, START, END
from langgraph.checkpoint.memory import  InMemorySaver
from pydantic import BaseModel, Field

# 1. 상태 정의(사용자 입력, 이름, 최종답변)
class MemoryBotState(BaseModel):
    user_message:str = Field(default="", description="사용자 입력")
    user_name : str = Field(default="", description="기억된 사용자 이름")
    response:str =Field(default="", description="봇 응답")

# 2. 메세지 처리 노드(이름 기억 로직)
def process_message(state:MemoryBotState)->Dict[str,Any]:
    msg = state.user_message
    name = state.user_name
    # 간단한 이름 추출 규칙
    if "이름은 " in msg and "야" in msg:
        extracted = msg.split("이름은 ")[1].split("야")[0].strip()
        name = extracted
        bot_res = f"반가워요, {name}님! 이름을 기억했습니다."
    elif "내 이름이 뭐지?" in msg or "내 이름을 알아?" in msg:
        if name:
            bot_res = f"당신의 이름은 {name}입니다."
        else:
            bot_res = "아직 이름을 알려주시 않았어요"
    else:
        bot_res = f"{msg}라고 말씀하셨군요!"
    return{
        "user_name" : name,
        "response":bot_res
    }

# 3. 그래프 생성 및 체크포인터 연결
checkpointer = InMemorySaver()
workflow = StateGraph(MemoryBotState)
workflow.add_node("process_message",process_message)

workflow.add_edge(START,"process_message")
workflow.add_edge("process_message",END)

graph = workflow.compile(checkpointer=checkpointer)

# 4 thread_id를 사용한 대화 실행
thread_config = {"configurable" : {"thread_id":"user_session_01"}}
# 첫번째 대화 : 이름 전달
res1 = graph.invoke({"user_message" : "내 이름은 홍길동이야"},thread_config  )
print("응답1:",res1["response"])
print("현재저장된 이름:",res1["user_name"])

# 두번째 대화 : 기억 확인
res2 = graph.invoke({"user_message" : "내 이름이 뭐지?"},thread_config  )
print("응답2:",res2["response"])