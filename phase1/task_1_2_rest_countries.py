# phase1/task_1_2_rest_countries.py

"""Phase 1, Task 1.2: Extract country metadata from REST Countries API.

Fetches country data (name, area, capital, region, population) from
the public REST Countries API v3.1. Applies retry logic with exponential
backoff for transient failures.
"""

import json
import logging
from datetime import datetime, timezone
from pathlib import Path

from constants import (
    REQUEST_TIMEOUT_SECONDS, RETRY_MAX_ATTEMPTS, RETRY_BACKOFF_FACTOR, RETRY_STATUS_CODES, REST_URL
)
from phase1.extraction_utils import (
    classify_error,
    get_with_retry,
    write_json_log,
)

logger = logging.getLogger("phase1.task_1_2")

def task_1_2_rest_countries() -> bool:
    """Fetch country metadata from REST Countries API.
    
    Queries the public REST Countries v3.1 endpoint to retrieve geographic
    and demographic data for all countries.
    
    Returns:
        bool: True if extraction succeeded, False if any error occurred.
    
    Outputs:
        - data/raw/rest_countries/rest_countries_data.json: Raw API response
        - data/raw/rest_countries/rest_countries_data_runlog.json: Execution metrics
    """
    # Start extraction and log start time
    start = datetime.now(timezone.utc)
    logger.info("Starting Task 1.2: REST Countries API extraction")

    output_dir = Path("data/raw/rest_countries")
    output_dir.mkdir(parents=True, exist_ok=True)
    out_json = output_dir / "rest_countries_data.json"
    out_log = output_dir / "rest_countries_data_runlog.json"

    try:
        # Fetch data from REST Countries API
        headers = {"User-Agent": "capstone-phase1/1.0 (contact: example@example.com)"}
        response = get_with_retry(
            REST_URL,
            headers=headers,
            timeout=REQUEST_TIMEOUT_SECONDS,
            logger=logger,
            label="REST Countries API request",
        )
        data = response.json()
        # Save data to JSON
        with out_json.open("w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        # Calculate metrics
        record_count = len(data)
        file_size_mb = round(out_json.stat().st_size / (1024*1024), 4)
        end = datetime.now(timezone.utc)
        # Write runlog JSON
        runlog = {
            "task": "phase1_task_1_2_rest_countries",
            "status": "success",
            "started_at": start.isoformat(),
            "ended_at": end.isoformat(),
            "duration_seconds": (end - start).total_seconds(),
            "file_size_mb": file_size_mb,
            "record_count": record_count
        }
        write_json_log(out_log, runlog)
        logger.info("Task 1.2 success: Records=%s  Size=%.4f MB", record_count, file_size_mb)
        return True
    except Exception as e:
        end = datetime.now(timezone.utc)
        error_type, retryable, status_code = classify_error(e)
        logger.error("REST Countries extraction failed: %s", e)
        # Write failure log
        failure_log = {
            "task": "phase1_task_1_2_rest_countries",
            "status": "failed",
            "started_at": start.isoformat(),
            "ended_at": end.isoformat(),
            "duration_seconds": (end - start).total_seconds(),
            "error": str(e),
            "error_type": error_type,
            "http_status_code": status_code,
            "is_retryable": retryable,
            "max_retries_configured": RETRY_MAX_ATTEMPTS,
            "backoff_factor": RETRY_BACKOFF_FACTOR,
            "retry_status_codes": list(RETRY_STATUS_CODES)
        }
        write_json_log(out_log, failure_log)
        return False
