# Pinecone(클라우드) vs FIASS(로컬) 비교 및 다국어)한/영 검색 검증


import os
from dotenv import load_dotenv
from langchain_community.vectorstores import FAISS
from langchain_core.documents import Document
from langchain_openai import OpenAIEmbeddings

load_dotenv('.env')

def main()->None:
    embeddings =  OpenAIEmbeddings(
        model=os.getenv('OPENAI_EMBEDDING_MODEL'),
        api_key=os.getenv('OPENAI_API_KEY')
    )

    # langchain 의 다양한 loader를 이용  (pdf doc xmls 웹사이트)  리스트컴프리핸성등..
    english_wine_reviews = [
         Document(
            page_content="Crisp Marlborough Sauvignon Blanc bursting with lime zest, green apple, and herbaceous acidity; ideal for garlic butter shrimp.",
            metadata={"wine": "Marlborough Sauvignon Blanc"},
        ),
        Document(
            page_content="Full-bodied Napa Cabernet Sauvignon with blackberry, cassis, cedar oak, and firm tannins made for grilled ribeye steak.",
            metadata={"wine": "Napa Cabernet Sauvignon"},
        ),
        Document(
            page_content="Silky Pinot Noir showing wild strawberry, earthy mushroom notes, and gentle acidity that complements duck breast and risotto.",
            metadata={"wine": "Willamette Pinot Noir"},
        ),
    ]
    store  = FAISS.from_documents(english_wine_reviews,embeddings)

    # 동일 의도에 대한 한국어 질의 vs 영어 질의 비교
    query_pairs = [
        ("버터 마늘 새우에 어울리는 상큼한 화이트 와인", "crisp white wine for garlic butter shrimp"),
        ("버섯 리조또와 잘 맞는 부드러운 레드 와인", "silky red wine for mushroom risotto"),
    ]

    for ko_q, en_q in query_pairs:
        ko_top, ko_score = store.similarity_search_with_score(ko_q, k=1)[0]
        en_top, en_score = store.similarity_search_with_score(en_q, k=1)[0]
        print(f"[한국어 질의] {ko_q}")
        print(f"   -> 1위: {ko_top.metadata['wine']} (L2={ko_score:.4f})")
        print(f"[영어   질의] {en_q}")
        print(f"   -> 1위: {en_top.metadata['wine']} (L2={en_score:.4f})\n")


if __name__ == "__main__":
    main()

