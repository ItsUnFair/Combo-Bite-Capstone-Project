// Filtering orders and choosing the best (task 3.3). See optimizer.hpp and
// docs/optimizer-rules.md.
#include "combobite/optimizer.hpp"

#include <algorithm>
#include <map>
#include <set>
#include <tuple>
#include <unordered_map>

namespace combobite {

std::string outline_key(const Purchase& purchase) {
    switch (purchase.kind) {
        case PurchaseKind::Combo:
            return "combo:" + purchase.combo->id + ":" + (purchase.upsize ? purchase.upsize->name : "");
        case PurchaseKind::Bundle: return "bundle:" + purchase.bundle->id;
        default: return "single:" + purchase.item->id + ":" + purchase.parts.front().size->size;
    }
}

std::vector<std::string> order_outline(const Candidate& order) {
    std::vector<std::string> keys;
    for (const Purchase* p : order.things) keys.push_back(outline_key(*p));
    std::sort(keys.begin(), keys.end());
    return keys;
}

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
        std::map<std::string, int> numbers;  // same outline_key, same number
        for (const auto& p : list) {
            info_[&p] = price_purchase(p);
            outline_[&p] = numbers.emplace(outline_key(p), static_cast<int>(numbers.size())).first->second;
        }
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
        make_notes();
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

    // Keeps one of each set of interchangeable things: the same combo,
    // bundle or item (so the next-best order is unaffected), the same price,
    // the same calories (when they matter), and parts that fill exactly the
    // same wanted items (for
    // example, the $5 Meal Deal with a Coke and with a Sprite, when the
    // target only asks for "a drink"). Any order using one could swap in
    // another with the same total, calories and number of things, so
    // searching both only repeats work. The first in the list is kept, so
    // the answer stays the same from run to run.
    void drop_interchangeable(std::vector<Purchase>& list) const {
        const Coverage check(chain_, target_);  // its memory of `list` ends here
        std::set<std::tuple<std::string, Cents, int, bool, std::vector<std::uint32_t>>> seen;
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
            if (seen.emplace(outline_key(p), i.price_cents, calories, complete, std::move(fits)).second)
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
            max_fit_ = std::max(max_fit_, fit);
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
        const PricedOrder* line = bar();
        return target_.goal == Goal::Cheapest && line && cost > line->total_cents;
    }

    // The order a new one has to be at least as good as to matter: the
    // next-best (task 3.5). An order that can't beat the best might still be
    // the next-best, so until there is one, nothing is cut for price.
    const PricedOrder* bar() const { return result_.next_best ? &result_.next_best->priced : nullptr; }

