# 문서 저장소 : 벡터데이터 뿐만 아니라 원본 텍스트와 메타데이터를 함께 관리
# 연속성 : FASISS.from_document() 구축한 저장소를 save_local() 디스크에 저장 후
    # index.faiss 와 index.pkl 파일이 생성되어서 api를 다시 호출하지 않아도 즉시 로드 및 검색
import os
from pathlib import Path
from dotenv import load_dotenv
from langchain_community.vectorstores import FAISS
from langchain_core.documents import Document
from langchain_openai import OpenAIEmbeddings

load_dotenv(".env", override=True)
INDEX_DIR = Path("faiss_wine_store")


def build_and_save_faiss_store() -> FAISS:
    embeddings = OpenAIEmbeddings(
        model=os.getenv("OPENAI_EMBEDDING_MODEL", "text-embedding-3-small"),
        api_key=os.getenv("OPENAI_API_KEY"),
    )

    docs = [
        Document(
            page_content="말보로 소비뇽 블랑: 상큼한 라임, 자몽, 허브 아로마와 톡 쏘는 산미가 특징이며 버터 갈릭 새우 및 해산물 샐러드에 어울린다.",
            metadata={"style": "white", "country": "New Zealand", "price_tier": "mid"},
        ),
        Document(
            page_content="샤블리 프리미에 크뤼 샤르도네: 오크 숙성을 절제한 미네랄리티와 청사과 풍미가 굴, 흰살 생선 구이와 조화를 이룬다.",
            metadata={"style": "white", "country": "France", "price_tier": "high"},
        ),
        Document(
            page_content="나파 밸리 카베르네 소비뇽: 블랙커런트, 다크 초콜릿, 탄탄한 타닌과 풀바디 구조감으로 립아이 스테이크 및 양갈비에 최적이다.",
            metadata={"style": "red", "country": "USA", "price_tier": "high"},
        ),
        Document(
            page_content="오리건 피노 누아: 라즈베리, 체리, 은은한 흙내음과 부드러운 타닌이 트러플 버섯 리조또 및 오리 가슴살 요리와 잘 맞는다.",
            metadata={"style": "red", "country": "USA", "price_tier": "mid"},
        ),
        Document(
            page_content="브뤼 샴페인: 조밀한 기포와 구운 브리오슈, 시트러스 산미가 튀김이나 식전 애피타이저의 기름기를 깔끔하게 정리한다.",
            metadata={"style": "sparkling", "country": "France", "price_tier": "high"},
        ),
    ]

    vector_store = FAISS.from_documents(docs, embeddings)
    vector_store.save_local(str(INDEX_DIR))
    print(f"로컬 FAISS 저장 완료 -> {INDEX_DIR.resolve()}")
    return vector_store


def load_and_search_with_filter() -> None:
    embeddings = OpenAIEmbeddings(
        model=os.getenv("OPENAI_EMBEDDING_MODEL", "text-embedding-3-small"),
        api_key=os.getenv("OPENAI_API_KEY"),
    )

    # 디스크에서 기존 FAISS 인덱스 로드
    loaded_store = FAISS.load_local(
        str(INDEX_DIR),
        embeddings,
        allow_dangerous_deserialization=True,
    )

    query = "풍미가 진한 메인 요리와 페어링할 와인"
    results = loaded_store.similarity_search_with_score(
        query,
        k=2,
        filter={"style": "red"},  # 메타데이터 조건 필터링
    )

    print(f"\n[필터(style='red') 적용 검색 결과] 질의: {query}")
    for doc, l2_score in results:
        print(f"- L2 거리={l2_score:.4f} | 메타={doc.metadata} | 내용={doc.page_content}")


if __name__ == "__main__":
    build_and_save_faiss_store()
    load_and_search_with_filter()