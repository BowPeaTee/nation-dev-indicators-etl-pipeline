# phase1/task_1_1_world_bank.py

import logging
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import wbgapi as wb

from constants import (
    COUNTRIES_ISO3, YEAR_START, YEAR_END, WORLD_BANK_ATTEMPT_TIMEOUT_SECONDS,
    RETRY_MAX_ATTEMPTS, INDICATORS_DB16, GDP_INDICATORS_DB2
)
from phase1.extraction_utils import (
    classify_error,
    retry_callable,
    write_json_log,
)

logger = logging.getLogger("phase1.task_1_1")

# -----------------------
# Extraction Function
# -----------------------


def _fetch_world_bank_dataframe(indicators: list[str], db: int, label: str) -> pd.DataFrame:
    """Fetch a World Bank dataframe with retry + exponential backoff."""
    return retry_callable(
        lambda: wb.data.DataFrame(
            indicators,
            COUNTRIES_ISO3,
            time=range(YEAR_START, YEAR_END),
            columns="series",
            db=db,
        ),
        logger=logger,
        label=label,
        attempt_timeout_seconds=WORLD_BANK_ATTEMPT_TIMEOUT_SECONDS,
    )

def task_1_1_world_bank() -> bool:
    """Extract World Bank Health/Population/GDP indicators.
    
    Fetches indicators from two World Bank API databases using wbgapi:
    - db=16: Health, Nutrition, and Population indicators
    - db=2: GDP indicators
    
    Applies exponential backoff retry logic to handle transient API failures.
    
    Returns:
        bool: True if extraction succeeded, False if any error occurred.
    
    Outputs:
        - data/raw/world_bank/world_bank_data.csv: Merged indicator data
        - data/raw/world_bank/world_bank_data_runlog.json: Execution metrics
    """

    start = datetime.now(timezone.utc)
    logger.info("Starting Task 1.1: World Bank Indicators extraction")

    try:
        # Fetch most recent 15 years of data for selected indicators and countries
        # 1. Fetch non-GDP indicators from db=16
        logger.info("Fetching indicators from World Bank db=16...")
        df_db16 = _fetch_world_bank_dataframe(
            indicators=list(INDICATORS_DB16.keys()),
            db=16,
            label="db=16 indicators",
        )
        df_db16 = df_db16.rename(columns=INDICATORS_DB16)
        df_db16 = df_db16.reset_index().rename(columns={"economy": "country", "time": "year"})

        # 2. Fetch GDP indicators from db=2
        logger.info("Fetching gdp indicators...")
        df_gdp = _fetch_world_bank_dataframe(
            indicators=list(GDP_INDICATORS_DB2.keys()),
            db=2,
            label="db=2 GDP indicators",
        )
        df_gdp = df_gdp.rename(columns=GDP_INDICATORS_DB2)
        df_gdp = df_gdp.reset_index().rename(columns={"economy": "country", "time": "year"})

        # 3. Merge on Country and Year
        df = pd.merge(df_db16, df_gdp, on=["country", "year"], how="outer")

        # Prepare output paths
        output_dir = Path("data/raw/world_bank")
        output_dir.mkdir(parents=True, exist_ok=True)

        out_csv = output_dir / "world_bank_data.csv"
        out_log = output_dir / "world_bank_data_runlog.json"


        df.to_csv(out_csv, index=False)
        # Calculate metrics
        record_count = len(df)
        file_size_mb = round(out_csv.stat().st_size / (1024*1024), 4)

        end = datetime.now(timezone.utc)
        # Write runlog JSON
        runlog = {
            "task": "phase1_task_1_1_world_bank",
            "status": "success",
            "started_at": start.isoformat(),
            "ended_at": end.isoformat(),
            "duration_seconds": (end - start).total_seconds(),
            "file_size_mb": file_size_mb,
            "record_count": record_count
        }

        write_json_log(out_log, runlog)

        # Verify all expected indicator columns are present
        all_indicators = list(INDICATORS_DB16.values()) + list(GDP_INDICATORS_DB2.values())
        missing_columns = [col for col in all_indicators if col not in df.columns]
        if missing_columns:
            for col in missing_columns:
                logger.warning("Expected indicator column not found: %s", col)

        logger.info("Task 1.1 success: Rows=%s  Size=%.4f MB", record_count, file_size_mb)
        return True

    except Exception as e:
        end = datetime.now(timezone.utc)
        error_type, retryable, _ = classify_error(e)
        logger.error("World Bank extraction failed: %s", e)
        # Write failure log
        failure_log = {
            "task": "phase1_task_1_1_world_bank",
            "status": "failed",
            "started_at": start.isoformat(),
            "ended_at": end.isoformat(),
            "duration_seconds": (end - start).total_seconds(),
            "error": str(e),
            "error_type": error_type,
            "is_retryable": retryable,
            "max_retries_configured": RETRY_MAX_ATTEMPTS,
            "backoff_strategy": "exponential",
            "attempt_timeout_seconds": WORLD_BANK_ATTEMPT_TIMEOUT_SECONDS
        }

        write_json_log(Path("data/raw/world_bank/world_bank_data_runlog.json"), failure_log)

        return False