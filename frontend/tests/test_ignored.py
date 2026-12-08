"""Task 2.5 tests: telling the customer which parts of a request were ignored.

The workbook's test is "run 5 requests with unsupported parts and check each
is named"; here every request runs the whole way through (prompt, scripted
LLM reply, reply checks) and the notes are checked to name every phrase."""

import json

import pytest

from combobite import ignored, llm, reply
from combobite.cli import parse_request
from combobite.engine import StartupReport

from chain_menus import CHAINS, ROOT

SAMPLES = json.loads((ROOT / "tests" / "parser_samples.json").read_text(encoding="utf-8"))["samples"]


def target(chain, items, unsupported, **fields):
    t = {"format_version": 1, "chain": chain, "goal": "cheapest", "max_price_cents": None, "min_calories": None,
         "max_calories": None, "items": items, "unsupported": unsupported}
    t.update(fields)
    return json.dumps({"target": t})


def item(item_id, quantity=1, size=None):
    return {"item": item_id, "quantity": quantity, "size": size, "add_ons": []}


def cat(category, quantity=1, size=None):
    return {"category": category, "quantity": quantity, "size": size, "add_ons": []}


# The five requests (and the LLM's flagged reply for each).
FIVE = [
    ("a vegetarian burrito at taco bell",
     target("taco_bell", [cat("burrito")], ["vegetarian"]),
     ["vegetarian"], ["I can't filter by ingredients or diets, so 'vegetarian' was ignored."]),
    ("whopper with no onions and extra pickles from BK",
     target("burger_king", [item("whopper")], ["no onions", "extra pickles"]),
     ["no onions", "extra pickles"],
     ["I can't change how items are made, so 'no onions' and 'extra pickles' were ignored. "
      "Ask for that when you order."]),
    ("something healthy under $8 at mcdonalds",
     target("mcdonalds", [], ["healthy"], goal="most_calories", max_price_cents=800),
     ["healthy"],
     ["I can't judge how healthy food is, so 'healthy' was ignored. "
      'A calorie limit works instead, like "under 600 calories".']),
    ("two spicy chicken sandwiches at wendys for pickup at 6, gluten free if possible",
     target("wendys", [item("spicy_chicken_sandwich", 2)], ["for pickup at 6", "gluten free"]),
     ["for pickup at 6", "gluten free"],
     ["I can't handle pickup, delivery, times, coupons or app deals, so 'for pickup at 6' was ignored. "
      "ComboBite only compares menu prices.",
      "I can't filter by ingredients or diets, so 'gluten free' was ignored."]),
    ("3 crunchy tacos, nothing too spicy, and use my app coupon",
     target("taco_bell", [item("crunchy_taco", 3)], ["nothing too spicy", "use my app coupon"]),
     ["nothing too spicy", "use my app coupon"],
     ["I can't tell how food tastes, so 'nothing too spicy' was ignored.",
      "I can't handle pickup, delivery, times, coupons or app deals, so 'use my app coupon' was ignored. "
      "ComboBite only compares menu prices."]),
]


@pytest.mark.parametrize("request_text, llm_reply, phrases, expected", FIVE, ids=[f"request{i}" for i in range(1, 6)])
def test_five_requests_name_every_ignored_part(request_text, llm_reply, phrases, expected):
    session = "taco_bell" if "at taco bell" not in request_text and "taco" in request_text else None
    result = reply.interpret(request_text, CHAINS, llm.ScriptedClient([llm_reply]), session)
    assert result.target.unsupported == phrases
    lines = ignored.notes(result.target.unsupported)
    assert lines == expected
    for phrase in phrases:
        assert sum(f"'{phrase}'" in line for line in lines) == 1  # named exactly once


@pytest.mark.parametrize("sample", [s for s in SAMPLES if (s["expect"].get("target") or {}).get("unsupported")],
                         ids=lambda s: s["id"])
def test_parser_flag_samples_are_named(sample):
    phrases = sample["expect"]["target"]["unsupported"]
    lines = ignored.notes(phrases)
    for phrase in phrases:
        assert any(f"'{phrase}' was ignored" in line or f"'{phrase}'" in line for line in lines)


# ----------------------------------------------------------- the safety net -

def test_a_wish_the_llm_dropped_is_still_reported():
    # The LLM read "vegetarian burrito" as just a burrito and flagged nothing.
    dropped = target("taco_bell", [cat("burrito")], [])
    result = reply.interpret("a vegetarian burrito at taco bell", CHAINS, llm.ScriptedClient([dropped]))
    assert result.calls == 1  # fixed here, not worth asking again
    assert result.target.unsupported == ["vegetarian"]
    assert "added 'vegetarian' to unsupported" in result.fixes[0]
    assert ignored.notes(result.target.unsupported) == [
        "I can't filter by ingredients or diets, so 'vegetarian' was ignored."]


def test_only_the_dropped_wishes_are_added():
    half = target("burger_king", [item("whopper")], ["no pickles"])
    result = reply.interpret("whopper no pickles, no onions, keto from BK", CHAINS, llm.ScriptedClient([half]))
    assert result.target.unsupported == ["no pickles", "no onions", "keto"]


