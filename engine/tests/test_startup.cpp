// Task 7.1 tests: loading and checking every chain at startup (use case 7).
//
// Runs on the real data folder, then on temporary folders with a broken
// chain file, a chain with a data error, no chain files at all, and old
// prices.
//
// Usage: startup_tests <project folder>
#include <fstream>
#include <string>
#include <vector>

#include "combobite/checks.hpp"  // kStalePriceDays
#include "combobite/startup.hpp"
#include "test_helpers.hpp"

using namespace combobite;
using namespace test;

namespace {

// A fresh, empty temporary folder.
fs::path temp_folder(const std::string& name) {
    const fs::path folder = fs::temp_directory_path() / ("combobite_startup_" + name);
    fs::remove_all(folder);
    fs::create_directories(folder);
    return folder;
}

void write(const fs::path& file, const std::string& text) {
    std::ofstream out(file);
    out << text;
}

const StartupReport::Loaded* loaded(const StartupReport& r, const std::string& id) {
    for (const auto& c : r.chains)
        if (c.chain->id == id) return &c;
    return nullptr;
}

void test_real_data(const fs::path& project) {
    const StartupReport r = start_up(project / "data" / "chains", Date{2026, 12, 7});
    check(r.ok() && r.chains.size() == 4 && r.skipped.empty(), "the real data: all 4 chains load, none skipped");
    const auto* tb = loaded(r, "taco_bell");
    check(tb && tb->no_calorie_data.size() == 2, "Taco Bell: two drink sizes have no calorie data");
    const auto* wendys = loaded(r, "wendys");
    check(wendys && wendys->no_calorie_data == std::vector<std::string>{"Double Stack"},
          "Wendy's: the Double Stack has no calorie data");

    // The JSON for the front end has names, never prices.
    const json j = startup_to_json(r);
    const std::string text = j.dump();
    check(j.at("ok") == true && j.at("chains").size() == 4 && j.at("skipped").empty(), "JSON: 4 chains");
    check(text.find("price_cents") == std::string::npos && text.find("extra_cents") == std::string::npos,
          "JSON: no prices, only names");
    check(text.find("\"Big Mac\"") != std::string::npos && text.find("\"Whopper Meal\"") != std::string::npos,
          "JSON: item and combo names");
}

void test_skipping_broken_chains(const fs::path& project) {
    const fs::path folder = temp_folder("broken");
    fs::copy_file(project / "data" / "chains" / "mcdonalds.json", folder / "mcdonalds.json");
    // A typo that breaks the JSON: nothing about the chain can be read.
    write(folder / "broken.json", "{ \"format_version\": 1, \"chain\": ");
    // A real chain with a data error: an item in a category that doesn't exist.
    std::ifstream in(project / "data" / "chains" / "wendys.json");
    json wendys = json::parse(in);
    wendys["items"][0]["category"] = "dessert_typo";
    write(folder / "wendys.json", wendys.dump(2));

    const StartupReport r = start_up(folder, Date{2026, 12, 7});
    check(r.ok() && r.chains.size() == 1 && r.chains[0].chain->id == "mcdonalds", "the good chain still loads");
    check(r.skipped.size() == 2, "both broken files are skipped");
    for (const auto& s : r.skipped) {
        if (s.file == "wendys.json")
            check(s.notice() == "Skipping Wendy's: 1 data error. Run `combobite --check-data` for details.",
                  "one-line notice names the chain: " + s.notice());
        if (s.file == "broken.json")
            check(s.notice().rfind("Skipping broken.json: ", 0) == 0, "a file that can't be read is named by file");
        check(!s.first_error.empty(), s.file + ": the first error is kept for the front end");
    }
    fs::remove_all(folder);
}

void test_nothing_to_start_with(const fs::path& project) {
    StartupReport r = start_up(project / "no_such_folder", Date{2026, 12, 7});
    check(!r.ok() && r.problem.find("Looked in") != std::string::npos && r.chains.empty(),
          "missing folder: nothing to start with, says where it looked");
    check(startup_to_json(r).at("ok") == false, "missing folder: JSON says not ok");

    const fs::path empty = temp_folder("empty");
    r = start_up(empty, Date{2026, 12, 7});
    check(!r.ok() && r.problem.find("No chain files") != std::string::npos, "no chain files: says so");

    write(empty / "broken.json", "not json");
    r = start_up(empty, Date{2026, 12, 7});
    check(!r.ok() && r.problem.find("No chain loaded") != std::string::npos && r.skipped.size() == 1,
          "every chain broken: nothing to start with");
    fs::remove_all(empty);
}

void test_old_prices(const fs::path& project) {
    // McDonald's prices were checked on this date.
    std::ifstream in(project / "data" / "chains" / "mcdonalds.json");
    const json chain = json::parse(in);
    const Date checked = *parse_date(chain.at("prices_checked").at("date").get<std::string>());
    auto days_later = [&](long long days) {
        Date d = checked;
        while (days_between(checked, d) < days) {  // step a day at a time; fine for a test
            ++d.day;
            if (!parse_date(format_date(d))) {
                d.day = 1;
                if (++d.month > 12) d.month = 1, ++d.year;
            }
        }
        return d;
    };
    const fs::path folder = project / "data" / "chains";
    StartupReport r = start_up(folder, days_later(kStalePriceDays));
    check(loaded(r, "mcdonalds")->price_age_days == kStalePriceDays && !loaded(r, "mcdonalds")->prices_stale,
          "exactly 90 days old: not stale yet");
    r = start_up(folder, days_later(kStalePriceDays + 1));
    check(loaded(r, "mcdonalds")->prices_stale, "91 days old: stale, but the chain still loads");
    check(r.ok() && r.chains.size() == 4, "stale chains still load");
}

}  // namespace

int main(int argc, char** argv) {
    if (argc != 2) {
        std::cerr << "usage: startup_tests <project folder>\n";
        return 2;
    }
    const fs::path project = argv[1];
    try {
        test_real_data(project);
        test_skipping_broken_chains(project);
        test_nothing_to_start_with(project);
        test_old_prices(project);
    } catch (const std::exception& e) {
        std::cerr << "FAIL: " << e.what() << '\n';
        return 1;
    }
    if (failures) {
        std::cerr << failures << " check(s) failed\n";
        return 1;
    }
    std::cout << "all startup checks passed\n";
    return 0;
}
