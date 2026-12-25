# Safety

## Controls
| Rule from the brief | How it is enforced | Test |
|---|---|---|
| No refund, discount or free-delivery promise | Replies come only from templates, and every agent message passes a code filter. The model writes no reply text | `tests/test_safety.py` |
| STOP opts out, no further messages | Checked by rules before anything else, written to the TMS, then silence, including reminders and operator replies | `tests/test_engine_flows.py`, `tests/test_operator_reply.py` |
| PII masked in LLM prompts | Phone, email, pincode, known customer name and recognised address lines are masked. A message goes to the model only if it has no address word, no number and at most 6 words | `tests/test_address_never_reaches_model.py`, `tests/test_model_gate.py` |
| PII masked in logs | Application logs record error types, not message text | `tests/test_safety.py` |
| No double booking | Idempotency key plus read-back | `tests/test_write_service*.py` |
| Injection | The model can only return a classification; writes need a code-validated, customer-confirmed payload | `tests/test_safety.py` |

## What testing found and we fixed
- Unseen phrasings were missed by the first rule sets, including 11 of 60 in one fresh batch.
- "Yes, but in the evening" booked the morning slot.
- The address parser copied chatter and phone numbers into the address line.
- An operator could reply without taking over, and could message a customer who had sent STOP.
- A Tamil address reached the model unmasked, and English landmarks slipped through.

## Known limits
- Address detection is a pattern check, not a guarantee. On 30 messages written for testing (20 addresses, 10 ordinary):

| | Recall on addresses | Precision | Ordinary messages held back |
|---|---|---|---|
| Address words and pincodes only | 8/20 (40%) | 8/8 | 0/10 |
| Plus: no numbers, at most 6 words | 15/20 (75%) | 15/18 | 3/10 |

  A short address with no number and no known word still gets through, for example "Lodha Splendora Thane". While an address is being collected nothing is sent to the model, so the risk is an address volunteered in another kind of conversation. This is a small set, not real traffic.
- A real rollout should collect addresses through a form, detect personal data on its own servers, and measure leaks on sampled messages.
- Names other than the customer's own, and phone numbers written in words, are not masked.
- Messages are stored unmasked in SQLite so that the desk can read them. The console is protected by a token. In demo mode a second token is shown on the public home page so reviewers can use the console, which is acceptable only with test data.
- If the TMS opt-out write fails after all retries, the opt-out holds locally but not in the TMS, and a restart would lose it.
- The customer chat link is protected only by an unguessable ID.
