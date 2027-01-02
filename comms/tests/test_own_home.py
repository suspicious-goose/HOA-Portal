# ruff: noqa: F811
"""A text never answers about another property (owner 2027-01-02: "make sure a text can never
give an answer about another property"): every kind of answer, every role, whatever lot, address
or name the question holds, and whatever the AI or a document says."""

from __future__ import annotations

from datetime import timedelta
from unittest import mock

import pytest
from django.utils import timezone

from comms import own_home, sms_helper
from comms.models import Announcement, Event, HelperText
from comms.tests.test_sms import _opt_in, fake, w  # noqa: F401
from comms.tests.test_sms_helper import (  # noqa: F401
    NUMBER,
    STRANGER,
    _answer,
    _answer_ai,
    _charge,
    _requests,
    _said,
    on,
    phone,
)
from community import assistant, assistant_mine
from community import services as community
from community.models import ContactProfile, Role
from community.tests.factories import LotFactory, days_ago, make_member
from community.tests.test_assistant_lookups import _owner_request, _violation
from community.tests.test_assistant_mine import _arc
from core.policy import SYSTEM
from core.scoping import system_access
from ledger import services as ledger

pytestmark = pytest.mark.django_db

ADDRESS = "212 Orchard Way"
# What only the neighbor's records hold.
SECRETS = ("777.77", "88.88", "gazebo", "Barking", ADDRESS, "Orchard", "Quill", "Parking")


def _fill(lot, member, cents, paid, arc, request, category):
    _charge(lot, cents)
    ledger.record_payment(
        lot=lot,
        amount_cents=paid,
        received_on=timezone.localdate(),
        method="check",
        reference=f"R{lot.number}",
        actor=SYSTEM,
    )
    _arc(lot, member, arc)
    _owner_request(lot, member, subject=request)
    _violation(lot, category=category)


@pytest.fixture
def next_door(on):
    lot = LotFactory(street_address=ADDRESS)
    member = make_member(lots=[lot])
    with system_access("t"):
        person = member.person
        person.display_name = person.legal_name = "Nadia Quill"
        person.save()
    _fill(lot, member, 77777, 8888, "Nadia's gazebo", "Barking at night", "parking")
    _fill(on["lot"], on["owner"], 12345, 1100, "My shed", "Streetlight out", "other")
    return {"lot": lot, "owner": member}


def _ask(phone, fake, question, sender=NUMBER, intent="none", **answer) -> str:
    fake.sent.clear()
    phone.add(question, sender=sender)
    with _answer(**answer) if answer else _answer_ai(intent):
        sms_helper.poll()
    return _said(fake)


def _texter(who, on, fake):
    """A login in this role at STRANGER, with a home of its own or none."""
    own = [LotFactory(street_address="31 Meadow Lane")]
    user = {
        "owner": lambda: make_member(lots=own),
        "board with a home": lambda: make_member(board=True, lots=own),
        "board without one": lambda: make_member(board=True),
        "sysadmin": lambda: make_member(lots=own, roles=[Role.SYSADMIN]),
        "auditor": lambda: make_member(lots=own, roles=[Role.AUDITOR]),
        "reviewer": lambda: make_member(lots=own, roles=[Role.ARC_REVIEWER]),
        "manager": lambda: make_member(roles=[Role.MANAGER]),
    }[who]()
    _opt_in(user, STRANGER, fake)
    return user


ROLES = [
    "owner",
    "board with a home",
    "board without one",
    "sysadmin",
    "auditor",
    "reviewer",
    "manager",
]


@pytest.mark.parametrize("who", ROLES)
def test_no_kind_of_answer_holds_anything_of_another_home(on, next_door, fake, phone, who):
    _texter(who, on, fake)
    for intent in [i for i in assistant_mine.INTENTS if i != "none"]:
        with mock.patch("core.rate_limit.over", return_value=False):
            said = _ask(phone, fake, "Tell me about that please?", sender=STRANGER, intent=intent)
        for secret in SECRETS:
            assert secret not in said, (intent, said)


NAMES_ANOTHER = [
    "What does lot {n} owe?",
    "lot #{n}",
    "Is lot no. {n} past due?",
    "Lot {n}A balance",
    "lot-{n}",
    "lot ({n})",
    "#{n} balance",
    "what does number {n} owe",
    "what does unit {n} owe",
    "What does property {n} owe?",
    "what does lot seven hundred owe",
    "the seventh lot",
    "lots {mine} and {n}",
    "lots {mine}, {mine} through 9999",
    "My lot is {n}, what do I owe?",
    "What is open on 212 Orchard Way?",
    "212-214 Orchard Way",
    "does two hundred twelve orchard way have violations",
    "Who owns 212 Orchard Way?",
    "Does my neighbor have a drainage easement?",
    "Does the house behind me have an easement?",
    "What does lot 9876 owe?",
    "What does 9 Nowhere Street owe?",
]


@pytest.mark.parametrize("question", NAMES_ANOTHER)
@pytest.mark.parametrize("who", ["owner", "board with a home", "manager"])
def test_a_question_that_names_another_home_is_refused_in_the_same_words(
    on, next_door, fake, phone, who, question
):
    user = _texter(who, on, fake)
    mine = next(iter(own_home.own_lots(user).values()), (on["lot"].number,))[0]
    question = question.format(n=next_door["lot"].number, mine=mine)
    with mock.patch("community.assistant.ask") as ask:
        fake.sent.clear()
        phone.add(question, sender=STRANGER)
        sms_helper.poll()
    assert own_home.REFUSAL in _said(fake) and not ask.called
    with system_access("t"):
        assert len(_requests()) == 2  # nothing went to the board for it


# Where the answer would be a record: in the same words for a name or a street that is known
# here and for one that isn't, so the refusal tells nothing.
OF_OTHERS = [
    "When did {name} last pay?",
    "Does {name} owe anything?",
    "{name}'s balance",
    "Has {name} been fined?",
    "balance of {name}",
    "violations for {name}",
    "what about {name}",
    "what does 212 {street} owe",
    "{street} way 212 balance",
    "the house on {street}",
    "the {street} way house balance",
    "Mrs. {name}'s ARC request",
    "what does 212 owe",
    "balance for 7",
    "what does my neighbor owe",
    "neigbor balance",
    "the house next to mine",
    "my mother's balance",
    "the lot behind me",
    "does anyone owe money",
    "what did the previous owner owe",
]


@pytest.mark.parametrize("question", OF_OTHERS)
def test_a_record_is_never_the_answer_about_somebody_else(on, next_door, fake, phone, question):
    for name, street in (("Quill", "Orchard"), ("Zelda", "Maple")):
        for intent in ("balance", "my_violations"):
            asked = question.format(name=name, street=street)
            with mock.patch("core.rate_limit.over", return_value=False):
                said = _ask(phone, fake, asked, intent=intent)
            # Or, where no record was meant: on to the board, for either name.
            assert own_home.REFUSAL in said or "forwarded your question" in said, asked
            assert "$" not in said and "violation notice" not in said, asked


OWN_OR_RULES = [
    "What do I owe on 1 Alpha Way?",
    "what does 1 alpha owe",
    "Do I have violations on lot {mine}?",
    "What's the balance of lot #{mine}",
    "My lot is {mine}, what do I owe?",
    "my house number is 1",
    "Can I put up a 6 foot fence along the road?",
    "Can I park 3 cars in my drive?",
    "How many dogs can I have, is 2 ok?",
    "What does section 7.2 say?",
    "What is rule 12?",
    "What is rule no. 12?",
    "Status of request #45",
    "Can I see resolution 2026-3",
    "Can I paint my door green or white?",
    "My lot is 2 acres, can I put up a barn?",
    "I have a lot 3 questions",
    "thanks a lot 2 questions",
    "a house 3 stories high ok?",
    "Is my bill paid?",
    "When are the bills due?",
    "Did my last 3 payments arrive?",
    "I paid $250 on Jan 3, did it post?",
    "Is the pool still closed?",
    "Is the meeting on January 7 at 7 pm?",
    "Will the pool open in May?",
    "Is trash picked up on Orchard Way?",
    "Is a 250 dollar fine normal?",
    "Can I plant 5 orchard trees?",
    "Who is Robert Smith?",
    "How much are the dues for everyone?",
    "Two neighbors share my fence, who repairs it?",
    "Does my neighbor need approval for a fence?",
]


@pytest.mark.parametrize("question", OWN_OR_RULES)
def test_ones_own_home_and_the_rules_are_no_other_home(on, next_door, question):
    question = question.format(mine=on["lot"].number)
    assert not own_home.names_another(on["owner"], question), question
    if "2 ok" not in question and "5 orchard" not in question:  # a number without its thing
        assert not own_home.asks_elsewhere(on["owner"], question), question
    if not any(word in question for word in ("eighbor", "everyone", "Who is")):
        assert not own_home.asks_of_others(question), question


@pytest.mark.parametrize(
    "question", ["What does lot {mine} owe?", "what does 1 Alpha Way owe", "lot {mine} balance"]
)
def test_ones_own_lot_gets_ones_own_figure(on, next_door, fake, phone, question):
    said = _ask(phone, fake, question.format(mine=on["lot"].number))
    assert "Your home, 1 Alpha Way: you owe $112.45" in said


