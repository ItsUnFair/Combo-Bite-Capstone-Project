// Task 8.2 tests: the optimizer test runner (use case 8).
//
// Runs the real case file (every case must pass), then copies of cases and
// chains changed on purpose to check each part of the report: a price
// change, a mistake in a hand calculation, stale cases, and the side-by-side
// breakdown.
//
// Usage: case_runner_tests <project folder>
#include <sstream>
#include <string>
#include <vector>

#include "combobite/case_runner.hpp"
#include "combobite/optimizer.hpp"
#include "test_helpers.hpp"

using namespace combobite;
using namespace test;

namespace {

bool has_text(const std::vector<std::string>& lines, const std::string& text) {
    for (const auto& line : lines)
        if (line.find(text) != std::string::npos) return true;
    return false;
}

json find_case(const CaseFile& file, const std::string& id) {
    for (const auto& c : file.doc.at("cases"))
        if (c.at("id") == id) return c;
    throw std::runtime_error("no case " + id);
}

void test_real_cases(const CaseFile& file) {
    check(file.load_problems.empty(), "every chain file loads");
    const CaseRunSummary summary = run_cases(file);
    check(summary.passed == static_cast<int>(file.doc.at("cases").size()) && summary.failed == 0 &&
              summary.stale == 0,
          "every hand-calculated case passes (" + std::to_string(summary.failed) + " failed, " +
              std::to_string(summary.stale) + " stale)");
    check(summary.exit_code() == 0, "a clean run exits with 0");

    const CaseRunSummary one = run_cases(file, "sample_double_cheese");
    check(one.cases.size() == 1 && one.passed == 1, "--case runs just one case");
    bool threw = false;
    try {
        run_cases(file, "no_such_case");
    } catch (const std::invalid_argument&) {
        threw = true;
    }
    check(threw, "an unknown --case is an error");
}

void test_price_change(const CaseFile& file) {
    // The Whopper Meal goes from $11.49 to $11.99 after the case was written.
    auto chains = file.chains;
    for (auto& combo : chains.at("burger_king").combos)
        if (combo.id == "whopper_meal") combo.price_cents = 1199;
    const CaseReport r = run_case(find_case(file, "bk_whopper_and_fries"), chains);
    check(r.outcome == CaseOutcome::Failed, "price change: the case fails");
    check(r.reason.find("expected $11.49") != std::string::npos, "price change: reason names the recorded total");
    check(has_text(r.details, "Recorded in the case") && has_text(r.details, "$11.99"),
          "price change: today's price is shown next to the recorded total");
    check(has_text(r.details, "Prices changed"), "price change: the diagnosis says prices changed");
}

void test_wrong_hand_calculation(const CaseFile& file) {
    // Someone thought the Dave's Single Combo ($9.29) was cheapest, but
    // buying separately is $9.28.
    json c = find_case(file, "wendys_daves_single_and_fries");
    c["expected"]["total_cents"] = 929;
    c["expected"]["order"] = json::parse(R"([{"combo":"daves_single_combo","upsize":null,"quantity":1,"contents":[
        {"role":"main","item":"daves_single","size":"regular"},{"role":"side","item":"fries","size":"medium"},
        {"role":"drink","item":"soft_drink","size":"medium"}]}])");
    const CaseReport r = run_case(c, file.chains);
    check(r.outcome == CaseOutcome::Failed, "wrong hand total: the case fails");
    check(has_text(r.details, "Check the hand calculation"), "wrong hand total: the diagnosis blames the hand math");
    check(has_text(r.details, "Expected (by hand)") && has_text(r.details, "| Engine"),
          "wrong hand total: expected and engine side by side");

    // A case that says "no valid order" when there is one.
    json none = find_case(file, "sample_combo_beats_parts");
    none["expected"] = {{"result", "no_valid_order"}};
    const CaseReport n = run_case(none, file.chains);
    check(n.outcome == CaseOutcome::Failed && n.reason.find("expected no valid order") != std::string::npos,
          "'no valid order' when the engine finds one: fails");
    check(has_text(n.details, "looks wrong"), "'no valid order' when the engine finds one: blames the case");

    // Task 3.6: a wrong nearest alternative fails, and the report shows
    // what the engine found.
    json near = find_case(file, "mcd_1500_calories_for_5");
    near["expected"]["nearest"][0]["total_cents"] = 799;
    const CaseReport w = run_case(near, file.chains);
    check(w.outcome == CaseOutcome::Failed && w.reason.find("nearest without the budget") != std::string::npos,
          "a wrong nearest alternative fails");
    check(has_text(w.details, "without the budget: $8.59"), "the report shows the engine's nearest alternatives");
    near = find_case(file, "mcd_1500_calories_for_5");
    near["expected"]["nearest"].erase(1);
    check(run_case(near, file.chains).reason.find("expected 1 nearest alternative") != std::string::npos,
          "a missing nearest alternative fails");

    // Most calories: the calories have to match too.
    json most = find_case(file, "tb_five_dollars_most_calories");
    most["expected"]["calories"] = 1300;
    const CaseReport m = run_case(most, file.chains);
    check(m.outcome == CaseOutcome::Failed && m.reason.find("calories") != std::string::npos,
          "most calories: a calorie mismatch fails");
}

