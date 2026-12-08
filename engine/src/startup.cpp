// Loading and checking every chain at startup (task 7.1). See startup.hpp.
#include "combobite/startup.hpp"

#include "combobite/checks.hpp"  // kStalePriceDays

namespace combobite {

std::string StartupReport::Skipped::notice() const {
    const std::string who = chain_name.empty() ? file : chain_name;
    return "Skipping " + who + ": " + (errors == 1 ? "1 data error" : std::to_string(errors) + " data errors") +
           ". Run `combobite --check-data` for details.";
}

StartupReport start_up(const std::filesystem::path& data_folder, const Date& today) {
    StartupReport report;
    report.data = load_data_folder(data_folder, today);
    if (!report.data.fatal.empty()) {
        report.problem = report.data.fatal;
        return report;
    }

    for (const ChainReport& file : report.data.files) {
        if (!file.loaded()) {
            StartupReport::Skipped skipped;
            skipped.file = file.file;
            skipped.chain_name = file.chain_name;
            skipped.errors = file.count(Severity::Error);
            for (const Issue& issue : file.issues)
                if (issue.severity == Severity::Error) {
                    skipped.first_error = issue.entry + ": " + issue.message;
                    break;
                }
            report.skipped.push_back(std::move(skipped));
            continue;
        }

        StartupReport::Loaded loaded;
        loaded.chain = &*file.chain;
        loaded.file = file.file;
        for (const Issue& issue : file.issues)
            if (issue.severity == Severity::Warning) loaded.warnings.push_back(issue);
        if (const auto checked = parse_date(loaded.chain->prices_checked.date)) {
            loaded.price_age_days = days_between(*checked, today);
            loaded.prices_stale = *loaded.price_age_days > kStalePriceDays;
        }
        for (const Item& item : loaded.chain->items)
            for (const SizeOption& size : item.sizes)
                if (!size.calories)
                    loaded.no_calorie_data.push_back(item.sizes.size() == 1 ? item.name
                                                                             : item.name + " (" + size.size + ")");
        report.chains.push_back(std::move(loaded));
    }

    if (report.chains.empty()) {
        std::error_code ec;
        report.problem = "No chain loaded: every chain file in " +
                         std::filesystem::absolute(data_folder, ec).string() +
                         " has errors. Run `combobite --check-data` for details.";
    }
    return report;
}

nlohmann::json startup_to_json(const StartupReport& report) {
    using nlohmann::json;
    std::error_code ec;
    json j = {{"ok", report.ok()},
              {"folder", std::filesystem::absolute(report.data.folder, ec).string()},
              {"problem", report.ok() ? json(nullptr) : json(report.problem)}};

    json chains = json::array();
    for (const auto& loaded : report.chains) {
        const Chain& c = *loaded.chain;
        json items = json::array();
        for (const Item& item : c.items) {
            json sizes = json::array();
            for (const SizeOption& s : item.sizes) sizes.push_back(s.size);
            items.push_back({{"id", item.id}, {"name", item.name}, {"category", item.category}, {"sizes", sizes}});
        }
        auto names = [](const auto& list) {
            json out = json::array();
            for (const auto& x : list) out.push_back({{"id", x.id}, {"name", x.name}});
            return out;
        };
        json warnings = json::array();
        for (const Issue& w : loaded.warnings) warnings.push_back({{"entry", w.entry}, {"message", w.message}});
        chains.push_back({{"id", c.id},
                          {"name", c.name},
                          {"file", loaded.file},
                          {"aliases", c.aliases},
                          {"categories", c.categories},
                          {"items", items},
                          {"combos", names(c.combos)},
                          {"bundles", names(c.bundles)},
                          {"add_ons", names(c.add_ons)},
                          {"prices_checked", {{"date", c.prices_checked.date}, {"store", c.prices_checked.store}}},
                          {"price_age_days", loaded.price_age_days ? json(*loaded.price_age_days) : json(nullptr)},
                          {"prices_stale", loaded.prices_stale},
                          {"no_calorie_data", loaded.no_calorie_data},
                          {"warnings", warnings}});
    }
    j["chains"] = chains;

    json skipped = json::array();
    for (const auto& s : report.skipped)
        skipped.push_back({{"file", s.file},
                           {"chain_name", s.chain_name},
                           {"errors", s.errors},
                           {"first_error", s.first_error},
                           {"notice", s.notice()}});
    j["skipped"] = skipped;
    return j;
}

}  // namespace combobite
