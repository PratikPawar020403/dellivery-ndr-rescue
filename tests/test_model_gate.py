"""M6: only short, number-free messages with no address signs may reach the third-party model."""
import pytest

from conftest import StubLlm, World

HELD_BACK = [
    "D-45 Vasant Kunj",
    "B 402 Hiranandani Estate",
    "C-204 Lodha Splendora Thane",
    "घर ४५ वसंत कुंज",
    "we live above the Sharma medical store",
    "come to Gupta sweets, I sit there",
    "my office is at Infosys campus gate two",
    "ask for me at the Reliance petrol pump",
]
ALLOWED = [
    "hmm let me think",
    "what is this about",
    "who sent this order",
    "can you explain again",
]


def seen_by_model(text):
    stub = StubLlm()
    w = World(llm=stub, rules_first=False)
    _, cid, _ = w.open("CUSTOMER_NOT_REACHABLE", language="en")
    replies = w.say(cid, text)
    assert replies, "the customer must still get a reply"
    return text in "\n".join(stub.prompts)


@pytest.mark.parametrize("text", HELD_BACK)
def test_numbers_or_long_messages_are_not_sent(text):
    assert not seen_by_model(text)


@pytest.mark.parametrize("text", ALLOWED)
def test_short_plain_messages_still_reach_the_model(text):
    assert seen_by_model(text)
