// combobite-engine: the C++ half of ComboBite.
//
//   combobite-engine --version
//   combobite-engine check-data [--data <folder>] [--today YYYY-MM-DD]
//   combobite-engine summary <chain file>
//   combobite-engine startup [--data <folder>] [--json] [--today YYYY-MM-DD]
//   combobite-engine candidates <target file> [--data <folder>] [--show N] [--limit N]
//   combobite-engine candidates --case <id> [--show N] [--limit N]
//   combobite-engine solve <target file> [--data <folder>] [--json] [--no-pruning] [--limit N]
//   combobite-engine solve --case <id> [--json] [--no-pruning] [--limit N]
//   combobite-engine speed-check [--cases <file>] [--targets <file>] [--plain-limit N]
//   combobite-engine test-optimizer [--cases <file>] [--case <id>]
//
// The Python front end runs `combobite --check-data`, which calls check-data,
// and `combobite --test-optimizer`, which calls test-optimizer.
// The front end will run `solve --json` to search (tasks 7.x and 4.3).
#include <algorithm>
#include <fstream>
#include <map>
#include <iostream>
#include <string>
#include <vector>

#include "combobite/candidates.hpp"
#include "combobite/case_runner.hpp"
#include "combobite/optimizer.hpp"
#include "combobite/pricing.hpp"
#include "combobite/speed_check.hpp"
#include "combobite/startup.hpp"
#include "combobite/checks.hpp"
#include "combobite/dates.hpp"
#include "combobite/loader.hpp"

using namespace combobite;

