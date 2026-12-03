import os
from pathlib import Path
import psycopg
from datasets import load_dataset
from dotenv import load_dotenv
from langchain_openai import OpenAIEmbeddings
from pgvector.psycopg import register_vector

load_dotenv(Path(__file__).with_name(".env"), override=True)

PG_PSYCOPG_URI = os.getenv("PG_PSYCOPG_URI")
EMBED_MODEL = os.getenv("OPENAI_EMBEDDING_MODEL", "text-embedding-3-small")
SAMPLE_LIMIT = 50


def load_wine_samples(limit: int = SAMPLE_LIMIT) -> list[dict]:
    """Hugging Face에서 실제 와인 리뷰 데이터셋을 로드해 정제합니다."""
    ds = load_dataset("james-burton/wine_reviews", split=f"train[:{limit * 2}]")
    cleaned: list[dict] = []
    for row in ds:
        desc = str(row.get("description") or "").strip()
        variety = str(row.get("variety") or "Unknown").strip()
        country = str(row.get("country") or "Unknown").strip()
        points = int(row.get("points") or 0)
        if not desc:
            continue
        cleaned.append(
            {
                "country": country,
                "variety": variety,
                "points": points,
                "description": desc,
            }
        )
        if len(cleaned) >= limit:
            break
    return cleaned


def main() -> None:
    if not PG_PSYCOPG_URI:
        raise ValueError(".env 파일에 PG_PSYCOPG_URI가 필요합니다.")

    records = load_wine_samples(SAMPLE_LIMIT)
    embeddings = OpenAIEmbeddings(model=EMBED_MODEL)
    vectors = embeddings.embed_documents([r["description"] for r in records])
    dim = len(vectors[0])

    with psycopg.connect(PG_PSYCOPG_URI, autocommit=True) as conn:
        conn.execute("CREATE EXTENSION IF NOT EXISTS vector;")
        register_vector(conn)
        conn.execute("DROP TABLE IF EXISTS wine_reviews_vec;")
        conn.execute(
            f"""
            CREATE TABLE IF NOT EXISTS wine_reviews_vec (
                id SERIAL PRIMARY KEY,
                country TEXT NOT NULL,
                variety TEXT NOT NULL,
                points INTEGER NOT NULL,
                description TEXT NOT NULL,
                embedding vector({dim}) NOT NULL
            );
            """
        )
        # 반복 실행 시 중복 적재 방지
        conn.execute("TRUNCATE TABLE wine_reviews_vec RESTART IDENTITY;")

        with conn.cursor() as cur:
            cur.executemany(
                """
                INSERT INTO wine_reviews_vec (country, variety, points, description, embedding)
                VALUES (%s, %s, %s, %s, %s);
                """,
                [
                    (r["country"], r["variety"], r["points"], r["description"], vec)
                    for r, vec in zip(records, vectors)
                ],
            )
        print(f"wine_reviews_vec 테이블에 {len(records)}건({dim}차원) 적재 완료")

        # 메타데이터 필터(points >= 88) + 코사인 유사도 검색
        query_text = "fruity red wine with dark cherry and smooth oak finish"
        query_vec = embeddings.embed_query(query_text)

        hits = conn.execute(
            """
            SELECT
                country,
                variety,
                points,
                round((1 - (embedding <=> %s::vector))::numeric, 4) AS similarity,
                left(description, 90) AS snippet
            FROM wine_reviews_vec
            WHERE points >= 88
            ORDER BY embedding <=> %s::vector
            LIMIT 3;
            """,
            (query_vec, query_vec),
        ).fetchall()

        print(f"\n[질의] {query_text}")
        for country, variety, points, sim, snippet in hits:
            print(f"  - [{sim}] {variety} ({country}, {points}점): {snippet}...")


if __name__ == "__main__":
    main()