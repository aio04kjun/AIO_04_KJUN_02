# 사전학습된 신경망 모델인 "text-embedding-3-small" 문장을 고정길이의 벡터로 반환
# 정해진 길이보다 짧은 문장은 /0 등으로 채우고 긴 문장은 앞이나 뒤를 기준으로 자른다
# 벡터 : 방향을 가지는 다차원 공간의 좌표
# 의미가 유사한 단어나 문장들은 다차원 공간에서 밀집형태를 띤다
# 1536차원은 256차원으로 차원축소를 효율성을 높은 모델

import os
from pathlib import Path

import numpy as np
from dotenv import dotenv_values, load_dotenv
from langchain_openai import OpenAIEmbeddings


def main() -> None:
    lesson_dir = Path(__file__).resolve().parent
    load_dotenv(lesson_dir / '.env', override=True)
    model = os.getenv('OPENAI_EMBEDDING_MODEL', '').strip()
    api_key = os.getenv('OPENAI_API_KEY', '').strip()

    if not model or not api_key:
        previous_lesson_env = dotenv_values(lesson_dir.parent / 'U2-09-Tool-Routing' / '.env')
        model = model or (previous_lesson_env.get('OPENAI_EMBEDDING_MODEL') or '').strip()
        api_key = api_key or (previous_lesson_env.get('OPENAI_API_KEY') or '').strip()

    model = model or 'text-embedding-3-small'
    if not api_key:
        raise SystemExit('OPENAI_API_KEY를 스크립트 폴더의 .env 또는 환경 변수에 설정하세요.')

    #1. 기본 1536차원 임베딩 모델 초기화
    emb_full = OpenAIEmbeddings(
        model=model,
        api_key=api_key,
    )
    #2. 차원을 256으로 축소한 경량 임베딩 모델 초기화
    emb_compact = OpenAIEmbeddings(
        model=model,
        dimensions=256,
        api_key=api_key,
    )
    sentences = [
        '버터와 마늘로 구운 새우 요리에는 산뜻한 화이트 와인이 잘 어울린다.',
        '갈릭 버터 쉬림프에는 산미가 좋은 소비뇽 블랄을 페어링한다.',
        '오늘 오후 서울 강남역 부근에 소나기가 내릴 예정이다.',
    ]
    vecs_1536 = np.array(emb_full.embed_documents(sentences), dtype=np.float32)
    vecs_256 = np.array(emb_compact.embed_documents(sentences), dtype=np.float32)

    print(f"[1536차원 행렬 Shape] : {vecs_1536.shape} dtype={vecs_1536.dtype}")
    print(f"[256차원 행렬 Shape] : {vecs_256.shape} dtype={vecs_256.dtype}")
    print(f"[첫 문장 벡터 앞 5개 값] : {vecs_1536[0][:5]}")
    print(f"[첫 문장 벡터 뒤 5개 값] : {vecs_1536[0][-5:]}")
    print(f"L2 Norm(벡터길이) : {np.linalg.norm(vecs_1536[0]):.6f}")

if __name__ == "__main__":
    main()
