// The speed check (task 3.4). See speed_check.hpp.
#include "combobite/speed_check.hpp"

#include <chrono>
#include <cstdio>
#include <fstream>
#include <stdexcept>

#include <nlohmann/json.hpp>

#include "combobite/checks.hpp"  // format_money
#include "combobite/loader.hpp"
#include "combobite/optimizer.hpp"

namespace combobite {

namespace {

std::string with_commas(long long value) {
    std::string n = std::to_string(value);
    for (int i = static_cast<int>(n.size()) - 3; i > (value < 0 ? 1 : 0); i -= 3)
        n.insert(static_cast<std::size_t>(i), ",");
    return n;
}

std::string answer_text(const OptimizeResult& r) {
    switch (r.kind) {
        case ResultKind::Order:
            return format_money(r.best->priced.total_cents) + ", " + with_commas(r.best->priced.calories) + " cal" +
                   (r.next_best ? "; next best " + format_money(r.next_best->priced.total_cents) + ", " +
                                      with_commas(r.next_best->priced.calories) + " cal"
                                : "; no next best");
        case ResultKind::NoValidOrder: return "no valid order";
        case ResultKind::TooManyItems: return "too many items";
    }
    return "";
}

// Same answer: same kind, same total, and for "most calories" the same
// calories (equal-price orders may differ in their items)...
bool same_order_value(const Target& target, const PricedOrder& a, const PricedOrder& b) {
    if (a.total_cents != b.total_cents) return false;
    return target.goal != Goal::MostCalories || a.calories == b.calories;
}

// ... and the same next-best order (task 3.5), by the same measure.
bool same_answer(const Target& target, const OptimizeResult& a, const OptimizeResult& b) {
    if (a.kind != b.kind) return false;
    if (a.kind != ResultKind::Order) return true;
    if (!same_order_value(target, a.best->priced, b.best->priced)) return false;
    if (a.next_best.has_value() != b.next_best.has_value()) return false;
    return !a.next_best || same_order_value(target, a.next_best->priced, b.next_best->priced);
}

// ... and for no valid order, the same nearest alternatives (task 3.6).
bool same_nearest(const OptimizeResult& a, const OptimizeResult& b) {
    if (a.nearest.size() != b.nearest.size()) return false;
    for (std::size_t i = 0; i < a.nearest.size(); ++i)
        if (a.nearest[i].dropped != b.nearest[i].dropped ||
            !same_order_value(a.nearest[i].relaxed, a.nearest[i].order().priced, b.nearest[i].order().priced))
            return false;
    return true;
}

std::string seconds_text(double s) {
    char text[32];
    if (s < 10) std::snprintf(text, sizeof text, "%.3fs", s);
    else std::snprintf(text, sizeof text, "%.1fs", s);
    return text;
}

std::string pad(std::string text, std::size_t width, bool right = false) {
    if (text.size() >= width) return text;
    const std::string space(width - text.size(), ' ');
    return right ? space + text : text + space;
}

}  // namespace

int SpeedReport::differences() const {
    int n = 0;
    for (const auto& r : rows)
        if (r.problem.empty() && !r.plain_gave_up && !r.same_answer) ++n;
    return n;
}

int SpeedReport::too_slow() const {
    int n = 0;
    for (const auto& r : rows)
        if (r.problem.empty() && r.too_slow()) ++n;
    return n;
}

int SpeedReport::problems() const {
    int n = 0;
    for (const auto& r : rows)
        if (!r.problem.empty()) ++n;
    return n;
}

SpeedReport run_speed_check(const std::vector<SpeedRequest>& requests, const std::map<std::string, Chain>& chains,
                            long long plain_limit) {
    using clock = std::chrono::steady_clock;
    SpeedReport report;
    report.plain_limit = plain_limit;
    for (const auto& request : requests) {
        SpeedRow row;
        row.id = request.id;
        row.max_seconds = request.max_seconds;
        const auto chain = request.target.chain ? chains.find(*request.target.chain) : chains.end();
        if (chain == chains.end()) {
            row.problem = "chain '" + request.target.chain.value_or("") + "' isn't loaded";
            report.rows.push_back(row);
            continue;
        }
        try {
            auto start = clock::now();
            const OptimizeResult fast = optimize(chain->second, request.target);
            row.fast_seconds = std::chrono::duration<double>(clock::now() - start).count();
            row.fast_orders = fast.partial_orders;
            row.fast_answer = answer_text(fast);

            OptimizeOptions plain_options;
            plain_options.prune = false;
            plain_options.max_partial_orders = plain_limit;
            start = clock::now();
            const OptimizeResult plain = optimize(chain->second, request.target, plain_options);
            row.plain_seconds = std::chrono::duration<double>(clock::now() - start).count();
            row.plain_orders = plain.partial_orders;
            row.plain_gave_up = plain.gave_up;
            row.plain_answer = answer_text(plain);
            row.same_answer = same_answer(request.target, fast, plain) && (plain.gave_up || same_nearest(fast, plain));
        } catch (const std::exception& e) {
            row.problem = e.what();
        }
        report.rows.push_back(row);
    }
    return report;
}

std::vector<SpeedRequest> load_speed_requests(const std::filesystem::path& file, const std::filesystem::path& project,
                                              const Date& today, std::map<std::string, Chain>& chains) {
    using nlohmann::json;
    std::ifstream in(file);
    if (!in) throw std::runtime_error("can't open " + file.string());
    json doc;
    try {
        doc = json::parse(in);
    } catch (const json::parse_error& e) {
        throw std::runtime_error(file.string() + " isn't valid JSON: " + e.what());
    }
    for (const auto& folder : doc.value("data_folders", json::array({"data/chains"}))) {
        const DataFolderReport data = load_data_folder(project / folder.get<std::string>(), today);
        for (const Chain* c : data.loaded_chains()) chains.emplace(c->id, *c);
    }
    const double max_seconds = doc.value("max_seconds", 0.0);
    std::vector<SpeedRequest> requests;
    const json& list = doc.contains("cases") ? doc.at("cases") : doc.at("targets");
    for (const auto& entry : list)
        requests.push_back({entry.at("id").get<std::string>(), entry.at("target").get<Target>(),
                            entry.value("max_seconds", max_seconds)});
    return requests;
}

void print_speed_report(std::ostream& out, const SpeedReport& report) {
    out << pad("", 32) << pad("fast search", 21) << "plain search (no shortcuts)\n"
        << pad("request", 32) << pad("time", 9) << pad("orders", 12) << pad("time", 9) << pad("orders", 12)
        << "same?\n";
    for (const auto& r : report.rows) {
        std::string name = r.id.size() > 31 ? r.id.substr(0, 30) + "~" : r.id;
        out << pad(name, 32);
        if (!r.problem.empty()) {
            out << "couldn't run: " << r.problem << '\n';
            continue;
        }
        out << pad(seconds_text(r.fast_seconds) + (r.too_slow() ? "!" : ""), 9)
            << pad(with_commas(r.fast_orders), 12) << pad(seconds_text(r.plain_seconds), 9);
        if (r.plain_gave_up) out << pad("gave up", 12) << "-";
        else out << pad(with_commas(r.plain_orders), 12) << (r.same_answer ? "yes" : "NO");
        out << '\n';
        if (!r.plain_gave_up && !r.same_answer)
            out << "    fast: " << r.fast_answer << "   plain: " << r.plain_answer << '\n';
        if (r.too_slow()) out << "    over the " << seconds_text(r.max_seconds) << " limit for the fast search\n";
    }

    int finished = 0;
    double fast_total = 0, slowest = 0;
    std::string slowest_id;
    for (const auto& r : report.rows) {
        if (!r.problem.empty()) continue;
        if (!r.plain_gave_up) ++finished;
        fast_total += r.fast_seconds;
        if (r.fast_seconds >= slowest) {
            slowest = r.fast_seconds;
            slowest_id = r.id;
        }
    }
    out << '\n'
        << report.rows.size() << " requests. Fast search: " << seconds_text(fast_total) << " in all, slowest "
        << slowest_id << " at " << seconds_text(slowest) << ".\n"
        << "The plain search finished " << finished << " of them";
    if (report.plain_limit > 0)
        out << " (it gives up after " << with_commas(report.plain_limit) << " orders)";
    out << "; the answers differed in " << report.differences() << ".\n";
    if (report.too_slow() > 0) out << report.too_slow() << " went over the fast search's time limit.\n";
    if (report.problems() > 0) out << report.problems() << " couldn't be run.\n";
}

}  // namespace combobite
