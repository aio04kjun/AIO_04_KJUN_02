# 문서 청킹, 오버랩
# 긴 문서를 통째로 1개의 벡터로 만들면 세부 주제가 희석됩니다. RecursiveCharacterTextSplitter로
# chunk_size=300 chunk_overlap=60 적용해서 문맥이 끊어지지 않도록 분할

from datasets import load_dataset
from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter

def load_chunked_korquad(doc_count:int = 5) ->list[Document]:
    '''실제 한국어 위키 데이터셋(KorQuAD/squad_kor_v1) 에서 고유 본문을 추출해 청킹'''
    ds = load_dataset("KorQuAD/squad_kor_v1",split="train")
    splitter = RecursiveCharacterTextSplitter(
        chunk_size = 300,
        chunk_overlap=60,
        separators = ["\n\n","\n" , ". " , ", "]
    )
    seen_contexts : set[str] = set()
    seen_titles : set[str] = set()
    chunked_docs : list[Document] = []

    for item in ds:
        ctx = str(item.get("context") or "").strip()
        title = str(item.get('title') or 'Untitled').strip()
        if not ctx or ctx in seen_contexts:
            continue
        
        seen_contexts.add(ctx)
        seen_titles.add(title)

        chunks = splitter.split_text(ctx)
        for idx, chunk_text in enumerate(chunks):
            chunk_text = chunk_text.strip()
            if not chunk_text:
                continue
            chunked_docs.append(
                Document(
                    page_content=chunk_text,
                    metadata = {
                        'dataset':'KorQuAD/squad_kor_v1',
                        'title':title,
                        'total_chunks':len(chunks),
                        'chunk_index':idx
                    }
                )
            )
        if len(seen_titles) >= doc_count:
            break
    return chunked_docs

if __name__=="__main__":
    docs = load_chunked_korquad(doc_count=3)
    print(f'총 3개 원본문서에서 {len(docs)}개의 청크 생성 완료')
    for d in docs[:4]:
        print(f'{d.metadata["title"]} {d.metadata["chunk_index"]+1} / {d.metadata["total_chunks"]} 글자쉬{len(d.page_content)}')
        print(f"        {d.page_content}")