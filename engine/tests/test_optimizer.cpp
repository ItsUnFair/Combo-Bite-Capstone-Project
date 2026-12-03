// Task 3.3 tests: budget and calorie limits, and choosing the best order.
// Task 3.4 tests: the fast search agrees with the plain search (no
// shortcuts) on every case and on 150 random requests, and stays fast on the
// big requests in tests/speed_targets.json.
//
// Expected answers for the sample chain were worked out by hand and checked
// with a separate brute-force script that tries every order. The last test
// runs every hand-calculated case in tests/optimizer_cases.json (task 8.1)
// through the full optimizer.
//
// Usage: optimizer_tests <project folder>
#include <algorithm>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <string>
#include <vector>

#include "combobite/optimizer.hpp"
#include "test_helpers.hpp"

using namespace combobite;
using namespace test;

namespace {

PricedOrder priced(Cents total, int calories, int things) {
    PricedOrder p;
    p.total_cents = total;
    p.calories = calories;
    p.things = things;
    return p;
}

json trio() {  // Classic Burger, medium fries, medium drink
    return target_json("sample_burger",
                       {wanted("classic_burger"), wanted("fries", 1, "medium"), wanted("soft_drink", 1, "medium")});
}

json order_of(const OptimizeResult& r) { return canonical(candidate_to_json(r.best->order)); }

const json kCombo = canonical(json::parse(R"([{"combo":"classic_burger_combo","upsize":null,"quantity":1,
    "contents":[{"role":"main","item":"classic_burger","size":"regular"},
                {"role":"side","item":"fries","size":"medium"},
                {"role":"drink","item":"soft_drink","size":"medium"}]}])"));

void test_rules() {
    json t = trio();
    t["max_price_cents"] = 900;
    t["min_calories"] = 500;
    t["max_calories"] = 1000;
    const Target limits = make_target(t);
    check(within_limits(limits, priced(900, 500, 1)), "exactly on the budget and calorie limits is fine");
    check(!within_limits(limits, priced(901, 800, 1)), "a cent over budget is out");
    check(!within_limits(limits, priced(800, 499, 1)), "under the calorie minimum is out");
    check(!within_limits(limits, priced(800, 1001, 1)), "over the calorie maximum is out");

    const Target cheapest = make_target(trio());
    check(better(cheapest, priced(800, 100, 3), priced(801, 900, 1)), "cheapest: lower total wins");
    check(better(cheapest, priced(800, 100, 1), priced(800, 900, 2)), "cheapest: same total, fewer things wins");
    check(same_price(cheapest, priced(800, 100, 1), priced(800, 900, 2)), "cheapest: calories don't matter for ties");

    const Target most = make_target(target_json("sample_burger", {}, "most_calories"));
    check(better(most, priced(900, 701, 3), priced(100, 700, 1)), "most calories: more calories wins over price");
    check(better(most, priced(478, 600, 2), priced(498, 600, 2)), "most calories: same calories, lower total wins");
    check(!same_price(most, priced(500, 600, 1), priced(500, 650, 1)), "most calories: a tie needs the same calories");
}

