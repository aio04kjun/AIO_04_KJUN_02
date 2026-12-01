# 유클리드거리 : 두 벡터 끝점 사이의 직선거리 값이 작을수록(0에 가깝게) 유사
# 내적 : 각 원소를 곱해 합산한 값
# 코사인 유사도 : 두 벡터사이의 각도에 대한 코사인 값 -1 ~ 1사이의 값을 가짐
# L2 정규화 : 모든 벡터의 단위 길이를 정규화(동일한 길이로 맞춤)

import os
import numpy as np
from dotenv import load_dotenv
from langchain_openai import OpenAIEmbeddings

def cosine_similarity(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b)))


def euclidean_distance(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.linalg.norm(a - b))


def inner_product(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.dot(a, b))

load_dotenv('.env',override=True)

def main()->None:    
    emb = OpenAIEmbeddings(
        model = os.getenv('OPENAI_EMBEDDING_MODEL'),       
        api_key= os.getenv('OPENAI_API_KEY')
    )
    query = "스테이크와 어울리는 묵직한 레드 와인 추천"
    candidates = [
       "나파 밸리 카베르네 소비뇽은 탄탄한 타닌과 블랙커런트 향으로 소고기 스테이크와 완벽하다.",
        "상큼한 소비뇽 블랑은 해산물 샐러드나 흰살 생선 요리에 적합하다.",
        "파이썬의 리스트 컴프리헨션은 반복문을 간결하게 작성하는 문법이다.",        
    ]
    q_vec = np.array(emb.embed_query(query),dtype=np.float32)  # (1596,)
    c_vecs = np.array(emb.embed_documents(candidates), dtype=np.float32) # (3,1596)
    print(f"질의 : {query}\n" + "="*75)
    for idx, (text,vec) in enumerate(zip(candidates, c_vecs), start=1):
        cos = cosine_similarity(q_vec,vec)
        l2 = euclidean_distance(q_vec,vec)
        ip = inner_product(q_vec,vec)
        print(f"[후보 {idx}] {text[:42]}...")
        print(f"    Cosine={cos:.4f}(높을수록 유사) | L2={l2:.4f}(낮을수록 유사) | ip = {ip:.4f}\n")

if __name__=="__main__":
    main()    
