import os
import re
import psycopg
from dotenv import load_dotenv

load_dotenv(".env", override=True)
PG_URI = os.getenv("PG_PSYCOPG_URI")


def run_explain(conn: psycopg.Connection, vec_str: str, use_index: bool) -> tuple[list[str], float]:
    """인덱스 사용 여부에 따라 EXPLAIN (ANALYZE, BUFFERS)를 실행하고 (계획 줄 목록, Execution Time ms) 반환"""
    with conn.transaction():
        if use_index:
            conn.execute("SET LOCAL hnsw.ef_search = 40;")
            conn.execute("SET LOCAL enable_seqscan = off;")
        else:
            conn.execute("SET LOCAL enable_indexscan = off;")
            conn.execute("SET LOCAL enable_bitmapscan = off;")
            conn.execute("SET LOCAL enable_indexonlyscan = off;")

        rows = conn.execute(
            """
            EXPLAIN (ANALYZE, BUFFERS)
            SELECT variety, points
            FROM wine_reviews_vec
            ORDER BY embedding <=> %s::vector
            LIMIT 3;
            """,
            (vec_str,),
        ).fetchall()

    plan_lines = [row[0] for row in rows]
    exec_ms = 0.0
    for line in plan_lines:
        match = re.search(r"Execution Time:\s*([\d.]+)\s*ms", line)
        if match:
            exec_ms = float(match.group(1))
            break
    return plan_lines, exec_ms


def main() -> None:
    with psycopg.connect(PG_URI, autocommit=True) as conn:
        # 1. HNSW 인덱스 생성
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_wine_reviews_vec_hnsw
            ON wine_reviews_vec
            USING hnsw (embedding vector_cosine_ops)
            WITH (m = 16, ef_construction = 64);
            """
        )
        print("HNSW 인덱스 생성 완료")

        # 2. 샘플 쿼리 벡터 1건 추출 (오타 수정: wine_reviews_vec)
        sample = conn.execute("SELECT embedding FROM wine_reviews_vec LIMIT 1;").fetchone()
        vec_str = str(sample[0])

        # 3. 캐시 워밍업 (첫 실행 디스크 I/O 편차 최소화)
        run_explain(conn, vec_str, use_index=False)

        # 4. 인덱스 미사용 (Seq Scan) vs 인덱스 사용 (HNSW Index Scan) 비교
        seq_plan, seq_ms = run_explain(conn, vec_str, use_index=False)
        idx_plan, idx_ms = run_explain(conn, vec_str, use_index=True)

        print("\n========== [1] 인덱스 미사용 (Seq Scan) ==========")
        for line in seq_plan:
            print(" ", line)

        print("\n========== [2] HNSW 인덱스 사용 (Index Scan) ==========")
        for line in idx_plan:
            print(" ", line)

        # 5. 요약 비교 출력
        ratio = (seq_ms / idx_ms) if idx_ms > 0 else 0.0
        print("\n========== 실행 시간 비교 요약 ==========")
        print(f"  Seq Scan  (인덱스 X): {seq_ms:.3f} ms")
        print(f"  HNSW Scan (인덱스 O): {idx_ms:.3f} ms")
        print(f"  속도 차이           : HNSW가 약 {ratio:.2f}배 빠름")


if __name__ == "__main__":
    main()