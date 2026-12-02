# 일반 DB 검색 VS 벡터 DB 검색
# sql  like '%새우%' : 정확히 매칭, 벡터DB(pgvector) 문장의 의미를 숫자로배열(벡터)로 바꾼뒤
# 좌표거리를 계산해 뜻이 비슷한 문장을 찾는다

# 거리연산자
    # <=>(코사인거리) 방향의 차이 0에까울수록 유사 1- (a <=> b)  0~1 사이의 값을 가짐
    # <->(L2 유클리드 거리) : 두점사이의 직선거리 작을수록 가깝다

import os
from pathlib import Path
import psycopg
from dotenv import load_dotenv
load_dotenv('.env',override=True)
PG_URI = os.getenv('PG_PSYCOPG_URI')
def main() -> None:
    with psycopg.connect(PG_URI,autocommit=True) as conn:
        conn.execute('create extension if not exists vector;')
        row = conn.execute(
            """
            select
                '[1,0,0]'::vector <=> '[0.8,0.6,0]'::vector as near_cosine_dist,
                1-( '[1,0,0]'::vector <=> '[0.8,0.6,0]'::vector ) as near_cosine_sim,
                '[1,0,0]'::vector <=> '[0,0,1]'::vector as far_cosine_dist,
                '[1,0,0]'::vector <-> '[0.8,0.6,0]'::vector as near_l2_dist
                ;
            """
        ).fetchone()
        print("=============== 벡터 거리 연산 테스트 ======================")
        print(f'1. 비슷한 방향 벡터 -> 코사인 거리 : {row[0]:.4f} | 코사인 유사도:{row[1]:.4f}')
        print(f'2. 무관한 수직 벡터 -> 코사인 거리 : {row[2]:.4f}')
        print(f'3. 비슷한 방향 벡터 -> L2 유클리드 거리 : {row[3]:.4f}')
if __name__=="__main__":
    main()