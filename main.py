from __future__ import annotations
import sys
import logging

# Configure logging once for the entire application
logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] %(levelname)s - %(message)s"
)
logging.getLogger("great_expectations").setLevel(logging.WARNING)

from phase1.task_1_1_world_bank import task_1_1_world_bank
from phase1.task_1_2_rest_countries import task_1_2_rest_countries
from phase1.task_1_3_hdi import task_1_3_hdi
from phase2.transform import transform_data
from phase3.load import load_into_duckdb
from phase3.test import run_analysis_showcase

logger = logging.getLogger(__name__)


def run_phase_1() -> bool:
    logger.info("=== Phase 1: Extraction ===")
    # Available tasks in order

    TASKS = {
        "1.1": ("World Bank indicators", task_1_1_world_bank),
        "1.2": ("REST Countries", task_1_2_rest_countries),
        "1.3": ("UNDP HDI", task_1_3_hdi)
    }

    # Execute all tasks in order
    for key in TASKS:
        name, func = TASKS[key]
        logger.info("-> Task %s: %s", key, name)
        ok = func()
        if not ok:
            logger.error("Task %s failed. Stopping Phase 1.", key)
            return False

    logger.info("Phase 1 completed.")
    return True


def run_phase_2() -> bool:
    logger.info("=== Phase 2: Transform ===")
    ok = transform_data()
    if not ok:
        logger.error("Phase 2 failed.")
        return False
    logger.info("Phase 2 completed.")
    return True


def run_phase_3() -> bool:
    logger.info("=== Phase 3: Load ===")
    ok = load_into_duckdb()
    if not ok:
        logger.error("Phase 3 failed.")
        return False
    
    query_ok = input("\nPhase 3 load succeeded. Do you want to run the test script for db queries? (y/n): ").strip().lower() == 'y'
    if query_ok:
        logger.info("=== Phase 3: Sample Querying ===")
        showcase_success = run_analysis_showcase()

        if not showcase_success:
            logger.warning("Phase 3 load succeeded, but database querying failed.")

    logger.info("Phase 3 completed.")
    return True



def print_custom_help() -> None:
    print("""
    Usage: python main.py --phases 1 [2 3] | all

    Choose phases to run. Examples:
        python main.py --phases 1
        python main.py --phases 1 2
        python main.py --phases all
    """)

def main(argv: list[str] | None = None) -> int:
    if argv is None:
        argv = sys.argv[1:]
    # Custom help for -h/--help or no args
    if not argv or argv[0] in ("-h", "--help"):
        print_custom_help()
        return 0
    # Only accept --phases as the first argument
    if argv[0] != "--phases" or len(argv) < 2:
        print_custom_help()
        return 1
    phases = argv[1:]
    if phases == ["all"]:
        phases = ["1", "2", "3"]
    valid_phases = {"1", "2", "3"}
    for ph in phases:
        if ph not in valid_phases:
            logger.error("Unknown phase '%s'. Valid options: 1, 2, 3, or all", ph)
            return 1
    for ph in phases:
        if ph == "1":
            if not run_phase_1():
                logger.error("Stopping pipeline after Phase 1 failure.")
                return 1
        elif ph == "2":
            if not run_phase_2():
                logger.error("Stopping pipeline after Phase 2 failure.")
                return 1
        elif ph == "3":
            if not run_phase_3():
                logger.error("Stopping pipeline after Phase 3 failure.")
                return 1
    logger.info("Pipeline finished.")
    return 0

if __name__ == "__main__":
    sys.exit(main())