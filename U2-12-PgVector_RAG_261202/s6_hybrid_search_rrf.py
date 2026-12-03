# 하이브이드 검색 (벡터 + 한국어 키워드) & RRF 순위
# 벡터검색의 한계 : 고유명사, 제품코드, 전문용어(법률용어), 한국어 복합어
# RRF : 서로 스케일이 다른 벡터 검색순위와 키워드 검색순위를 결합 점수가 상위권이
# (1/60+벡터 검색 순위) + (1/60+키워드 검색순위)
#  TIP : 대용량 한국어 키워드 검색 PostgreSQL 확장 pg_bigm(바익그램 인덱스) 또는 ParadeDB, pg_search

import os
from pathlib import Path
import psycopg
from dotenv import load_dotenv
from langchain_openai import OpenAIEmbeddings
from pgvector.psycopg import register_vector

load_dotenv(Path(__file__).with_name(".env"), override=True)

PG_PSYCOPG_URI = os.getenv("PG_PSYCOPG_URI")
EMBED_MODEL = os.getenv("OPENAI_EMBEDDING_MODEL", "text-embedding-3-small")
KB_TABLE_NAME = "korquad_longterm_kb_v2"


def hybrid_search_rrf(
    query: str,
    keyword: str,
    top_k: int = 3,
    rrf_k: int = 60,
    title_filter: str | None = None,
) -> list[dict]:
    """pgvector 코사인 검색과 한국어 키워드 검색을 단일 SQL CTE + RRF로 결합합니다."""
    embeddings = OpenAIEmbeddings(model=EMBED_MODEL)
    query_vec = embeddings.embed_query(query)

    sql = f"""
    WITH vector_rank AS (
        SELECT
            langchain_id,
            title,
            content,
            ROW_NUMBER() OVER (ORDER BY embedding <=> %s::vector) AS v_rank
        FROM {KB_TABLE_NAME}
        WHERE (%s::text IS NULL OR title = %s::text)
        ORDER BY embedding <=> %s::vector
        LIMIT 20
    ),
    keyword_rank AS (
        SELECT
            langchain_id,
            title,
            content,
            ROW_NUMBER() OVER (
                ORDER BY
                    CASE WHEN content ILIKE %s THEN 0 ELSE 1 END,
                    ts_rank(to_tsvector('simple', content), plainto_tsquery('simple', %s)) DESC
            ) AS k_rank
        FROM {KB_TABLE_NAME}
        WHERE (%s::text IS NULL OR title = %s::text)
          AND (content ILIKE %s OR to_tsvector('simple', content) @@ plainto_tsquery('simple', %s))
        LIMIT 20
    )
    SELECT
        COALESCE(v.langchain_id, k.langchain_id) AS doc_id,
        COALESCE(v.title, k.title) AS title,
        COALESCE(v.content, k.content) AS content,
        v.v_rank,
        k.k_rank,
        COALESCE(1.0 / (%s + v.v_rank), 0.0) + COALESCE(1.0 / (%s + k.k_rank), 0.0) AS rrf_score
    FROM vector_rank v
    FULL OUTER JOIN keyword_rank k ON v.langchain_id = k.langchain_id
    ORDER BY rrf_score DESC
    LIMIT %s;
    """

    like_pattern = f"%{keyword}%"
    params = (
        query_vec,
        title_filter,
        title_filter,
        query_vec,
        like_pattern,
        keyword,
        title_filter,
        title_filter,
        like_pattern,
        keyword,
        rrf_k,
        rrf_k,
        top_k,
    )

    with psycopg.connect(PG_PSYCOPG_URI, autocommit=True) as conn:
        register_vector(conn)
        rows = conn.execute(sql, params).fetchall()

    return [
        {
            "doc_id": str(row[0]),
            "title": row[1],
            "content": row[2],
            "vector_rank": row[3],
            "keyword_rank": row[4],
            "rrf_score": float(row[5]),
        }
        for row in rows
    ]


def main() -> None:
    with psycopg.connect(PG_PSYCOPG_URI, autocommit=True) as conn:
        sample = conn.execute(
            f"SELECT title, content FROM {KB_TABLE_NAME} LIMIT 1;"
        ).fetchone()
    if sample is None:
        raise RuntimeError(f"'{KB_TABLE_NAME}' 테이블이 비어 있습니다. 5차시를 먼저 실행하세요.")

    sample_title, sample_content = sample
    # 본문 앞 어절 중 하나를 핵심 키워드로 추출해 하이브리드 테스트
    words = [w for w in sample_content.split() if len(w) >= 2]
    keyword = words[0] if words else sample_title
    query = f"{sample_title}에 대해 설명해줘"

    results = hybrid_search_rrf(query=query, keyword=keyword, top_k=3)
    print(f"[하이브리드 RRF 검색] 질의='{query}' | 키워드='{keyword}'\n")
    for idx, item in enumerate(results, 1):
        print(
            f"  {idx}. RRF={item['rrf_score']:.5f} "
            f"(vec_rank={item['vector_rank']}, kw_rank={item['keyword_rank']}) "
            f"| 출처={item['title']}"
        )
        print(f"     {item['content'][:90]}...")


if __name__ == "__main__":
    main()