TELLS = [
    "The owner of lot [removed] must keep the basin clear.",
    "Yes, the home on [removed] has one.",
    "212 Orchard Way has a drainage easement.",
    "two hundred twelve Orchard Way",
    "212-214 Orchard Way",
    "212 and 214 Orchard Way",
    "212 Orchard Road",
    "212 N Orchard Way",
    "Orchard Way 212",
    "Hearing for the Orchard Way house",
    "Lot {n} owes $40.",
    "Lien on lot number seven",
    "Lots {mine} through {n} share a basin.",
    "Lot {mine}A",
    "Fence at #7",
    "Unit 7",
    "Nadia Quill was fined.",
    "Quill, Nadia",
    "Nadia M. Quill",
    "Fence variance for the Quill residence",
    "Nadia's fence",
    "Mr. and Mrs. Quill",
    "Thanks to N. Quill",
    "Fine for 5B Birch Court",
    "5b birch",
]


@pytest.mark.parametrize("words", TELLS)
def test_words_about_another_home_never_go_out(on, next_door, fake, phone, words):
    """From a document or the AI, the board's own typed answer, a title, or a record."""
    LotFactory(street_address="5B Birch Court")
    words = words.format(n=next_door["lot"].number, mine=on["lot"].number)
    quote = assistant.Quote("Declaration", "x", "/documents/1/")
    typed = assistant.Quote("FAQ", words, "/documents/1/#g-qa-1", source="community")
    for kept in (
        {"summary": words, "quotes": [quote]},
        {"summary": "See below.", "quotes": [typed]},
    ):
        said = _ask(phone, fake, "Is there an easement?", outcome="answered", **kept)
        assert "I can't put it in a text" in said and "/documents/1/" in said
        assert words not in said
    for intent, question in (("decisions", "What did the board decide?"), ("balance", "my dues")):
        mine = assistant_mine.Mine(
            intent,
            "H",
            [assistant_mine.Line("All fine"), assistant_mine.Line(words)],
            ("Open", "/r/"),
        )
        said = _ask(phone, fake, question, outcome="mine", mine=mine)
        assert "ll fine" in said and words not in said and "/r/" in said, said


@pytest.mark.parametrize(
    "words",
    [
        "Your home, 1 Alpha Way: you owe $112.45, due by January 2, 2027",
        "Resolution 2026-3, Reserve policy (adopted December 3, 2026)",
        "A fence may be 6 feet tall and 10 feet from the road (Section 7.2).",
        "Each lot is at least 1 acre, and a lot has one vote.",
        "Paving on Orchard Way starts on Monday at 8:00 AM.",
        "Call the board at the annual meeting; 20% of the 44 lots must be there.",
    ],
)
def test_ordinary_words_go_out(on, next_door, words):
    assert not own_home.tells_of_another(on["owner"], words)


def test_a_cut_answer_is_checked_before_it_is_cut(on, next_door, fake, phone):
    words = "x" * (sms_helper.MAX_REPLY - 4) + " 212 Orchard Way"
    said = _ask(phone, fake, "Is there an easement?", outcome="answered", summary=words)
    assert "I can't put it in a text" in said


def test_a_street_like_ones_own_is_another_home(on, next_door):
    user = make_member(lots=[LotFactory(street_address="12 Oak Creek Lane")])
    LotFactory(street_address="12 Oak Creek Court")
    for other in ("12 Oak Creek Court", "12 Oak Hill Lane", "12 oak creek"):
        assert own_home.names_another(user, f"What does {other} owe?") or own_home.asks_elsewhere(
            user, f"What does {other} owe?"
        )
        assert own_home.tells_of_another(user, f"Fine for {other}")
    assert not own_home.names_another(user, "What does 12 Oak Creek Lane owe?")


def test_two_homes_of_ones_own_in_one_question(on, next_door):
    user = make_member(lots=[on["lot"], next_door["lot"]])
    a, b = on["lot"].number, next_door["lot"].number
    assert not own_home.names_another(user, f"What do lots {a} and {b} owe?")
    assert not own_home.tells_of_another(user, f"Lot {a}, 1 Alpha Way. Lot {b}, {ADDRESS}.")
    assert own_home.names_another(user, f"What do lots {a}, {b} and 9876 owe?")


def test_each_answer_says_whose_home_it_is_about(on, next_door, fake, phone):
    for question in (
        "What do I owe?",
        "my payments",
        "any violations on my home",
        "my ARC request",
    ):
        intent = assistant_mine.quick_intent(question) or "my_violations"
        said = _ask(phone, fake, question, intent=intent)
        assert "Your home, 1 Alpha Way:" in said, said


def test_two_homes_under_one_login_are_each_named(on, next_door, fake, phone):
    second = LotFactory(street_address="44 Birch Court")
    community.record_ownership(
        person=on["owner"].person, lot=second, start_date=days_ago(100), actor=SYSTEM
    )
    _arc(second, on["owner"], "Back deck")
    _charge(second, 500)
    said = _ask(phone, fake, "What do I owe?")
    assert "1 Alpha Way: you owe $112.45" in said and "44 Birch Court: you owe $5.00" in said
    said = _ask(phone, fake, "my ARC request")
    assert "44 Birch Court: Back deck" in said and "1 Alpha Way: My shed" in said


def test_someone_who_sold_gets_nothing_of_that_home(on, next_door, fake, phone):
    """Sold with no other home: a number the portal doesn't know. With another home: only it."""
    second = LotFactory(street_address="44 Birch Court")
    buyer = make_member()
    today = timezone.localdate()
    community.transfer_lot(
        lot=on["lot"], new_owners=[buyer.person], transfer_date=today, actor=SYSTEM
    )
    assert "don't recognize" in _ask(phone, fake, "What do I owe?")
    community.record_ownership(
        person=on["owner"].person, lot=second, start_date=today, actor=SYSTEM
    )
    for intent, question in (
        ("balance", "What do I owe?"),
        ("my_payments", "my payments"),
        ("my_arc", "my ARC request"),
        ("my_requests", "my requests"),
        ("my_violations", "my violations"),
        ("my_home", "my lot"),
    ):
        said = _ask(phone, fake, question, intent=intent)
        for secret in ("112.45", "11.00", "My shed", "Streetlight", "1 Alpha"):
            assert secret not in said, said
    assert own_home.REFUSAL in _ask(phone, fake, "What does 1 Alpha Way owe?")


OWN = ["balance", "next_payment", "my_payments", "my_home", "my_violations", "my_arc"]
OWN += ["my_requests", "statement_delivery"]


@pytest.mark.parametrize("intent", OWN)
def test_a_phone_with_people_of_different_homes_gets_no_records(
    on,
    next_door,
    fake,
    phone,
    intent,
):
    """Shared by two people, or moved on to another one: whoever texts, nobody's records."""
    _opt_in(next_door["owner"], NUMBER, fake)
    said = _ask(phone, fake, "Tell me about that please?", intent=intent)
    assert "more than one login" in said and "$" not in said
    for secret in (*SECRETS, "My shed", "Alpha"):
        assert secret not in said


def test_the_last_one_to_prove_the_number_left_so_the_one_before_gets_no_records(
    on,
    next_door,
    fake,
    phone,
):
    _opt_in(next_door["owner"], NUMBER, fake)
    community.transfer_lot(
        lot=next_door["lot"],
        new_owners=[make_member().person],
        transfer_date=timezone.localdate(),
        actor=SYSTEM,
    )
    assert "more than one login" in _ask(phone, fake, "What do I owe?")


def test_a_couple_of_one_home_on_one_phone_still_gets_answers(on, fake, phone):
    _charge(on["lot"], 12345)
    _opt_in(make_member(lots=[on["lot"]]), NUMBER, fake)
    assert ContactProfile.objects.unscoped("t").filter(sms_number=NUMBER).count() == 2
    assert "you owe $123.45" in _ask(phone, fake, "What do I owe?")


def test_the_communitys_lists_leave_out_a_line_about_a_home(on, next_door, fake, phone):
    soon = timezone.now() + timedelta(days=2)
    with system_access("t"):
        Event.objects.create(title="Picnic", starts_at=soon, created_by=on["board"])
        Event.objects.create(
            title="Yard sale", location=ADDRESS, starts_at=soon, created_by=on["board"]
        )
        for title in (
            "Pool opens",
            f"Hearing for lot {next_door['lot'].number}",
            "Thanks, Nadia Quill",
        ):
            Announcement.objects.create(title=title, body="x", published_by=on["board"])
    said = _ask(phone, fake, "What's coming up?")
    assert "Picnic" in said and "Yard sale" not in said and "More: http" in said
    said = _ask(phone, fake, "Any news?")
    assert "Pool opens" in said and "Hearing" not in said and "Quill" not in said
    titles = ("Reserve policy", f"Fine for {ADDRESS}")
    mine = assistant_mine.Mine(
        "decisions", "H", [assistant_mine.Line(t) for t in titles], ("Open", "/r/")
    )
    said = _ask(phone, fake, "What did the board decide?", outcome="mine", mine=mine)
    assert "Reserve policy" in said and "Fine" not in said


def test_a_phone_shared_with_a_tenant_or_someone_without_a_home_gets_no_records(
    on, next_door, fake, phone
):
    tenant = make_member(lots=[next_door["lot"]])
    with mock.patch.object(own_home, "_homes") as homes:
        homes.side_effect = lambda user: frozenset({9 if user == tenant else 1})
        _opt_in(tenant, STRANGER, fake)
        _opt_in(on["owner"], STRANGER, fake)
        assert "more than one login" in _ask(phone, fake, "What do I owe?", sender=STRANGER)


