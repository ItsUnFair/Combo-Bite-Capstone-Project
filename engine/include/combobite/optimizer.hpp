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

struct OptimizeResult {
    ResultKind kind = ResultKind::NoValidOrder;
    std::optional<ScoredOrder> best;
    std::vector<ScoredOrder> alternatives;  // same price as best (and same calories for "most calories")
    std::vector<std::string> left_out;      // item sizes skipped for having no calorie data
    long long candidates_checked = 0;       // candidate orders priced and checked against the limits
    long long within_limits = 0;            // of those, how many met the budget and calorie limits
    long long partial_orders = 0;           // orders looked at along the way

    // The orders above point into this list, so a result can be moved but
    // not copied.
    PurchaseList purchases;

    OptimizeResult() = default;
    OptimizeResult(OptimizeResult&&) = default;
    OptimizeResult& operator=(OptimizeResult&&) = default;
    OptimizeResult(const OptimizeResult&) = delete;
    OptimizeResult& operator=(const OptimizeResult&) = delete;
};

// Does the priced order fit the target's budget and calorie range?
bool within_limits(const Target& target, const PricedOrder& order);

// Is order `a` strictly better than order `b` for this target's goal?
// Price (or calories, then price), then fewer things to order.
bool better(const Target& target, const PricedOrder& a, const PricedOrder& b);

// Same price, and the same calories for "most calories": an equal-price
// alternative, whichever has fewer things.
bool same_price(const Target& target, const PricedOrder& a, const PricedOrder& b);

// Finds the best order for the target. Throws std::invalid_argument when
// the target names an add-on the chain doesn't have.
//
// To keep the search small, it never grows an order that is already over
// the budget or over the calorie maximum, or that can no longer beat the
// best order found so far (costs more, or for "most calories" can't reach
// its calories even if every remaining thing were the highest-calorie one).
// Prices and calories never go down as things are added, so none of these
// cuts can skip the best order. Orders are searched smallest first, so a
// good order is found early.
OptimizeResult optimize(const Chain& chain, const Target& target);

// The result as JSON, in the same shape as "expected" in
// tests/optimizer_cases.json:
//   {"result": "order", "total_cents", "calories", "calories_complete",
//    "separately_cents", "order": [...], "equal_price_alternatives": [...],
//    "left_out": [...], "candidates_checked": n}
// or {"result": "no_valid_order" | "too_many_items", "left_out": [...], ...}.
nlohmann::json result_to_json(const OptimizeResult& result);

}  // namespace combobite
