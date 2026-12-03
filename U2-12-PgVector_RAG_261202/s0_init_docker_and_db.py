# '''
# docker rm -f campus-pgvector

# docker run -d ^
#   --name campus-pgvector  ^
#   -e POSTGRES_USER=postgres ^
#   -e POSTGRES_PASSWORD=postgres ^
#   -e POSTGRES_DB=ai_longterm_db ^
#   -p 5432:5432 ^
#   pgvector/pgvector:pg16

# pip install -U python-dotenv datasets pydantic "psycopg[binary,pool]" pgvector langchain langchain-core langchain-openai langchain-postgres langchain-text-splitters langsmith  

# 컨터이너 정상 실행 및 vector 확장 확인

# docker ps --filter "name=campus-pgvector"
# docker exec -it campus-pgvector psql -U postgres -d ai_longterm_db -c "CREATE EXTENSION IF NOT EXISTS vector;" -c "\dx"

# '''



import os
from pathlib import Path
from urllib.parse import urlparse, urlunparse
import psycopg
from dotenv import load_dotenv

load_dotenv(Path(__file__).with_name(".env"), override=True)
# load_dotenv(".env", override=True)

PG_URI = os.getenv("PG_PSYCOPG_URI")

def ensure_database_and_extension() -> None:
    parsed = urlparse(PG_URI)
    target_db = parsed.path.lstrip("/") or "ai_longterm_db"

    # 1. 기본 관리용 db에 접속해서 대상 db가 존재하는 확인
    admin_uri = urlunparse(parsed._replace(path="/postgres"))
    with psycopg.connect(admin_uri, autocommit=True) as admin_conn:
        exists = admin_conn.execute( "select 1 from pg_database where datname = %s;",(target_db, ), ).fetchone()
        if not exists:
            safe_db_ident = target_db.replace('"','""')
            admin_conn.execute(f'create database "{safe_db_ident}";')
            print(f'데이터 베이스 신규 생성 완료 {target_db}')
        else:
            print(f'데이터 베이스 가 존재합니다. {target_db}')

    # 2. 대상 db에 접속해 pgvector 확장 활성화
    with psycopg.connect(PG_URI,autocommit=True) as target_conn:
        target_conn.execute("CREATE EXTENSION IF NOT EXISTS vector;")
        ext = target_conn.execute("SELECT extname, extversion FROM pg_extension WHERE extname = 'vector';"
                                  ).fetchone()
        info = target_conn.execute("SELECT current_database(), inet_server_port();").fetchone()
        print(f'현재 접속 db={info[0]} 포트={info[1]} pgvector 확장={ext}')
if __name__=="__main__":
    ensure_database_and_extension()    