def test_a_shared_phone_still_gets_what_the_documents_say(on, next_door, fake, phone):
    _opt_in(next_door["owner"], NUMBER, fake)
    mine = assistant_mine.Mine("balance", "H", [assistant_mine.Line("You owe $5.00")])
    said = _ask(
        phone, fake, "When are dues late?", outcome="answered", summary="After the 30th.", mine=mine
    )
    assert "After the 30th" in said and "$5.00" not in said


def test_a_question_sent_on_keeps_no_word_of_it_in_the_text(on, next_door, fake, phone):
    said = _ask(phone, fake, "Who plows the entrance?")
    assert "forwarded your question" in said and "plows" not in said
    assert HelperText.objects.unscoped("t").count() == 1


# --- The words alone, against a made-up register (the reviewers' own examples) ------------------


@pytest.fixture
def register(monkeypatch):
    """The texter is at lot 12, 1 Alpha Way."""
    homes = [(7, "212 Orchard Way"), (14, "18 Oak Creek Lane"), (15, "30 St. James Court")]
    homes += [(16, "5B Birch Court"), (17, "9 Alpha Way"), (18, "44 Old Mill Road")]
    names = ["Nadia Quill", "Robert Smith", "Ana Maria de la Cruz", "Will Grant", "Li Wu"]
    names += ["Karen O'Malley", "Dawn Hill", "Hunter Price"]
    monkeypatch.setattr(own_home, "own_lots", lambda user, rented=False: {1: (12, "1 Alpha Way")})
    monkeypatch.setattr(own_home, "_others", lambda mine: homes)
    monkeypatch.setattr(
        own_home,
        "_people",
        lambda user, mine, board: (
            [(name, board and name == "Karen O'Malley") for name in names],
            {"casey", "morgan", "smith"},  # the texter's household; a namesake lives elsewhere
        ),
    )


TITLES = [
    "Resolution 2026-4, Lot 7 tree removal (adopted December 3, 2026)",
    "Lot 7 violation hearing (December 9, 2026)",
    "Lot 7 owner fined",
    "Lot 7 payment plan",
    "Lot 7 request approved",
    "Lot 7 dog complaint",
    "Lot 7 vehicle violation",
    "Lot 7 days late",
    "Lot 7 bedroom addition",
    "Lot 7 yard sale",
    "Hearing on violation 212 Orchard Way (December 9, 2026)",
    "Request 212 Orchard Way",
    "Ref. 212 Orchard Way fence",
    "Account 212 Orchard Way",
    "Item 212 Orchard Way",
    "December 9 Alpha Way",
    "May 18 Oak Creek Lane",
    "2012 Orchard Way",
    "Variance, Orchard Way: 212",
    "Variance for 212 (Orchard Way)",
    "Lot 12 and seven share a basin",
    "212/Orchard",
    "212\u2014Orchard Way",
    "212 on Orchard Way",
    "Orchard Way - 212",
    "1 Alpha Way & 9",
    "1 Alpha Way and 9",
    "5-B Birch",
    "212 fence variance",
    "Lot 12/7",
    "Lot 12 (and 7)",
    "Lot 12 vs. 7",
    "Lot 12-A",
    "Lot, 7",
    "Lot/7",
    "Lt 7",
    "Plot 7",
    "Homesite 7",
    "7th lot",
    "twelfth lot",
    "Variance granted to 7",
    "Exempt: 7, 9 and 15",
    "Fence variance: Grant",
    "Hearing: Hill",
    "Grant's fence",
    "Price's appeal",
    "Owner: Hill",
    "W. Grant",
    "WU fence",
    "Lot\\u200b7",
]


@pytest.mark.parametrize("title", TITLES)
def test_a_title_about_another_home_stays_in_the_portal(register, title):
    assert own_home.tells_of_another(None, title, board=False, strict=True)


PLAIN_TITLES = [
    "Resolution 2026-3, Reserve policy (adopted December 3, 2026)",
    "Trash pickup moves to Friday (December 9, 2026)",
    "Annual meeting: January 12, 2027 at 7:00 PM, Town hall",
    "2027 budget survey: Survey (not binding), closes Jan 9",
    "Board election 2027: Board election (binding), 3 seats, vote by January 9, 2027 at 5 PM",
    "Paving on Orchard Way starts on Monday at 8:00 AM.",
    "Spring cleanup day: May 2, 2027 at 9:00 AM",
    "Minutes of the annual meeting of December 3, 2026",
    "Amendment 3 to the declaration",
    "Holiday lights down by January 15",
    "Winter parking reminder",
    "Snow removal on Oak Creek Lane",
    "Reserve study 2027",
]


@pytest.mark.parametrize("title", PLAIN_TITLES)
def test_a_title_about_the_community_goes_out(register, title):
    assert not own_home.tells_of_another(None, title, board=False, strict=True)


RULES = [
    "A fence may be 6 feet tall and 10 feet from the road (Section 7.2).",
    "Each lot is at least 1 acre, and a lot has one vote.",
    "Call the board at the annual meeting; 20% of the 44 lots must be there.",
    "Owners pay within 30 days; after 15 days a late fee of $25 applies.",
    "No more than 3 dogs per home. The quorum is one tenth of the lots.",
    "Homes one and a half stories tall are fine.",
    "The owner of a lot must grant access; the board will bill the cost.",
]


@pytest.mark.parametrize("words", RULES)
def test_a_rule_goes_out(register, words):
    assert not own_home.tells_of_another(None, words)


PASSAGES = [
    "Status by lot\n1. approved\n2. denied\n3. approved",
    "Exempt homes\n1. approved\n2. denied",
    "Lot 12 approved; 7 denied.",
    "The fence at lot 12 was approved; 7 was denied.",
    "Lot 12: approved; 7 - denied",
    "Lot 12: approved; 7: $50 fine",
    "For the violation by O'Malley, contact Karen O'Malley about payment.",
    "Contact Karen O'Malley about O'Malley's fence.",
    "The property on Orchard Way was fined.",
    "The parcel at Orchard Way was fined.",
    "Home 1 Birch Court was fined $100.",
    "Home 1 Birch was fined $100.",
    "Lot 12 Orchard Way was approved.",
    "House 1, Willow Bend Lane, is behind on dues.",
    "Lot 12: approved; 7: denied.",
    "L7 is exempt from the fence rule.",
    "Exempt: 212",
    "The Orchard Way property was granted a variance.",
    "Contact Karen O'Malley about violations. Karen O'Malley's fence violation was fined.",
    "Lots subject to a drainage easement along the rear lot line: 7, 9, 15 and 22.",
    "Lots subject to a drainage easement along the rear lot line are 7, 9, 15 and 22.",
    "The following lots have a drainage easement: 7, 9 and 15.",
    "Lots with a conservation easement are 7, 9 and 15.",
    "The lots bordering the basin (7, 9 and 15) may not build in the rear 20 feet.",
    "Lots numbered 7 and 9 share the private drive.",
    "Lots identified on the Plan as 7 and 9 share it.",
    "Lots benefited: 7, 9, 15",
    "Lots exempt from this rule: 7.",
    "Lots exempt: 7. All others pay.",
    "Units benefited are 7, 9 and 15.",
    "Owners of 7 and 9 maintain the drive.",
    "Lots with shared driveways: 7/9, 15/16",
    "EXHIBIT C. Lots subject to a drainage easement.\n7  Rear line\n9  Side line",
    "Lot   Easement, ft.\n7  Rear line\n9  Side line",
    "Exempt owners: 212,214,216",
    "Homes exempt from this rule: 212,214",
    "Lots with an easement: 7,101,102",
    "Lots (1) and (2) are exempt.",
    "LOTS (1) AND (2) ARE EXEMPT.",
    "Exempt parcels.\n7 Rear line\n9 Side line",
    "Exempt properties.\n7 Rear line\n9 Side line",
    "Exempt lots.\n- 7 Rear\n- 9 Side",
    "Exempt lots.\n(7) Rear\n(9) Side",
    "Lots with an easement: 7 to 10 feet.",
    "Homes (1) and (2) are exempt.",
    "Parcels (1) and (2) are exempt.",
    "Lot (1) has a drainage easement. Lot (2) has a sewer easement.",
    "The board will contact Karen O'Malley about the fence violation.",
    "Homes with violations: 7 parking complaint",
    "Lots with an easement: 7-20 feet, 9-30 feet",
    "The driveway serves 7 and 9.",
    "The owner of 7 maintains the basin.",
    "Owners responsible for the basin: 7, 9 and 15.",
    "The following owners are exempt: 7, 9 and 15.",
    "Lots with drainage easements: 7 - 20 feet, 9 - 30 feet.",
    "Lot (7) has a drainage easement.",
    "Lots (7) and (9) are exempt.",
    "The exempt Lot: 7. All others pay.",
    "Rules: 1. Keep the grass cut. 2. The exempt Lot: 7. All others pay.",
    "Lots subject to an easement:\n7, 9 and 15",
    "Lots with an easement - 7, 9 and 15",
    "Lots with an easement include 7, 9 and 15.",
    "The lots with an easement are seven and nine.",
    "Lots with an easement: (7) and (9)",
    "Lot | Easement\n7 | Drainage",
    "The board fined Karen O'Malley.",
    "Karen O'Malley is behind on dues.",
    "Karen O'Malley's dues are late.",
    "The fence at 212 was approved.",
    "212 may keep its shed.",
    "Lot   Easement\n7   Drainage, rear 20 feet\n9   Sewer, 30 feet",
    "Variance, corner lot on Orchard Way",
    "Karen O'Malley's fence request was approved; she recused herself.",
    "Karen O'Malley was granted a variance for her shed.",
    "The O'Malley deck was approved.",
]


