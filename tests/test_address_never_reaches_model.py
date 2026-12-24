"""M6: customer addresses must not reach the third-party model, in any language."""
import pytest

from conftest import StubLlm, World

ADDRESSES = [
    ("புது முகவரி 12 காந்தி தெரு, அண்ணா நகர்", ["காந்தி", "அண்ணா"]),
    ("नया पता मकान 12 गांधी गली, शिवाजी नगर", ["गांधी", "शिवाजी"]),
    ("ghar Lane 3 Shivaji Nagar mein hai, mandir ke peeche", ["Shivaji", "mandir"]),
    ("Flat 4B Sai Residency near SBI bank Andheri 400053", ["Sai Residency", "SBI", "Andheri", "400053"]),
    ("send it to Rose Villa, opposite Don Bosco school, Borivali", ["Rose Villa", "Don Bosco", "Borivali"]),
]


def run(reason, text):
    prompts = []
    stub = StubLlm(lambda p: {"language": "en", "script": "latin", "intent": "unclear", "slots": {}})

    def spy(prompt):
        prompts.append(prompt)
        return stub(prompt)

    w = World(llm=spy, rules_first=False)
    _, cid, _ = w.open(reason, language=None)
    replies = w.say(cid, text)
    return replies, "\n".join(prompts)


@pytest.mark.parametrize("reason", ["ADDRESS_ISSUE", "CUSTOMER_NOT_REACHABLE"])
@pytest.mark.parametrize("text,secrets", ADDRESSES)
def test_address_fragments_never_reach_the_model(reason, text, secrets):
    replies, seen = run(reason, text)
    assert replies, "the customer must still get a reply"
    for s in secrets:
        assert s not in seen, s


def test_model_is_still_used_for_ordinary_unclear_messages():
    _, seen = run("CUSTOMER_NOT_REACHABLE", "hmm let me think about it")
    assert "hmm let me think" in seen
