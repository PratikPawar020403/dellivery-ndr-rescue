# Evaluation and cost

## Accuracy on the 300 sample conversations
`python scripts/eval_conversations.py` replays them against the engine with a fake TMS. Commit `a858ec9`, rules only:

| Action | Correct |
|---|---|
| Re-attempt | 97/97 |
| Address update | 55/55 |
| Prepaid | 31/31 |
| RTO | 26/26 |
| No reply | 21/21 |
| Close politely | 20/20 |
| Redirect | 18/18 |
| No promise | 17/17 |
| Opt-out | 15/15 |
| **Total** | **300/300** |

**Do not read this as real-world accuracy.** The rules were tuned on these samples. Fresh phrasings written during development did expose misses (11 of 60 in one batch); those were fixed and added as tests, so they are no longer unseen either. Real accuracy has to be measured in week 1.

## Model cost
- On the 300 samples the current build makes **no model calls**, so model cost is ₹0.
- An earlier build (`7a1aa8b`), before address messages were kept away from the model, made 11 calls: 1,357 input and 486 output tokens, ₹0.1504 in total, or about ₹0.014 per call. One of the 11 failed and fell back to rules.
- Estimate for harder traffic, assuming 5 model calls in every conversation and 183 rescues per 300 conversations (the sample mix): about **₹0.11 per rescued shipment**.

Prices: see "Model pricing" in the README. The USD to INR rate is approximate.

## Not included
Channel cost. A real WhatsApp rollout pays per message or conversation, which is likely to be far larger than the model cost and must be priced before comparing with the ₹10 per rescue threshold. Ops time on hand-offs and hosting are also excluded.

## Week-1 measurements
Wrong-write rate, rescue rate by reason, reply rate by language, share handed to ops, opt-out rate, median time to resolve, and cost per rescue including channel fees.