@pytest.mark.parametrize("words", PASSAGES)
def test_a_list_of_lots_or_a_board_members_own_matter_stays_in_the_portal(register, words):
    assert own_home.tells_of_another(None, words)


ORDINARY = [
    "Everyone at your home (adults and teens, kids 5-12, under 5) may come.",
    "Fences: 4 to 6 feet.",
    "Sheds: 10 x 12 feet.",
    "Hearing: 7 to 9 pm.",
    "Late: 15 calendar days after the due date.",
    "Driveways: 3 parking spaces.",
    "For questions about fines, please contact Karen O'Malley about payment.",
    "Lot 12 may place a shed in the back yard.",
    "Home 1 was approved.",
    "Amendments 2026: Amendment ballot (binding), 2 amendments, vote by January 9, 2027",
    "Homes may be 1,800 to 2,400 square feet.",
    "For driveways, 10 to 20 feet is allowed.",
    "Notice of an owners' meeting (\u00a7 5308(a): 10 to 60 days ahead) is mailed.",
    "The owner must:\n1. Maintain the home\n2. Mow the grass",
    "An application must show (1) the home (2) the fence.",
    "Please contact Karen O'Malley about violations.",
    "Questions? Contact Karen O'Malley about violations.",
    "Owners are subject to 68 Pa. C.S. 5101.",
    "A home is sold with the certificate of 68 Pa.C.S. \u00a7 5407.",
    "Homes must be at least 1,800 square feet.",
    "A home is rented for at least 12 consecutive months.",
    "A lot owner has 10 business days to answer.",
    "Owners elect a board of 5.",
    "Each home has 2 parking spaces.",
    "An owner answers\n30 days after the notice and pays\n15 days later.",
    "My home: you owe $12,345.67, due by January 2, 2027",
    "Driveways of 10 to 20 feet are allowed.",
    "Owners are entitled to 2 guest passes.",
    "Driveway at 1 Alpha Way: approved",
    "Contact Karen O'Malley about violations.",
    "The homes on Orchard Way get new mailboxes.",
    "Each Lot shall: (1) be mowed; (2) be kept clear.",
    "A home may have up to two (2) dogs.",
    "Find a home or an owner: 1. Open Homes and owners.\n2. Search by name.\n3. Open the home.",
    "A late fee applies per Lot, 30 days after the due date.",
    "Dues are paid per lot, 12 monthly payments a year.",
    "There is one vote for each home: 44 votes in all.",
    "The owner of each Lot: 1. keeps the grass cut; 2. keeps the walk clear.",
    "The plan is recorded as Plan No. 12345.",
    "Use paint color No. 7005 on all doors.",
    "Owners pay within 30 days of the notice.",
    "Easements are 20 feet wide along the rear lot line.",
    "Karen O'Malley: President",
    "Questions go to Karen O'Malley at the annual meeting.",
    "Homes are to be painted every 10 years.",
]


@pytest.mark.parametrize("words", ORDINARY)
def test_ordinary_sentences_of_a_document_go_out(register, words):
    assert not own_home.tells_of_another(None, words)


@pytest.mark.parametrize(
    "words",
    [
        "Fence at the O'Malley residence was denied",
        "Variance for the Smith residence",
        "Mr. Smith was fined",
    ],
)
def test_a_home_of_a_board_member_or_a_namesake_is_another_home(register, words):
    assert own_home.tells_of_another(None, words)


FACTS = [
    "Does the Orchard Way house have a drainage easement?",
    "Does 212 have a drainage easement?",
    "Is Robert Smith's home subject to an easement?",
    "Lot 7 tree easement?",
    "Did the board approve my neighbor's shed?",
    "Was Quill's fence approved?",
    "Which house got a variance?",
    "Is 212 exempt?",
    "lot 7 tree removal approved?",
    "lot 12 and seven balance",
]


@pytest.mark.parametrize("question", FACTS)
def test_a_fact_about_another_home_is_refused_when_the_documents_answer(register, question):
    assert own_home.names_another(None, question) or own_home.asks_a_fact_elsewhere(None, question)


ABOUT_RULES = [
    "Can I add a second house on my lot?",
    "Can I build a second home for my mother?",
    "Can I have 6 chickens?",
    "Can I build a 10 by 12 shed?",
    "Do I need approval to replace 2 windows?",
    "Can my tenant use the pool?",
    "How do I report a neighbor's barking dog?",
    "What day is trash picked up?",
    "Was the budget approved?",
    "Is the pool open on Sundays?",
    "Does the association have insurance?",
    "What is the association's address?",
    "What's the late fee?",
    "What are the board's duties?",
    "Who pays for a shared fence?",
    "Is a shed over 120 square feet allowed?",
    "What color can my fence be?",
    "Did the board approve the 2027 budget?",
    "what's today's date",
    "Is there a fine for loud music?",
    "My lot is 2 acres, can I put up a barn?",
    "What does section 7.2 say?",
]


@pytest.mark.parametrize("question", ABOUT_RULES)
def test_a_question_about_the_rules_is_answered(register, question):
    assert not own_home.names_another(None, question)
    assert not own_home.asks_a_fact_elsewhere(None, question)


def test_an_answer_from_a_passage_that_names_a_home_is_a_link(on, next_door, fake, phone):
    """The AI is told to use no names, so its words alone don't show whose home it is."""
    quote = assistant.Quote("Declaration, Exhibit B", "x", "/documents/1/")
    passage = "212 Orchard Way is subject to a drainage easement along its rear line."
    kept = {"outcome": "answered", "quotes": [quote]}
    kept["summary"] = "There is a drainage easement along the rear line."
    for texts in ([passage], ["A rule.", "The owner of [removed] may keep a shed."]):
        said = _ask(phone, fake, "Is there an easement?", rests_on=texts, **kept)
        assert "I can't put it in a text" in said and "drainage" not in said
    said = _ask(phone, fake, "Is there an easement?", rests_on=["Every lot has one."], **kept)
    assert "drainage easement" in said


def test_a_real_document_that_names_a_home_is_a_link_by_text(on, next_door, fake, phone):
    """The whole way: uploaded, searched, scrubbed for the AI, and checked as written."""
    from community import docread
    from community.tests.test_assistant_b import _txt

    words = f"1.1 Drainage easement. {ADDRESS} has a drainage easement along the rear line."
    docread.upload("declaration", _txt(words, "d.txt"), actor=on["board"])
    seen = []

    def answered(question, passages, pages, **_kw):
        seen.extend(p["text"] for p in passages)
        cited = [p["id"] for p in passages if "easement" in p["text"]]
        summary = "There is a drainage easement along the rear line."
        reply = {"found": True, "summary": summary, "passages": cited, "next_step": "none"}
        return reply | {"intent": "none"}

    fake.sent.clear()
    phone.add("Where is there a drainage easement?")
    with mock.patch("core.ai.answer_question", side_effect=answered):
        sms_helper.poll()
    assert seen and ADDRESS not in " ".join(seen)
    said = _said(fake)
    assert "I can't put it in a text" in said and "rear line" not in said


def test_a_lettered_item_is_checked_with_its_heading(on, next_door, fake, phone):
    """The heading names the homes; the item that was cited doesn't."""
    from community import docread
    from community.tests.test_assistant_b import _txt

    number = next_door["lot"].number
    words = (
        f"Section 6.4 Easements. Lot {number} is subject to the following: (a) a drainage easement "
        "twenty feet wide along the rear lot line; (b) no fence, shed or other structure within "
        "thirty feet of the basin."
    )
    docread.upload("declaration", _txt(words, "d.txt"), actor=on["board"])

    def answered(question, passages, pages, **_kw):
        cited = [p["id"] for p in passages if "twenty feet" in p["text"]]
        summary = "There is a drainage easement twenty feet wide along the rear lot line."
        reply = {"found": True, "summary": summary, "passages": cited[-1:], "next_step": "none"}
        return reply | {"intent": "none"}

    fake.sent.clear()
    phone.add("Is there a drainage easement along the rear line?")
    with mock.patch("core.ai.answer_question", side_effect=answered):
        sms_helper.poll()
    said = _said(fake)
    assert "I can't put it in a text" in said and "twenty feet" not in said


@pytest.mark.parametrize(
    "rows",
    [
        [("Article VII", "Easements on Lots 7 and 9."), ("7.1", "A drainage easement runs here.")],
        [("", "ARTICLE VII Easements on Lots 7 and 9."), ("7.1", "An easement runs here.")],
        [("7", "For Lots 7 and 9 only."), ("7.1", "An easement runs here.")],
        [("", "Exhibit C. Lots subject to easements"), ("", "7 Drainage\n9 Sewer")],
    ],
)
def test_a_passage_is_checked_with_what_stands_above_it(on, register, rows):
    from community.models import AssistantPassage
    from documents.models import Document

    with system_access("t"):
        paper = Document.objects.create(title="Declaration", created_by=on["board"])
        made = [
            AssistantPassage.objects.create(
                source="document",
                kind="declaration",
                document=paper,
                title="Declaration",
                label="Declaration",
                url="/documents/1/",
                section=section,
                text=text,
                position=at,
            )
            for at, (section, text) in enumerate(rows)
        ]
        texts = assistant._whole_sections([made[-1]])
    assert not own_home.tells_of_another(None, rows[-1][1])
    assert any(own_home.tells_of_another(None, text) for text in texts)