    // False when nothing that starts with this order can be within the
    // limits and at least as good as the next-best so far (so it can't
    // become the best or the next-best).
    bool worth_growing(const std::vector<const Purchase*>& order) const {
        if (!within_hard_limits(order)) return false;
        const Totals t = totals(order);
        const PricedOrder* best = bar();
        const int matched = coverage_->units() > 0 ? coverage_->matched_units(order) : 0;
        // The wanted items still missing have to fit in the places this pass
        // has left, and no thing covers more than max_fit_ of them. Without
        // this, the passes too small to hold every wanted item tried every
        // order of their size (a sandwich, 3 fries and 3 Frostys with a
        // calorie minimum took 30 seconds, task 4.3).
        if (coverage_->units() > matched &&
            static_cast<long long>(coverage_->units() - matched) >
                static_cast<long long>(pass_max_ - static_cast<int>(order.size())) * max_fit_)
            return false;

        if (target_.goal == Goal::Cheapest) {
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

        // Most calories. The wanted items still missing cost at least the
        // menu's lowest price per wanted item, and have to fit the budget.
        Cents rest = 0;
        const int missing = coverage_->units() - matched;
        if (missing > 0) {
            if (!unit_rate_) return false;  // nothing on the menu covers them
            rest = div_up(missing * unit_rate_->first, unit_rate_->second);
        }
        if (target_.max_price_cents && t.cost + rest > *target_.max_price_cents) return false;
        // The most this order could still reach.
        const int room = pass_max_ - static_cast<int>(order.size());
        long long more = static_cast<long long>(room) * max_thing_calories_;
        if (target_.max_price_cents && !free_calories_) {
            const Cents left = *target_.max_price_cents - t.cost;
            more = calories_per_cent_ ? std::min<long long>(more, left * calories_per_cent_->second / calories_per_cent_->first)
                                      : 0;
        }
        long long reachable = t.calories + more;
        // No valid order goes over the calorie maximum, so neither can this
        // estimate. Without this cut, "most food for $24, under 2,850
        // calories" searched for a minute once an order hit 2,850 (task 4.3).
        if (target_.max_calories) reachable = std::min<long long>(reachable, *target_.max_calories);
        // It can't reach the calorie minimum. Until some order is found,
        // nothing else rules an order out, so without this an impossible
        // request tried every order (54 seconds for 3 Dave's Singles and
        // 3,550 calories for $25.75, task 4.3).
        if (target_.min_calories && reachable < *target_.min_calories) return false;
        if (!best) return true;
        if (reachable < best->calories) return false;
        if (reachable > best->calories) return true;
        // It can at most match the calories (always, once an order is at the
        // calorie maximum), so it has to reach them for no more money. The
        // calories still missing cost at least the menu's lowest price per
        // calorie (task 4.3).
        Cents fill = rest;  // the missing wanted items, or the missing calories, whichever costs more
        const long long need = static_cast<long long>(best->calories) - t.calories;
        if (need > 0 && calorie_cost_) fill = std::max<Cents>(fill, div_up(need * calorie_cost_->first, calorie_cost_->second));
        return t.cost + fill <= best->total_cents;
    }

    void score(const Candidate& c) {
        ++result_.candidates_checked;
        const PricedOrder priced = price_order(c);
        if (!within_limits(target_, priced)) return;
        ++result_.within_limits;
        Scored scored{{c, priced}, outline(c)};
        if (!result_.best) {
            set_best(std::move(scored));
            return;
        }
        const PricedOrder& best = result_.best->priced;
        if (better(target_, priced, best)) {
            // A new best. The old one is now an equal-price alternative (same
            // price, more things) or not; either way it may be the next-best.
            Scored old{std::move(*result_.best), best_outline_};
            if (same_price(target_, priced, old.order.priced)) {
                result_.alternatives.insert(result_.alternatives.begin(), old.order);
                if (result_.alternatives.size() > kMaxAlternatives) result_.alternatives.resize(kMaxAlternatives);
            } else {
                result_.alternatives.clear();
            }
            set_best(std::move(scored));
            offer_next_best(std::move(old));
            return;
        }
        if (same_price(target_, priced, best) && result_.alternatives.size() < kMaxAlternatives)
            result_.alternatives.push_back(scored.order);
        offer_next_best(std::move(scored));
    }

    // An order with its outline (see order_outline), as numbers so the
    // millions of comparisons in a plain search stay quick.
    struct Scored {
        ScoredOrder order;
        std::vector<int> outline;
    };

    std::vector<int> outline(const Candidate& c) const {
        std::vector<int> keys;
        keys.reserve(c.things.size());
        for (const Purchase* p : c.things) keys.push_back(outline_.at(p));
        std::sort(keys.begin(), keys.end());
        return keys;
    }

    void set_best(Scored scored) {
        result_.best = std::move(scored.order);
        best_outline_ = std::move(scored.outline);
        // The next-best has to be a different order from the best.
        if (result_.next_best && next_outline_ == best_outline_) result_.next_best.reset();
    }

    // Keeps the order as the next-best if it's a different order from the
    // best and better than the current next-best. (When the best changes,
    // the old best is offered here; it was better than everything seen
    // before it, so nothing better is lost when a next-best of the same
    // order as the new best is dropped.)
    void offer_next_best(Scored scored) {
        if (scored.outline == best_outline_) return;
        if (result_.next_best && !better(target_, scored.order.priced, result_.next_best->priced)) return;
        result_.next_best = std::move(scored.order);
        next_outline_ = std::move(scored.outline);
    }

    // Facts for the explanation: what nobody asked for, what the wanted
    // items alone would cost, whether a deal is in the order at all.
    void make_notes() {
        if (!result_.best) return;
        const Candidate& order = result_.best->order;
        OrderNotes& notes = result_.notes;
        notes.all_single_items = std::all_of(order.things.begin(), order.things.end(),
                                             [](const Purchase* p) { return p->kind == PurchaseKind::Single; });
        notes.upsized = std::any_of(order.things.begin(), order.things.end(),
                                    [](const Purchase* p) { return p->upsize != nullptr; });
        // Extras only make sense when the target names items; for a
        // budget-only target nothing was asked for in particular.
        if (coverage_->units() == 0) return;
        const auto used = coverage_->used_parts(order.things);
        for (std::size_t t = 0; t < order.things.size(); ++t)
            for (std::size_t p = 0; p < order.things[t]->parts.size(); ++p)
                if (std::find(used.begin(), used.end(), std::make_pair(static_cast<int>(t), static_cast<int>(p))) ==
                    used.end())
                    notes.extras.push_back({order.things[t], &order.things[t]->parts[p]});
        Cents alone = add_ons_cents_;
        for (const auto& [t, p] : used)
            alone += order.things[static_cast<std::size_t>(t)]->parts[static_cast<std::size_t>(p)].size->price_cents;
        notes.wanted_only_cents = alone;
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
    std::unordered_map<const Purchase*, int> outline_;  // each thing's outline_key, numbered
    std::vector<int> best_outline_, next_outline_;
    // Wanted units covered by the order being grown, by its size (the
    // search grows one order at a time, so entry n is its first n things).
    mutable std::vector<int> matched_by_size_ = std::vector<int>(kItemCap + 2, 0);
    // Best rates on the menu, as (price, amount) so they're compared exactly.
    int max_thing_calories_ = 0;
    int max_fit_ = 0;  // the most wanted items one thing can cover
    std::optional<std::pair<Cents, int>> unit_rate_;          // price per wanted item covered
    std::optional<std::pair<Cents, int>> calorie_cost_;       // price per calorie
    std::optional<std::pair<Cents, int>> calories_per_cent_;  // calories per cent
    bool free_calories_ = false;                              // something with calories costs $0
};

}  // namespace

const ScoredOrder& NearestAlternative::order() const { return *search->best; }

std::string dropped_name(DroppedLimit dropped) {
    switch (dropped) {
        case DroppedLimit::Budget: return "budget";
        case DroppedLimit::MinCalories: return "min_calories";
        case DroppedLimit::MaxCalories: return "max_calories";
        case DroppedLimit::CalorieLimits: return "calorie_limits";
    }
    return "";
}

namespace {

// Task 3.6: nothing met the target, so search again with one limit dropped
// at a time, using the same fast search.
void find_nearest(const Chain& chain, const Target& target, const OptimizeOptions& options, OptimizeResult& result) {
    OptimizeOptions once = options;
    once.find_nearest = false;  // never drop a second limit

    auto attempt = [&](DroppedLimit dropped, Target relaxed) {
        auto search = std::make_shared<OptimizeResult>(optimize(chain, relaxed, once));
        result.gave_up = result.gave_up || search->gave_up;
        if (search->kind != ResultKind::Order) return;
        const PricedOrder& p = search->best->priced;
        NearestAlternative alt;
        alt.dropped = dropped;
        // How far it misses the limit that was dropped. Calories are only
        // known when the relaxed search still used calories (so items with
        // no calorie data were left out) or the total is complete anyway.
        switch (dropped) {
            case DroppedLimit::Budget: alt.miss = p.total_cents - *target.max_price_cents; break;
            case DroppedLimit::MinCalories:
                if (p.calories_complete) alt.miss = static_cast<long long>(*target.min_calories) - p.calories;
                break;
            case DroppedLimit::MaxCalories:
                if (p.calories_complete) alt.miss = static_cast<long long>(p.calories) - *target.max_calories;
                break;
            case DroppedLimit::CalorieLimits: break;
        }
        alt.relaxed = std::move(relaxed);
        alt.search = std::move(search);
        result.nearest.push_back(std::move(alt));
    };

    if (target.max_price_cents) {
        Target relaxed = target;
        relaxed.max_price_cents.reset();
        relaxed.goal = Goal::Cheapest;  // what it would take: the cheapest order that fits the rest
        attempt(DroppedLimit::Budget, relaxed);
    }
    if (target.min_calories) {
        Target relaxed = target;
        relaxed.min_calories.reset();
        // With a budget: the most calories it buys. Without: the cheapest.
        relaxed.goal = target.max_price_cents ? Goal::MostCalories : Goal::Cheapest;
        attempt(DroppedLimit::MinCalories, relaxed);
    }
    if (target.max_calories) {
        Target relaxed = target;
        relaxed.max_calories.reset();
        attempt(DroppedLimit::MaxCalories, relaxed);
    }
    // Both calorie limits, when items were left out for having no calorie
    // data: dropping just one still leaves them out.
    if (target.min_calories && target.max_calories && !result.left_out.empty() &&
        target.goal == Goal::Cheapest) {
        Target relaxed = target;
        relaxed.min_calories.reset();
        relaxed.max_calories.reset();
        attempt(DroppedLimit::CalorieLimits, relaxed);
    }
}

}  // namespace

OptimizeResult optimize(const Chain& chain, const Target& target, const OptimizeOptions& options) {
    OptimizeResult result;
    Search(chain, target, options, result).run();
    if (result.kind == ResultKind::NoValidOrder && options.find_nearest) find_nearest(chain, target, options, result);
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
        // Task 3.5: numbers for the "Why this order" explanation.
        j["savings_cents"] = p.savings_cents();
        j["wanted_only_cents"] = result.notes.wanted_only_cents ? json(*result.notes.wanted_only_cents) : json(nullptr);
        json extras = json::array();
        for (const auto& extra : result.notes.extras) {
            json e = {{"item", extra.part->item->id}, {"size", extra.part->size->size}};
            switch (extra.thing->kind) {
                case PurchaseKind::Combo: e["in_combo"] = extra.thing->combo->id; break;
                case PurchaseKind::Bundle: e["in_bundle"] = extra.thing->bundle->id; break;
                default: break;
            }
            extras.push_back(e);
        }
        j["extras"] = extras;
        j["all_single_items"] = result.notes.all_single_items;
        j["upsized"] = result.notes.upsized;
        if (result.next_best) {
            const PricedOrder& n = result.next_best->priced;
            j["next_best"] = {{"total_cents", n.total_cents},
                              {"calories", n.calories},
                              {"calories_complete", n.calories_complete},
                              {"separately_cents", n.separately_cents},
                              {"costs_more_cents", n.total_cents - p.total_cents},
                              {"fewer_calories", p.calories - n.calories},
                              {"order", candidate_to_json(result.next_best->order)}};
        } else {
            j["next_best"] = nullptr;
        }
    }
    if (result.kind == ResultKind::NoValidOrder) {
        // Task 3.6: the nearest alternatives.
        json nearest = json::array();
        for (const auto& alt : result.nearest) {
            const PricedOrder& n = alt.order().priced;
            json a = {{"dropped", dropped_name(alt.dropped)},
                      {"goal", alt.relaxed.goal == Goal::MostCalories ? "most_calories" : "cheapest"},
                      {"total_cents", n.total_cents},
                      {"calories", n.calories},
                      {"calories_complete", n.calories_complete},
                      {"order", candidate_to_json(alt.order().order)}};
            if (alt.miss) {
                switch (alt.dropped) {
                    case DroppedLimit::Budget: a["over_budget_cents"] = *alt.miss; break;
                    case DroppedLimit::MinCalories: a["calories_short"] = *alt.miss; break;
                    case DroppedLimit::MaxCalories: a["calories_over"] = *alt.miss; break;
                    case DroppedLimit::CalorieLimits: break;
                }
            }
            nearest.push_back(a);
        }
        j["nearest"] = nearest;
    }
    j["left_out"] = result.left_out;
    j["candidates_checked"] = result.candidates_checked;
    j["within_limits"] = result.within_limits;
    j["partial_orders"] = result.partial_orders;
    if (result.gave_up) j["gave_up"] = true;
    return j;
}

}  // namespace combobite
