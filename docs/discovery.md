# Discovery note: Dellivery NDR Rescue

## Problem
About 18% of cash-on-delivery shipments fail the first attempt (an NDR). Each one that becomes a return to origin (RTO) costs the brand INR 150 to 200 in two-way freight, and brands are leaving over RTO rates. The NDR desk reaches about 35% of customers, usually after the courier has already marked the shipment for return.

## Users
- **Customers** with a failed COD delivery. They write in English, Hinglish (Roman script, mostly north), Hindi script (older customers in UP and Bihar) and Tamil (Tamil Nadu). Some are angry or abusive; some say they never ordered.
- **NDR desk** (40 people, Gurugram; lead: Fatima). They need one screen showing every conversation, the ability to take over, and clean hand-offs.
- **Head of Last-Mile Operations** (Ritu). Owns the outcome: rescue rate and cost per rescued shipment (needs a story for finance above INR 10).
- **Brands** (10 in the pilot data). Sensitive to promises made in their name; they bill Dellivery for unauthorised discounts.
- **Couriers.** Penalised for double-booked re-attempts, so they are an indirect user of every write.
- **TMS team** (Karan). Owns the sandbox and its limits.

## Today's process
NDR arrives in the TMS. A desk agent calls from a spreadsheet, reaches about 35% of customers, often after the courier has marked the shipment for return. The agent fixes the slot, address or payment mode by hand in the TMS. After a failed contact, the shipment goes to return.

## What we build
An agent that contacts each NDR customer within 30 minutes on a WhatsApp-style chat, in their language, resolves the cause, confirms back, writes the outcome to the TMS exactly once, and shows everything in an ops console with human takeover.

| Reason | Agent aim | TMS write |
|---|---|---|
| Customer not reachable / future delivery requested | New slot (today to +3 days, no Sunday) | re-attempt |
| Address issue | House number, landmark and a serviceable pincode | address |
| COD not ready | Switch to prepaid (TMS sends the link) | payment-mode |
| Refused / "not ordered" | Do not argue; one confirmation, then RTO | rto |
| No reply | One reminder, then hand to ops | none |
| STOP | Opt out, confirm once, never message again | opt-out |

## Success metrics
Targets from the brief, after 4 weeks on pilot brands.

| Metric | Definition | Target |
|---|---|---|
| RTO rate | RTOs / shipments with an NDR, pilot brands | 31% to below 24% |
| Re-attempt success | Re-attempts that are delivered / re-attempts scheduled | above 70% |
| Time to resolve | NDR created to outcome written, median | under 2 hours |
| Contact within 30 min | NDRs where the first message went out inside 30 minutes | tracked, aim for 95% |
| Rescued % | Contacted NDRs ending in re-attempt, address fix or prepaid / contacted NDRs | tracked |
| Cost per rescued shipment | (LLM + channel cost) / rescued shipments | under INR 10 |
| Wrong-write rate | Outcomes the desk corrected or reversed / outcomes written | under 1%, a guard metric |

The TMS sandbox only shows that a re-attempt was scheduled. "Delivered on re-attempt" needs the courier outcome in the real TMS, so in the sandbox we report scheduled and treat delivery as a real-rollout measurement.

## Scope
In: the five failure reasons above, four languages, Roman and native-script replies, pincode check before any address write, one reminder, STOP, abuse handling, human takeover, per-shipment timeline, metrics, PII masking, per-brand config (tone, allowed actions, languages).

## Non-scope, and why
- **Refunds, discounts, free delivery.** Nobody can promise them; the agent routes such asks to the desk.
- **Real WhatsApp Business API.** Approval takes weeks; the pilot uses a web chat with the same message contract.
- **Taking payment.** The TMS sends the link.
- **Outbound voice, and non-COD shipments.** Later phases.
- **Multi-carrier logic and re-planning courier routes.** The TMS owns this.

## Decisions on unclear points
1. A firm "I never ordered this" goes to RTO after one confirmation. We do not persuade, since Ritu said not to fight.
2. The TMS does not treat RTO_CONFIRMED as final (a later re-attempt succeeds), so our service treats it as final and refuses further writes.
3. Sunday is not an offered slot, even though a Sunday inside the window is untested. We offer the nearest valid day.
4. The stored language is missing for 31% of events. We open bilingually and lock the language from the customer's first reply.
5. 500s count against the 30-per-minute limit. All requests, including retries, go through one limiter.

## Risks
| Risk | Mitigation |
|---|---|
| Wrong or double re-attempt, penalising the courier | Idempotency key from AWB, action and payload; read the shipment back before retrying; never trust a 200 alone |
| TMS flakiness (about 15% of reads return 500; 30 requests a minute) | Shared limiter with backoff; poll as the source of truth; capacity of about 43,000 calls a day, enough for the pilot but not for all brands at once |
| Agent promises a refund or discount | Code-level output filter, not only prompt instructions |
| Customer data leaks to a third-party LLM or logs | Mask phone, name and address before every LLM call; log only masked text; test that scans for leaks |
| Message sent after STOP | Check the opted-out flag before every outbound message; TMS also returns 409 |
| Misread language, date or address | Confirm back before any write; validate slots in code, not in the model |
| Cost above INR 10 per rescue | Small model, one call per turn, cost tracked per conversation |

## Week-1 rollout plan
Run in shadow mode first (agent drafts, desk sends) for a day, then live on one brand at 10% of NDRs. Watch: wrong-write rate, rescue rate by reason, reply rate by language, opt-out and abuse rate, median time to resolve, cost per rescue. Pause the brand if wrong-write exceeds 1% or any message is sent after a STOP.
