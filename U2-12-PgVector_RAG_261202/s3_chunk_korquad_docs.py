from datasets import load_dataset
from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter


def load_chunked_korquad(
    doc_count: int = 5,
    chunk_size: int = 300,
    chunk_overlap: int = 100,
) -> list[Document]:
    """KorQuAD/squad_kor_v1에서 고유 본문(context)을 추출해 문맥 오버랩을 유지하며 청킹합니다."""
    ds = load_dataset("KorQuAD/squad_kor_v1", split="train")
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        separators=["\n\n", "\n", ". ", ", ", " ", ""],
        keep_separator="end",  # 마침표를 다음 청크 맨 앞이 아니라 문장 끝에 유지
    )

    seen_contexts: set[str] = set()
    chunked_docs: list[Document] = []

    for item in ds:
        ctx = str(item.get("context") or "").strip()
        title = str(item.get("title") or "Untitled").strip()
        if not ctx or ctx in seen_contexts:
            continue

        seen_contexts.add(ctx)
        chunks = splitter.split_text(ctx)
        for idx, chunk_text in enumerate(chunks):
            cleaned = chunk_text.strip()
            if not cleaned:
                continue
            chunked_docs.append(
                Document(
                    page_content=cleaned,
                    metadata={
                        "dataset": "KorQuAD/squad_kor_v1",
                        "title": title,
                        "total_chunks": len(chunks),
                        "chunk_index": idx,
                    },
                )
            )

        if len(seen_contexts) >= doc_count:
            break

    return chunked_docs


def find_overlap_text(prev_text: str, next_text: str) -> str:
    """연속된 두 청크 사이에 실제로 겹치는 문자열을 탐지합니다."""
    max_len = min(len(prev_text), len(next_text))
    for length in range(max_len, 0, -1):
        if prev_text.endswith(next_text[:length]):
            return next_text[:length]
    return ""


if __name__ == "__main__":
    docs = load_chunked_korquad(doc_count=3, chunk_size=300, chunk_overlap=100)
    print(f"고유 본문 3건에서 총 {len(docs)}개의 청크 생성 완료\n")

    for i, doc in enumerate(docs[:6]):
        meta = doc.metadata
        print(
            f"[{i + 1}] {meta['title']} "
            f"({meta['chunk_index'] + 1}/{meta['total_chunks']}, {len(doc.page_content)}자)"
        )
        print(f"    {doc.page_content}")
        if i > 0 and docs[i - 1].metadata["title"] == meta["title"]:
            overlap = find_overlap_text(docs[i - 1].page_content, doc.page_content)
            print(f"    ↳ 이전 청크와 실제 겹친 구간 ({len(overlap)}자): {overlap!r}")