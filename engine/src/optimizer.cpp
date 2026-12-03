// Filtering orders and choosing the best (task 3.3). See optimizer.hpp and
// docs/optimizer-rules.md.
#include "combobite/optimizer.hpp"

#include <algorithm>
#include <set>
#include <tuple>
#include <unordered_map>

namespace combobite {

bool within_limits(const Target& target, const PricedOrder& order) {
    if (target.max_price_cents && order.total_cents > *target.max_price_cents) return false;
    if (target.min_calories && order.calories < *target.min_calories) return false;
    if (target.max_calories && order.calories > *target.max_calories) return false;
    return true;
}

bool same_price(const Target& target, const PricedOrder& a, const PricedOrder& b) {
    if (a.total_cents != b.total_cents) return false;
    return target.goal != Goal::MostCalories || a.calories == b.calories;
}

bool better(const Target& target, const PricedOrder& a, const PricedOrder& b) {
    if (target.goal == Goal::MostCalories && a.calories != b.calories) return a.calories > b.calories;
    if (a.total_cents != b.total_cents) return a.total_cents < b.total_cents;
    return a.things < b.things;
}

namespace {

// a / b rounded up, for a, b > 0.
long long div_up(long long a, long long b) { return (a + b - 1) / b; }

class Search {
public:
    Search(const Chain& chain, const Target& target, const OptimizeOptions& options, OptimizeResult& result)
        : chain_(chain), target_(target), options_(options), result_(result) {}

    void run() {
        result_.purchases = list_purchases(chain_, uses_calories(target_));
        result_.left_out = result_.purchases.left_out;
        if (wanted_units(target_) > kItemCap) {
            result_.kind = ResultKind::TooManyItems;
            return;
        }
        add_ons_cents_ = requested_add_ons_cents(chain_, target_);
        for (const auto& w : target_.items)
            for (const auto& id : w.add_ons)
                for (const auto& a : chain_.add_ons)
                    if (a.id == id && a.calories) add_on_calories_ += *a.calories * w.quantity;

        auto& list = result_.purchases.purchases;
        if (options_.prune) {
            // Cheapest first, so once one thing at a step costs too much,
            // everything after it does too (see skip_rest).
            std::stable_sort(list.begin(), list.end(), [](const Purchase& a, const Purchase& b) {
                return price_purchase(a).price_cents < price_purchase(b).price_cents;
            });
        }
        if (options_.prune) drop_interchangeable(list);
        // Price and calories of each thing, worked out once (after sorting,
        // since sorting moves them).
        for (const auto& p : list) info_[&p] = price_purchase(p);
        coverage_.emplace(chain_, target_);
        if (options_.prune) {
            find_best_rates();
            // Every wanted item has to come from something on the menu. If
            // one can't (for example, its only match was left out for
            // having no calorie data), no order can work.
            std::uint32_t fillable = 0;
            for (const auto& p : list)
                for (std::uint32_t bits : coverage_->part_fits(p)) fillable |= bits;
            const std::uint32_t all = coverage_->units() >= 32 ? ~0u : (1u << coverage_->units()) - 1;
            if ((fillable & all) != all) {
                result_.kind = ResultKind::NoValidOrder;
                return;
            }
        }

        needed_only_ = target_.goal == Goal::Cheapest && !target_.min_calories;
        if (!options_.prune || needed_only_) {
            // One pass. The "cheapest, no calorie minimum" search already
            // stops at the number of wanted units.
            run_pass(kItemCap, 0);
        } else {
            // Smallest orders first: each pass allows one more thing and only
            // scores orders of exactly that size (smaller ones were scored in
            // earlier passes). A good order found early makes the later
            // passes much shorter.
            for (int size = 1; size <= kItemCap && !result_.gave_up; ++size) run_pass(size, size);
        }
        result_.kind = result_.best ? ResultKind::Order : ResultKind::NoValidOrder;
    }

private:
    void run_pass(int max_things, int score_size) {
        pass_max_ = max_things;
        SearchHooks hooks;
        hooks.max_things = max_things;
        hooks.keep_growing = [this](const std::vector<const Purchase*>& order) {
            if (options_.max_partial_orders > 0 && ++looked_at_ > options_.max_partial_orders) result_.gave_up = true;
            if (result_.gave_up) return false;
            return options_.prune ? worth_growing(order) : within_hard_limits(order);
        };
        hooks.skip_rest = [this](const std::vector<const Purchase*>& order) {
            return result_.gave_up || (options_.prune && too_expensive(order));
        };
        hooks.visit = [this, score_size](const Candidate& c) {
            if (score_size == 0 || static_cast<int>(c.things.size()) == score_size) score(c);
            return true;
        };
        const SearchStats stats = find_candidates(chain_, target_, result_.purchases, hooks);
        result_.partial_orders += stats.partial_orders;
    }

