// Filtering orders and choosing the best (task 3.3). See optimizer.hpp and
// docs/optimizer-rules.md.
#include "combobite/optimizer.hpp"

#include <algorithm>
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

class Search {
public:
    Search(const Chain& chain, const Target& target, OptimizeResult& result)
        : chain_(chain), target_(target), result_(result) {}

    void run() {
        result_.purchases = list_purchases(chain_, uses_calories(target_));
        result_.left_out = result_.purchases.left_out;
        if (wanted_units(target_) > kItemCap) {
            result_.kind = ResultKind::TooManyItems;
            return;
        }

        // Price and calories of each thing, worked out once.
        for (const auto& p : result_.purchases.purchases) {
            info_[&p] = price_purchase(p);
            max_thing_calories_ = std::max(max_thing_calories_, info_[&p].calories);
        }
        add_ons_cents_ = requested_add_ons_cents(chain_, target_);

        // Smallest orders first: each pass allows one more thing and only
        // scores orders of exactly that size (smaller ones were scored in
        // earlier passes). A good order found in a small pass makes the
        // later passes much shorter. The "cheapest, no calorie minimum"
        // search already stops at the number of wanted units, so one pass
        // covers it.
        const bool needed_only = target_.goal == Goal::Cheapest && !target_.min_calories;
        for (int size = needed_only ? kItemCap : 1; size <= kItemCap; ++size) {
            pass_size_ = needed_only ? 0 : size;
            pass_max_ = size;
            SearchHooks hooks;
            hooks.max_things = size;
            hooks.keep_growing = [this](const std::vector<const Purchase*>& order) { return worth_growing(order); };
            hooks.visit = [this](const Candidate& c) {
                if (pass_size_ == 0 || static_cast<int>(c.things.size()) == pass_size_) score(c);
                return true;
            };
            const SearchStats stats = find_candidates(chain_, target_, result_.purchases, hooks);
            result_.partial_orders += stats.partial_orders;
        }
        result_.kind = result_.best ? ResultKind::Order : ResultKind::NoValidOrder;
    }

private:
    // False when nothing that starts with this order can be within the
    // limits and at least as good as the best so far.
    bool worth_growing(const std::vector<const Purchase*>& order) const {
        Cents cost = add_ons_cents_;  // every candidate carries exactly the requested add-ons
        int calories = 0;
        for (const Purchase* p : order) {
            const PurchasePrice& i = info_.at(p);
            cost += i.price_cents;
            calories += i.calories;
        }
        if (target_.max_price_cents && cost > *target_.max_price_cents) return false;
        // When calories matter, every item has calorie data (the rest were
        // left out), so the count is exact and only grows. Add-on calories
        // only add to it.
        if (target_.max_calories && calories > *target_.max_calories) return false;
        if (!result_.best) return true;
        const PricedOrder& best = result_.best->priced;
        if (target_.goal == Goal::Cheapest) return cost <= best.total_cents;
        // Most calories: the most this order could still reach.
        const int room = pass_max_ - static_cast<int>(order.size());
        const long long reachable = static_cast<long long>(calories) + add_on_calories() +
                                    static_cast<long long>(room) * max_thing_calories_;
        if (reachable < best.calories) return false;
        // Even matching the calories, it would cost more.
        return !(reachable == best.calories && cost > best.total_cents);
    }

    int add_on_calories() const {
        if (add_on_calories_) return *add_on_calories_;
        int total = 0;
        for (const auto& w : target_.items)
            for (const auto& id : w.add_ons)
                for (const auto& a : chain_.add_ons)
                    if (a.id == id && a.calories) total += *a.calories * w.quantity;
        add_on_calories_ = total;
        return total;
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
    OptimizeResult& result_;
    std::unordered_map<const Purchase*, PurchasePrice> info_;
    int max_thing_calories_ = 0;
    Cents add_ons_cents_ = 0;
    int pass_size_ = 0;  // only orders of this size are scored (0 = any size)
    int pass_max_ = kItemCap;
    mutable std::optional<int> add_on_calories_;
};

}  // namespace

OptimizeResult optimize(const Chain& chain, const Target& target) {
    OptimizeResult result;
    Search(chain, target, result).run();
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
    return j;
}

}  // namespace combobite