void test_stale(const CaseFile& file) {
    const json base = find_case(file, "mcd_big_mac_meal");
    auto stale_reason = [&](json c) {
        const CaseReport r = run_case(c, file.chains);
        check(r.outcome == CaseOutcome::Stale, c.dump().substr(0, 60) + ": should be stale");
        return r.reason;
    };

    json c = base;
    c["expected"]["order"][0]["combo"] = "big_mac_super_meal";
    check(stale_reason(c).find("big_mac_super_meal") != std::string::npos, "stale: a combo that's gone");

    c = base;
    c["target"]["items"][0]["item"] = "mcrib";
    check(stale_reason(c).find("mcrib") != std::string::npos, "stale: a target item that's gone");

    c = base;
    c["target"]["items"][1]["size"] = "super size";
    check(stale_reason(c).find("super size") != std::string::npos, "stale: a size that's gone");

    c = base;
    c["target"]["chain"] = "arbys";
    check(stale_reason(c).find("arbys") != std::string::npos, "stale: a chain that's gone");

    c = base;
    c["expected"]["order"][0]["contents"][1]["item"] = "apple_slices";
    check(stale_reason(c).find("doesn't match the menu") != std::string::npos, "stale: a choice that's gone");

    // Stale cases are listed, not counted as failures.
    CaseFile mixed;
    mixed.chains = file.chains;
    json gone = base;
    gone["id"] = "gone";
    gone["expected"]["order"][0]["combo"] = "big_mac_super_meal";
    mixed.doc = {{"cases", json::array({find_case(file, "sample_double_cheese"), gone})}};
    const CaseRunSummary s = run_cases(mixed);
    check(s.passed == 1 && s.stale == 1 && s.failed == 0 && s.exit_code() == 0, "stale cases don't fail the run");
    std::ostringstream report;
    print_case_report(report, s);
    check(report.str().find("1 passed, 0 failed, 1 stale") != std::string::npos, "the counts include stale cases");
}

void test_breakdown(const CaseFile& file) {
    const Chain& sample = file.chains.at("sample_burger");
    const Target target = make_target(target_json(
        "sample_burger", {wanted("classic_burger", 2, nullptr, {"add_bacon"}), wanted("fries", 1, "large")}));
    const OptimizeResult r = optimize(sample, target);
    check(r.best.has_value(), "breakdown: an order to show");
    if (!r.best) return;
    const auto lines = price_breakdown(r.best->order, r.best->priced, 35);
    // 2 for $6 with both burgers, bacon under each, and the large fries.
    check(has_text(lines, "2 for $6 Mix & Match          $6.00"), "breakdown: the bundle with its price");
    check(has_text(lines, "    + Add Bacon               $1.29"), "breakdown: each add-on under its item");
    check(has_text(lines, "Total                        $12.37"), "breakdown: $6.00 + 2 x $1.29 + $3.79 = $12.37");
    for (const auto& line : lines) check(line.size() <= 35, "breakdown: fits its column: " + line);
    for (const auto& line : side_by_side(lines, lines, 35))
        check(line.size() <= 73, "side by side: fits 80 columns with the indent");
}

}  // namespace

int main(int argc, char** argv) {
    if (argc != 2) {
        std::cerr << "usage: case_runner_tests <project folder>\n";
        return 2;
    }
    const fs::path project = argv[1];
    try {
        const CaseFile file =
            load_case_file(project / "tests" / "optimizer_cases.json", project, combobite::Date{2026, 11, 30});
        test_real_cases(file);
        test_price_change(file);
        test_wrong_hand_calculation(file);
        test_stale(file);
        test_breakdown(file);
    } catch (const std::exception& e) {
        std::cerr << "FAIL: " << e.what() << '\n';
        return 1;
    }
    if (failures) {
        std::cerr << failures << " check(s) failed\n";
        return 1;
    }
    std::cout << "all case runner checks passed\n";
    return 0;
}
