// Filtering orders and choosing the best (task 3.3).
//
// Puts the pieces together: candidate orders (task 3.1) are priced
// (task 3.2), orders outside the budget or calorie range are dropped, and
// the best one left is chosen:
//   - goal "cheapest": lowest total;
//   - goal "most calories": most calories, then the lower total;
//   - still tied: fewer things to order. Other orders with the same price
//     (and the same calories, for "most calories") are kept as equal-price
//     alternatives.
//
// The rules are in docs/optimizer-rules.md.
#pragma once

#include <memory>
#include <optional>
#include <string>
#include <vector>

#include <nlohmann/json.hpp>

#include "combobite/candidates.hpp"
#include "combobite/menu.hpp"
#include "combobite/pricing.hpp"
#include "combobite/target.hpp"

namespace combobite {

// How many equal-price alternatives are kept at most.
inline constexpr std::size_t kMaxAlternatives = 5;

enum class ResultKind {
    Order,         // a best order was found
    NoValidOrder,  // nothing on the menu meets the target
    TooManyItems,  // the target wants more than kItemCap units; not searched
};

// An order with its price and calories.
struct ScoredOrder {
    Candidate order;
    PricedOrder priced;
};

// Facts about the best order for the "Why this order" explanation (task 3.5;
// the sentences themselves are task 5.1).
struct OrderNotes {
    // Something in the order nobody asked for, like the drink in a combo
    // when the target wants a burger and fries. `part` is the item; `thing`
    // is what it came in (a combo, a bundle, or the item itself). Empty for
    // a budget-only target, which doesn't ask for anything in particular.
    struct Extra {
        const Purchase* thing = nullptr;
        const Part* part = nullptr;
    };
    std::vector<Extra> extras;
    // Just the wanted items bought one at a time, at the sizes in the order,
    // add-ons included: "still $0.39 cheaper than the burger and fries on
    // their own". Not set when the target names no items (budget only).
    std::optional<Cents> wanted_only_cents;
    // No combo or bundle in the order: ordering separately is cheapest, so
    // the explanation says "No combo helps here".
    bool all_single_items = false;
    // A combo in the order is made large.
    bool upsized = false;
};

struct OptimizeResult;

// Which limit a nearest alternative leaves out (task 3.6).
enum class DroppedLimit {
    Budget,         // the cheapest order that meets everything else
    MinCalories,    // with a budget, the most calories within it; otherwise the cheapest
    MaxCalories,    // the best order for the same goal without the calorie maximum
    CalorieLimits,  // both calorie limits, when items were left out for having no calorie data
};

// When nothing meets the target, the search runs again with one limit
// dropped at a time. Each one that finds an order is a nearest alternative.
struct NearestAlternative {
    DroppedLimit dropped = DroppedLimit::Budget;
    Target relaxed;  // the target that was searched
    // That search's result; its best order is the alternative. (Shared, so
    // the things the order points to stay alive with it.)
    std::shared_ptr<const OptimizeResult> search;
    // How far the order misses the dropped limit: cents over the budget,
    // calories short of the minimum, or calories over the maximum. Not set
    // when the calories aren't known (items with no calorie data).
    std::optional<long long> miss;

    const ScoredOrder& order() const;
};

struct OptimizeResult {
    ResultKind kind = ResultKind::NoValidOrder;
    std::optional<ScoredOrder> best;
    // The best *different* order (task 3.5): different things to order, not
    // just different choices inside the same combo or bundle (see
    // order_outline). Not set when only one order meets the target. It can
    // cost the same as the best one.
    std::optional<ScoredOrder> next_best;
    OrderNotes notes;                       // about `best`
    std::vector<ScoredOrder> alternatives;  // same price as best (and same calories for "most calories")
    // Only when kind is NoValidOrder (task 3.6): the closest orders with one
    // limit dropped, in the order budget, calorie minimum, calorie maximum,
    // calorie limits. Empty when dropping a limit doesn't help either.
    std::vector<NearestAlternative> nearest;
    std::vector<std::string> left_out;      // item sizes skipped for having no calorie data
    long long candidates_checked = 0;       // candidate orders priced and checked against the limits
    long long within_limits = 0;            // of those, how many met the budget and calorie limits
    long long partial_orders = 0;           // orders looked at along the way
    bool gave_up = false;                   // hit OptimizeOptions::max_partial_orders; the answer may not be the best

    // The orders above point into this list, so a result can be moved but
    // not copied.
    PurchaseList purchases;

