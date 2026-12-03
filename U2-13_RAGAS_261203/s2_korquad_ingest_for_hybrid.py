import json
import os
from pathlib import Path
import psycopg
from datasets import load_dataset
from dotenv import load_dotenv
from langchain_openai import OpenAIEmbeddings
from langchain_text_splitters import RecursiveCharacterTextSplitter
from pgvector.psycopg import register_vector
from s1_hybrid_schema_and_indexes import TABLE_NAME, init_hybrid_schema

load_dotenv(Path(__file__).with_name(".env"), override=True)

PG_PSYCOPG_URI = os.getenv("PG_PSYCOPG_URI")
EMBED_MODEL = os.getenv("OPENAI_EMBEDDING_MODEL", "text-embedding-3-small")
GOLD_PATH = Path(__file__).with_name("korquad_eval_gold.json")


def prepare_korquad_data(
    doc_count: int = 12,
    chunk_size: int = 300,
    chunk_overlap: int = 100,
) -> tuple[list[dict], list[dict]]:
    """KorQuAD에서 고유 본문을 청킹하고, 동일 문서 기반의 질문-정답 평가셋을 함께 추출합니다."""
    ds = load_dataset("KorQuAD/squad_kor_v1", split="train")
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        separators=["\n\n", "\n", ". ", ", ", " ", ""],
        keep_separator="end",
    )

    seen_contexts: set[str] = set()
    chunk_rows: list[dict] = []
    eval_gold: list[dict] = []

    for item in ds:
        ctx = str(item.get("context") or "").strip()
        title = str(item.get("title") or "Untitled").strip()
        question = str(item.get("question") or "").strip()
        answers = item.get("answers", {}).get("text", [])
        reference = str(answers[0]).strip() if answers else ""

        if not ctx or not question or not reference or ctx in seen_contexts:
            continue

        seen_contexts.add(ctx)
        chunks = [c.strip() for c in splitter.split_text(ctx) if c.strip()]
        for idx, chunk_text in enumerate(chunks):
            chunk_rows.append(
                {
                    "title": title,
                    "chunk_index": idx,
                    "total_chunks": len(chunks),
                    "content": chunk_text,
                }
            )

        eval_gold.append(
            {
                "title": title,
                "user_input": question,
                "reference": reference,
                "source_context": ctx,
            }
        )

        if len(seen_contexts) >= doc_count:
            break

    return chunk_rows, eval_gold


def main() -> None:
    if not PG_PSYCOPG_URI:
        raise ValueError(".env 파일에 PG_PSYCOPG_URI가 필요합니다.")

    init_hybrid_schema(reset=False)
    chunk_rows, eval_gold = prepare_korquad_data(doc_count=12)

    embeddings = OpenAIEmbeddings(model=EMBED_MODEL)
    vectors = embeddings.embed_documents([r["content"] for r in chunk_rows])

    with psycopg.connect(PG_PSYCOPG_URI, autocommit=True) as conn:
        register_vector(conn)
        conn.execute(f"TRUNCATE TABLE {TABLE_NAME} RESTART IDENTITY;")
        with conn.cursor() as cur:
            cur.executemany(
                f"""
                INSERT INTO {TABLE_NAME} (title, chunk_index, total_chunks, content, embedding)
                VALUES (%s, %s, %s, %s, %s);
                """,
                [
                    (r["title"], r["chunk_index"], r["total_chunks"], r["content"], vec)
                    for r, vec in zip(chunk_rows, vectors)
                ],
            )

    GOLD_PATH.write_text(
        json.dumps(eval_gold, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"'{TABLE_NAME}' 테이블에 총 {len(chunk_rows)}개 청크 적재 완료")
    print(f"골든 평가셋 {len(eval_gold)}건 저장 완료: {GOLD_PATH}")


if __name__ == "__main__":
    main()