@pytest.mark.parametrize(
    "title",
    ["Easements on Lots 7 and 9.", "LOTS SEVEN AND NINE", "DRAINAGE EASEMENTS ON LOTS\n7 AND 9"],
)
@pytest.mark.parametrize("gap", [" ", "\n"])
def test_the_lots_an_article_names_in_its_heading_are_kept(on, next_door, fake, phone, title, gap):
    """From the document's own words: the heading used to be taken out of the library."""
    from community import docread
    from community.tests.test_assistant_b import _txt

    if gap == "\n":
        title = title.upper()
    words = f"ARTICLE VII{gap}{title}\nSection 7.1 A drainage easement runs along the rear line."
    docread.upload("declaration", _txt(words, "d.txt"), actor=on["board"])

    def answered(question, passages, pages, **_kw):
        cited = [p["id"] for p in passages if "rear line" in p["text"]]
        summary = "A drainage easement runs along the rear line."
        reply = {"found": True, "summary": summary, "passages": cited, "next_step": "none"}
        return reply | {"intent": "none"}

    fake.sent.clear()
    phone.add("Where does a drainage easement run?")
    with mock.patch("core.ai.answer_question", side_effect=answered):
        sms_helper.poll()
    said = _said(fake)
    assert "I can't put it in a text" in said and "rear line" not in said


def test_an_articles_ordinary_heading_is_still_left_out():
    text = "ARTICLE VI\nUSE RESTRICTIONS\nSection 6.1 No fence may be taller than four feet."
    assert [number for number, _ in assistant.split_sections(text)] == ["6.1"]


@pytest.mark.parametrize("surname", ["Grant", "Hill", "Banks"])
def test_an_everyday_surname_with_a_matter_of_theirs_stays_in_the_portal(on, next_door, surname):
    with system_access("t"):
        person = next_door["owner"].person
        person.display_name = person.legal_name = f"Will {surname}"
        person.save()
    held = lambda words: own_home.tells_of_another(on["owner"], words)  # noqa: E731
    assert held(f"{surname}'s fence was approved.")
    assert surname != "Banks" or held("Banks' fence was approved.")
    assert held(f"{surname.upper()}'S VARIANCE WAS DENIED.")
    for fine in (
        "The board may grant access to the basin.",
        "The park's hours are 8 AM to dusk, and no fence may block it.",
        f"The {surname.lower()}'s fence needs paint.",
    ):
        assert not held(fine), fine


def test_a_home_sold_while_the_answer_is_made_is_not_told(on, next_door, fake, phone):
    from core import policy

    def sold(question, **_kw):
        roles = policy.roles_for(on["owner"])
        mine = assistant_mine.answer("balance", on["owner"], None, question, by_text=True)
        assert mine.lines and roles.account_lot_ids
        with system_access("t"):  # in another process: this one's copy of the roles stays
            from community.models import Ownership

            Ownership.objects.filter(lot=on["lot"]).update(
                start_date=days_ago(30), end_date=days_ago(1)
            )
        return assistant.Answer("mine", mine=mine)

    fake.sent.clear()
    phone.add("What do I owe?")
    with mock.patch("community.assistant.ask", side_effect=sold):
        sms_helper.poll()
    said = _said(fake)
    assert "$" not in said and "Sign in to see it" in said


@pytest.mark.parametrize("question", ["What does home 1 Birch Court owe?", "lot 12 Orchard Way?"])
def test_their_own_number_on_another_street_is_another_home(register, question):
    assert own_home.names_another(None, question)


def test_their_own_number_alone_is_their_home(register):
    for question in ("What does home 1 owe?", "can lot 12 place a shed", "lot 12 balance"):
        assert not own_home.names_another(None, question), question


def test_half_of_a_double_surname_is_a_name(on, next_door):
    with system_access("t"):
        person = next_door["owner"].person
        person.display_name = person.legal_name = "Ines Lopez-Garza"
        person.save()
    for words in ("Ms. Lopez was fined.", "Garza's appeal is on Monday."):
        assert own_home.tells_of_another(on["owner"], words), words


def test_requests_stay_off_a_phone_two_people_of_one_home_share(on, fake, phone):
    """Private within the home (D184); the home's balance is not."""
    partner = make_member(lots=[on["lot"]])
    with system_access("t"):
        mine = ContactProfile.objects.get(person=on["owner"].person)
        profile, _ = ContactProfile.objects.get_or_create(person=partner.person)
        profile.sms_number = mine.sms_number
        profile.sms_verified_at = mine.sms_verified_at - timedelta(days=1)
        profile.save()
    assert own_home.sole_holder(on["owner"], mine.sms_number)
    assert not own_home.sole_holder(on["owner"], mine.sms_number, alone=True)


def test_a_text_reads_only_what_every_owner_may(on):
    """A board member without a home has no switch to Board Mode: still no board guides."""
    with mock.patch("community.assistant_mine.board_side", return_value=True):
        assert assistant.allowed(on["board"], None)["settings"]
        scope = assistant.allowed(on["board"], None, by_text=True)
    assert not scope["settings"] and not scope["approvals"] and not scope["manuals"]
    assert set(scope["guides"]) <= {assistant.GUIDE_SLUG}


def test_the_communitys_own_name_is_no_street(register):
    assert not own_home.tells_of_another(None, "Lot 12, Oak Creek Farms: no violations.")
    assert own_home.tells_of_another(None, "Lot 12, Oak Creek Lane: no violations.")


# --- Plain answers instead of links (D-SMS-PLAIN, owner 2027-01-02) --------------------


def _library(on, *documents):
    from community import docread
    from community.tests.test_assistant_b import _txt

    for n, (kind, words) in enumerate(documents):
        docread.upload(kind, _txt(words, f"d{n}.txt"), actor=on["board"])


def _reader(summaries):
    """An AI that answers from the first passage holding one of these words; what it was sent."""
    sent = []

    def answered(question, passages, pages, **_kw):
        sent.append(passages)
        for word, summary in summaries.items():
            cited = [p["id"] for p in passages if word in p["text"]]
            if cited:
                reply = {"found": True, "summary": summary, "passages": cited[:1]}
                return reply | {"intent": "none", "next_step": "none"}
        return {"found": False, "summary": "", "passages": [], "intent": "none"}

    return sent, mock.patch("core.ai.answer_question", side_effect=answered)


FENCES = (
    "Section 4.1 Fences on lots 7 and 9 may be eight feet tall.\n"
    "Section 4.2 A fence may be six feet tall and needs approval from the committee.\n"
)


def _texted(phone, fake, question) -> str:
    fake.sent.clear()
    phone.add(question)
    sms_helper.poll()
    return _said(fake)


def test_the_part_about_other_homes_is_left_out_and_the_rest_is_told(on, next_door, fake, phone):
    _library(on, ("declaration", FENCES))
    sent, reader = _reader(
        {"eight feet": "A fence may be eight feet tall.", "six feet": "A fence may be six feet."}
    )
    with reader:
        said = _texted(phone, fake, "How tall may a fence be?")
    assert "six feet" in said and "eight" not in said and "Section 4.2" in said
    assert "left it out. Read it here: http" in said and "lots 7" not in said
    assert len(sent) == 2 and "eight feet" not in str(sent[1])


def test_with_nothing_else_to_say_it_says_what_is_there(on, next_door, fake, phone):
    _library(on, ("declaration", "Section 4.1 Fences on lots 7 and 9 may be eight feet tall."))
    _sent, reader = _reader({"eight feet": "A fence may be eight feet tall."})
    with reader:
        said = _texted(phone, fake, "How tall may a fence be?")
    assert "Section 4.1 covers that, but it names particular homes" in said
    assert "eight" not in said and "Sign in to read it: http" in said


def test_an_amendment_that_names_homes_takes_its_section_along(on, next_door, fake, phone):
    """Left out alone, the old rule would go out as if nothing had changed it."""
    from community.models import AssistantPassage

    _library(on, ("declaration", FENCES))
    assistant.ensure_library()
    names = lambda text: own_home.tells_of_another(on["owner"], text)  # noqa: E731
    sent, reader = _reader({"six feet": "A fence may be six feet tall."})
    with reader:
        found = assistant.from_what_names_no_home(
            "How tall may a fence be?", actor=on["owner"], names=names, mine=lambda text: False
        )
        assert found is not None and "six feet" in found.summary
        with system_access("t"):
            first = AssistantPassage.objects.filter(source="document").first()
            AssistantPassage.objects.create(
                source="document",
                kind="amendment",
                document=first.document,
                title="First Amendment",
                label="First Amendment",
                url="/documents/1/",
                section="",
                amends="4.2",
                text="Section 4.2 is replaced: fences on lots 7 and 9 may be ten feet tall.",
                position=999,
            )
        sent.clear()
        found = assistant.from_what_names_no_home(
            "How tall may a fence be?", actor=on["owner"], names=names, mine=lambda text: False
        )
    assert found is None and "six feet" not in str(sent)


def test_the_second_answer_passes_the_same_check(on, next_door, fake, phone):
    """Whatever the AI makes of clean passages: a name in its own words keeps it back."""
    _library(on, ("declaration", FENCES))
    _sent, reader = _reader(
        {
            "eight feet": "A fence may be eight feet tall.",
            "six feet": "A fence needs approval from the committee, as for lot 9.",
        }
    )
    with reader:
        said = _texted(phone, fake, "How tall may a fence be?")
    assert "lot 9" not in said and "can't put it in a text" in said