    // Keeps one of each set of interchangeable things: the same price, the
    // same calories (when they matter), and parts that fill exactly the same
    // wanted items (for
    // example, the $5 Meal Deal with a Coke and with a Sprite, when the
    // target only asks for "a drink"). Any order using one could swap in
    // another with the same total, calories and number of things, so
    // searching both only repeats work. The first in the list is kept, so
    // the answer stays the same from run to run.
    void drop_interchangeable(std::vector<Purchase>& list) const {
        const Coverage check(chain_, target_);  // its memory of `list` ends here
        std::set<std::tuple<Cents, int, bool, std::vector<std::uint32_t>>> seen;
        std::vector<Purchase> kept;
        // Calories only matter when the target has a calorie limit or wants
        // the most calories; otherwise things that differ only in calories
        // are interchangeable too.
        const bool calories_matter = uses_calories(target_);
        for (auto& p : list) {
            const PurchasePrice i = price_purchase(p);
            std::vector<std::uint32_t> fits = check.part_fits(p);
            std::sort(fits.begin(), fits.end());
            const int calories = calories_matter ? i.calories : 0;
            const bool complete = calories_matter ? i.calories_complete : true;
            if (seen.emplace(i.price_cents, calories, complete, std::move(fits)).second)
                kept.push_back(std::move(p));
        }
        list = std::move(kept);
    }

    // The best rates on the menu, for the "least the rest could cost" and
    // "most the rest could add" estimates in worth_growing.
    void find_best_rates() {
        for (const auto& p : result_.purchases.purchases) {
            const PurchasePrice& i = info_.at(&p);
            max_thing_calories_ = std::max(max_thing_calories_, i.calories);
            // Lowest price per wanted item it could cover.
            const int fit = coverage_->fitting_parts(p);
            if (fit > 0 && (!unit_rate_ || i.price_cents * unit_rate_->second < unit_rate_->first * fit))
                unit_rate_ = {i.price_cents, fit};
            if (i.calories > 0) {
                // Lowest price per calorie, and most calories per cent.
                if (!calorie_cost_ || i.price_cents * calorie_cost_->second < calorie_cost_->first * i.calories)
                    calorie_cost_ = {i.price_cents, i.calories};
                if (i.price_cents == 0) free_calories_ = true;
                else if (!calories_per_cent_ ||
                         static_cast<long long>(i.calories) * calories_per_cent_->first >
                             static_cast<long long>(calories_per_cent_->second) * i.price_cents)
                    calories_per_cent_ = {i.price_cents, i.calories};
            }
        }
    }

    struct Totals {
        Cents cost = 0;
        long long calories = 0;
    };
    Totals totals(const std::vector<const Purchase*>& order) const {
        Totals t{add_ons_cents_, add_on_calories_};  // every candidate carries exactly the requested add-ons
        for (const Purchase* p : order) {
            const PurchasePrice& i = info_.at(p);
            t.cost += i.price_cents;
            t.calories += i.calories;
        }
        return t;
    }

    // The plain search's only cut: already over the budget or calorie
    // maximum. Prices and calories only grow, so it can never become valid.
    // (When calories matter, every item has calorie data; the rest were
    // left out, so the count is exact.)
    bool within_hard_limits(const std::vector<const Purchase*>& order) const {
        const Totals t = totals(order);
        if (target_.max_price_cents && t.cost > *target_.max_price_cents) return false;
        if (target_.max_calories && t.calories > *target_.max_calories) return false;
        return true;
    }

    // The order alone costs more than anything it could lead to may cost.
    // Every later thing at this step costs at least as much (they're sorted),
    // so they can all be skipped.
    bool too_expensive(const std::vector<const Purchase*>& order) const {
        const Cents cost = totals(order).cost;
        if (target_.max_price_cents && cost > *target_.max_price_cents) return true;
        return target_.goal == Goal::Cheapest && result_.best && cost > result_.best->priced.total_cents;
    }