@pytest.mark.parametrize(
    "request_text, flagged, expected",
    [
        ("a vegetarian burrito", [], ["vegetarian"]),
        ("whopper w/ no pickles, no onions and hold the mayo", [], ["no pickles", "no onions", "hold the mayo"]),
        ("gluten-free and dairy free please", [], ["gluten-free", "dairy free"]),
        ("2 crunchy tacos no tomatoes, without the bun", [], ["no tomatoes", "without the bun"]),
        ("something healthy, low-carb", [], ["healthy", "low-carb"]),
        # Already flagged, in other words:
        ("a vegetarian burrito", ["Vegetarian"], []),
        ("gluten-free bun", ["gluten free"], []),
        ("no pickles or onions", ["no pickles or onions"], []),
        ("no tomatoes", ["no tomato"], []),
        # Not wishes ComboBite ignores:
        ("spicy chicken sandwich at wendys", [], []),  # a menu item
        ("extra large fries", [], []),  # a size
        ("no more than $10", [], []),  # a budget
        ("a cheeseburger and a bacon king", [], []),  # cheese and bacon inside item names
        ("nothing spicy", [], []),  # left to the LLM: "spicy" is also in item names
        ("cheap meal under five dollars", [], []),
        ("a large fries and no iced tea", [], []),  # "no ice" only as a whole word
        ("the bueno pickles", [], []),  # "no" only as a whole word
    ],
)
def test_missed(request_text, flagged, expected):
    assert ignored.missed(request_text, flagged) == expected


# ---------------------------------------------------------- the wording ---

@pytest.mark.parametrize(
    "phrase, reason",
    [
        ("vegetarian", "diet"), ("vegan", "diet"), ("gluten free", "diet"), ("no beef", "diet"),
        ("nut allergy", "diet"), ("halal", "diet"),
        ("no pickles", "changes"), ("extra cheese", "changes"), ("hold the mayo", "changes"),
        ("sauce on the side", "changes"), ("don't add salt", "changes"), ("no ice", "changes"),
        ("healthy", "health"), ("low sodium", "health"), ("high protein", "health"),
        ("nothing spicy", "taste"), ("the best one", "taste"),
        ("for pickup at 5", "service"), ("delivery", "service"), ("use my coupon", "service"),
        ("closest one", "service"), ("in the app", "service"),
        ("make it a happy meal toy", "other"), ("blue", "other"),
    ],
)
def test_reason_for(phrase, reason):
    assert ignored.reason_for(phrase) == reason


def test_one_line_per_reason_in_the_order_they_come_up():
    lines = ignored.notes(["no onions", "vegan", "extra mayo", "healthy", "no ketchup"])
    assert len(lines) == 3
    assert lines[0].startswith("I can't change how items are made, so 'no onions', 'extra mayo', and 'no ketchup' "
                               "were ignored.")
    assert lines[1].startswith("I can't filter by ingredients or diets, so 'vegan' was ignored.")
    assert lines[2].startswith("I can't judge how healthy food is, so 'healthy' was ignored.")


def test_nothing_ignored_means_no_notes():
    assert ignored.notes([]) == []
    assert ignored.notes(["", "   "]) == []


def test_the_same_phrase_is_named_once():
    assert ignored.notes(["vegan", "Vegan", " vegan "]) == ["I can't filter by ingredients or diets, so 'vegan' was ignored."]


def test_phrases_are_cleaned_for_the_screen():
    assert ignored.clean_phrase('  "no\nonions"  ') == "no onions"
    long = ignored.clean_phrase("x" * 200)
    assert len(long) == ignored.MAX_PHRASE_CHARS and long.endswith("...")
    assert ignored.notes(["don't add salt"])[0].startswith("I can't change how items are made, so 'don't add salt'")


def test_unknown_wishes_still_get_a_note():
    assert ignored.notes(["make it a happy meal toy"]) == [
        "I can't act on that, so 'make it a happy meal toy' was ignored."]


# ------------------------------------------------------------ --parse -----

def test_parse_prints_the_notes(monkeypatch, capsys):
    monkeypatch.setattr("combobite.cli.start_up", lambda data_folder=None: StartupReport(folder="x", chains=CHAINS))
    flagged = target("taco_bell", [cat("burrito")], ["vegetarian"])

    def groq(url, headers, body, timeout):
        data = {"model": "openai/gpt-oss-120b", "usage": {"prompt_tokens": 2300, "completion_tokens": 80},
                "choices": [{"message": {"role": "assistant", "content": flagged}, "finish_reason": "stop"}]}
        return 200, json.dumps(data).encode()

    assert parse_request("a vegetarian burrito at taco bell", environ={"GROQ_API_KEY": "gsk_x"}, transport=groq) == 0
    out = capsys.readouterr().out
    assert "What the customer is told was ignored (task 2.5):" in out
    assert "  I can't filter by ingredients or diets, so 'vegetarian' was ignored." in out


def test_parse_without_ignored_parts_prints_no_notes(monkeypatch, capsys):
    monkeypatch.setattr("combobite.cli.start_up", lambda data_folder=None: StartupReport(folder="x", chains=CHAINS))
    plain = target("taco_bell", [cat("burrito")], [])

    def groq(url, headers, body, timeout):
        data = {"model": "m", "choices": [{"message": {"content": plain}, "finish_reason": "stop"}]}
        return 200, json.dumps(data).encode()

    assert parse_request("a burrito at taco bell", environ={"GROQ_API_KEY": "gsk_x"}, transport=groq) == 0
    assert "ignored" not in capsys.readouterr().out