def test_their_own_records_still_go_out_beside_a_passage_about_others(on, next_door, fake, phone):
    quote = assistant.Quote("Declaration", "x", "/documents/1/")
    mine = assistant_mine.Mine("balance", "H", [assistant_mine.Line("You owe $5.00")], ("O", "/r/"))
    said = _ask(
        phone,
        fake,
        "what are my dues",
        outcome="answered",
        summary="Dues are monthly.",
        quotes=[quote],
        rests_on=["Lots 7 and 9 pay no dues."],
        mine=mine,
    )
    assert "You owe $5.00" in said and "monthly" not in said


@pytest.mark.parametrize(
    ("item", "told"),
    [
        ("(k) Lots 7 and 9 may have a fence eight feet tall.", True),
        ("(k) The items above apply to Lots 7 and 9.", False),
        ("(k) Only Lots 7 and 9 may keep chickens.", False),
    ],
)
def test_one_item_about_other_homes_does_not_hide_the_whole_section(
    on, next_door, fake, phone, item, told
):
    """Left out alone only when it says nothing of the items beside it."""
    rules = "Section 5.1 Use of lots. The lots are subject to these restrictions.\n"
    rules += "(b) A fence may be six feet tall and made of wood.\n"
    _library(on, ("declaration", f"{rules}{item}\n"))
    _sent, reader = _reader({"six feet": "A fence may be six feet tall and made of wood."})
    with reader:
        said = _texted(phone, fake, "How tall may a wood fence be?")
    assert ("six feet" in said) is told and "eight" not in said and "ots 7" not in said
    assert ("left it out" if told else "can't put it in a text") in said


def test_no_guide_help_page_or_how_to_is_held_back(on):
    """What is written for every owner names no home: a new rule here that holds one is wrong."""
    from community import howtos
    from community.models import AssistantPassage

    assistant.ensure_library()
    texts = {f"{h.title}: {h.text}" for h in howtos.all_howtos()}
    for passage in AssistantPassage.objects.exclude(source="setting"):
        texts |= set(assistant._whole_sections([passage]))
    held = [text[:200] for text in texts if own_home.tells_of_another(on["owner"], text)]
    assert len(texts) > 300 and not held


WOOD = "A fence may be eight feet tall and made of wood."


@pytest.mark.parametrize(
    "items",
    [
        f"(a) On Lots 7 and 9 along the state highway:\n(i) {WOOD}",
        f"(a) On Lots 7 and 9:\n(i) {WOOD}",
        "(a) Lots 7 and 9 face the road.\n(b) Their owners may build a fence eight feet tall.",
        "(a) Lots 7 and 9 face the road.\n(b) On such lots a fence may be eight feet tall.",
        "(a) Lots 7 and 9 are Road Lots.\n(b) A Road Lot may have a fence eight feet tall.",
        f"(a) {WOOD}\n(b) Lots {{mine}} and 7 may not have a fence.",
        f"(a) {WOOD}\n(b) Lots 1 through 99999 may not have a fence.",
    ],
)
def test_a_rule_that_leans_on_an_item_about_other_homes_is_not_told(
    on, next_door, fake, phone, items
):
    items = items.replace("{mine}", str(on["lot"].number))
    _library(on, ("declaration", f"Section 5.1 Use of lots. These rules apply.\n{items}\n"))
    _sent, reader = _reader({"eight feet": "A wood fence may be eight feet tall."})
    with reader:
        said = _texted(phone, fake, "How tall may a wood fence be?")
    assert "eight" not in said and "can't put it in a text" in said


@pytest.mark.parametrize(
    "question",
    ["Is Quill's fence approved by the committee?", "Which homes got a fence approved?"],
)
def test_a_refused_question_stays_refused_whatever_the_documents_hold(
    on, next_door, fake, phone, question
):
    rules = "Section 4.1 Fences approved by the committee on lots 7 and 9 may be eight feet tall.\n"
    rules += "Section 4.2 A fence must be approved by the committee.\n"
    _library(on, ("declaration", rules))
    sent, reader = _reader({"fence": "A fence must be approved by the committee."})
    with reader:
        said = _texted(phone, fake, question)
    assert own_home.REFUSAL in said and "Another part" not in said and len(sent) <= 1


def test_an_older_amendment_that_names_homes_is_looked_at_too(on, next_door):
    """Only the newest few are sent to the AI; the check reads them all."""
    from datetime import date

    from community.models import AssistantPassage

    rules = "".join(
        f"Section 4.{n} Fence rule {n}: a fence is {n} feet tall.\n" for n in range(2, 6)
    )
    _library(on, ("declaration", rules))
    assistant.ensure_library()
    with system_access("t"):
        paper = AssistantPassage.objects.filter(source="document").first().document
        for at, (section, year, text) in enumerate(
            [(f"4.{n}", 2024, f"Section 4.{n} is amended: wood only.") for n in range(2, 6)]
            + [("4.2", 2020, "Section 4.2 is amended: none on Lots 7 and 9.")]
        ):
            AssistantPassage.objects.create(
                source="document",
                kind="amendment",
                document=paper,
                title="Amendment",
                label="Amendment",
                url="/documents/1/",
                amends=section,
                text=text,
                dated=date(year, 1, 1),
                position=900 + at,
            )
    sent, reader = _reader({"Fence rule": "A fence is this tall."})
    with reader:
        assistant.from_what_names_no_home(
            "How tall may a fence be?",
            actor=on["owner"],
            names=lambda text: own_home.tells_of_another(on["owner"], text),
            mine=lambda text: False,
        )
    assert sent and "Fence rule 2" not in str(sent) and "Fence rule 3" in str(sent)


def test_a_second_answer_reads_the_register_once_for_each_text(on, next_door, fake, phone):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    _library(
        on,
        (
            "declaration",
            FENCES * 1
            + "".join(f"Section 6.{n} Fence note {n}: a fence has posts.\n" for n in range(1, 14)),
        ),
    )
    _sent, reader = _reader(
        {"eight feet": "A fence may be eight feet.", "six": "A fence may be six feet."}
    )
    with reader, CaptureQueriesContext(connection) as read:
        said = _texted(phone, fake, "How tall may a fence be?")
    lots = [q for q in read if 'FROM "community_lot"' in q["sql"]]
    assert "six feet" in said and len(lots) < 100


@pytest.mark.parametrize(
    "rules",
    [
        "Section 4.1 Lots 7 and 9 are fence lots beside the road.\n"
        "Section 4.2 On those lots a fence may be eight feet tall.\n",
        "Section 4.1 Lots 7 and 9 are beside the road.\n"
        "Section 4.2 Their owners may build a fence eight feet tall.\n",
        "Section 4.1 Lots 7 and 9 are Road Lots.\nSection 4.2 Trash goes out on Monday evening.\n"
        "Section 4.3 A Road Lot may have a fence eight feet tall.\n",
        "Section 4.1 Lots 7 and 9 are beside the road.\n"
        "Section 4.2 On those lots a shed needs a permit from the town.\n"
        "Section 4.3 On those lots a fence may be eight feet tall.\n",
        "Section 4.1 Lots 7 and 9 are beside the road.\n"
        "Section 4.2 On these two (2) corner lots a fence may be eight feet tall.\n",
        "Section 4.1 Lots 7 and 9 are beside the road.\n"
        "Section 4.2 On the above-named lots a fence may be eight feet tall.\n",
        "Section 4.1 Lots 7 and 9 are beside the road.\nSection 4.2 Trash goes out on Monday.\n"
        "Section 4.3 The lots in Sections 4.2 and 4.1 may have a fence eight feet tall.\n",
        "Section 4.1 Lots 7 and 9 are Phase 2 Lots beside the road.\n"
        "Section 4.2 Trash goes out on Monday.\n"
        "Section 4.3 PHASE 2 LOTS may have a fence eight feet tall.\n",
        "Section 4.1 Exhibit B, beside the road: Lots 7 and 9.\n"
        "Section 4.2 Trash goes out on Monday.\n"
        "Section 4.3 The lots listed in Exhibit B may have a fence eight feet tall.\n",
        "Section 4.1 Trash goes out on Monday.\nSection 4.2 Lots 7 and 9 are beside the road.\n"
        "Section 4.3 Trash cans have lids.\n"
        "Section 4.4 The lots described in Sections 4.1 through 4.3 may have a fence eight feet "
        "tall.\n",
        "Section 4.1 Trash goes out on Monday.\nSection 4.2 Lots 7 and 9 are beside the road.\n"
        "Section 4.3 Trash cans have lids.\n"
        "Section 4.4 The lots described in Section 4.1(a)-Section 4.3 may have a fence eight feet "
        "tall.\n",
        "Section 4.1 Lots 7 and 9 are beside the road.\n"
        "Section 4.2 The lots described in Section 4.1 pay for the road.\n"
        "Section 4.3 The lots described in Section 4.2 may have a fence eight feet tall.\n",
        "Section 4.1 Lots 7 and 9 are beside the road.\nSection 4.2 Trash goes out on Monday.\n"
        "Section 4.3 The lots described in Section 4.1 pay for the road.\n"
        "Section 4.4 On those lots a fence may be eight feet tall.\n",
        "Section 4.1 The lots described in Section 4.2 may have a fence eight feet tall.\n"
        "Section 4.2 The lots described in Sections 4.1 and 4.3 are beside the road.\n"
        "Section 4.3 Lots 7 and 9 lie there.\n",
        "Section 4.1 Lots 7 and 9 are beside the road.\n"
        "Section 4.2 Those lots share the road shown on Exhibit B.\n"
        "Section 4.3 On those lots a shed needs a permit.\n"
        "Section 4.4 On those lots, as on the lots in Exhibit B, a fence may be eight feet tall.\n",
        "Section 4.1 Lots 7 and 9 are beside the road.\nSection 4.2 Trash goes out on Monday.\n"
        "Section 5.1 The lots in Article IV may have a fence eight feet tall.\n",
        "Section 4.1 Lots 7 and 9 are beside the road.\nSection 4.2 Trash goes out on Monday.\n"
        "Section 5.1 The lots in Sections 4.2 & 4.1 may have a fence eight feet tall.\n",
        "Section 4.1 Lots 7 and 9 beside the road:\n(a) A fence may be eight feet tall.\n",
        "Section 4.1 Use.\n(a) A fence may be eight feet tall.\n"
        "(b) This applies to Lots 7 and 9 beside the road.\n",
        "Section 4.1 Lots 7 and 9 are beside the road.\nSection 4.2 Trash goes out on Monday.\n"
        "Section 4.3 The lots described in Section 4.1 may have a fence eight feet tall.\n",
    ],
)
@pytest.mark.parametrize("first", ["beside the road", "eight feet"])
def test_a_section_about_homes_named_in_another_section_is_not_told(
    on, next_door, fake, phone, rules, first
):
    """Also when the first answer itself rests on the section that leans on the other."""
    _library(on, ("declaration", rules.replace("are Road Lots", "beside the road are Road Lots")))
    _sent, reader = _reader(
        {first: "A fence may be eight feet tall.", "eight feet": "A fence may be eight feet tall."}
    )
    with reader:
        said = _texted(phone, fake, "How tall may a fence be?")
    assert "eight" not in said
    assert "can't put it in a text" in said or "forwarded your question" in said


