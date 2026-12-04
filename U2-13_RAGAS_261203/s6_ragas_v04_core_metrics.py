import asyncio
import json
import os
from pathlib import Path
from dotenv import load_dotenv
from openai import AsyncOpenAI
from ragas.embeddings import embedding_factory
from ragas.llms import llm_factory
from ragas.metrics.collections import (
    AnswerRelevancy,
    ContextPrecision,
    ContextRecall,
    Faithfulness,
)
from s5_hybrid_rag_pipeline import run_rag

load_dotenv(Path(__file__).with_name(".env"), override=True)

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
EVAL_LLM_MODEL = os.getenv("OPENAI_CHAT_MODEL", "gpt-4o-mini")
EVAL_EMBED_MODEL = os.getenv("OPENAI_EMBEDDING_MODEL", "text-embedding-3-small")
GOLD_PATH = Path(__file__).with_name("korquad_eval_gold.json")


def create_ragas_evaluators():
    """RAGAS v0.4 공식 표준: AsyncOpenAI + llm_factory + embedding_factory."""
    client = AsyncOpenAI(api_key=OPENAI_API_KEY)
    eval_llm = llm_factory(EVAL_LLM_MODEL, client=client)
    eval_embeddings = embedding_factory(
        provider="openai",
        model=EVAL_EMBED_MODEL,
        client=client,
    )
    return {
        "faithfulness": Faithfulness(llm=eval_llm),
        "answer_relevancy": AnswerRelevancy(llm=eval_llm, embeddings=eval_embeddings),
        "context_precision": ContextPrecision(llm=eval_llm),
        "context_recall": ContextRecall(llm=eval_llm),
    }


async def score_single_rag_result(
    evaluators: dict,
    user_input: str,
    response: str,
    retrieved_contexts: list[str],
    reference: str,
) -> dict[str, float]:
    """RAGAS v0.4 collections 지표 4종을 비동기로 동시 채점합니다."""
    faith_res, rel_res, prec_res, rec_res = await asyncio.gather(
        evaluators["faithfulness"].ascore(
            user_input=user_input,
            response=response,
            retrieved_contexts=retrieved_contexts,
        ),
        evaluators["answer_relevancy"].ascore(
            user_input=user_input,
            response=response,
        ),
        evaluators["context_precision"].ascore(
            user_input=user_input,
            retrieved_contexts=retrieved_contexts,
            reference=reference,
        ),
        evaluators["context_recall"].ascore(
            user_input=user_input,
            retrieved_contexts=retrieved_contexts,
            reference=reference,
        ),
    )
    return {
        "faithfulness": round(float(faith_res.value), 4),
        "answer_relevancy": round(float(rel_res.value), 4),
        "context_precision": round(float(prec_res.value), 4),
        "context_recall": round(float(rec_res.value), 4),
    }


async def main() -> None:
    gold = json.loads(GOLD_PATH.read_text(encoding="utf-8"))
    sample = gold[-1]
    rag_out = run_rag(sample["user_input"], mode="hybrid", top_k=3)

    evaluators = create_ragas_evaluators()
    scores = await score_single_rag_result(
        evaluators=evaluators,
        user_input=rag_out["user_input"],
        response=rag_out["response"],
        retrieved_contexts=rag_out["retrieved_contexts"],
        reference=sample["reference"],
    )

    print(f"[평가 질의] {sample['user_input']}")
    print(f"[정답 참조] {sample['reference']}")
    print(f"[RAG 답변]  {rag_out['response']}\n")
    print("=== RAGAS v0.4 4대 지표 채점 결과 ===")
    for k, v in scores.items():
        print(f"  - {k:18s}: {v:.4f}")


if __name__ == "__main__":
    asyncio.run(main())