    // False when nothing that starts with this order can be within the
    // limits and at least as good as the best so far.
    bool worth_growing(const std::vector<const Purchase*>& order) const {
        if (!within_hard_limits(order)) return false;
        const Totals t = totals(order);
        const PricedOrder* best = result_.best ? &result_.best->priced : nullptr;

        if (target_.goal == Goal::Cheapest) {
            const int matched = coverage_->units() > 0 ? coverage_->matched_units(order) : 0;
            if (needed_only_) {
                // Every thing in a "cheapest" candidate is needed. Adding a
                // thing to an order can only add less, never more, coverage
                // than adding it to a smaller order would; so if the thing
                // just added covers nothing new now, it never will, and no
                // candidate starts with this order.
                const std::size_t n = order.size();
                if (matched <= matched_by_size_[n - 1]) return false;
                matched_by_size_[n] = matched;
            }
            // The least the rest of the order could cost: it must cover the
            // wanted items still missing, and reach any calorie minimum.
            Cents rest = 0;
            const int missing = coverage_->units() - matched;
            if (missing > 0) {
                if (!unit_rate_) return false;  // nothing on the menu covers them
                rest = div_up(missing * unit_rate_->first, unit_rate_->second);
            }
            if (target_.min_calories && t.calories < *target_.min_calories) {
                if (!calorie_cost_) return false;  // nothing on the menu has calories
                const long long need = *target_.min_calories - t.calories;
                // This pass only builds orders of up to pass_max_ things.
                // Even if every remaining place held the highest-calorie
                // thing on the menu, could it reach the minimum?
                const long long room = pass_max_ - static_cast<long long>(order.size());
                if (room * max_thing_calories_ < need) return false;
                rest = std::max<Cents>(rest, div_up(need * calorie_cost_->first, calorie_cost_->second));
            }
            if (target_.max_price_cents && t.cost + rest > *target_.max_price_cents) return false;
            return !best || t.cost + rest <= best->total_cents;
        }

        // Most calories: the most this order could still reach.
        if (!best) return true;
        const int room = pass_max_ - static_cast<int>(order.size());
        long long more = static_cast<long long>(room) * max_thing_calories_;
        if (target_.max_price_cents && !free_calories_) {
            const Cents left = *target_.max_price_cents - t.cost;
            more = calories_per_cent_ ? std::min<long long>(more, left * calories_per_cent_->second / calories_per_cent_->first)
                                      : 0;
        }
        const long long reachable = t.calories + more;
        if (reachable < best->calories) return false;
        // Even matching the calories, it would cost more.
        return !(reachable == best->calories && t.cost > best->total_cents);
    }

    void score(const Candidate& c) {
        ++result_.candidates_checked;
        const PricedOrder priced = price_order(c);
        if (!within_limits(target_, priced)) return;
        ++result_.within_limits;
        ScoredOrder scored{c, priced};
        if (!result_.best) {
            result_.best = std::move(scored);
            return;
        }
        const PricedOrder& best = result_.best->priced;
        if (same_price(target_, priced, best)) {
            if (priced.things < best.things) {
                // Same price, fewer things: it takes over, and the old best
                // becomes an alternative.
                result_.alternatives.insert(result_.alternatives.begin(), std::move(*result_.best));
                result_.best = std::move(scored);
            } else {
                result_.alternatives.push_back(std::move(scored));
            }
            if (result_.alternatives.size() > kMaxAlternatives) result_.alternatives.resize(kMaxAlternatives);
        } else if (better(target_, priced, best)) {
            result_.best = std::move(scored);
            result_.alternatives.clear();
        }
    }

    const Chain& chain_;
    const Target& target_;
    const OptimizeOptions options_;
    OptimizeResult& result_;
    std::optional<Coverage> coverage_;  // made after the list is final, since it remembers things by address
    std::unordered_map<const Purchase*, PurchasePrice> info_;
    Cents add_ons_cents_ = 0;
    long long add_on_calories_ = 0;
    int pass_max_ = kItemCap;
    long long looked_at_ = 0;
    bool needed_only_ = false;  // "cheapest" with no calorie minimum: every thing must be needed
    // Wanted units covered by the order being grown, by its size (the
    // search grows one order at a time, so entry n is its first n things).
    mutable std::vector<int> matched_by_size_ = std::vector<int>(kItemCap + 2, 0);
    // Best rates on the menu, as (price, amount) so they're compared exactly.
    int max_thing_calories_ = 0;
    std::optional<std::pair<Cents, int>> unit_rate_;          // price per wanted item covered
    std::optional<std::pair<Cents, int>> calorie_cost_;       // price per calorie
    std::optional<std::pair<Cents, int>> calories_per_cent_;  // calories per cent
    bool free_calories_ = false;                              // something with calories costs $0
};

}  // namespace

OptimizeResult optimize(const Chain& chain, const Target& target, const OptimizeOptions& options) {
    OptimizeResult result;
    Search(chain, target, options, result).run();
    return result;
}

nlohmann::json result_to_json(const OptimizeResult& result) {
    using nlohmann::json;
    json j;
    switch (result.kind) {
        case ResultKind::Order: j["result"] = "order"; break;
        case ResultKind::NoValidOrder: j["result"] = "no_valid_order"; break;
        case ResultKind::TooManyItems: j["result"] = "too_many_items"; break;
    }
    if (result.best) {
        const PricedOrder& p = result.best->priced;
        j["total_cents"] = p.total_cents;
        j["calories"] = p.calories;
        j["calories_complete"] = p.calories_complete;
        j["separately_cents"] = p.separately_cents;
        j["order"] = candidate_to_json(result.best->order);
        json alternatives = json::array();
        for (const auto& alt : result.alternatives) alternatives.push_back(candidate_to_json(alt.order));
        j["equal_price_alternatives"] = alternatives;
    }
    j["left_out"] = result.left_out;
    j["candidates_checked"] = result.candidates_checked;
    j["within_limits"] = result.within_limits;
    j["partial_orders"] = result.partial_orders;
    if (result.gave_up) j["gave_up"] = true;
    return j;
}

}  // namespace combobite
