import asyncio
import json
import os
import re
from pathlib import Path
from dotenv import load_dotenv
from langsmith import traceable
from openai import AsyncOpenAI
from ragas.llms import llm_factory
from ragas.metrics import MetricResult, discrete_metric, numeric_metric
from ragas.metrics.collections import Faithfulness
from s5_hybrid_rag_pipeline import run_rag

load_dotenv(Path(__file__).with_name(".env"), override=True)

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
EVAL_LLM_MODEL = os.getenv("OPENAI_CHAT_MODEL", "gpt-4o-mini")
GOLD_PATH = Path(__file__).with_name("korquad_eval_gold.json")


@discrete_metric(name="citation_compliance", allowed_values=["pass", "fail"])
def citation_compliance(response: str) -> MetricResult:
    """답변에 [출처 N] 형식의 근거 표기가 포함되어 있는지 검사합니다."""
    matched = bool(re.search(r"\[출처\s*\d+\]", response))
    return MetricResult(
        value="pass" if matched else "fail",
        reason="출처 표기([출처 N]) 확인됨" if matched else "출처 표기 누락",
    )


@numeric_metric(name="conciseness_score", allowed_values=(0.0, 1.0))
def conciseness_score(response: str) -> MetricResult:
    """답변 길이가 실무 권장 범위(20~400자)에 들어오는지 0~1 점수로 평가합니다."""
    length = len(response.strip())
    if 20 <= length <= 400:
        score = 1.0
    elif length < 20:
        score = round(length / 20.0, 2)
    else:
        score = round(max(0.0, 1.0 - (length - 400) / 600.0), 2)
    return MetricResult(value=score, reason=f"응답 길이: {length}자")


@traceable(name="hybrid_rag_quality_gate")
async def run_quality_gate(
    question: str,
    faithfulness_metric: Faithfulness,
    min_faithfulness: float = 0.80,
) -> dict:
    rag_out = run_rag(question, mode="hybrid", top_k=3)

    faith_res = await faithfulness_metric.ascore(
        user_input=rag_out["user_input"],
        response=rag_out["response"],
        retrieved_contexts=rag_out["retrieved_contexts"],
    )
    cite_res = citation_compliance.score(response=rag_out["response"])
    concise_res = conciseness_score.score(response=rag_out["response"])

    faith_val = round(float(faith_res.value), 4)
    passed = (faith_val >= min_faithfulness) and (cite_res.value == "pass")

    return {
        "question": question,
        "response": rag_out["response"],
        "faithfulness_ko": faith_val,
        "citation_compliance": cite_res.value,
        "conciseness_score": float(concise_res.value),
        "gate_passed": passed,
    }


async def main() -> None:
    client = AsyncOpenAI(api_key=OPENAI_API_KEY)
    eval_llm = llm_factory(EVAL_LLM_MODEL, client=client)

    # 1. RAGAS v0.4 BasePrompt.adapt()로 Faithfulness의 2개 평가 프롬프트를 한국어에 적응
    ko_faithfulness = Faithfulness(llm=eval_llm)
    ko_faithfulness.statement_generator_prompt = await ko_faithfulness.statement_generator_prompt.adapt(
        target_language="korean",
        llm=eval_llm,
        adapt_instruction=True,
    )
    ko_faithfulness.nli_statement_prompt = await ko_faithfulness.nli_statement_prompt.adapt(
        target_language="korean",
        llm=eval_llm,
        adapt_instruction=True,
    )
    print("Faithfulness 평가 프롬프트(진술문 생성·NLI 판정) 한국어 적응 완료\n")

    # 2. 골든 평가셋 상위 3건으로 품질 게이트 실행
    gold = json.loads(GOLD_PATH.read_text(encoding="utf-8"))[:3]
    results = []
    for sample in gold:
        res = await run_quality_gate(sample["user_input"], ko_faithfulness, min_faithfulness=0.80)
        results.append(res)
        status = "PASS" if res["gate_passed"] else "FAIL"
        print(
            f"[{status}] faithfulness={res['faithfulness_ko']:.4f} | "
            f"citation={res['citation_compliance']} | "
            f"conciseness={res['conciseness_score']:.2f} | Q: {res['question'][:40]}..."
        )

    out_path = Path(__file__).with_name("ragas_quality_gate_report.json")
    out_path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n품질 게이트 리포트 저장 완료: {out_path}")


if __name__ == "__main__":
    asyncio.run(main())