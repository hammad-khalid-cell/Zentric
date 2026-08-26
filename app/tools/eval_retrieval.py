"""Retrieval accuracy for the FAQ RAG pipeline (Phase X evaluation).

**Why retrieval is measured on its own.** "The FAQ answers are bad" is not one problem,
it is two: the wrong document was fetched, or the right document was fetched and the
answer was written badly. They have different causes and different fixes, and conflating
them wastes time — a live review of this system concluded the RAG was weak when it had
in fact retrieved the correct FAQ and paraphrased it faithfully. The source content was
simply vague. Measuring retrieval separately makes that distinction immediately.

This half needs **no LLM**, which is the point: it is deterministic, repeatable, cheap
enough to run on every change, and cannot be accused of grading itself.

    python -m app.tools.eval_retrieval                # paraphrase set (the real eval)
    python -m app.tools.eval_retrieval --self-check   # every FAQ must retrieve itself
    python -m app.tools.eval_retrieval --all
    python -m app.tools.eval_retrieval --show-failures

Three tiers, doing different jobs:

- **Self-check** — each FAQ's own question must come back at rank 1. A *canary*, not a
  quality measure: it fails when ingestion broke, the embedding model changed under us,
  or the collection is the wrong one. Worth having on a project where a provider
  silently retired a model mid-session.
- **Paraphrases** — the real evaluation. Reworded questions, English and Roman Urdu,
  reported separately because Roman Urdu against English source documents is the part
  that can genuinely fail, and it is the product's headline claim.
- **Uncovered** — courier-adjacent questions no FAQ answers. There is no right document
  to retrieve, so the useful output is the *distance* distribution: how far apart are
  answerable and unanswerable questions? That gap is what a confidence threshold would
  be built on.
"""
import argparse
import json
import statistics
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parents[2] / "data"
FAQ_FILE = DATA_DIR / "logistics_customer_support_faqs.json"
EVAL_FILE = DATA_DIR / "rag_eval_set.json"

#: Matches app/agents/faq_agent.py — evaluating a different k would measure a pipeline
#: that isn't the one in production.
TOP_K = 3


# --- pure scoring (no network, no LLM) -----------------------------------

def rank_of(expected_id: str, retrieved_ids: list[str]) -> int | None:
    """1-based rank of the expected document, or None if it wasn't retrieved at all."""
    for position, doc_id in enumerate(retrieved_ids, start=1):
        if doc_id == expected_id:
            return position
    return None


def score_results(results: list[dict]) -> dict:
    """Hit@1, Hit@3 and MRR over `{"expected_id", "retrieved_ids"}` rows.

    MRR is reported alongside the hit rates because they hide different failures: a
    system that always puts the right answer second scores 0% Hit@1 and 100% Hit@3,
    which reads as "fine" until you remember the answer is generated from all three.
    """
    scored = [r for r in results if r.get("expected_id")]
    if not scored:
        return {"n": 0, "hit_at_1": 0.0, "hit_at_3": 0.0, "mrr": 0.0}

    ranks = [rank_of(r["expected_id"], r["retrieved_ids"]) for r in scored]
    n = len(ranks)
    return {
        "n": n,
        "hit_at_1": sum(1 for rank in ranks if rank == 1) / n,
        "hit_at_3": sum(1 for rank in ranks if rank is not None and rank <= 3) / n,
        "mrr": sum((1 / rank) if rank else 0.0 for rank in ranks) / n,
    }


def group_by_language(results: list[dict]) -> dict[str, dict]:
    languages = sorted({r["language"] for r in results if r.get("expected_id")})
    return {
        lang: score_results([r for r in results if r.get("language") == lang])
        for lang in languages
    }


def separation(results: list[dict]) -> dict:
    """How far apart the top-match distances are for answerable vs unanswerable
    questions. A wide gap means a confidence threshold is viable; an overlap means the
    system cannot tell "I don't know" from "I know", which is the failure that produces
    a confidently wrong policy answer."""
    def tops(rows):
        return [r["top_distance"] for r in rows if r.get("top_distance") is not None]

    covered = tops([r for r in results if r.get("expected_id")])
    uncovered = tops([r for r in results if not r.get("expected_id")])
    if not covered or not uncovered:
        return {}
    return {
        "covered_median": statistics.median(covered),
        "covered_worst": max(covered),
        "uncovered_median": statistics.median(uncovered),
        "uncovered_best": min(uncovered),
        "gap": min(uncovered) - max(covered),
    }


