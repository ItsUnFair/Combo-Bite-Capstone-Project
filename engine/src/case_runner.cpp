// The optimizer test runner (task 8.2). See case_runner.hpp.
#include "combobite/case_runner.hpp"

#include <algorithm>
#include <fstream>
#include <optional>
#include <sstream>
#include <stdexcept>

#include "combobite/checks.hpp"  // format_money
#include "combobite/loader.hpp"
#include "combobite/optimizer.hpp"

namespace combobite {

using nlohmann::json;

namespace {

constexpr std::size_t kColumn = 35;  // two columns plus " | " and the indent fit in 80

// ------------------------------------------------------------ text layout --

// Splits text into lines of at most `width`, breaking between words.
std::vector<std::string> wrap(const std::string& text, std::size_t width) {
    std::vector<std::string> lines;
    std::istringstream words(text);
    std::string word, line;
    while (words >> word) {
        while (word.size() > width) {  // a single very long word
            if (!line.empty()) lines.push_back(line), line.clear();
            lines.push_back(word.substr(0, width));
            word = word.substr(width);
        }
        if (line.empty()) line = word;
        else if (line.size() + 1 + word.size() <= width) line += " " + word;
        else lines.push_back(line), line = word;
    }
    if (!line.empty()) lines.push_back(line);
    return lines;
}

// "label ......... $1.29": the amount right-aligned on the label's last line.
void add_line(std::vector<std::string>& out, const std::string& label, const std::string& amount,
              std::size_t width, std::size_t indent = 0) {
    const std::string pad(indent, ' ');
    std::vector<std::string> lines = wrap(label, width - indent);
    if (lines.empty()) lines.push_back("");
    for (std::size_t i = 0; i + 1 < lines.size(); ++i) out.push_back(pad + lines[i]);
    std::string last = pad + lines.back();
    if (!amount.empty()) {
        if (last.size() + 1 + amount.size() > width) {
            out.push_back(last);
            last.clear();
        }
        last += std::string(width - last.size() - amount.size(), ' ') + amount;
    }
    out.push_back(last);
}

std::string part_name(const Part& part) {
    if (part.size->size == "regular") return part.item->name;
    return part.size->size + " " + part.item->name;
}

std::string with_commas(long long value) {
    std::string n = std::to_string(value);
    for (int i = static_cast<int>(n.size()) - 3; i > (value < 0 ? 1 : 0); i -= 3)
        n.insert(static_cast<std::size_t>(i), ",");
    return n;
}

// --------------------------------------------------- reading a case's data --

const Item* item_by_id(const Chain& chain, const std::string& id) { return find_item(chain, id); }

bool has_category(const Chain& chain, const std::string& category) {
    return std::find(chain.categories.begin(), chain.categories.end(), category) != chain.categories.end();
}

// Why the target no longer fits the chain's data, or nullopt if it does.
std::optional<std::string> stale_target(const Chain& chain, const json& target) {
    for (const auto& w : target.at("items")) {
        const json size = w.value("size", json());
        if (w.contains("item") && !w["item"].is_null()) {
            const std::string id = w["item"];
            const Item* item = item_by_id(chain, id);
            if (!item) return "the target's item '" + id + "' isn't in " + chain.name + "'s data";
            if (size.is_string() && !find_size(*item, size.get<std::string>()))
                return "'" + id + "' no longer comes in size '" + size.get<std::string>() + "'";
        } else if (w.contains("category")) {
            const std::string category = w["category"];
            if (!has_category(chain, category))
                return "the target's category '" + category + "' isn't in " + chain.name + "'s data";
        }
        for (const auto& add_on : w.value("add_ons", json::array())) {
            const std::string id = add_on;
            if (std::none_of(chain.add_ons.begin(), chain.add_ons.end(), [&](const AddOn& a) { return a.id == id; }))
                return "the add-on '" + id + "' isn't in " + chain.name + "'s data";
        }
    }
    return std::nullopt;
}

// Turns an order written as JSON lines into a list of things from `list`.
// On failure returns nullopt with `problem` saying what no longer matches.
std::optional<std::vector<const Purchase*>> things_from_json(const Chain& chain, const PurchaseList& list,
                                                             const json& order, std::string& problem) {
    // Every thing on the menu, keyed by how it's written in JSON (without
    // add-ons, quantity 1).
    std::map<std::string, const Purchase*> by_line;
    auto key_of = [](json line) {
        line["quantity"] = 1;
        line.erase("add_ons");
        if (line.contains("contents")) {
            std::vector<std::string> parts;
            for (auto part : line["contents"]) {
                part.erase("add_ons");
                parts.push_back(part.dump());
            }
            std::sort(parts.begin(), parts.end());
            line["contents"] = parts;
        }
        return line.dump();
    };
    for (const auto& p : list.purchases) {
        const Candidate one{{&p}, {}};
        by_line[key_of(candidate_to_json(one)[0])] = &p;
    }

    std::vector<const Purchase*> things;
    for (const auto& line : order) {
        const auto found = by_line.find(key_of(line));
        if (found == by_line.end()) {
            // Say which part no longer exists, if we can tell.
            if (line.contains("item") && !item_by_id(chain, line["item"]))
                problem = "the expected order's item '" + line["item"].get<std::string>() + "' isn't in the data";
            else if (line.contains("combo") && !std::any_of(chain.combos.begin(), chain.combos.end(),
                                                            [&](const Combo& c) { return c.id == line["combo"]; }))
                problem = "the combo '" + line["combo"].get<std::string>() + "' isn't in the data";
            else if (line.contains("bundle") && !std::any_of(chain.bundles.begin(), chain.bundles.end(),
                                                             [&](const Bundle& b) { return b.id == line["bundle"]; }))
                problem = "the bundle '" + line["bundle"].get<std::string>() + "' isn't in the data";
            else
                problem = "this line of the expected order doesn't match the menu anymore (a size, upsize or "
                          "choice changed): " + line.dump();
            return std::nullopt;
        }
        const int quantity = line.value("quantity", 1);
        for (int q = 0; q < quantity; ++q) things.push_back(found->second);
    }
    return things;
}

// Does an order meet every part of the target? Empty if it does, else why not.
std::string target_problem(const Chain& chain, const Target& target, const Candidate& order,
                           const PricedOrder& priced) {
    if (static_cast<int>(order.things.size()) > kItemCap)
        return "it has " + std::to_string(order.things.size()) + " things, over the " + std::to_string(kItemCap) +
               "-item cap";
    if (!Coverage(chain, target).covers(order.things)) return "it doesn't include every wanted item";
    if (target.max_price_cents && priced.total_cents > *target.max_price_cents) return "it's over the budget";
    if (uses_calories(target) && !priced.calories_complete)
        return "it has items with no calorie data, but the target has a calorie limit";
    if (target.min_calories && priced.calories < *target.min_calories) return "it's under the calorie minimum";
    if (target.max_calories && priced.calories > *target.max_calories) return "it's over the calorie maximum";
    return "";
}

std::string kind_text(const std::string& result) {
    if (result == "no_valid_order") return "no valid order";
    if (result == "too_many_items") return "too many items";
    return "an order";
}

std::string kind_name(ResultKind kind) {
    switch (kind) {
        case ResultKind::Order: return "order";
        case ResultKind::NoValidOrder: return "no_valid_order";
        case ResultKind::TooManyItems: return "too_many_items";
    }
    return "order";
}

}  // namespace

// --------------------------------------------------------- price breakdown --

std::vector<std::string> price_breakdown(const Candidate& order, const PricedOrder& priced, std::size_t width) {
    std::vector<std::string> out;
    for (const OrderLine& line : group_order(order)) {
        const Purchase& thing = *line.thing;
        const Cents q = line.quantity;
        const std::string times = line.quantity > 1 ? std::to_string(line.quantity) + " x " : "";
        auto money = [&](Cents each) { return format_money(each * q); };

        // Add-ons go right under the item they're on.
        auto add_ons_on = [&](std::size_t part, std::size_t indent) {
            for (const auto& [p, add_on] : line.add_ons)
                if (p == static_cast<int>(part)) add_line(out, "+ " + add_on->name, money(add_on->price_cents), width, indent);
        };
        if (thing.kind == PurchaseKind::Single) {
            add_line(out, times + part_name(thing.parts.front()), money(thing.parts.front().size->price_cents), width);
            add_ons_on(0, 2);
        } else {
            const bool combo = thing.kind == PurchaseKind::Combo;
            add_line(out, times + (combo ? thing.combo->name : thing.bundle->name),
                     money(combo ? thing.combo->price_cents : thing.bundle->price_cents), width);
            if (thing.upsize) add_line(out, "made " + thing.upsize->name, money(thing.upsize->extra_cents), width, 2);
            for (std::size_t p = 0; p < thing.parts.size(); ++p) {
                const Part& part = thing.parts[p];
                add_line(out, part_name(part), part.extra_cents ? money(part.extra_cents) : "", width, 2);
                add_ons_on(p, 4);
            }
        }
    }
    out.push_back(std::string(width, '-'));
    add_line(out, "Total", format_money(priced.total_cents), width);
    add_line(out, "Calories", with_commas(priced.calories) + (priced.calories_complete ? "" : "+"), width);
    add_line(out, "One at a time", format_money(priced.separately_cents), width);
    return out;
}

std::vector<std::string> side_by_side(const std::vector<std::string>& left, const std::vector<std::string>& right,
                                      std::size_t width) {
    std::vector<std::string> out;
    for (std::size_t i = 0; i < std::max(left.size(), right.size()); ++i) {
        std::string l = i < left.size() ? left[i] : "";
        const std::string r = i < right.size() ? right[i] : "";
        if (l.size() < width) l += std::string(width - l.size(), ' ');
        std::string row = l + " | " + r;
        while (!row.empty() && row.back() == ' ') row.pop_back();
        out.push_back(row);
    }
    return out;
}

// -------------------------------------------------------------- one case ----

CaseReport run_case(const json& test_case, const std::map<std::string, Chain>& chains) {
    CaseReport report;
    report.id = test_case.value("id", "(no id)");
    report.request = test_case.value("request", "");
    auto stale = [&](const std::string& why) {
        report.outcome = CaseOutcome::Stale;
        report.reason = why;
        return report;
    };
    auto fail = [&](const std::string& why) {
        report.outcome = CaseOutcome::Failed;
        report.reason = why;
    };

    const json& expected = test_case.at("expected");
    const std::string want = expected.at("result");
    const Target target = test_case.at("target").get<Target>();
    if (!target.chain) return stale("the target doesn't name a chain");
    const auto chain_it = chains.find(*target.chain);
    if (chain_it == chains.end()) return stale("the chain '" + *target.chain + "' isn't in the data");
    const Chain& chain = chain_it->second;
    if (auto why = stale_target(chain, test_case.at("target"))) return stale(*why);

    // The expected order, priced at today's prices.
    const PurchaseList all = list_purchases(chain, false);
    std::optional<Candidate> expected_order;
    std::optional<PricedOrder> expected_priced;
    if (want == "order") {
        std::string problem;
        auto things = things_from_json(chain, all, expected.at("order"), problem);
        if (!things) return stale(problem);
        Candidate c;
        c.things = *things;
        Coverage(chain, target).covers(c.things, &c.add_ons);  // places the add-ons, if it can
        expected_priced = price_order(c);
        expected_order = std::move(c);
    }

    // The same search the customer uses.
    const OptimizeResult got = optimize(chain, target);
    const std::string got_kind = kind_name(got.kind);

    std::string got_problem;
    if (got.best) got_problem = target_problem(chain, target, got.best->order, got.best->priced);

    if (got_kind != want) {
        fail("expected " + kind_text(want) + ", the engine found " + kind_text(got_kind));
    } else if (want == "order") {
        const Cents recorded = expected.at("total_cents");
        const PricedOrder& p = got.best->priced;
        if (p.total_cents != recorded)
            fail("total " + format_money(p.total_cents) + ", expected " + format_money(recorded));
        else if (target.goal == Goal::MostCalories && p.calories != expected.at("calories").get<int>())
            fail(with_commas(p.calories) + " calories, expected " + with_commas(expected.at("calories").get<int>()));
        else if (!got_problem.empty())
            fail("the engine's order doesn't meet the target: " + got_problem);
    } else if (want == "no_valid_order" && expected.contains("nearest")) {
        // Task 3.6: the nearest alternatives, by which limit was dropped,
        // their totals, and (for a "most calories" search) their calories.
        const json& listed = expected.at("nearest");
        std::string why;
        if (listed.size() != got.nearest.size())
            why = "expected " + std::to_string(listed.size()) + " nearest alternative(s), the engine found " +
                  std::to_string(got.nearest.size());
        for (std::size_t i = 0; why.empty() && i < listed.size(); ++i) {
            const std::string dropped = listed[i].at("dropped");
            const auto alt = std::find_if(got.nearest.begin(), got.nearest.end(), [&](const NearestAlternative& a) {
                return dropped_name(a.dropped) == dropped;
            });
            if (alt == got.nearest.end()) {
                why = "no nearest alternative without the " + dropped;
                continue;
            }
            const PricedOrder& n = alt->order().priced;
            const Cents want_total = listed[i].at("total_cents");
            if (n.total_cents != want_total)
                why = "nearest without the " + dropped + ": total " + format_money(n.total_cents) + ", expected " +
                      format_money(want_total);
            else if (alt->relaxed.goal == Goal::MostCalories && listed[i].contains("calories") &&
                     n.calories != listed[i].at("calories").get<int>())
                why = "nearest without the " + dropped + ": " + with_commas(n.calories) + " calories, expected " +
                      with_commas(listed[i].at("calories").get<int>());
        }
        if (!why.empty()) {
            fail(why);
            // Show what the engine found instead.
            report.details.push_back("The engine's nearest alternatives:");
            for (const auto& a : got.nearest)
                report.details.push_back("  without the " + dropped_name(a.dropped) + ": " +
                                         format_money(a.order().priced.total_cents) + ", " +
                                         with_commas(a.order().priced.calories) + " cal");
            if (got.nearest.empty()) report.details.push_back("  (none)");
            report.details.push_back("Check the hand calculation, or the rules in docs/optimizer-rules.md.");
            return report;
        }
    }
    if (report.outcome != CaseOutcome::Failed) {
        report.outcome = CaseOutcome::Passed;
        return report;
    }

    // ---- details for a failure: side by side, then a diagnosis.
    std::vector<std::string> left{"Expected (by hand)"}, right{"Engine"};
    if (expected_order) {
        left.push_back("at today's prices:");
        for (auto& l : price_breakdown(*expected_order, *expected_priced, kColumn)) left.push_back(l);
        add_line(left, "Recorded in the case", format_money(expected.at("total_cents").get<Cents>()), kColumn);
    } else {
        left.push_back(kind_text(want));
    }
    if (got.best) {
        right.push_back("");
        for (auto& l : price_breakdown(got.best->order, got.best->priced, kColumn)) right.push_back(l);
    } else {
        right.push_back(kind_text(got_kind));
    }
    report.details = side_by_side(left, right, kColumn);
    report.details.push_back("");

    std::string diagnosis;
    if (expected_order) {
        const Cents recorded = expected.at("total_cents");
        const std::string expected_problem =
            target_problem(chain, target, *expected_order, *expected_priced);
        if (expected_priced->total_cents != recorded) {
            diagnosis = "Prices changed: the expected order costs " + format_money(expected_priced->total_cents) +
                        " at today's prices, not the " + format_money(recorded) +
                        " recorded in the case. Redo the hand calculation; the cheapest order may have changed too.";
        } else if (!expected_problem.empty()) {
            diagnosis = "The expected order doesn't meet the target (" + expected_problem +
                        "). Check the hand calculation.";
        } else if (got.best && got_problem.empty() && better(target, got.best->priced, *expected_priced)) {
            diagnosis = "The engine's order meets the target and is better than the expected one. Check the hand "
                        "calculation.";
        } else {
            diagnosis = "The expected order meets the target and the engine didn't find it or anything as good. "
                        "This looks like a bug in the optimizer.";
        }
    } else if (got.best && got_problem.empty()) {
        diagnosis = "The engine found an order that meets the target, so the case's \"" + kind_text(want) +
                    "\" looks wrong. Check the hand calculation.";
    } else {
        diagnosis = "The engine's answer doesn't match the case. Compare the target with the rules in "
                    "docs/optimizer-rules.md.";
    }
    for (auto& l : wrap(diagnosis, 2 * kColumn + 3)) report.details.push_back(l);
    return report;
}

// ------------------------------------------------------------ whole file ----

CaseFile load_case_file(const std::filesystem::path& cases_file, const std::filesystem::path& project,
                        const Date& today) {
    CaseFile file;
    std::ifstream in(cases_file);
    if (!in) throw std::runtime_error("can't open " + cases_file.string());
    try {
        file.doc = json::parse(in);
    } catch (const json::parse_error& e) {
        throw std::runtime_error(cases_file.string() + " isn't valid JSON: " + e.what());
    }
    for (const auto& folder : file.doc.value("data_folders", json::array({"data/chains"}))) {
        const DataFolderReport report = load_data_folder(project / folder.get<std::string>(), today);
        if (!report.fatal.empty()) {
            file.load_problems.push_back(report.fatal);
            continue;
        }
        for (const auto& chain_file : report.files) {
            if (chain_file.loaded()) {
                file.chains[chain_file.chain->id] = *chain_file.chain;
            } else {
                std::string why = "has errors";
                for (const auto& issue : chain_file.issues)
                    if (issue.severity == Severity::Error) {
                        why = issue.entry + ": " + issue.message;
                        break;
                    }
                file.load_problems.push_back(chain_file.file + ": " + why);
            }
        }
    }
    return file;
}

CaseRunSummary run_cases(const CaseFile& file, const std::string& only_id) {
    CaseRunSummary summary;
    bool found = only_id.empty();
    for (const auto& test_case : file.doc.at("cases")) {
        if (!only_id.empty() && test_case.value("id", "") != only_id) continue;
        found = true;
        CaseReport report;
        try {
            report = run_case(test_case, file.chains);
        } catch (const std::exception& e) {
            report.id = test_case.value("id", "(no id)");
            report.outcome = CaseOutcome::Failed;
            report.reason = std::string("the case couldn't be run: ") + e.what();
        }
        switch (report.outcome) {
            case CaseOutcome::Passed: ++summary.passed; break;
            case CaseOutcome::Failed: ++summary.failed; break;
            case CaseOutcome::Stale: ++summary.stale; break;
        }
        summary.cases.push_back(std::move(report));
    }
    if (!found) throw std::invalid_argument("no case '" + only_id + "' in the case file");
    return summary;
}

void print_case_report(std::ostream& out, const CaseRunSummary& summary) {
    for (const auto& c : summary.cases) {
        switch (c.outcome) {
            case CaseOutcome::Passed: out << "  pass   " << c.id << '\n'; break;
            case CaseOutcome::Failed:
                out << "  FAIL   " << c.id << ": " << c.reason << '\n';
                if (!c.request.empty()) out << "         (" << c.request << ")\n";
                out << '\n';
                for (const auto& line : c.details) out << (line.empty() ? "" : "     ") << line << '\n';
                out << '\n';
                break;
            case CaseOutcome::Stale: break;  // listed below
        }
    }
    if (summary.stale > 0) {
        out << "\nStale cases (they name something no longer in the menu data; rewrite them):\n";
        for (const auto& c : summary.cases)
            if (c.outcome == CaseOutcome::Stale) out << "  stale  " << c.id << ": " << c.reason << '\n';
    }
    out << '\n'
        << summary.passed << " passed, " << summary.failed << " failed";
    if (summary.stale > 0) out << ", " << summary.stale << " stale";
    out << " (" << summary.cases.size() << " case" << (summary.cases.size() == 1 ? "" : "s") << ")\n";
}

}  // namespace combobite
