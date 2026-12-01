# FAISS 인덱스
# C++ 기반으로 최적화된 로컬 벡터검색 라이브러리 python에서는 numpy.float32 2차원 배열을 직접사용
# FAISS 에서 코사인 유사도 구현:
    # faiss.normalize_L2()로 벡터길이를 1로 맞춘뒤 faiss.IndexFlatIP(dimension)을 사용 코사인
        # 유사도를 구함
# pip install faiss-cpu

import os
import faiss
from dotenv import load_dotenv
from langchain_openai import OpenAIEmbeddings
import numpy as np


load_dotenv(".env", override=True)

DOCUMENTS = [
    "말보로 소비뇽 블랑: 라임과 청사과의 산뜻한 산미로 버터 갈릭 새우와 조화롭다.",
    "나파 카베르네 소비뇽: 진한 블랙베리와 오크 타닌이 그릴 스테이크의 육즙을 잡아준다.",
    "부르고뉴 피노 누아: 붉은 베리와 은은한 버섯 향이 오리 로스트 및 리조또와 어울린다.",
    "브뤼 샴페인: 섬세한 기포와 브리오슈 아로마가 튀김 요리나 카나페의 느끼함을 씻어준다.",
    "모스카토 다스티: 달콤한 복숭아 향과 낮은 도수로 과일 타르트 디저트에 제격이다.",
]


def main() -> None:
    emb = OpenAIEmbeddings(
        model=os.getenv("OPENAI_EMBEDDING_MODEL", "text-embedding-3-small"),
        api_key=os.getenv("OPENAI_API_KEY"),
    )

    # 1. 문서 임베딩 생성 (float32 필수)
    doc_vectors = np.array(emb.embed_documents(DOCUMENTS), dtype=np.float32)
    dim = doc_vectors.shape[1]

    # 2-A. 유클리드 거리 기반 Exact Index (IndexFlatL2)
    index_l2 = faiss.IndexFlatL2(dim)
    index_l2.add(doc_vectors)

    # 2-B. L2 정규화 + 내적 기반 Cosine Exact Index (IndexFlatIP)
    norm_vectors = doc_vectors.copy()
    faiss.normalize_L2(norm_vectors)
    index_ip = faiss.IndexFlatIP(dim)
    index_ip.add(norm_vectors)

    # 3. 질의 검색 (Top-2)
    query = "버섯 크림 리조또랑 같이 마실 와인"
    q_vec = np.array([emb.embed_query(query)], dtype=np.float32)

    dist_l2, idx_l2 = index_l2.search(q_vec, k=2)

    q_norm = q_vec.copy()
    faiss.normalize_L2(q_norm)
    sim_ip, idx_ip = index_ip.search(q_norm, k=2)

    print(f"질의: {query}\n")
    print("[IndexFlatL2 결과 - 거리가 작을수록 1위]")
    for rank, (i, d) in enumerate(zip(idx_l2[0], dist_l2[0]), start=1):
        print(f"  {rank}위 (L2={d:.4f}): {DOCUMENTS[i]}")

    print("\n[IndexFlatIP + L2정규화 결과 - 코사인 유사도가 클수록 1위]")
    for rank, (i, s) in enumerate(zip(idx_ip[0], sim_ip[0]), start=1):
        print(f"  {rank}위 (Cosine={s:.4f}): {DOCUMENTS[i]}")


if __name__ == "__main__":
    main()