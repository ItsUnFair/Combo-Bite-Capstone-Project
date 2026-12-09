"""The loaded menus as the engine hands them to Python (task 7.1): names, never
prices. Built straight from the data files, so the prompt and reply tests
need no engine."""

import json
from pathlib import Path

from combobite.engine import ChainMenu

ROOT = Path(__file__).resolve().parents[2]
FILES = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in sorted((ROOT / "data" / "chains").glob("*.json"))}
SAMPLE_FILE = json.loads((ROOT / "data" / "sample" / "sample_chain.json").read_text(encoding="utf-8"))


def as_menu(data: dict) -> ChainMenu:
    """What engine.start_up gives Python for one chain."""
    return ChainMenu(
        id=data["chain"]["id"], name=data["chain"]["name"], aliases=data["chain"].get("aliases", []),
        categories=data["categories"],
        items=[{"id": i["id"], "name": i["name"], "category": i["category"], "sizes": [s["size"] for s in i["sizes"]]}
               for i in data["items"]],
        combos=[{"id": c["id"], "name": c["name"]} for c in data["combos"]],
        bundles=[{"id": b["id"], "name": b["name"]} for b in data["bundles"]],
        add_ons=[{"id": a["id"], "name": a["name"]} for a in data["add_ons"]],
        prices_checked=data["prices_checked"], price_age_days=40, prices_stale=False,
        no_calorie_data=_no_calorie_data(data), warnings=[],
    )


def _no_calorie_data(data: dict) -> list:
    """Items with no calories listed, named the way the engine names them
    (task 7.1): just the name for a one-size item, "Pepsi (small)" otherwise."""
    names = []
    for item in data["items"]:
        for size in item["sizes"]:
            if size.get("calories") is None:
                names.append(item["name"] if len(item["sizes"]) == 1 else f"{item['name']} ({size['size']})")
    return names


CHAINS = [as_menu(data) for data in FILES.values()]
SAMPLE_CHAIN = as_menu(SAMPLE_FILE)
BY_ID = {c.id: c for c in CHAINS}