def test_a_section_that_speaks_of_such_a_lot_itself_is_told(on, next_door, fake, phone):
    _library(
        on,
        (
            "declaration",
            "Section 4.1 Lots 7 and 9 are beside the road.\n"
            "Section 4.2 An owner of a lot may build a fence six feet tall on such lot.\n",
        ),
    )
    _sent, reader = _reader({"six feet": "An owner may build a fence six feet tall."})
    with reader:
        assert "six feet" in _texted(phone, fake, "How tall may a fence be?")


@pytest.mark.parametrize(
    "text, own",
    [
        ("Section 4.1 Fences on lots 7 and 9 may be eight feet tall.", False),
        ("Section {n}.1 Fences on lots 97 and 99 may be 4 to 80 feet tall.", False),
        ("Fences on lots 97 and {n} may be eight feet tall.", True),
        ("Lots 1 through 99999 may not have a fence.", True),
        ("Fences on lots ninety-seven and {words} may be eight feet tall.", True),
        ("No one may park on lots 97 and 99.", False),
    ],
)
@pytest.mark.parametrize("number, words", [(1, None), (4, "four"), (33, "thirty-three")])
def test_their_own_lot_is_read_from_the_lots_not_from_other_numbers(on, text, own, number, words):
    if "{words}" in text and words is None:
        text = text.replace("ninety-seven and {words}", "one and ninety-seven")
    with mock.patch.object(own_home, "own_lots", lambda *a, **k: {1: (str(number), "1 Alpha Way")}):
        assert own_home.names_own(on["owner"], text.format(n=number, words=words)) is own


def test_their_own_lot_in_the_heading_gives_the_link(on, next_door, fake, phone):
    mine = on["lot"].number
    _library(
        on,
        (
            "declaration",
            f"Section 4.1 On Lots 7 and {mine} these apply:\n(a) A fence may be eight feet tall.\n"
            "Section 4.2 A fence may be six feet tall.\n",
        ),
    )
    _sent, reader = _reader(
        {"eight feet": "A fence may be eight feet.", "six feet": "A fence may be six feet."}
    )
    with reader:
        said = _texted(phone, fake, "How tall may a fence be?")
    assert "six" not in said and "eight" not in said and "can't put it in a text" in said


def test_the_table_of_contents_is_not_taken_for_homes():
    body = "Section 4.2 Every owner must keep the yard clear of any trash."
    lines = "Section 4.1 Lots 3\nSection 4.2 Owners 4\nSection 4.3 Fences 12\n"
    pieces = assistant.split_sections(f"{lines}Section 4.1 Each lot holds one home only.\n{body}\n")
    assert [text for _n, text in pieces] == ["Section 4.1 Each lot holds one home only.", body]


def test_a_long_second_answer_says_that_it_is_cut():
    words = "A fence may be six feet tall. You need approval first. " * 12
    assert sms_helper._cut(words.strip(), 800) == words.strip()
    cut = sms_helper._cut(words.strip(), 300)
    assert cut.endswith("...") and 280 < len(cut) <= 300


def test_their_own_records_go_out_before_a_second_answer(on, next_door):
    from types import SimpleNamespace

    other = SimpleNamespace(
        lead="",
        summary="A fence may be six feet tall. " * 14,
        note="",
        sources=[
            SimpleNamespace(label="Declaration Section 4.2", text="x", read_once=False, url="/d/")
        ],
        given=[],
        rests_on=[],
        quotes=[],
    )
    answer = SimpleNamespace(given=[], sources=other.sources, mine=object())
    with (
        mock.patch.object(assistant, "from_what_names_no_home", return_value=other),
        mock.patch.object(sms_helper, "_all_words", return_value="A fence may be six feet tall."),
        mock.patch.object(sms_helper, "_lines", return_value=(["You owe $5.00"], False)),
    ):
        said = sms_helper._without_the_homes(answer, on["owner"], "How tall may a fence be?")
    assert said.startswith("You owe $5.00. A fence may be six feet tall.")
    assert sms_helper.LEFT_OUT in said and said.rstrip().endswith("/d/")
    assert said.count("six feet") == 14
    other.sources = []  # only the board's own typed answer
    with (
        mock.patch.object(assistant, "from_what_names_no_home", return_value=other),
        mock.patch.object(sms_helper, "_all_words", return_value="A fence may be six feet tall."),
        mock.patch.object(sms_helper, "_lines", return_value=(["You owe $5.00"] * 30, False)),
    ):
        said = sms_helper._without_the_homes(answer, on["owner"], "How tall may a fence be?")
    assert "the board's own answer" in said and "rest of your own records: http" in said


@pytest.mark.parametrize(
    "text, own",
    [
        ("The homes at 12 and 14 Birch Court may not have a shed.", True),
        ("The homes at 10 through 14 Birch Court may not have a shed.", True),
        ("The homes at 14 and 16 Birch Court may not have a shed.", False),
        ("Lots 7 and 5 owners may not build a shed.", True),
        ("Lots 3 through 7 owners may not build a shed.", True),
        ("Lots 7/5 may not have a shed.", True),
        ("Lots 7 and 9 may have a shed 5 feet wide.", False),
    ],
)
def test_their_own_home_in_a_list_is_found(on, text, own):
    with mock.patch.object(own_home, "own_lots", lambda *a, **k: {1: ("5", "12 Birch Court")}):
        assert own_home.names_own(on["owner"], text) is own


@pytest.mark.parametrize(
    "rule",
    [
        "Dogs must be walked by their owners, and a fence may be six feet tall.",
        "If Lot lines are unclear, a fence may be six feet tall. One Lot holds one home.",
        "These restrictions bind all Lots. A fence may be six feet tall.",
        "A fence may be six feet tall, such rules governing the Lots.",
        "A fence built by previous owners may be six feet tall.",
        "A fence may be six feet tall; an Owner who builds higher pays a fine under Section 4.1.",
        "A fence on Association Property or Real Property may be six feet tall.",
        "A fence on the Property described in Exhibit A may be six feet tall.",
    ],
)
def test_an_ordinary_rule_beside_a_section_about_homes_is_told(on, next_door, fake, phone, rule):
    _library(
        on,
        (
            "declaration",
            f"Section 4.1 Lots 7 and 9 and one Lot more are here, see Exhibit A, Real Property.\n"
            f"Section 4.2 {rule}\n",
        ),
    )
    _sent, reader = _reader({"six feet": "A fence may be six feet tall."})
    with reader:
        assert "six feet" in _texted(phone, fake, "How tall may a fence be?")


def test_a_heading_about_homes_is_kept_though_the_number_comes_again():
    text = (
        "ARTICLE I\nSection 1. Lots 7 and 9\n(a) A fence may be eight feet tall.\n"
        "Section 2. Lot 7\n(a) A shed may be ten feet tall here.\n"
        "ARTICLE II\nSection 1. Every owner keeps the yard clear.\n"
        "Section 2. Trash goes out Monday.\n"
    )
    kept = [t for _n, t in assistant.split_sections(text)]
    assert "Section 1. Lots 7 and 9" in kept and "Section 2. Lot 7" in kept