void test_limits(const Chain& sample) {
    OptimizeResult r = optimize(sample, make_target(trio()));
    check(r.kind == ResultKind::Order && order_of(r) == kCombo && r.best->priced.total_cents == 849,
          "no limits: the combo at $8.49");
    // 42 candidates exist (task 3.1), but once the combo is found, orders
    // that already cost more than $8.49 aren't grown, so fewer get checked.
    check(r.candidates_checked >= 1 && r.candidates_checked < 42, "no limits: the search skips orders that can't win");

    json t = trio();
    t["max_price_cents"] = 848;
    check(optimize(sample, make_target(t)).kind == ResultKind::NoValidOrder, "budget $8.48: no valid order");
    t["max_price_cents"] = 849;
    check(optimize(sample, make_target(t)).kind == ResultKind::Order, "budget $8.49: the combo fits exactly");

    // At least 1,200 calories: the combo has 1,070, so add the cheapest
    // thing that brings 130+: a small drink (150 cal, $1.29). $9.78.
    t = trio();
    t["min_calories"] = 1200;
    r = optimize(sample, make_target(t));
    check(r.kind == ResultKind::Order && r.best->priced.total_cents == 978 && r.best->priced.calories == 1220,
          "calorie minimum 1,200: combo + small drink, $9.78, 1,220 cal");
    check(r.best->priced.things == 2, "calorie minimum 1,200: two things");

    // The trio alone is 1,070 calories however it's bought.
    t = trio();
    t["max_calories"] = 1000;
    check(optimize(sample, make_target(t)).kind == ResultKind::NoValidOrder, "calorie maximum 1,000: no valid order");
}

void test_budget_only(const Chain& sample) {
    // $4.99, most calories. 600 is the most: double cheeseburger + small
    // drink ($4.78) or two cheeseburgers ($4.98). The lower total wins, and
    // the other isn't an equal-price alternative (it costs more).
    json t = target_json("sample_burger", {}, "most_calories");
    t["max_price_cents"] = 499;
    OptimizeResult r = optimize(sample, make_target(t));
    const json want = canonical(json::parse(R"([{"item":"double_cheeseburger","size":"regular","quantity":1},
                                                 {"item":"soft_drink","size":"small","quantity":1}])"));
    check(r.kind == ResultKind::Order && order_of(r) == want, "$4.99: double cheeseburger + small drink");
    check(r.best->priced.total_cents == 478 && r.best->priced.calories == 600, "$4.99: $4.78 for 600 calories");
    check(r.alternatives.empty(), "$4.99: two cheeseburgers cost more, so they're not an equal-price alternative");
    check(r.left_out == std::vector<std::string>{"Chocolate Chip Cookie"}, "$4.99: the cookie is left out");

    // No budget at all: 10 large Classic Burger Combos, 13,100 calories.
    // The "can't beat the best" cut keeps this fast.
    const auto start = std::chrono::steady_clock::now();
    r = optimize(sample, make_target(target_json("sample_burger", {}, "most_calories")));
    const double seconds =
        std::chrono::duration<double>(std::chrono::steady_clock::now() - start).count();
    check(r.kind == ResultKind::Order && r.best->priced.calories == 13100 && r.best->priced.total_cents == 9690 &&
              r.best->priced.things == 10,
          "no budget: 10 large combos, 13,100 calories, $96.90");
    check(seconds < 20, "no budget: finishes in reasonable time");
}

void test_fewer_things_wins(const fs::path& project) {
    // Make the Classic Burger Combo cost exactly what its parts do ($9.37),
    // so the combo and the three singles tie. Fewer things wins.
    std::ifstream in(project / "data" / "sample" / "sample_chain.json");
    json chain_json = json::parse(in);
    for (auto& combo : chain_json["combos"])
        if (combo["id"] == "classic_burger_combo") combo["price_cents"] = 937;
    const fs::path file = fs::temp_directory_path() / "combobite_tie_test.json";
    {
        std::ofstream out(file);
        out << chain_json.dump(2);
    }
    const Chain tie = load(file);
    fs::remove(file);

    OptimizeResult r = optimize(tie, make_target(trio()));
    check(r.kind == ResultKind::Order && order_of(r) == kCombo, "tie: the combo (1 thing) beats 3 singles");
    bool singles_listed = false;
    for (const auto& alt : r.alternatives)
        singles_listed = singles_listed || alt.priced.things == 3;
    check(singles_listed, "tie: the three singles are kept as an equal-price alternative");
}

