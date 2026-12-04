import json
import os
from pathlib import Path
import psycopg
from dotenv import load_dotenv
from langchain_openai import OpenAIEmbeddings
from pgvector.psycopg import register_vector
from s1_hybrid_schema_and_indexes import TABLE_NAME

load_dotenv(Path(__file__).with_name(".env"), override=True)

PG_PSYCOPG_URI = os.getenv("PG_PSYCOPG_URI")
EMBED_MODEL = os.getenv("OPENAI_EMBEDDING_MODEL", "text-embedding-3-small")
GOLD_PATH = Path(__file__).with_name("korquad_eval_gold.json")


def hybrid_search_rrf(
    query: str,
    top_k: int = 3,
    candidate_k: int = 20,
    rrf_k: int = 60,
    w_vec: float = 0.6,
    w_kw: float = 0.4,
    title_filter: str | None = None,
    show_explain: bool = False,
) -> list[dict]:
    """단일 PostgreSQL CTE 쿼리로 벡터 + 키워드 검색을 가중 RRF로 결합합니다."""
    embeddings = OpenAIEmbeddings(model=EMBED_MODEL)
    q_vec = embeddings.embed_query(query)

    core_sql = f"""
    WITH vector_candidates AS (
        SELECT
            id,
            title,
            content,
            ROW_NUMBER() OVER (ORDER BY embedding <=> %s::vector) AS v_rank
        FROM {TABLE_NAME}
        WHERE (%s::text IS NULL OR title = %s::text)
        ORDER BY embedding <=> %s::vector
        LIMIT %s
    ),
    keyword_candidates AS (
        SELECT
            id,
            title,
            content,
            ROW_NUMBER() OVER (
                ORDER BY
                    (
                        word_similarity(%s, title || ' ' || content) * 0.7
                        + ts_rank(tsv_content, plainto_tsquery('simple', %s)) * 0.3
                    ) DESC
            ) AS k_rank
        FROM {TABLE_NAME}
        WHERE (%s::text IS NULL OR title = %s::text)
          AND (
              word_similarity(%s, title || ' ' || content) > 0.12
              OR tsv_content @@ plainto_tsquery('simple', %s)
          )
        LIMIT %s
    )
    SELECT
        COALESCE(v.id, k.id) AS doc_id,
        COALESCE(v.title, k.title) AS title,
        COALESCE(v.content, k.content) AS content,
        v.v_rank,
        k.k_rank,
        (
            COALESCE(%s::double precision / (%s + v.v_rank), 0.0)
            + COALESCE(%s::double precision / (%s + k.k_rank), 0.0)
        ) AS rrf_score
    FROM vector_candidates v
    FULL OUTER JOIN keyword_candidates k ON v.id = k.id
    ORDER BY rrf_score DESC
    LIMIT %s;
    """

    params = (
        q_vec,
        title_filter,
        title_filter,
        q_vec,
        candidate_k,
        query,
        query,
        title_filter,
        title_filter,
        query,
        query,
        candidate_k,
        w_vec,
        rrf_k,
        w_kw,
        rrf_k,
        top_k,
    )

    with psycopg.connect(PG_PSYCOPG_URI, autocommit=True) as conn:
        register_vector(conn)
        with conn.transaction():
            conn.execute("SET LOCAL hnsw.ef_search = 64;")
            conn.execute("SET LOCAL hnsw.iterative_scan = relaxed_order;")

            if show_explain:
                plan_rows = conn.execute(f"EXPLAIN (ANALYZE, BUFFERS)\n{core_sql}", params).fetchall()
                print("\n[하이브리드 RRF 실행계획]")
                for line in plan_rows:
                    print(" ", line[0])

            rows = conn.execute(core_sql, params).fetchall()

    return [
        {
            "id": r[0],
            "title": r[1],
            "content": r[2],
            "vector_rank": r[3],
            "keyword_rank": r[4],
            "rrf_score": float(r[5]),
        }
        for r in rows
    ]


def main() -> None:
    gold = json.loads(GOLD_PATH.read_text(encoding="utf-8"))
    sample = gold[0]
    results = hybrid_search_rrf(
        query=sample["user_input"],
        top_k=3,
        w_vec=0.6,
        w_kw=0.4,
        show_explain=True,
    )

    print(f"\n[질의] {sample['user_input']} (정답 출처: {sample['title']})")
    for i, item in enumerate(results, 1):
        print(
            f"  {i}. RRF={item['rrf_score']:.5f} "
            f"(v_rank={item['vector_rank']}, k_rank={item['keyword_rank']}) "
            f"| {item['title']} | {item['content'][:60]}..."
        )


if __name__ == "__main__":
    main()