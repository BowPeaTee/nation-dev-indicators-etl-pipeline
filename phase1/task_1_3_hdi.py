"""Phase 1, Task 1.3: Download UNDP HDI Composite Indices CSV.

Downloads the Human Development Index time series data from the UNDP's
Human Development Report website. The data includes HDI and Gender Development
Index metrics for all countries.
"""

import csv
import logging
from datetime import datetime, timezone
from pathlib import Path

from constants import (
    REQUEST_TIMEOUT_SECONDS, RETRY_MAX_ATTEMPTS, RETRY_BACKOFF_FACTOR, RETRY_STATUS_CODES, HDI_URL
)
from phase1.extraction_utils import (
    classify_error,
    get_with_retry,
    write_json_log,
)

logger = logging.getLogger("phase1.task_1_3")

def task_1_3_hdi() -> bool:
    """Download UNDP HDI Composite Indices CSV.
    
    Downloads the complete time series of Human Development Index and
    Gender Development Index data from the UNDP for all countries and years.
    Handles both UTF-8 and Latin1 encodings for compatibility.
    
    Returns:
        bool: True if download succeeded, False if any error occurred.
    
    Outputs:
        - data/raw/hdi/HDR25_Composite_indices_complete_time_series.csv: Raw HDI data
        - data/raw/hdi/hdi_download_runlog.json: Execution metrics
    """
    # Start extraction and log start time
    output_dir = Path("data/raw/hdi")
    output_dir.mkdir(parents=True, exist_ok=True)
    out_csv = output_dir / "HDR25_Composite_indices_complete_time_series.csv"
    out_runlog = output_dir / "hdi_download_runlog.json"
    start = datetime.now(timezone.utc)
    logger.info("Starting Task 1.3: UNDP HDI extraction")
    try:
        # Download the HDI CSV file
        headers = {"User-Agent": "capstone-phase1/1.0"}
        response = get_with_retry(
            HDI_URL,
            headers=headers,
            timeout=REQUEST_TIMEOUT_SECONDS,
            logger=logger,
            label="UNDP HDI download",
        )
        with out_csv.open("wb") as f:
            f.write(response.content)
        # Try reading with utf-8-sig, fallback to latin1 if needed
        try:
            with out_csv.open("r", encoding="utf-8-sig") as f:
                reader = csv.reader(f)
                row_count = sum(1 for _ in reader) - 1  # Exclude header
        except UnicodeDecodeError:
            with out_csv.open("r", encoding="latin1") as f:
                reader = csv.reader(f)
                row_count = sum(1 for _ in reader) - 1  # Exclude header
        # Calculate metrics
        file_size_mb = round(out_csv.stat().st_size / (1024*1024), 4)
        end = datetime.now(timezone.utc)
        # Write runlog JSON
        runlog = {
            "task": "phase1_task_1_3_hdi",
            "status": "success",
            "started_at": start.isoformat(),
            "ended_at": end.isoformat(),
            "duration_seconds": (end - start).total_seconds(),
            "file_size_mb": file_size_mb,
            "record_count": row_count
        }
        write_json_log(out_runlog, runlog)
        logger.info("Task 1.3 success: Records=%s  Size=%.4f MB", row_count, file_size_mb)
        return True
    except Exception as e:
        end = datetime.now(timezone.utc)
        error_type, retryable, status_code = classify_error(e)
        logger.error("HDI extraction failed: %s", e)
        # Write failure log
        failure_log = {
            "task": "phase1_task_1_3_hdi",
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
        write_json_log(out_runlog, failure_log)
        return False