void test_impossible_requests(const fs::path& project) {
    // A Double Stack (no calorie data) with a calorie minimum: it's left
    // out, so nothing can work. This used to search for minutes.
    const OptimizerCases cases = load_optimizer_cases(project);
    json t = target_json("wendys", {wanted("double_stack"), wanted("jr_cheeseburger")});
    t["min_calories"] = 2126;
    const auto start = std::chrono::steady_clock::now();
    const OptimizeResult r = optimize(cases.chains.at("wendys"), make_target(t));
    const double seconds = std::chrono::duration<double>(std::chrono::steady_clock::now() - start).count();
    check(r.kind == ResultKind::NoValidOrder && !r.gave_up, "an item that was left out: no valid order");
    check(seconds < 1, "and it's known at once");

    // Far more calories than 10 things can hold: no valid order, quickly.
    json huge = target_json("taco_bell", {wanted("bean_burrito")});
    huge["min_calories"] = 100000;
    check(optimize(cases.chains.at("taco_bell"), make_target(huge)).kind == ResultKind::NoValidOrder,
          "100,000 calories: no valid order");
}

void test_refusals(const Chain& sample) {
    check(optimize(sample, make_target(target_json("sample_burger", {wanted("cheeseburger", 11)}))).kind ==
              ResultKind::TooManyItems,
          "11 items: refused");
    json t = target_json("sample_burger", {wanted("cookie")});
    t["max_calories"] = 500;
    const OptimizeResult r = optimize(sample, make_target(t));
    check(r.kind == ResultKind::NoValidOrder && r.left_out.size() == 1, "cookie with a calorie limit: none, cookie left out");
    const json j = result_to_json(r);
    check(j["result"] == "no_valid_order" && !j.contains("order"), "JSON for no valid order");
}

// Task 3.4: the plain search (no shortcuts) gives the same answers.
bool same_answer(const Target& target, const OptimizeResult& a, const OptimizeResult& b) {
    if (a.kind != b.kind) return false;
    if (a.kind != ResultKind::Order) return true;
    if (a.best->priced.total_cents != b.best->priced.total_cents) return false;
    return target.goal != Goal::MostCalories || a.best->priced.calories == b.best->priced.calories;
}

void test_plain_search_agrees(const fs::path& project) {
    const OptimizerCases cases = load_optimizer_cases(project);
    OptimizeOptions plain;
    plain.prune = false;
    plain.max_partial_orders = 300'000;
    int compared = 0;
    for (const auto& c : cases.doc.at("cases")) {
        const Target target = make_target(c.at("target"));
        const Chain& chain = cases.chains.at(*target.chain);
        const OptimizeResult fast = optimize(chain, target);
        const OptimizeResult slow = optimize(chain, target, plain);
        check(!fast.gave_up, c.at("id").get<std::string>() + ": the fast search never gives up on its own");
        if (slow.gave_up) continue;
        ++compared;
        check(same_answer(target, fast, slow), c.at("id").get<std::string>() + ": fast and plain searches agree");
        check(fast.partial_orders <= slow.partial_orders,
              c.at("id").get<std::string>() + ": the fast search looks at no more orders than the plain one");
    }
    check(compared >= 35, "the plain search finished most cases (" + std::to_string(compared) + ")");

    // A limit stops the search and says so.
    OptimizeOptions tiny;
    tiny.max_partial_orders = 10;
    const Target big = make_target(cases.doc.at("cases")[20].at("target"));
    const OptimizeResult stopped = optimize(cases.chains.at(*big.chain), big, tiny);
    // After giving up it backs out of each step it was in, one more look per step.
    check(stopped.gave_up && stopped.partial_orders <= 10 + kItemCap + 1, "a search stops at its limit and says it gave up");
    check(result_to_json(stopped).value("gave_up", false), "and the JSON says so too");
}

