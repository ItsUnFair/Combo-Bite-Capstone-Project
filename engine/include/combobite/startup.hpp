// Loading and checking every chain at startup (task 7.1, use case 7).
//
// Each time ComboBite starts, the engine reads every chain file in the data
// folder and runs the same checks as `combobite --check-data` (tasks 6.3 and
// 6.4). It reports which chains loaded, their item and category names (names
// only, never prices: the front end uses them for the chain list and, later,
// the LLM's instructions), their warnings, and how old their prices are.
//
// A chain whose file has errors is skipped for the session with a one-line
// notice; the other chains still work. If the folder is missing, has no
// chain files, or no chain loads, there's nothing to start with, and the
// report says where it looked.
//
// Nothing here uses the internet.
#pragma once

#include <filesystem>
#include <optional>
#include <string>
#include <vector>

#include <nlohmann/json.hpp>

#include "combobite/dates.hpp"
#include "combobite/loader.hpp"
#include "combobite/menu.hpp"

namespace combobite {

struct StartupReport {
    // Everything that was read. The chains below point into it, so a report
    // can be moved but not copied.
    DataFolderReport data;

    // A chain that loaded.
    struct Loaded {
        const Chain* chain = nullptr;
        std::string file;
        std::vector<Issue> warnings;
        // Days since its prices were checked, when the date is a real date.
        std::optional<long long> price_age_days;
        // More than kStalePriceDays old: the customer is warned when they
        // pick this chain (task 7.2), but can still use it.
        bool prices_stale = false;
        // Item sizes with no calorie data, e.g. "Double Stack": left out of
        // searches with a calorie limit.
        std::vector<std::string> no_calorie_data;
    };
    // A chain that didn't load.
    struct Skipped {
        std::string file;
        std::string chain_name;  // from the file, if it got that far
        int errors = 0;
        std::string first_error;  // e.g. "item 'fries': price_cents must be a number"
        // "Skipping Wendy's: 2 data errors. Run `combobite --check-data` for details."
        std::string notice() const;
    };

    std::vector<Loaded> chains;
    std::vector<Skipped> skipped;
    // Set when there's nothing to start with: the folder is missing, has no
    // chain files, or no chain loaded. Says where it looked.
    std::string problem;

    bool ok() const { return problem.empty(); }

    StartupReport() = default;
    StartupReport(StartupReport&&) = default;
    StartupReport& operator=(StartupReport&&) = default;
    StartupReport(const StartupReport&) = delete;
    StartupReport& operator=(const StartupReport&) = delete;
};

StartupReport start_up(const std::filesystem::path& data_folder, const Date& today);

// The report as JSON, for the front end:
//   {"ok": true, "folder": "...", "problem": null,
//    "chains": [{"id", "name", "file", "aliases", "categories",
//                "items": [{"id", "name", "category", "sizes": [...]}],
//                "combos": [{"id", "name"}], "bundles": [...], "add_ons": [...],
//                "prices_checked": {"date", "store"}, "price_age_days", "prices_stale",
//                "no_calorie_data": [...], "warnings": [{"entry", "message"}]}],
//    "skipped": [{"file", "chain_name", "errors", "first_error", "notice"}]}
nlohmann::json startup_to_json(const StartupReport& report);

}  // namespace combobite