# --- the impure half -----------------------------------------------------

def load_faqs() -> list[dict]:
    return json.loads(FAQ_FILE.read_text(encoding="utf-8"))["faqs"]


def load_cases() -> list[dict]:
    return json.loads(EVAL_FILE.read_text(encoding="utf-8"))["cases"]


def retrieve(query: str, top_k: int = TOP_K) -> tuple[list[str], float | None]:
    """The ids the production pipeline would retrieve, plus the best distance.

    Deliberately calls the same `embed_text` and collection the FAQ agent uses — an
    evaluation that reimplements retrieval measures the reimplementation.
    """
    from app.core.embeddings import embed_text
    from app.services.vector_store import get_collection

    result = get_collection().query(query_embeddings=[embed_text(query)], n_results=top_k)
    ids = list(result["ids"][0])
    distances = list(result["distances"][0])
    return ids, (distances[0] if distances else None)


def run_cases(cases: list[dict], top_k: int = TOP_K) -> list[dict]:
    rows = []
    for case in cases:
        ids, top_distance = retrieve(case["query"], top_k)
        rows.append({
            "query": case["query"],
            "language": case.get("language", "unknown"),
            "expected_id": case.get("expected_id"),
            "retrieved_ids": ids,
            "top_distance": top_distance,
            "rank": rank_of(case["expected_id"], ids) if case.get("expected_id") else None,
        })
    return rows


def self_check_cases() -> list[dict]:
    """Every FAQ, asked in its own words. Ground truth is free."""
    return [
        {"query": faq["question"], "expected_id": faq["id"], "language": "english"}
        for faq in load_faqs()
    ]


# --- reporting -----------------------------------------------------------

def _pct(value: float) -> str:
    return f"{value * 100:5.1f}%"


def report(label: str, rows: list[dict], show_failures: bool = False) -> dict:
    overall = score_results(rows)
    print(f"\n=== {label} ({overall['n']} scored cases, top_k={TOP_K}) ===")
    if not overall["n"]:
        print("  nothing to score")
        return overall
    print(f"  Hit@1 {_pct(overall['hit_at_1'])}    "
          f"Hit@3 {_pct(overall['hit_at_3'])}    MRR {overall['mrr']:.3f}")

    by_lang = group_by_language(rows)
    if len(by_lang) > 1:
        for lang, scores in by_lang.items():
            print(f"    {lang:<12} n={scores['n']:<3} Hit@1 {_pct(scores['hit_at_1'])} "
                  f"Hit@3 {_pct(scores['hit_at_3'])} MRR {scores['mrr']:.3f}")

    gap = separation(rows)
    if gap:
        print(f"\n  answerable   top-distance median {gap['covered_median']:.3f} "
              f"(worst {gap['covered_worst']:.3f})")
        print(f"  unanswerable top-distance median {gap['uncovered_median']:.3f} "
              f"(best  {gap['uncovered_best']:.3f})")
        verdict = "separable" if gap["gap"] > 0 else "OVERLAPPING — no safe threshold"
        print(f"  gap {gap['gap']:+.3f}  -> {verdict}")

    if show_failures:
        misses = [r for r in rows if r.get("expected_id") and r["rank"] != 1]
        if misses:
            print(f"\n  {len(misses)} not retrieved at rank 1:")
            for r in misses:
                got = ", ".join(r["retrieved_ids"][:TOP_K])
                place = f"rank {r['rank']}" if r["rank"] else "MISSED"
                print(f"    [{r['language']:<10}] {place:<8} want {r['expected_id']}  got [{got}]")
                print(f"                        query: {r['query']!r}")
    return overall


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--self-check", action="store_true",
                        help="Only the canary:every FAQ must retrieve itself at rank 1")
    parser.add_argument("--all", action="store_true", help="Both tiers")
    parser.add_argument("--show-failures", action="store_true",
                        help="Print every case not retrieved at rank 1")
    parser.add_argument("--top-k", type=int, default=TOP_K)
    args = parser.parse_args(argv)

    run_self = args.self_check or args.all
    run_paraphrase = args.all or not args.self_check

    if run_self:
        report("SELF-CHECK — each FAQ asked in its own words",
               run_cases(self_check_cases(), args.top_k), args.show_failures)
    if run_paraphrase:
        report("PARAPHRASES — reworded questions, the real evaluation",
               run_cases(load_cases(), args.top_k), args.show_failures)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
