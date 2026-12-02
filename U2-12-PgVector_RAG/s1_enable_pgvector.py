import os
from pathlib import Path
import psycopg
from dotenv import load_dotenv
from pgvector.psycopg import register_vector

load_dotenv(Path(__file__).with_name(".env"), override=True)
PG_PSYCOPG_URI = os.getenv("PG_PSYCOPG_URI")


def main() -> None:
    if not PG_PSYCOPG_URI:
        raise ValueError(".env 파일에 PG_PSYCOPG_URI가 설정되어 있지 않습니다.")

    with psycopg.connect(PG_PSYCOPG_URI, autocommit=True) as conn:
        # 1. pgvector 확장 활성화 및 버전 확인
        conn.execute("CREATE EXTENSION IF NOT EXISTS vector;")
        register_vector(conn)

        pg_ver = conn.execute("SELECT version();").fetchone()[0]
        ext_ver = conn.execute(
            "SELECT extversion FROM pg_extension WHERE extname = 'vector';"
        ).fetchone()[0]
        print(f"PostgreSQL: {pg_ver.split(',')[0]}")
        print(f"pgvector  : v{ext_ver}")

        # 2. 임시 테이블로 3차원 벡터 거리 연산자 테스트
        conn.execute("DROP TABLE IF EXISTS demo_vectors;")
        conn.execute(
            """
            CREATE TABLE demo_vectors (
                id SERIAL PRIMARY KEY,
                label TEXT NOT NULL,
                embedding vector(3) NOT NULL
            );
            """
        )

        samples = [
            ("레드 와인", [0.9, 0.1, 0.0]),
            ("화이트 와인", [0.7, 0.3, 0.1]),
            ("에스프레소", [0.0, 0.1, 0.9]),
        ]
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO demo_vectors (label, embedding) VALUES (%s, %s);",
                samples,
            )

        query_vec = [0.85, 0.15, 0.0]
        rows = conn.execute(
            """
            SELECT
                label,
                round((embedding <=> %s::vector)::numeric, 4) AS cosine_dist,
                round((1 - (embedding <=> %s::vector))::numeric, 4) AS cosine_sim,
                round((embedding <-> %s::vector)::numeric, 4) AS l2_dist
            FROM demo_vectors
            ORDER BY embedding <=> %s::vector
            LIMIT 3;
            """,
            (query_vec, query_vec, query_vec, query_vec),
        ).fetchall()

        print("\n[코사인 거리 기준 유사도 검색 결과]")
        for label, cos_dist, cos_sim, l2_dist in rows:
            print(f"  - {label:8s} | cosine_dist={cos_dist} | cosine_sim={cos_sim} | l2_dist={l2_dist}")


if __name__ == "__main__":
    main()
