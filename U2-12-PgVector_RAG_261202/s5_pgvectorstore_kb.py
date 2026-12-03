import os
from pathlib import Path
import psycopg
from dotenv import load_dotenv
from langchain_openai import OpenAIEmbeddings
from langchain_postgres import Column, PGEngine, PGVectorStore
from langchain_postgres.v2.indexes import HNSWIndex
from s3_chunk_korquad_docs import load_chunked_korquad

load_dotenv(Path(__file__).with_name(".env"), override=True)

PG_PSYCOPG_URI = os.getenv("PG_PSYCOPG_URI")
PG_SQLALCHEMY_URI = os.getenv("PG_SQLALCHEMY_URI")
KB_TABLE_NAME = "korquad_longterm_kb_v2"
EMBED_MODEL = os.getenv("OPENAI_EMBEDDING_MODEL", "text-embedding-3-small")


def ensure_vector_table_exists(
    engine: PGEngine, table_name: str, vector_size: int = 1536
) -> bool:
    """테이블 존재 여부를 확인하고 없을 때만 멱등하게 생성합니다. 신규 생성 시 True 반환."""
    with psycopg.connect(PG_PSYCOPG_URI, autocommit=True) as conn:
        conn.execute(f'DROP TABLE IF EXISTS {table_name};')
        exists = conn.execute(
            "SELECT to_regclass(%s);",
            (f"public.{table_name}",),
        ).fetchone()[0]

    if exists is None:
        engine.init_vectorstore_table(
            table_name=table_name,
            vector_size=vector_size,
            metadata_columns=[
                Column("title", "TEXT"),
                Column("dataset", "TEXT"),
                Column("chunk_index", "INTEGER"),
                Column("total_chunks", "INTEGER"),
            ],
            store_metadata=True,
        )
        print(f"신규 벡터 테이블 '{table_name}' 생성 완료")
        return True
    return False


def get_longterm_kb_store() -> tuple[PGVectorStore, bool]:
    if not PG_SQLALCHEMY_URI or not PG_SQLALCHEMY_URI.startswith("postgresql+asyncpg://"):
        raise ValueError(
            "Windows Python 3.13 호환을 위해 .env의 PG_SQLALCHEMY_URI는 "
            "'postgresql+asyncpg://...' 형식이어야 합니다."
        )

    engine = PGEngine.from_connection_string(url=PG_SQLALCHEMY_URI)
    created = ensure_vector_table_exists(engine, KB_TABLE_NAME, vector_size=1536)
    embeddings = OpenAIEmbeddings(model=EMBED_MODEL)
    store = PGVectorStore.create_sync(
        engine=engine,
        table_name=KB_TABLE_NAME,
        embedding_service=embeddings,
        metadata_columns=["title", "dataset", "chunk_index", "total_chunks"],
    )
    return store, created


def main() -> None:
    docs = load_chunked_korquad(doc_count=5, chunk_size=300, chunk_overlap=100)
    store, created = get_longterm_kb_store()

    # 반복 실행 시 중복 적재 방지: 테이블에 데이터가 없을 때만 적재
    with psycopg.connect(PG_PSYCOPG_URI, autocommit=True) as conn:
        row_count = conn.execute(f"SELECT COUNT(*) FROM {KB_TABLE_NAME};").fetchone()[0]

    if row_count == 0:
        store.add_documents(docs)
        print(f"장기 지식 테이블 '{KB_TABLE_NAME}'에 {len(docs)}개 청크 적재 완료")
    else:
        print(f"기존 데이터 {row_count}건 유지 (중복 적재 생략)")

    # HNSW 인덱스 적용 (이미 존재하면 건너뜀)
    if created:
        store.apply_vector_index(HNSWIndex(name=f"idx_{KB_TABLE_NAME}_hnsw"))
        print("PGVectorStore HNSW 인덱스 생성 완료")

    sample_query = docs[0].page_content[:45]
    hits = store.similarity_search_with_score(sample_query, k=2)
    print(f"\n[검색 테스트] 질의: {sample_query}")
    for doc, dist in hits:
        print(
            f"  - 거리={dist:.4f} | 출처={doc.metadata.get('title')} "
            f"| 내용={doc.page_content[:75]}..."
        )


if __name__ == "__main__":
    main()