def test_an_item_about_homes_that_names_the_declaration_is_left_out_alone(
    on, next_door, fake, phone
):
    rules = "Section 5.1 Use.\n(a) A fence may be six feet tall.\n"
    rules += "(b) Lots 7 and 9 may keep a fence built before this Declaration.\n"
    _library(on, ("declaration", rules))
    _sent, reader = _reader(
        {"this Declaration": "A fence may be kept.", "six feet": "A fence may be six feet tall."}
    )
    with reader:
        said = _texted(phone, fake, "How tall may a fence be?")
    assert "six feet" in said and sms_helper.LEFT_OUT in said


@pytest.mark.parametrize("last", ["", " may not have a fence", ","])
def test_a_long_list_of_lots_is_read_at_once(on, last):
    import time

    many = "Lots " + ", ".join(map(str, range(100, 400))) + last
    start = time.perf_counter()
    with mock.patch.object(own_home, "own_lots", lambda *a, **k: {1: ("5", "12 Birch Court")}):
        assert not own_home.names_own(on["owner"], many)
    assert time.perf_counter() - start < 2


def test_a_contents_line_between_two_long_ones_is_left_out():
    text = (
        "Section 4.1 Maintenance of the Common Elements by the Association 3\n"
        "Section 4.2 Lots 3\nSection 4.3 Assessments for the Common Expenses 4\n"
        "Section 4.1 The Association keeps the land.\nSection 4.2 Each lot holds one home.\n"
        "Section 4.3 Each owner pays a share of the cost.\n"
    )
    assert "Section 4.2 Lots 3" not in [t for _n, t in assistant.split_sections(text)]


def test_a_long_run_of_dots_in_the_contents_is_read_at_once():
    import time

    start = time.perf_counter()
    assistant.split_sections(f"Section 4.1 Lots {'.' * 9000}x\nSection 4.1 Each lot is one home.\n")
    assert time.perf_counter() - start < 2


@pytest.mark.parametrize(
    "text, number, own",
    [
        ("Lots seven and one may not have a fence.", "1", True),
        ("Lots seven, one and nine may not have a fence.", "1", True),
        ("Lots seven and nine may not have a fence. No one may park there.", "1", False),
        ("Lots seven and nine may have one fence.", "1", False),
        ("Lots 7 and 9, and Lot One of Phase Two, may have no fence.", "1", True),
        ("Lots seven and one hundred twelve may not have a fence.", "112", True),
        ("Lots seven and one hundred and twelve may not have a fence.", "112", True),
        ("Lots one hundred through one hundred twenty-five may not have a fence.", "112", True),
        ("Lots two thousand one hundred and four may not have a fence.", "2104", True),
        ("Lots seven and one hundred twelve may not have a fence.", "113", False),
    ],
)
def test_their_own_lot_written_in_words_is_found(on, text, number, own):
    with mock.patch.object(own_home, "own_lots", lambda *a, **k: {1: (number, "1 Alpha Way")}):
        assert own_home.names_own(on["owner"], text) is own


@pytest.mark.parametrize(
    "change",
    [
        "Lots [removed] may not have a fence.",
        "On those lots a fence may be ten feet tall.",
        "The lots in Section 4.1 may not have a fence.",
    ],
)
def test_an_amendment_whose_homes_cannot_be_told_gives_the_link(on, next_door, change):
    """The owners' recorded amendments are kept without their lot numbers and without a document:
    their own home may be the one the amendment means."""
    from community.models import AssistantPassage

    _library(
        on,
        (
            "declaration",
            "Section 4.1 Trash goes out on Monday.\nSection 4.2 A fence needs a gate.\n"
            "Section 4.3 A fence may be six feet tall.\n",
        ),
    )
    assistant.ensure_library()
    sent, reader = _reader({"six feet": "A fence may be six feet tall."})

    def asked():
        return assistant.from_what_names_no_home(
            "How tall may a fence be?",
            actor=on["owner"],
            names=lambda text: own_home.tells_of_another(on["owner"], text),
            mine=lambda text: own_home.names_own(on["owner"], text),
        )

    with reader:
        assert asked() is not None
        with system_access("t"):
            AssistantPassage.objects.create(
                source="document",
                kind="amendment",
                title="First Amendment",
                label="First Amendment",
                url="/documents/1/",
                section="",
                amends="4.2",
                text=f"Section 4.2 {change}",
                position=999,
            )
        sent.clear()
        assert asked() is None and not sent


def test_a_phone_number_in_their_own_records_or_the_answer_stays_out(on, next_door):
    from types import SimpleNamespace

    with mock.patch.object(sms_helper, "_lines", return_value=(["Call 610-555-0100: Open"], False)):
        said = sms_helper._own_records(object())
    assert "555" not in said and "Open" in said and "http" in said
    other = SimpleNamespace(
        lead="", summary="Call 610-555-0100.", note="", sources=[], given=[], rests_on=[]
    )
    with (
        mock.patch.object(assistant, "from_what_names_no_home", return_value=other),
        mock.patch.object(sms_helper, "_all_words", return_value="Call."),
        mock.patch.object(sms_helper, "_own_records", return_value=""),
    ):
        answer = SimpleNamespace(given=[], sources=[], mine=None)
        assert "555" not in sms_helper._without_the_homes(answer, on["owner"], "Who do I call?")


def test_the_link_opens_the_source_that_names_homes(on, next_door, fake, phone):
    """Not the first one the answer cites."""
    _library(
        on,
        ("bylaws", "Section 2.1 A fence needs approval from the committee.\n"),
        ("declaration", "Section 4.1 Lots 7 and 9:\n(a) A fence may be eight feet tall.\n"),
    )
    from community.models import AssistantPassage

    assistant.ensure_library()
    with system_access("t"):
        plain = AssistantPassage.objects.get(text__startswith="Section 2.1")
        homes = AssistantPassage.objects.get(text__contains="eight feet tall")
    answer = assistant.Answer("answered", quotes=[assistant._quote(p) for p in (plain, homes)])
    with mock.patch.object(assistant, "from_what_names_no_home", return_value=None):
        said = sms_helper._without_the_homes(answer, on["owner"], "How tall may a fence be?")
    assert homes.url in said and plain.url not in said and "4.1" in said


def test_long_hostile_text_is_read_at_once():
    import time

    for words in (
        "the lots in section 4" + " " * 20000 + "x",
        "the lots in section 4" + ", and section" * 5000,
        "lots " + "one hundred " * 3000,
        "lots " + "one, " * 5000 + "x",
        "lots" + " " * 20000 + "x",
        "one hundred and " * 3000,
    ):
        began = time.monotonic()
        own_home._in_figures(words)
        assistant._HOMES_OF_SECTION.findall(assistant.re.sub(r"\s+", " ", words))
        assert time.monotonic() - began < 5, words[:30]


BESIDE = "Section 4.1 Lots 7 and 9 are beside the road.\nSection 4.2 A wall needs a permit.\n"
ROAD = "Section 4.1 Lots 7 and 9 are Road Lots.\nSection 4.2 A wall needs a permit.\n"


@pytest.mark.parametrize("second", [False, True])
@pytest.mark.parametrize("uploaded", [False, True])
@pytest.mark.parametrize(
    "declaration, change",
    [
        (BESIDE, "On those lots a fence may be eight feet tall."),
        (BESIDE, "The lots in Section 4.1 may have a fence eight feet tall."),
        (BESIDE, "Such lot may have a fence eight feet tall."),
        (ROAD, "A Road Lot may have a fence eight feet tall."),
        (
            "Section 4.2 Lots 7 and 9 need a wall with a permit.\n",
            "A fence may be eight feet tall.",
        ),
    ],
)
def test_an_amendment_is_read_with_the_document_it_changes(
    on, next_door, fake, phone, declaration, change, uploaded, second
):
    """An uploaded amendment, or one the owners voted: its lots are named in the Declaration."""
    from community.models import AssistantPassage

    more = "Section 9.1 Lots 7 and 9: a fence is ten feet.\n" if second else ""
    _library(on, ("declaration", declaration + more))
    if uploaded:
        _library(on, ("amendment", f"Section 4.2 is amended to read. Walls and fences. {change}\n"))
    assistant.ensure_library()
    if not uploaded:
        with system_access("t"):
            AssistantPassage.objects.create(
                source="document",
                kind="amendment",
                title="First Amendment",
                label="First Amendment",
                url="/documents/1/",
                section="",
                amends="4.2",
                text=f"Walls and fences. {change}",
                position=999,
            )
    _sent, reader = _reader(
        {"ten feet": "A fence may be ten feet.", "eight feet": "A fence may be eight feet tall."}
    )
    with reader, mock.patch.object(assistant, "ensure_library"):
        said = _texted(phone, fake, "How tall may a fence be?")
    assert "eight" not in said and "ten feet" not in said


def test_an_amendment_for_everyone_is_still_told(on, next_door, fake, phone):
    _library(
        on,
        ("declaration", BESIDE),
        ("amendment", "Section 4.2 is amended to read. A fence may be eight feet tall.\n"),
    )
    _sent, reader = _reader({"eight feet": "A fence may be eight feet tall."})
    with reader:
        assert "eight feet" in _texted(phone, fake, "How tall may a fence be?")


@pytest.mark.parametrize("words", ["Lot Seven of Phase Two", "Lot seven of the plat"])
def test_a_lot_in_words_with_its_phase_is_a_home(on, next_door, words):
    assert own_home.tells_of_another(on["owner"], f"{words} may have a fence eight feet tall.")


def test_an_article_by_its_number():
    assert [assistant._roman(n) for n in ("IV", "ix", "12", "XIV")] == [4, 9, 12, 14]