    OptimizeResult() = default;
    OptimizeResult(OptimizeResult&&) = default;
    OptimizeResult& operator=(OptimizeResult&&) = default;
    OptimizeResult(const OptimizeResult&) = delete;
    OptimizeResult& operator=(const OptimizeResult&) = delete;
};

// How a thing is named at the counter, ignoring the choices inside it:
// "single:fries:medium", "combo:big_mac_meal:large", "bundle:two_for_six".
std::string outline_key(const Purchase& purchase);

// An order's outline: the outline keys of its things, sorted. Two orders are
// different (for the next-best order) when their outlines differ. A Big Mac
// Meal with a Coke and one with a Sprite have the same outline; a Big Mac
// Meal and a Big Mac with fries and a Coke bought separately don't.
std::vector<std::string> order_outline(const Candidate& order);

// Does the priced order fit the target's budget and calorie range?
bool within_limits(const Target& target, const PricedOrder& order);

// Is order `a` strictly better than order `b` for this target's goal?
// Price (or calories, then price), then fewer things to order.
bool better(const Target& target, const PricedOrder& a, const PricedOrder& b);

// Same price, and the same calories for "most calories": an equal-price
// alternative, whichever has fewer things.
bool same_price(const Target& target, const PricedOrder& a, const PricedOrder& b);

// How the search runs (task 3.4).
struct OptimizeOptions {
    // true: the fast search (see optimize). false: the plain search, which
    // tries every candidate up to 10 things and only skips orders already
    // over the budget or calorie maximum (they can never become valid). The
    // plain search is kept to check the fast one gives the same answers.
    bool prune = true;
    // Give up after looking at this many partial orders (0 = never). A
    // search that gives up sets OptimizeResult::gave_up. The default is a
    // safety net so no request can run for minutes: every test case and
    // speed target needs far fewer (the most is about 200,000). The plain
    // search can take hours on big requests, so comparisons set their own.
    long long max_partial_orders = 50'000'000;
    // When nothing meets the target, look for the nearest alternatives
    // (task 3.6). The searches for them turn this off, so a limit is never
    // dropped from an already relaxed target.
    bool find_nearest = true;
};

// Finds the best order for the target. Throws std::invalid_argument when
// the target names an add-on the chain doesn't have.
//
// The fast search (the default) tries the cheapest things first, searches
// small orders before big ones, and stops growing an order as soon as it
// can't end up within the limits and at least as good as the best order
// found so far:
//   - already over the budget or the calorie maximum;
//   - "cheapest": what it costs plus the least the rest could cost is more
//     than the best total (or the budget). The rest has to cover every
//     wanted item still missing and reach any calorie minimum, and can't do
//     that for less than the best price per item or per calorie on the menu;
//   - "most calories": even spending the rest of the budget (and filling the
//     remaining places) at the menu's best calories per item and per cent,
//     it couldn't reach the best order's calories (or only at a higher price).
// Prices and calories never go down as things are added, so none of these
// cuts can skip the best order; the plain search (options.prune = false)
// and a brute-force script give the same answers.
//
// When no order meets the target, it searches again with one limit dropped
// at a time (the same fast search) and returns what it finds in `nearest`:
//   - without the budget: the cheapest order that meets everything else;
//   - without the calorie minimum: with a budget, the most calories within
//     it ("990 calories for $5, 510 short"); otherwise the cheapest order;
//   - without the calorie maximum: the best order for the same goal;
//   - without either calorie limit, when the target has both and items were
//     left out for having no calorie data.
OptimizeResult optimize(const Chain& chain, const Target& target, const OptimizeOptions& options = {});

// A short name for the dropped limit: "budget", "min_calories",
// "max_calories" or "calorie_limits" (used in the JSON).
std::string dropped_name(DroppedLimit dropped);

// The result as JSON, in the same shape as "expected" in
// tests/optimizer_cases.json:
//   {"result": "order", "total_cents", "calories", "calories_complete",
//    "separately_cents", "order": [...], "equal_price_alternatives": [...],
//    "left_out": [...], "candidates_checked": n}
// plus, for the explanation (task 3.5): "savings_cents" (one at a time minus
// the total), "wanted_only_cents", "extras" ([{"item", "size", "in_combo" or
// "in_bundle"}]), "all_single_items", "upsized", and "next_best" ({"total_cents",
// "calories", "calories_complete", "separately_cents", "costs_more_cents",
// "fewer_calories", "order"} or null),
// or {"result": "no_valid_order" | "too_many_items", "left_out": [...], ...}.
nlohmann::json result_to_json(const OptimizeResult& result);

}  // namespace combobite