namespace {

constexpr const char* kDefaultDataFolder = "data/chains";
constexpr const char* kCasesFile = "tests/optimizer_cases.json";

void print_usage(std::ostream& out) {
    out << "usage:\n"
           "  combobite-engine --version\n"
           "  combobite-engine check-data [--data <folder>] [--today YYYY-MM-DD]\n"
           "  combobite-engine summary <chain file>\n"
           "  combobite-engine startup [--data <folder>] [--json] [--today YYYY-MM-DD]\n"
           "  combobite-engine candidates <target file> [--data <folder>] [--show N] [--limit N]\n"
           "  combobite-engine candidates --case <id> [--show N] [--limit N]\n"
           "  combobite-engine solve <target file> [--data <folder>] [--json] [--no-pruning] [--limit N]\n"
           "  combobite-engine solve --case <id> [--json] [--no-pruning] [--limit N]\n"
           "  combobite-engine speed-check [--cases <file>] [--targets <file>] [--plain-limit N]\n"
           "  combobite-engine test-optimizer [--cases <file>] [--case <id>]\n";
}

std::string plural(int n, const char* word) {
    return std::to_string(n) + " " + word + (n == 1 ? "" : "s");
}

void print_issues(const ChainReport& report) {
    // Errors first, then warnings, each in file order.
    for (const Severity severity : {Severity::Error, Severity::Warning})
        for (const auto& issue : report.issues)
            if (issue.severity == severity)
                std::cout << (severity == Severity::Error ? "  error    " : "  warning  ") << issue.entry << ": "
                          << issue.message << '\n';
}

// Exit codes: 0 = no errors (warnings are fine), 1 = errors, 2 = nothing to check.
int check_data(const std::string& folder, const Date& today) {
    const DataFolderReport report = load_data_folder(folder, today);
    if (!report.fatal.empty()) {
        std::cout << report.fatal << '\n';
        return 2;
    }

    std::cout << "Checking chain files in " << folder << " (today is " << format_date(today) << ")\n\n";
    int not_loaded = 0;
    for (const auto& file : report.files) {
        const int errors = file.count(Severity::Error);
        const int warnings = file.count(Severity::Warning);
        std::cout << file.file;
        if (!file.chain_name.empty()) std::cout << " (" << file.chain_name << ")";
        if (file.loaded()) {
            std::cout << ": loaded";
            if (warnings) std::cout << ", " << plural(warnings, "warning");
        } else {
            ++not_loaded;
            std::cout << ": NOT LOADED, " << plural(errors, "error");
            if (warnings) std::cout << ", " << plural(warnings, "warning");
        }
        std::cout << '\n';
        print_issues(file);
    }

    const int files = static_cast<int>(report.files.size());
    std::cout << '\n'
              << plural(files, "chain file") << ": " << (files - not_loaded) << " loaded, " << not_loaded
              << " not loaded. " << plural(report.count(Severity::Error), "error") << ", "
              << plural(report.count(Severity::Warning), "warning") << ".\n";
    if (not_loaded == files) std::cout << "No chain loaded, so ComboBite can't start until these are fixed.\n";
    return report.count(Severity::Error) > 0 ? 1 : 0;
}

int summary(const std::string& path) {
    const ChainReport report = load_chain_file(path, today_local());
    if (!report.loaded()) {
        std::cout << report.file << ": NOT LOADED\n";
        print_issues(report);
        return 1;
    }
    const Chain& chain = *report.chain;
    std::cout << chain.name << " (" << chain.id << ")\n"
              << "  prices checked " << chain.prices_checked.date << " at " << chain.prices_checked.store << '\n'
              << "  " << chain.items.size() << " items, " << chain.combos.size() << " combos, "
              << chain.bundles.size() << " bundles, " << chain.add_ons.size() << " add-ons\n";
    print_issues(report);
    return 0;
}

// "1,170".
std::string with_commas(long long value) {
    std::string n = std::to_string(value);
    for (int i = static_cast<int>(n.size()) - 3; i > (value < 0 ? 1 : 0); i -= 3)
        n.insert(static_cast<std::size_t>(i), ",");
    return n;
}

// "1,170 cal", or "590+ cal" when some items have no calorie data.
std::string calories_text(const PricedOrder& order) {
    return with_commas(order.calories) + (order.calories_complete ? "" : "+") + " cal";
}

// Tasks 3.1 and 3.2: lists the candidate orders for a target with each
// one's price and calories, ignoring the budget and calorie limits (`solve`
// applies them), so this shows everything the search could choose from.
// With case_id set, the target is that case from tests/optimizer_cases.json
// (task 8.1), and the sample chain is read from data/sample.
// Reads a target from a file, or with case_id set, from that case in
// tests/optimizer_cases.json (task 8.1); the sample chain's cases switch
// `folder` to data/sample. `request` gets the case's request text. Prints
// the problem and returns false if anything is wrong.
bool read_target(const std::string& target_file, const std::string& case_id, std::string& folder, Target& target,
                 std::string& request) {
    const std::string source = case_id.empty() ? target_file : std::string(kCasesFile);
    try {
        std::ifstream in(source);
        if (!in) {
            std::cerr << "error: can't open " << source << " (run this from the project folder)\n";
            return false;
        }
        const nlohmann::json j = nlohmann::json::parse(in);
        if (case_id.empty()) {
            target = j.get<Target>();
        } else {
            const nlohmann::json* found = nullptr;
            for (const auto& c : j.at("cases"))
                if (c.at("id") == case_id) found = &c;
            if (!found) {
                std::cerr << "error: no case '" << case_id << "' in " << source << '\n';
                return false;
            }
            target = found->at("target").get<Target>();
            request = found->value("request", "");
            if (target.chain == std::string("sample_burger")) folder = "data/sample";
        }
    } catch (const std::exception& e) {
        std::cerr << "error: " << source << ": " << e.what() << '\n';
        return false;
    }
    if (!target.chain) {
        std::cerr << "error: the target doesn't name a chain\n";
        return false;
    }
    return true;
}

// The target's chain from the loaded folder, or nullptr (with a message).
const Chain* find_chain(const DataFolderReport& data, const Target& target, const std::string& folder) {
    for (const Chain* c : data.loaded_chains())
        if (c->id == *target.chain) return c;
    std::cerr << "error: no chain '" << *target.chain << "' loaded from " << folder << '\n';
    return nullptr;
}

std::string goal_text(const Target& target) {
    return target.goal == Goal::MostCalories ? "most calories" : "cheapest";
}

int candidates(const std::string& target_file, const std::string& case_id, std::string folder, long long show,
               long long limit) {
    Target target;
    std::string request;
    if (!read_target(target_file, case_id, folder, target, request)) return 2;
    if (!case_id.empty()) std::cout << "Case " << case_id << ": " << request << '\n';
    const DataFolderReport data = load_data_folder(folder, today_local());
    const Chain* chain = find_chain(data, target, folder);
    if (!chain) return 2;

    const PurchaseList list = list_purchases(*chain, uses_calories(target));
    std::cout << chain->name << ": " << plural(wanted_units(target), "wanted item") << ", goal "
              << goal_text(target) << '\n';
    if (!list.left_out.empty()) {
        std::cout << "Left out (no calorie data): ";
        for (std::size_t i = 0; i < list.left_out.size(); ++i) std::cout << (i ? ", " : "") << list.left_out[i];
        std::cout << '\n';
    }

    if (wanted_units(target) > kItemCap) {
        std::cout << "More than " << kItemCap << " items wanted, so the search isn't run.\n";
        return 0;
    }

    // Show the first `show` candidates; stop counting at `limit` (0 = no limit).
    SearchHooks hooks;
    long long seen = 0;
    Cents lowest = -1;
    std::string lowest_text;
    hooks.visit = [&](const Candidate& c) {
        ++seen;
        const PricedOrder priced = price_order(c);
        if (lowest < 0 || priced.total_cents < lowest) {
            lowest = priced.total_cents;
            lowest_text = describe_candidate(c);
        }
        if (seen <= show)
            std::cout << "  " << seen << ". " << format_money(priced.total_cents) << "  " << calories_text(priced)
                      << "  " << describe_candidate(c) << '\n';
        return limit <= 0 || seen < limit;
    };
    std::cout << "Candidate orders" << (show > 0 ? " (first " + std::to_string(show) + ")" : "") << ":\n";
    const SearchStats result = find_candidates(*chain, target, list, hooks);
    if (result.candidates == 0) std::cout << "  none\n";
    std::cout << "\n"
              << list.purchases.size() << " things to order on the menu, " << result.things_to_choose_from
              << " tried for this target.\n"
              << (result.status == SearchStatus::Stopped ? "Stopped after " : "")
              << plural(static_cast<int>(result.candidates), "candidate order") << " ("
              << result.partial_orders << " orders looked at).\n";
    if (lowest >= 0 && result.status == SearchStatus::Done)
        std::cout << "Lowest total: " << format_money(lowest) << ", " << lowest_text << '\n'
                  << "(This list ignores budget and calorie limits; `solve` applies them.)\n";
    if (result.status == SearchStatus::Stopped)
        std::cout << "This list ignores budget and calorie limits; `solve` applies them and searches much less.\n";
    return 0;
}

// Task 3.3: the best order for a target, within its budget and calorie
// limits. --json prints the result in the format of "expected" in
// tests/optimizer_cases.json, for the Python front end and the optimizer
// test runner (task 8.2).
// --no-pruning runs the plain search with no shortcuts (task 3.4), to
// compare; --limit stops a search after that many partial orders.
int solve(const std::string& target_file, const std::string& case_id, std::string folder, bool as_json,
          const OptimizeOptions& options) {
    Target target;
    std::string request;
    if (!read_target(target_file, case_id, folder, target, request)) return 2;
    const DataFolderReport data = load_data_folder(folder, today_local());
    const Chain* chain = find_chain(data, target, folder);
    if (!chain) return 2;

    OptimizeResult result;
    try {
        result = optimize(*chain, target, options);
    } catch (const std::exception& e) {
        std::cerr << "error: " << e.what() << '\n';
        return 2;
    }
    if (as_json) {
        std::cout << result_to_json(result).dump(2) << '\n';
        return 0;
    }

    if (!case_id.empty()) std::cout << "Case " << case_id << ": " << request << '\n';
    std::cout << chain->name << ": " << plural(wanted_units(target), "wanted item") << ", goal " << goal_text(target);
    if (target.max_price_cents) std::cout << ", budget " << format_money(*target.max_price_cents);
    if (target.min_calories) std::cout << ", at least " << with_commas(*target.min_calories) << " cal";
    if (target.max_calories) std::cout << ", at most " << with_commas(*target.max_calories) << " cal";
    std::cout << "\n\n";

    switch (result.kind) {
        case ResultKind::TooManyItems:
            std::cout << "More than " << kItemCap << " items wanted, so the search isn't run.\n";
            return 0;
        case ResultKind::NoValidOrder:
            std::cout << "No order on this menu meets the target.\n";
            // Task 3.6: the closest orders with one limit dropped.
            if (!result.nearest.empty()) std::cout << "\nNearest alternatives:\n";
            for (const auto& alt : result.nearest) {
                const PricedOrder& n = alt.order().priced;
                std::string label, miss;
                switch (alt.dropped) {
                    case DroppedLimit::Budget:
                        label = "Without the budget";
                        if (alt.miss) miss = format_money(*alt.miss) + " over your " + format_money(*target.max_price_cents) + " budget";
                        break;
                    case DroppedLimit::MinCalories:
                        label = target.max_price_cents ? "Most calories within the budget" : "Without the calorie minimum";
                        if (alt.miss) miss = with_commas(*alt.miss) + " cal short of " + with_commas(*target.min_calories);
                        break;
                    case DroppedLimit::MaxCalories:
                        label = "Without the calorie maximum";
                        if (alt.miss) miss = with_commas(*alt.miss) + " cal over " + with_commas(*target.max_calories);
                        break;
                    case DroppedLimit::CalorieLimits: label = "Without the calorie limits"; break;
                }
                if (!alt.miss && alt.dropped != DroppedLimit::Budget) miss = "calories unknown: some items have no calorie data";
                std::cout << "  " << label << ": " << format_money(n.total_cents) << ", " << calories_text(n)
                          << (miss.empty() ? "" : " (" + miss + ")") << "\n    " << describe_candidate(alt.order().order)
                          << '\n';
            }
            if (result.nearest.empty() &&
                (target.max_price_cents || target.min_calories || target.max_calories))
                std::cout << "Dropping one limit at a time doesn't help either.\n";
            break;
        case ResultKind::Order: {
            const PricedOrder& p = result.best->priced;
            std::cout << "Best order: " << format_money(p.total_cents) << ", " << calories_text(p) << '\n'
                      << "  " << describe_candidate(result.best->order) << '\n';
            const OrderNotes& notes = result.notes;
            if (notes.all_single_items)
                std::cout << "No combo or bundle helps: ordering these separately is cheapest.\n";
            else
                std::cout << "Bought one at a time: " << format_money(p.separately_cents) << " (saves "
                          << format_money(p.savings_cents()) << ")\n";
            for (const auto& extra : notes.extras) {
                std::string where = extra.thing->kind == PurchaseKind::Combo    ? extra.thing->combo->name
                                    : extra.thing->kind == PurchaseKind::Bundle ? extra.thing->bundle->name
                                                                                : "";
                std::cout << "Not asked for: " << (extra.part->size->size == "regular" ? "" : extra.part->size->size + " ")
                          << extra.part->item->name << (where.empty() ? "" : " (in the " + where + ")") << '\n';
            }
            if (!notes.extras.empty() && notes.wanted_only_cents && *notes.wanted_only_cents > p.total_cents)
                std::cout << "  Still " << format_money(*notes.wanted_only_cents - p.total_cents)
                          << " cheaper than just the items asked for, one at a time ("
                          << format_money(*notes.wanted_only_cents) << ").\n";
            if (notes.upsized) std::cout << "A combo in it is made large.\n";
            if (result.next_best) {
                const PricedOrder& n = result.next_best->priced;
                std::cout << "Next best: " << format_money(n.total_cents) << ", " << calories_text(n);
                if (target.goal == Goal::MostCalories && n.calories != p.calories)
                    std::cout << " (" << with_commas(p.calories - n.calories) << " fewer)";
                else if (n.total_cents != p.total_cents)
                    std::cout << " (" << format_money(n.total_cents - p.total_cents) << " more)";
                else
                    std::cout << " (same price)";
                std::cout << "\n  " << describe_candidate(result.next_best->order) << '\n';
            } else {
                std::cout << "Next best: none; this is the only order that meets the target.\n";
            }
            for (const auto& alt : result.alternatives)
                std::cout << "Same price: " << describe_candidate(alt.order) << '\n';
            break;
        }
    }
    if (!result.left_out.empty()) {
        std::cout << "Left out (no calorie data): ";
        for (std::size_t i = 0; i < result.left_out.size(); ++i) std::cout << (i ? ", " : "") << result.left_out[i];
        std::cout << '\n';
    }
    if (result.gave_up)
        std::cout << "\nThe search stopped at the --limit of " << with_commas(options.max_partial_orders)
                  << " orders, so this may not be the best order.\n";
    std::cout << "\n" << (options.prune ? "Fast" : "Plain") << " search: looked at "
              << with_commas(result.partial_orders) << " orders along the way.\n";
    std::cout << "Checked " << with_commas(result.candidates_checked) << " candidate order"
              << (result.candidates_checked == 1 ? "" : "s") << " (" << with_commas(result.within_limits)
              << " within the limits).\n";
    return 0;
}


// Task 8.2 (use case 8): runs the hand-calculated optimizer cases through
// the same search the customer uses. Run from the project folder: the case
// file's data folders are relative to it. Exit codes: 0 = no failures
// (stale cases don't count), 1 = a case failed, 2 = couldn't run.
int test_optimizer(const std::string& cases_file, const std::string& only_id) {
    CaseFile file;
    try {
        file = load_case_file(cases_file, ".", today_local());
    } catch (const std::exception& e) {
        std::cerr << "error: " << e.what() << " (run this from the project folder)\n";
        return 2;
    }
    std::cout << "Optimizer tests from " << cases_file << "\n";
    for (const auto& problem : file.load_problems)
        std::cout << "  note: a chain file didn't load (run --check-data): " << problem << '\n';
    std::cout << '\n';

    CaseRunSummary summary;
    try {
        summary = run_cases(file, only_id);
    } catch (const std::exception& e) {
        std::cerr << "error: " << e.what() << '\n';
        return 2;
    }
    print_case_report(std::cout, summary);
    return summary.exit_code();
}

// True for a whole number like "5000000".
bool is_count(const std::string& text) {
    return !text.empty() && text.size() < 16 &&
           std::all_of(text.begin(), text.end(), [](char c) { return c >= '0' && c <= '9'; });
}

// Task 3.4: times the fast search on the hand-calculated cases and the big
// requests in tests/speed_targets.json, and checks the plain search (no
// shortcuts) gives the same answers. Exit codes: 0 = all the same and fast
// enough, 1 = a difference, a request over its time limit, or one that
// couldn't run, 2 = couldn't start.
int speed_check(const std::vector<std::string>& files, long long plain_limit) {
    std::map<std::string, Chain> chains;
    std::vector<SpeedRequest> requests;
    try {
        for (const auto& file : files) {
            auto more = load_speed_requests(file, ".", today_local(), chains);
            requests.insert(requests.end(), more.begin(), more.end());
        }
    } catch (const std::exception& e) {
        std::cerr << "error: " << e.what() << " (run this from the project folder)\n";
        return 2;
    }
    std::cout << "Speed check: " << requests.size() << " requests from ";
    for (std::size_t i = 0; i < files.size(); ++i) std::cout << (i ? " and " : "") << files[i];
    std::cout << "\n\n";
    const SpeedReport report = run_speed_check(requests, chains, plain_limit);
    print_speed_report(std::cout, report);
    return report.exit_code();
}

// Task 7.1 (use case 7): loads and checks every chain, as ComboBite does each
// time it starts. --json prints the report for the Python front end. Exit
// codes: 0 = at least one chain loaded, 2 = nothing to start with (the
// folder is missing, has no chain files, or no chain loaded).
int startup(const std::string& folder, bool as_json, const Date& today) {
    const StartupReport report = start_up(folder, today);
    if (as_json) {
        std::cout << startup_to_json(report).dump(2) << '\n';
        return report.ok() ? 0 : 2;
    }
    if (!report.ok()) {
        std::cout << report.problem << '\n';
        return 2;
    }
    std::cout << "Loaded " << plural(static_cast<int>(report.chains.size()), "chain") << " from " << folder << ":\n";
    for (const auto& c : report.chains) {
        std::cout << "  " << c.chain->name << ": " << plural(static_cast<int>(c.chain->items.size()), "item") << ", "
                  << plural(static_cast<int>(c.chain->combos.size()), "combo") << ", "
                  << plural(static_cast<int>(c.chain->bundles.size()), "bundle") << "; prices from "
                  << c.chain->prices_checked.date;
        if (c.price_age_days)
            std::cout << " (" << plural(static_cast<int>(*c.price_age_days), "day") << " ago"
                      << (c.prices_stale ? ", may be out of date" : "") << ")";
        std::cout << '\n';
        if (!c.no_calorie_data.empty()) {
            std::cout << "    no calorie data: ";
            for (std::size_t i = 0; i < c.no_calorie_data.size(); ++i)
                std::cout << (i ? ", " : "") << c.no_calorie_data[i];
            std::cout << '\n';
        }
    }
    for (const auto& s : report.skipped) std::cout << s.notice() << '\n';
    return 0;
}
}  // namespace