// A small, fixed random number source, so every computer makes the same
// requests (the standard library's distributions can differ by compiler).
struct Random {
    std::uint64_t state;
    std::uint64_t next() {
        state += 0x9E3779B97F4A7C15ull;
        std::uint64_t z = state;
        z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9ull;
        z = (z ^ (z >> 27)) * 0x94D049BB133111EBull;
        return z ^ (z >> 31);
    }
    int below(int n) { return static_cast<int>(next() % static_cast<std::uint64_t>(n)); }
    bool chance(int percent) { return below(100) < percent; }
};

// 150 random requests across every chain: the fast search must agree with
// the plain one wherever the plain one finishes.
void test_random_requests(const fs::path& project) {
    const OptimizerCases cases = load_optimizer_cases(project);
    std::vector<const Chain*> chains;
    for (const auto& [id, chain] : cases.chains) chains.push_back(&chain);
    Random random{20261202};
    OptimizeOptions plain;
    plain.prune = false;
    plain.max_partial_orders = 50'000;
    int compared = 0, orders = 0;
    for (int n = 0; n < 150; ++n) {
        const Chain& chain = *chains[static_cast<std::size_t>(random.below(static_cast<int>(chains.size())))];
        json t = target_json(chain.id, {});
        if (random.chance(20)) {
            t["goal"] = "most_calories";
            t["max_price_cents"] = 150 + random.below(1500);
        } else {
            for (int w = 0, count = 1 + random.below(4); w < count; ++w) {
                const Item& item = chain.items[static_cast<std::size_t>(random.below(static_cast<int>(chain.items.size())))];
                json want = {{"quantity", random.chance(25) ? 2 : 1}, {"size", nullptr}, {"add_ons", json::array()}};
                if (random.chance(30)) {
                    want["category"] = item.category;
                } else {
                    want["item"] = item.id;
                    if (item.sizes.size() > 1 && random.chance(60))
                        want["size"] = item.sizes[static_cast<std::size_t>(random.below(static_cast<int>(item.sizes.size())))].size;
                    for (const auto& add_on : chain.add_ons)
                        if (std::count(add_on.applies_to_categories.begin(), add_on.applies_to_categories.end(),
                                       item.category) && random.chance(30)) {
                            want["add_ons"].push_back(add_on.id);
                            break;
                        }
                }
                t["items"].push_back(want);
            }
            const int limits = random.below(10);
            if (limits < 3) t["max_price_cents"] = 300 + random.below(2500);
            else if (limits < 5) t["min_calories"] = 400 + random.below(2000);
            else if (limits < 6) t["max_calories"] = 400 + random.below(2000);
            else if (limits < 7) {
                t["max_price_cents"] = 500 + random.below(2500);
                t["min_calories"] = 400 + random.below(1800);
            }
        }
        const Target target = make_target(t);
        const OptimizeResult fast = optimize(chain, target);
        const OptimizeResult slow = optimize(chain, target, plain);
        if (slow.gave_up) continue;
        ++compared;
        if (fast.kind == ResultKind::Order) ++orders;
        check(same_answer(target, fast, slow), "random request " + std::to_string(n) + ": " + t.dump());
    }
    check(compared >= 100 && orders >= 50, "enough random requests compared (" + std::to_string(compared) + ", " +
                                               std::to_string(orders) + " with an order)");
    std::cout << "random requests: " << compared << " of 150 compared with the plain search (" << orders
              << " had an order), all the same\n";
}

// The big requests in tests/speed_targets.json stay fast.
void test_speed_targets(const fs::path& project) {
    std::ifstream in(project / "tests" / "speed_targets.json");
    const json doc = json::parse(in);
    const OptimizerCases cases = load_optimizer_cases(project);
    const double limit = doc.value("max_seconds", 5.0);
    double slowest = 0;
    for (const auto& entry : doc.at("targets")) {
        const Target target = make_target(entry.at("target"));
        const auto start = std::chrono::steady_clock::now();
        const OptimizeResult r = optimize(cases.chains.at(*target.chain), target);
        const double seconds = std::chrono::duration<double>(std::chrono::steady_clock::now() - start).count();
        slowest = std::max(slowest, seconds);
        check(r.kind == ResultKind::Order, entry.at("id").get<std::string>() + ": finds an order");
        check(seconds < limit, entry.at("id").get<std::string>() + ": under " + std::to_string(limit) + " s");
    }
    char secs[32];
    std::snprintf(secs, sizeof secs, "%.2f", slowest);
    std::cout << "speed targets: slowest " << secs << " s\n";
}

