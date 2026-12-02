// The optimizer test runner (task 8.2, use case 8).
//
// Runs every hand-calculated case in tests/optimizer_cases.json (task 8.1)
// through the same search the customer uses (optimize, task 3.3) and checks
// the answer. Runs entirely in the engine: no Python, no LLM, no internet.
//
// A case passes when the result kind matches, the total matches the hand
// total (and the calories, for "most calories"), and the engine's order
// meets every part of the target. The items may differ when orders tie on
// price.
//
// A case is "stale" when it names something that's no longer in the menu
// data (a chain, item, size, combo, bundle, upsize, add-on or slot choice).
// Stale cases are listed separately, not counted as failures, so they can
// be rewritten.
//
// For a failure the report shows the expected and actual orders side by
// side with full price breakdowns, what the expected order costs at today's
// prices next to the total recorded in the case, and a one-line diagnosis.
#pragma once

#include <filesystem>
#include <map>
#include <ostream>
#include <string>
#include <vector>

#include <nlohmann/json.hpp>

#include "combobite/candidates.hpp"
#include "combobite/dates.hpp"
#include "combobite/menu.hpp"
#include "combobite/pricing.hpp"

namespace combobite {

enum class CaseOutcome { Passed, Failed, Stale };

struct CaseReport {
    std::string id;
    std::string request;
    CaseOutcome outcome = CaseOutcome::Passed;
    std::string reason;                // one line: why it failed or is stale
    std::vector<std::string> details;  // the side-by-side breakdown and diagnosis
};

struct CaseRunSummary {
    std::vector<CaseReport> cases;
    int passed = 0, failed = 0, stale = 0;

    // 1 if any case failed, else 0. Stale cases don't fail the run.
    int exit_code() const { return failed > 0 ? 1 : 0; }
};

// The case file and the chains its cases use.
struct CaseFile {
    nlohmann::json doc;
    std::map<std::string, Chain> chains;
    // Chain files that didn't load, as "file: reason" (run --check-data).
    std::vector<std::string> load_problems;
};

// Reads the case file and loads every chain in its "data_folders", which
// are relative to `project`. Throws std::runtime_error when the case file
// is missing or isn't valid JSON.
CaseFile load_case_file(const std::filesystem::path& cases_file, const std::filesystem::path& project,
                        const Date& today);

// Runs one case.
CaseReport run_case(const nlohmann::json& test_case, const std::map<std::string, Chain>& chains);

// Runs every case, or only the one named `only_id` when it isn't empty.
// Throws std::invalid_argument when `only_id` isn't in the file.
CaseRunSummary run_cases(const CaseFile& file, const std::string& only_id = "");

// The report: one line per case, details under failures, and the counts.
void print_case_report(std::ostream& out, const CaseRunSummary& summary);

// A full price breakdown of an order, `width` characters wide: each line of
// the order with its price, upsize and choice charges, add-ons, then the
// total, calories and the one-at-a-time cost.
std::vector<std::string> price_breakdown(const Candidate& order, const PricedOrder& priced, std::size_t width);

// Two columns of text side by side, separated by " | ".
std::vector<std::string> side_by_side(const std::vector<std::string>& left, const std::vector<std::string>& right,
                                      std::size_t width);

}  // namespace combobite
