# PostgresChatMessageHistory
    # session_id 는 반드시 유효한 UUID문자열 또는 uuid5로 생성되어야 함
    # add_user_message() 등 호출하면 즉시 insert 해서 history.message 프로퍼티를조회하면
    # DB에서 시간순으로 select 해서 basemessage에 복원

import os
import uuid
import psycopg
from dotenv import load_dotenv
from langchain_postgres import PostgresChatMessageHistory
from s1_postgres_chema_setup import init_database_tables

load_dotenv('.env',override=True)
POSTGRES_URI = os.getenv('POSTGRES_URI')

def make_session_uuid(raw_session_key:str)->str:
    '''임의의 세션 키 문자열을 PostgresChatMessageHistory가 요구하는 uuid 문자열로 반환'''
    return str(uuid.uuid5(uuid.NAMESPACE_DNS,raw_session_key))

def test_persistent_history()->None:
    init_database_tables()
    session_uuid = make_session_uuid('campus-user01-sessionA')
    #1 단계 첫번째 연결에서 대화 저장
    with psycopg.connect(POSTGRES_URI) as conn_1:
        history_1 = PostgresChatMessageHistory(
            'chat_message_store',
            session_uuid,
            sync_connection=conn_1
        )
        history_1.clear() # 초기화
        history_1.add_user_message('안녕 나는 해산물 파스타를 좋아하고 갑각류 알러지가 없어')
        history_1.add_ai_message("반가워 해산물 파스타와 어울리는 화이트 와인이나 메뉴를 추천해 줄수 있어요")
        print(f'[1단계 저장 완료] session_uuid = {session_uuid}')
    # 2단계 연결을 완전히 끊고 새 커넥션으로 복원 조회(프로세스 재시작 시뮬레이션)
    with psycopg.connect(POSTGRES_URI) as conn_2:
        history_2 = PostgresChatMessageHistory(
            'chat_message_store',
            session_uuid,
            sync_connection=conn_2,
        )
        restore_messages = history_2.messages
        print(f'[2단계 DB 복원 결과] 총 {len(restore_messages)}건 로드')
        for idx, msg in enumerate(restore_messages,start=1):
            print(f"  {idx}. {msg.type} {msg.content}")
if __name__ == '__main__':
    test_persistent_history()