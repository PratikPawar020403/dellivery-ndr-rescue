"""A wrong line1 reaches the courier. When in doubt the parser must return line1=None (the agent then asks
the customer to resend in a fixed format). It must never return chatter or a phone number as part of line1."""
import pytest

from app.convo import parse


@pytest.mark.parametrize("text,line1,pin", [
    ("I have 2 kids so call first. Address: 9, MG Road, near SBI, 560001", "9, MG Road", "560001"),
    ("Order 2 din se ruka hai. Ghar 45, Nehru Nagar, mandir ke paas, 226010", "Ghar 45, Nehru Nagar", "226010"),
    ("Deliver tomorrow. Also address is Sunrise Villa, Baner Road, near Axis Bank, 411045",
     "Sunrise Villa, Baner Road", "411045"),
    ("My number is 9876543210, address Flat 2, Lake View, near Metro, 560038", "Flat 2, Lake View", "560038"),
])
def test_chatter_and_phone_numbers_never_reach_line1(text, line1, pin):
    a = parse.parse_address(text)
    assert a.line1 in (line1, None), a.line1     # exact, or honestly unsure
    assert a.pincode == pin


def test_landmark_in_the_middle_is_still_found():
    a = parse.parse_address("Flat 4, Sai Krupa, near Bus Depot, 2nd floor, pincode 411001")
    assert a.landmark == "Bus Depot" and a.pincode == "411001"
    assert a.line1 is None or ("Flat 4, Sai Krupa" in a.line1 and "Bus Depot" not in a.line1)
