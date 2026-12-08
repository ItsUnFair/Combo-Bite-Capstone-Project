if(MSVC)
    set(COMBOBITE_WARNINGS /W4 /permissive-)
else()
    set(COMBOBITE_WARNINGS -Wall -Wextra -Wpedantic)
endif()

# Shared code: the menu and target data models, the loader and the data
# checks, and the optimizer (task 3.1 onward).
add_library(combobite_core STATIC
    src/dates.cpp
    src/loader.cpp
    src/checks.cpp
    src/candidates.cpp
    src/pricing.cpp
    src/optimizer.cpp
    src/case_runner.cpp
    src/speed_check.cpp
    src/startup.cpp)
target_include_directories(combobite_core PUBLIC ${CMAKE_CURRENT_SOURCE_DIR}/include)
target_link_libraries(combobite_core PUBLIC nlohmann_json::nlohmann_json)
target_compile_definitions(combobite_core PUBLIC COMBOBITE_VERSION="${PROJECT_VERSION}")
target_compile_options(combobite_core PRIVATE ${COMBOBITE_WARNINGS})

# The engine program the Python front end runs.
add_executable(combobite-engine src/main.cpp)
target_link_libraries(combobite-engine PRIVATE combobite_core)
target_compile_options(combobite-engine PRIVATE ${COMBOBITE_WARNINGS})

# ------------------------------------------------------------------ tests ---

add_executable(engine_tests tests/test_menu_format.cpp)
target_link_libraries(engine_tests PRIVATE combobite_core)
target_compile_options(engine_tests PRIVATE ${COMBOBITE_WARNINGS})
add_test(NAME menu_format_sample
    COMMAND engine_tests ${PROJECT_SOURCE_DIR}/data/sample/sample_chain.json)
foreach(chain mcdonalds wendys burger_king taco_bell)
    add_test(NAME menu_format_${chain}
        COMMAND engine_tests ${PROJECT_SOURCE_DIR}/data/chains/${chain}.json)
endforeach()

add_executable(target_tests tests/test_target_format.cpp)
target_link_libraries(target_tests PRIVATE combobite_core)
target_compile_options(target_tests PRIVATE ${COMBOBITE_WARNINGS})
add_test(NAME target_format
    COMMAND target_tests ${PROJECT_SOURCE_DIR}/tests/target_examples.json)

# Tasks 6.3 and 6.4: one bad input per loader rule and data check.
add_executable(loader_tests tests/test_loader.cpp)
target_link_libraries(loader_tests PRIVATE combobite_core)
target_compile_options(loader_tests PRIVATE ${COMBOBITE_WARNINGS})
add_test(NAME loader_and_checks
    COMMAND loader_tests ${PROJECT_SOURCE_DIR}/data/chains)

# Task 3.1: things to order and candidate orders, including every
# hand-calculated case in tests/optimizer_cases.json.
add_executable(candidates_tests tests/test_candidates.cpp)
target_link_libraries(candidates_tests PRIVATE combobite_core)
target_compile_options(candidates_tests PRIVATE ${COMBOBITE_WARNINGS})
add_test(NAME candidates
    COMMAND candidates_tests ${PROJECT_SOURCE_DIR})

# Task 3.2: prices and calories, checked against every hand-calculated case.
add_executable(pricing_tests tests/test_pricing.cpp)
target_link_libraries(pricing_tests PRIVATE combobite_core)
target_compile_options(pricing_tests PRIVATE ${COMBOBITE_WARNINGS})
add_test(NAME pricing
    COMMAND pricing_tests ${PROJECT_SOURCE_DIR})

# Task 3.3: limits and choosing the best order, checked against every
# hand-calculated case.
add_executable(optimizer_tests tests/test_optimizer.cpp)
target_link_libraries(optimizer_tests PRIVATE combobite_core)
target_compile_options(optimizer_tests PRIVATE ${COMBOBITE_WARNINGS})
add_test(NAME optimizer
    COMMAND optimizer_tests ${PROJECT_SOURCE_DIR})

# Task 8.2: the optimizer test runner. The unit tests check the report
# (stale cases, price changes, failures), and `optimizer_cases` runs the
# real command on every hand-calculated case, exactly as
# `combobite --test-optimizer` does.
add_executable(case_runner_tests tests/test_case_runner.cpp)
target_link_libraries(case_runner_tests PRIVATE combobite_core)
target_compile_options(case_runner_tests PRIVATE ${COMBOBITE_WARNINGS})
add_test(NAME case_runner
    COMMAND case_runner_tests ${PROJECT_SOURCE_DIR})
add_test(NAME optimizer_cases
    COMMAND combobite-engine test-optimizer
    WORKING_DIRECTORY ${PROJECT_SOURCE_DIR})

# Task 3.4: the fast and plain searches give the same answers, and the fast
# one stays within its time limits (tests/speed_targets.json).
add_test(NAME speed_check
    COMMAND combobite-engine speed-check --plain-limit 100000
    WORKING_DIRECTORY ${PROJECT_SOURCE_DIR})

# Task 7.1: loading and checking every chain at startup.
add_executable(startup_tests tests/test_startup.cpp)
target_link_libraries(startup_tests PRIVATE combobite_core)
target_compile_options(startup_tests PRIVATE ${COMBOBITE_WARNINGS})
add_test(NAME startup
    COMMAND startup_tests ${PROJECT_SOURCE_DIR})
