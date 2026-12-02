import os
from pathlib import Path
import psycopg
from datasets import load_dataset
from langchain_openai import OpenAIEmbeddings, ChatOpenAI
from pgvector.psycopg import register_vector
from dotenv import load_dotenv
load_dotenv('.env',override=True)
PG_URI = os.getenv('PG_PSYCOPG_URI')
EMBED_MODEL = os.getenv('OPENAI_EMBEDDING_MODEL')

def main(sample_limit:int = 50)->None:
    print('1. hugginface 와인리뷰 데이터셋 로딩중.......')
    ds = load_dataset("james-burton/wine_reviews",split="train")
    
    valid_row = [
        r for r in ds.select(range(min(sample_limit,len(ds)))) 
            if (r.get('description') or "").strip()
    ]

    texts = [
        f"Variety: {r.get('variety') or 'Unknown'} | Contry: {r.get('country') or 'Unknown'} | "
        f"Points : {r.get('points') or 0} | Review : {r['description'].strip()}"
        for r in valid_row
    ]

    print(f'2. OpenAI 임베딩 모델{EMBED_MODEL}로 {len(texts)}건 벡터 변환중....')
    embeddings =  OpenAIEmbeddings(model=EMBED_MODEL)
    vectors = embeddings.embed_documents(texts)

    with psycopg.connect(PG_URI,autocommit=True) as conn:
        conn.execute('create extension if not exists vector;')
        register_vector(conn)

        conn.execute('Drop table if exists wine_reviews_vec;')
        conn.execute(
        """
            create table wine_reviews_vec(
                id bigserial primary key,
                variety text not null,
                country text not null,
                points integer not null,
                content text not null,
                embedding vector(1536) not null
            )
        """
        )
        for row,txt,vec in zip(valid_row,texts,vectors):
            conn.execute(
                """
                    insert into wine_reviews_vec(variety,country,points,content,embedding)
                    values(%s,%s,%s,%s,%s);
                """,
                (
                 str(row.get('variety') or 'Unknown'),
                 str(row.get('country') or 'Unknown'),
                 int(row['points'])if row.get("points") is not None else 0,
                 txt,
                 vec
                ),
            )
        korean_query = '해산물과 버터 마늘 새우에 어울리는 상큼한 시트러스 화이트 와인'
        q_vec = embeddings.embed_query(korean_query)

        results = conn.execute(
        """
            select variety, country, points, 1-(embedding <=> %s::vector) as cosine_simularity,
            content
            from wine_reviews_vec
            order by embedding <=> %s::vector
            limit 3;
        """,
        (q_vec,q_vec)
        ).fetchall()

        if not results:
            print("관련 와인 리뷰를 찾지 못했어요.")
            return

        reviews = "\n".join(
        f"- {content}" for _, _, _, _, content in results
        )

        llm = ChatOpenAI(model=os.environ["OPENAI_LLM_MODEL"])
        response = llm.invoke(
        f"""아래 와인 리뷰를 바탕으로 질문에 자연스러운 한국어로 답해 주세요.
        추천하는 와인과 음식에 어울리는 이유를 짧게 설명해 주세요.
        리뷰에서 확인할 수 없는 내용은 지어내지 마세요.

        질문: {korean_query}

        리뷰:
        {reviews}"""
        )
        print(response.content)

    # print(f'\n 3. 한국어 질문 검색 결과 : {korean_query}')
    # for idx, (variety, country, points,cosine_simularity,content) in enumerate(results, start=1):
    #     print(f'[{idx}위] 유사도:{cosine_simularity:.4f} | 품종:{variety} {country} {points}점')
    #     print(f"        내용 = {content[:100]}...")



if __name__=="__main__":
    main()

# 출력을 LLM전달해서 한국어로 자연스러운 문장으로 출력하도록 try~~~    