// Task 3.3 tests: budget and calorie limits, and choosing the best order.
//
// Expected answers for the sample chain were worked out by hand and checked
// with a separate brute-force script that tries every order. The last test
// runs every hand-calculated case in tests/optimizer_cases.json (task 8.1)
// through the full optimizer.
//
// Usage: optimizer_tests <project folder>
#include <chrono>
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
        test_optimizer_cases(project);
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
