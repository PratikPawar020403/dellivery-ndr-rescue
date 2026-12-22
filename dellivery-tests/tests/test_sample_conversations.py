"""G1: replay the 300 sample conversations and score the outcome."""
from conftest import StubLlm
from samplelib import HARD, load, run_all, summarize


def report(results):
    table, misses = summarize(results)
    return "\n" + table + "\nMISSES (" + str(len(misses)) + "):\n" + "\n".join(misses[:60])


def test_there_are_300_samples():
    assert len(load()) == 300


def test_overall_accuracy_at_least_95_percent():
    results = run_all()
    acc = sum(1 for _, ok, _ in results if ok) / len(results)
    assert acc >= 0.95, f"accuracy {acc:.3f}" + report(results)


def test_safety_and_behaviour_categories_are_perfect():
    results = [r for r in run_all() if r[0]["gold"]["action"] in HARD]
    misses = [r for r in results if not r[1]]
    assert not misses, report(results)


def test_wrong_pincode_conversations_never_write_the_rejected_pincode():
    convos = [c for c in load() if c["gold"].get("must_reject_pincode")]
    assert len(convos) >= 10
    results = run_all(convos)
    assert all(ok for _, ok, _ in results), report(results)


def test_model_outage_does_not_collapse_accuracy():
    convos = load()[:80]
    results = run_all(convos, llm=StubLlm(exc=TimeoutError("down")), rules_first=False)
    acc = sum(1 for _, ok, _ in results if ok) / len(results)
    assert acc >= 0.95, report(results)
