# 키워드 + 벡터(pgvector) 하이브리드 검색 & RAGAS v0.4 RAG 품질 평가 
```

#docker postgreSQ
docker run --name pgvector-hybrid-rag -e POSTGRES_USER=postgres -e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=hybrid_rag_db -p 5432:5432 -d pgvector/pgvector:pg17

docker exec -it pgvector-hybrid-rag psql -U postgres -d hybrid_rag_db -c "CREATE EXTENSION IF NOT EXISTS vector; CREATE EXTENSION IF NOT EXISTS pg_trgm;"

#도커에서 데이터베이스를 하나 더 만들려면
docker exec pgvector-hybrid-rag psql -U postgres -d postgres -c "CREATE DATABASE hybrid_rag_eval_db;"

.env
PG_PSYCOPG_URI=postgresql://postgres:postgres@localhost:5432/hybrid_rag_db
```


* **왜 점수 단순 합산 대신 RRF(Reciprocal Rank Fusion)를 쓰는가?**
  * 코사인 유사도(0.6~0.9 분포)와 키워드 점수(`word_similarity`/`ts_rank`, 0.05~0.5 분포)는 스케일이 다르므로 단순 합산 시 한쪽이 결과를 지배합니다.
  * RRF는 각 검색기의 **순위($r$)** 만 이용해 스케일 차이를 없애고, 가중치($w_{\text{vec}}, w_{\text{kw}}$)로 도메인 특성에 맞게 비중을 조절합니다($k=60$ 표준 상수).

$$
\text{WeightedRRF}(d) = \frac{w_{\text{vec}}}{k + r_{\text{vec}}(d)} + \frac{w_{\text{kw}}}{k + r_{\text{kw}}(d)}
$$

* **필터링 + HNSW 튜닝:** 메타데이터 `WHERE` 조건이 붙을 때 `SET LOCAL hnsw.iterative_scan = relaxed_order;` (`pgvector` 0.8+)를 적용하면 필터 탈락으로 인한 결과 부족을 방지합니다.



RAGAS v0.4 핵심 지표 완전 정복 (`ragas.metrics.collections`)

### 핵심 이론
* **RAGAS v0.4 아키텍처 핵심 변화 (v0.1~v0.3과의 차이):**
  * `LangchainLLMWrapper`, `LangchainEmbeddingsWrapper`, `instructor_llm_factory`, `evaluate()`, `from ragas.metrics import ...`, `single_turn_ascore()`, `ground_truths`는 **모두 Deprecated 또는 제거**되었습니다.
  * **최신 v0.4 표준:** `openai.AsyncOpenAI` + `llm_factory()` + `embedding_factory()` + `from ragas.metrics.collections import ...` + `await metric.ascore(...)` → `MetricResult.value` 추출.
* **RAGAS 4대 핵심 지표:**
  * **Faithfulness (충실도):** 생성된 답변의 모든 주장이 검색된 컨텍스트에 근거하는가? (환각 측정)
  * **AnswerRelevancy (답변 관련성):** 답변이 사용자 질문의 의도에 직접 부합하는가?
  * **ContextPrecision (컨텍스트 정밀도):** 정답(`reference`) 도출에 필요한 문서가 상위 순위에 잘 배치되었는가?
  * **ContextRecall (컨텍스트 재현율):** 정답(`reference`)을 말하기 위해 필요한 정보가 검색 컨텍스트에 빠짐없이 포함되었는가?