int main(int argc, char** argv) {
    const std::vector<std::string> args(argv + 1, argv + argc);
    if (args.empty()) {
        print_usage(std::cout);
        return 0;
    }
    if (args[0] == "--version") {
        std::cout << "combobite-engine " << COMBOBITE_VERSION << '\n';
        return 0;
    }
    if (args[0] == "summary" && args.size() == 2) return summary(args[1]);
    if (args[0] == "startup") {
        std::string folder = kDefaultDataFolder;
        bool as_json = false;
        Date today = today_local();
        for (std::size_t i = 1; i < args.size(); ++i) {
            if (args[i] == "--data" && i + 1 < args.size()) folder = args[++i];
            else if (args[i] == "--json") as_json = true;
            else if (args[i] == "--today" && i + 1 < args.size()) {
                const auto parsed = parse_date(args[++i]);
                if (!parsed) {
                    std::cerr << "error: --today needs a date like 2026-12-07, got '" << args[i] << "'\n";
                    return 2;
                }
                today = *parsed;
            } else {
                std::cerr << "error: unknown option '" << args[i] << "'\n";
                print_usage(std::cerr);
                return 2;
            }
        }
        return startup(folder, as_json, today);
    }
    if (args[0] == "candidates" && args.size() >= 2) {
        std::string folder = kDefaultDataFolder, target_file, case_id;
        long long show = 10, limit = 100000;
        for (std::size_t i = 1; i < args.size(); ++i) {
            try {
                if (args[i] == "--data" && i + 1 < args.size()) folder = args[++i];
                else if (args[i] == "--case" && i + 1 < args.size()) case_id = args[++i];
                else if (i == 1 && args[i].rfind("--", 0) != 0) target_file = args[i];
                else if (args[i] == "--show" && i + 1 < args.size()) show = std::stoll(args[++i]);
                else if (args[i] == "--limit" && i + 1 < args.size()) limit = std::stoll(args[++i]);
                else throw std::invalid_argument(args[i]);
            } catch (const std::exception&) {
                std::cerr << "error: unknown option or bad number near '" << args[i] << "'\n";
                print_usage(std::cerr);
                return 2;
            }
        }
        if (target_file.empty() == case_id.empty()) {
            std::cerr << "error: give a target file or --case <id>\n";
            print_usage(std::cerr);
            return 2;
        }
        return candidates(target_file, case_id, folder, show, limit);
    }
    if (args[0] == "solve" && args.size() >= 2) {
        std::string folder = kDefaultDataFolder, target_file, case_id;
        bool as_json = false;
        OptimizeOptions options;
        for (std::size_t i = 1; i < args.size(); ++i) {
            if (args[i] == "--data" && i + 1 < args.size()) folder = args[++i];
            else if (args[i] == "--case" && i + 1 < args.size()) case_id = args[++i];
            else if (args[i] == "--json") as_json = true;
            else if (args[i] == "--no-pruning") options.prune = false;
            else if (args[i] == "--limit" && i + 1 < args.size() && is_count(args[i + 1]))
                options.max_partial_orders = std::stoll(args[++i]);
            else if (i == 1 && args[i].rfind("--", 0) != 0) target_file = args[i];
            else {
                std::cerr << "error: unknown option '" << args[i] << "'\n";
                print_usage(std::cerr);
                return 2;
            }
        }
        if (target_file.empty() == case_id.empty()) {
            std::cerr << "error: give a target file or --case <id>\n";
            print_usage(std::cerr);
            return 2;
        }
        return solve(target_file, case_id, folder, as_json, options);
    }
    if (args[0] == "speed-check") {
        std::vector<std::string> files;
        long long plain_limit = 5'000'000;
        for (std::size_t i = 1; i < args.size(); ++i) {
            if ((args[i] == "--cases" || args[i] == "--targets") && i + 1 < args.size()) files.push_back(args[++i]);
            else if (args[i] == "--plain-limit" && i + 1 < args.size() && is_count(args[i + 1]))
                plain_limit = std::stoll(args[++i]);
            else {
                std::cerr << "error: unknown option or bad number near '" << args[i] << "'\n";
                print_usage(std::cerr);
                return 2;
            }
        }
        if (files.empty()) files = {kCasesFile, "tests/speed_targets.json"};
        return speed_check(files, plain_limit);
    }
    if (args[0] == "test-optimizer") {
        std::string cases_file = kCasesFile, only_id;
        for (std::size_t i = 1; i < args.size(); ++i) {
            if (args[i] == "--cases" && i + 1 < args.size()) cases_file = args[++i];
            else if (args[i] == "--case" && i + 1 < args.size()) only_id = args[++i];
            else {
                std::cerr << "error: unknown option '" << args[i] << "'\n";
                print_usage(std::cerr);
                return 2;
            }
        }
        return test_optimizer(cases_file, only_id);
    }
    if (args[0] == "check-data") {
        std::string folder = kDefaultDataFolder;
        Date today = today_local();
        for (std::size_t i = 1; i < args.size(); ++i) {
            if (args[i] == "--data" && i + 1 < args.size()) {
                folder = args[++i];
            } else if (args[i] == "--today" && i + 1 < args.size()) {
                const auto date = parse_date(args[++i]);
                if (!date) {
                    std::cerr << "error: --today needs a date written as YYYY-MM-DD\n";
                    return 2;
                }
                today = *date;
            } else {
                std::cerr << "error: unknown option '" << args[i] << "'\n";
                print_usage(std::cerr);
                return 2;
            }
        }
        return check_data(folder, today);
    }
    print_usage(std::cerr);
    return 2;
}