// Every hand-calculated case through the full optimizer. A case passes when
// the result kind matches, the total matches (and the calories, for most
// calories), and the order meets the target. The exact items may differ only
// when orders tie on price.
void test_optimizer_cases(const fs::path& project) {
    const OptimizerCases cases = load_optimizer_cases(project);
    int passed = 0, orders = 0, same_items = 0;
    double slowest = 0;
    std::string slowest_id;
    for (const auto& c : cases.doc.at("cases")) {
        const std::string id = c.at("id");
        const json& expected = c.at("expected");
        const Target target = make_target(c.at("target"));
        const Chain& chain = cases.chains.at(*target.chain);

        const auto start = std::chrono::steady_clock::now();
        const OptimizeResult r = optimize(chain, target);
        const double seconds = std::chrono::duration<double>(std::chrono::steady_clock::now() - start).count();
        if (seconds > slowest) {
            slowest = seconds;
            slowest_id = id;
        }

        const json got = result_to_json(r);
        const int before = failures;
        check(got.at("result") == expected.at("result"),
              id + ": got " + got.at("result").get<std::string>() + ", expected " +
                  expected.at("result").get<std::string>());
        if (expected.at("result") == "order") ++orders;
        if (expected.at("result") == "order" && r.best) {
            const PricedOrder& p = r.best->priced;
            check(p.total_cents == expected.at("total_cents").get<Cents>(),
                  id + ": total " + format_money(p.total_cents) + ", expected " +
                      format_money(expected.at("total_cents").get<Cents>()));
            if (target.goal == Goal::MostCalories)
                check(p.calories == expected.at("calories").get<int>(), id + ": calories " + std::to_string(p.calories));
            check(within_limits(target, p), id + ": best order is within the limits");
            check(Coverage(chain, target).covers(r.best->order.things), id + ": best order covers the target");

            std::vector<json> listed{canonical(expected.at("order"))};
            for (const auto& alt : expected.value("equal_price_alternatives", json::array()))
                listed.push_back(canonical(alt));
            if (std::find(listed.begin(), listed.end(), order_of(r)) != listed.end()) ++same_items;
        }
        if (failures == before) ++passed;
    }
    const int total = static_cast<int>(cases.doc.at("cases").size());
    char secs[32];
    std::snprintf(secs, sizeof secs, "%.2f", slowest);
    std::cout << "optimizer cases: " << passed << " of " << total << " passed; " << same_items << " of " << orders
              << " orders have exactly the listed items; slowest " << slowest_id << " at " << secs << " s\n";
    check(passed == total, "every optimizer case passes");
}

}  // namespace

int main(int argc, char** argv) {
    if (argc != 2) {
        std::cerr << "usage: optimizer_tests <project folder>\n";
        return 2;
    }
    const fs::path project = argv[1];
    try {
        test_rules();
        const Chain sample = load(project / "data" / "sample" / "sample_chain.json");
        test_limits(sample);
        test_budget_only(sample);
        test_fewer_things_wins(project);
        test_refusals(sample);
        test_impossible_requests(project);
        test_optimizer_cases(project);
        test_plain_search_agrees(project);
        test_random_requests(project);
        test_speed_targets(project);
    } catch (const std::exception& e) {
        std::cerr << "FAIL: " << e.what() << '\n';
        return 1;
    }
    if (failures) {
        std::cerr << failures << " check(s) failed\n";
        return 1;
    }
    std::cout << "all optimizer checks passed\n";
    return 0;
}
