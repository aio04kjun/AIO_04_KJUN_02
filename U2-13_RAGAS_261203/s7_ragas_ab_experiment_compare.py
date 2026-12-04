import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path
from dotenv import load_dotenv
from pydantic import BaseModel
from s5_hybrid_rag_pipeline import SearchMode, run_rag
from s6_ragas_v04_core_metrics import create_ragas_evaluators, score_single_rag_result

load_dotenv(Path(__file__).with_name(".env"), override=True)

GOLD_PATH = Path(__file__).with_name("korquad_eval_gold.json")
REPORT_PATH = Path(__file__).with_name("ragas_ab_comparison.json")


class ModeSummary(BaseModel):
    mode: str
    sample_count: int
    faithfulness: float
    answer_relevancy: float
    context_precision: float
    context_recall: float


async def evaluate_mode(
    evaluators: dict,
    gold_samples: list[dict],
    mode: SearchMode,
    top_k: int = 3,
) -> tuple[ModeSummary, list[dict]]:
    details: list[dict] = []
    for sample in gold_samples:
        rag_out = run_rag(sample["user_input"], mode=mode, top_k=top_k)
        scores = await score_single_rag_result(
            evaluators=evaluators,
            user_input=rag_out["user_input"],
            response=rag_out["response"],
            retrieved_contexts=rag_out["retrieved_contexts"],
            reference=sample["reference"],
        )
        details.append(
            {
                "title": sample["title"],
                "user_input": sample["user_input"],
                "reference": sample["reference"],
                "response": rag_out["response"],
                "scores": scores,
            }
        )

    n = len(details)
    summary = ModeSummary(
        mode=mode,
        sample_count=n,
        faithfulness=round(sum(d["scores"]["faithfulness"] for d in details) / n, 4),
        answer_relevancy=round(sum(d["scores"]["answer_relevancy"] for d in details) / n, 4),
        context_precision=round(sum(d["scores"]["context_precision"] for d in details) / n, 4),
        context_recall=round(sum(d["scores"]["context_recall"] for d in details) / n, 4),
    )
    return summary, details


async def main() -> None:
    gold = json.loads(GOLD_PATH.read_text(encoding="utf-8"))[:5]
    evaluators = create_ragas_evaluators()

    vec_summary, vec_details = await evaluate_mode(evaluators, gold, mode="vector", top_k=3)
    hyb_summary, hyb_details = await evaluate_mode(evaluators, gold, mode="hybrid", top_k=3)

    report = {
        "evaluated_at_utc": datetime.now(timezone.utc).isoformat(),
        "sample_count": len(gold),
        "vector_only": vec_summary.model_dump(),
        "hybrid_rrf": hyb_summary.model_dump(),
        "details": {"vector": vec_details, "hybrid": hyb_details},
    }
    REPORT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print("=== RAGAS v0.4 A/B 비교 결과 (Vector 단독 vs Hybrid RRF) ===")
    print(f"{'지표':20s} | {'Vector 단독':>12s} | {'Hybrid RRF':>12s} | {'개선폭':>10s}")
    print("-" * 64)
    for metric in ["faithfulness", "answer_relevancy", "context_precision", "context_recall"]:
        v_val = getattr(vec_summary, metric)
        h_val = getattr(hyb_summary, metric)
        diff = h_val - v_val
        print(f"{metric:20s} | {v_val:12.4f} | {h_val:12.4f} | {diff:+10.4f}")
    print(f"\n상세 리포트 저장 완료: {REPORT_PATH}")


if __name__ == "__main__":
    asyncio.run(main())