# 키워드 + 벡터(pgvector) 하이브리드 검색 & RAGAS v0.4 RAG 품질 평가 
```

#docker postgreSQ
docker run --name pgvector-hybrid-rag -e POSTGRES_USER=postgres -e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=hybrid_rag_db -p 5432:5432 -d pgvector/pgvector:pg17

docker exec -it pgvector-hybrid-rag psql -U postgres -d hybrid_rag_db -c "CREATE EXTENSION IF NOT EXISTS vector; CREATE EXTENSION IF NOT EXISTS pg_trgm;"
```


