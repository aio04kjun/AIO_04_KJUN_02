import os
import re
from pathlib import Path
import psycopg
from dotenv import load_dotenv

load_dotenv(Path(__file__).with_name(".env"), override=True)
PG_PSYCOPG_URI = os.getenv("PG_PSYCOPG_URI")


def run_explain(
    conn: psycopg.Connection, vec_str: str, use_index: bool
) -> tuple[list[str], float]:
    """인덱스 사용 여부에 따라 EXPLAIN (ANALYZE, BUFFERS) 실행계획과 소요 시간(ms)을 반환합니다."""
    with conn.transaction():
        if use_index:
            conn.execute("SET LOCAL hnsw.ef_search = 40;")
            conn.execute("SET LOCAL hnsw.iterative_scan = relaxed_order;")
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
    if not PG_PSYCOPG_URI:
        raise ValueError(".env 파일에 PG_PSYCOPG_URI가 필요합니다.")

    with psycopg.connect(PG_PSYCOPG_URI, autocommit=True) as conn:
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_wine_reviews_vec_hnsw
            ON wine_reviews_vec
            USING hnsw (embedding vector_cosine_ops)
            WITH (m = 16, ef_construction = 64);
            """
        )
        print("HNSW 인덱스(idx_wine_reviews_vec_hnsw) 생성/확인 완료")

        sample = conn.execute("SELECT embedding FROM wine_reviews_vec LIMIT 1;").fetchone()
        if sample is None:
            raise RuntimeError("wine_reviews_vec 테이블이 비어 있습니다. 2차시 스크립트를 먼저 실행하세요.")
        vec_str = str(sample[0])

        # 캐시 워밍업
        run_explain(conn, vec_str, use_index=False)

        seq_plan, seq_ms = run_explain(conn, vec_str, use_index=False)
        idx_plan, idx_ms = run_explain(conn, vec_str, use_index=True)

        print("\n========== [1] 인덱스 미사용 (Seq Scan) ==========")
        for line in seq_plan:
            print(" ", line)

        print("\n========== [2] HNSW 인덱스 사용 (Index Scan) ==========")
        for line in idx_plan:
            print(" ", line)

        print("\n========== 실행 시간 비교 요약 ==========")
        print(f"  Seq Scan  (인덱스 X): {seq_ms:.3f} ms")
        print(f"  HNSW Scan (인덱스 O): {idx_ms:.3f} ms")
        if idx_ms > 0:
            print(f"  비교 배수           : Seq/HNSW = {seq_ms / idx_ms:.2f}배")
        print("  (참고: 50행 수준의 소규모 테이블에서는 Seq Scan이 더 빠를 수 있으며, 수만 행 이상에서 HNSW가 역전합니다.)")


if __name__ == "__main__":
    main()