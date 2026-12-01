# docker run -d  --name campus-postgres-memory  -e POSTGRES_USER=postgres  -e POSTGRES_PASSWORD=postgres  -e POSTGRES_DB=ai_memory_db  -p 5432:5432   postgres:16
# pip install -U python-dotenv pydantic "psycopg[binary,pool]" langchain langchain-core langchain-openai langchain-postgres langgraph langgraph-checkpoint-postgres langsmith
# 세션메모리 : 3계층 구조
    # 세션 메타데이터 계층 : 어떤 사용자가 언제 세션을 생성했고 누적요약과 상태를 관리
    # 대화 메세지 계층 : Humanmessage Aimessage Toolmessage 를 시간순으로 영구 적재
    # 에이전트 상태 체크포인트 계층 : 다중 턴 도구 호출도중에 상태 스냅샷 저장해 중단 지점부터 재개

import os
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from langchain_postgres import PostgresChatMessageHistory

load_dotenv(Path(__file__).with_name('.env'))
POSTGRES_URI = os.getenv('POSTGRES_URI')

def init_database_tables() -> None:
    if not POSTGRES_URI:
        raise SystemExit('실습 폴더의 .env에 POSTGRES_URI를 설정하세요.')

    with psycopg.connect(POSTGRES_URI, autocommit=True) as conn:
        conn.execute('SELECT 1')
        # 1 대화 이력 테이블 생성
        PostgresChatMessageHistory.create_tables(conn,'chat_message_store')

        # 2.세션 메타데이터 및 누적 요약 관리 테이블
        with conn.cursor() as cur:
            cur.execute(
            """
                create table if not exists chat_sessions(
                    session_id varchar(128) primary key,
                    user_id varchar(128) not null,
                    title varchar(255) default '새 대화',
                    running_summary text default '',
                    created_at timestamptz default now(),
                    updated_at timestamptz default now()
                );
            """
            )
            cur.execute(
            """
                create index if not exists idx_chat_sessions_user_id
                on chat_sessions(user_id);
            """
            )
            # 3 운영 감사 및 도구 호출 이력 테이블
            cur.execute(
            """
                create table if not exists session_audit_logs(
                    log_id bigserial primary key,
                    session_id varchar(128) not null,
                    user_id varchar(128) not null,
                    event_type varchar(64) not null,
                    created_at timestamptz default now()
                );
            """
            )
    print('PostgreSQL 테이블 초기화 완료')

if __name__ == "__main__":
    init_database_tables()

# 컨테이너 확인
# docker desktop container 에서    ... 누르고 터미널 접속
# psql -U postgres -d ai_memory_db  -> postgresSQL에 접속

# 명령어	설명
# \l	전체 데이터베이스 목록
# \c ai_memory_db	데이터베이스 선택
# \dt	현재 스키마의 테이블 목록
# \dt *.*	모든 스키마의 테이블 목록
# \d	데이터베이스 객체 목록
# \d 테이블명	테이블 구조 및 컬럼 확인
# \du	사용자 및 권한 확인
# \dn	스키마 목록 확인
# \conninfo	현재 접속 정보 확인
# \x	데이터 세로 출력 모드 전환
# \q	PostgreSQL 접속 종료