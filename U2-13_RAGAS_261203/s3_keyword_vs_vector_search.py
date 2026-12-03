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


def search_keyword_only(query: str, top_k: int = 3) -> list[dict]:
    """pg_trgm word_similarity와 tsvector ts_rank를 결합한 순수 키워드 검색."""
    sql = f"""
    SELECT
        id,
        title,
        content,
        (
            word_similarity(%s, title || ' ' || content) * 0.7
            + ts_rank(tsv_content, plainto_tsquery('simple', %s)) * 0.3
        ) AS kw_score
    FROM {TABLE_NAME}
    WHERE word_similarity(%s, title || ' ' || content) > 0.12
       OR tsv_content @@ plainto_tsquery('simple', %s)
    ORDER BY kw_score DESC
    LIMIT %s;
    """
    with psycopg.connect(PG_PSYCOPG_URI, autocommit=True) as conn:
        rows = conn.execute(sql, (query, query, query, query, top_k)).fetchall()

    return [
        {"id": r[0], "title": r[1], "content": r[2], "score": float(r[3])}
        for r in rows
    ]


def search_vector_only(query: str, top_k: int = 3) -> list[dict]:
    """pgvector 코사인 유사도 기반 순수 벡터 검색."""
    embeddings = OpenAIEmbeddings(model=EMBED_MODEL)
    q_vec = embeddings.embed_query(query)

    sql = f"""
    SELECT
        id,
        title,
        content,
        1 - (embedding <=> %s::vector) AS vec_score
    FROM {TABLE_NAME}
    ORDER BY embedding <=> %s::vector
    LIMIT %s;
    """
    with psycopg.connect(PG_PSYCOPG_URI, autocommit=True) as conn:
        register_vector(conn)
        rows = conn.execute(sql, (q_vec, q_vec, top_k)).fetchall()

    return [
        {"id": r[0], "title": r[1], "content": r[2], "score": float(r[3])}
        for r in rows
    ]


def main() -> None:
    if not GOLD_PATH.exists():
        raise FileNotFoundError("korquad_eval_gold.json이 없습니다. 2차시 스크립트를 먼저 실행하세요.")

    gold = json.loads(GOLD_PATH.read_text(encoding="utf-8"))
    for sample in gold[:3]:
        q = sample["user_input"]
        expected = sample["title"]
        kw_hits = search_keyword_only(q, top_k=3)
        vec_hits = search_vector_only(q, top_k=3)

        print(f"\n[질의] {q} (정답 출처: {expected})")
        print("  [키워드 단독 Top-3]")
        if not kw_hits:
            print("    - 결과 없음")
        for i, h in enumerate(kw_hits, 1):
            print(f"    {i}. score={h['score']:.4f} | {h['title']} | {h['content'][:55]}...")

        print("  [벡터 단독 Top-3]")
        for i, h in enumerate(vec_hits, 1):
            print(f"    {i}. score={h['score']:.4f} | {h['title']} | {h['content'][:55]}...")


if __name__ == "__main__":
    main()
