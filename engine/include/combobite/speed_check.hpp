// The speed check (task 3.4).
//
// Runs each request two ways: the fast search (the one customers get) and
// the plain search with no shortcuts (OptimizeOptions::prune = false). It
// reports how long each took and how many orders it looked at, and checks
// they give the same answer wherever the plain search finishes. The plain
// search is stopped after a set number of orders, since on big requests it
// can run for hours.
//
// Requests come from tests/optimizer_cases.json (the hand-calculated cases)
// and tests/speed_targets.json (big requests with no hand answer, each with
// a time limit for the fast search).
#pragma once

#include <filesystem>
#include <map>
#include <ostream>
#include <string>
#include <vector>

#include "combobite/dates.hpp"
#include "combobite/menu.hpp"
#include "combobite/target.hpp"

namespace combobite {

struct SpeedRow {
    std::string id;
    std::string problem;        // set when the request couldn't be run (unknown chain, bad add-on)
    double fast_seconds = 0;
    long long fast_orders = 0;  // partial orders looked at
    double plain_seconds = 0;
    long long plain_orders = 0;
    bool plain_gave_up = false;
    bool same_answer = true;    // only meaningful when the plain search finished
    std::string fast_answer;    // e.g. "$17.39, 3,220 cal" or "no valid order"
    std::string plain_answer;
    double max_seconds = 0;     // 0 = no limit for the fast search
    bool too_slow() const { return max_seconds > 0 && fast_seconds > max_seconds; }
};

struct SpeedReport {
    std::vector<SpeedRow> rows;
    long long plain_limit = 0;
    int differences() const;
    int too_slow() const;
    int problems() const;
    // 1 if the two searches ever disagree, the fast search is ever over its
    // time limit, or a request couldn't be run; otherwise 0.
    int exit_code() const { return differences() + too_slow() + problems() > 0 ? 1 : 0; }
};

// One request: the target, its id, and a time limit for the fast search.
struct SpeedRequest {
    std::string id;
    Target target;
    double max_seconds = 0;
};

// Runs every request both ways. `plain_limit` is the most partial orders the
// plain search may look at before giving up (0 = no limit).
SpeedReport run_speed_check(const std::vector<SpeedRequest>& requests, const std::map<std::string, Chain>& chains,
                            long long plain_limit);

// Reads requests from a case file ("cases", each with "id" and "target") or
// a speed target file ("targets", plus an optional "max_seconds" for all of
// them), and loads the chains in its "data_folders" (relative to
// `project`) into `chains`. Throws std::runtime_error if it can't.
std::vector<SpeedRequest> load_speed_requests(const std::filesystem::path& file, const std::filesystem::path& project,
                                              const Date& today, std::map<std::string, Chain>& chains);

void print_speed_report(std::ostream& out, const SpeedReport& report);

}  // namespace combobite
