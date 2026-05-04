from __future__ import annotations

import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError
from pathlib import Path

import requests
from requests.exceptions import ConnectionError as RequestsConnectionError
from requests.exceptions import HTTPError, RequestException, Timeout

from constants import RETRY_MAX_ATTEMPTS, RETRY_BACKOFF_FACTOR, RETRY_STATUS_CODES

def _get_backoff_delay(attempt: int) -> float:
    """Return exponential backoff delay for a 1-based attempt counter."""
    return RETRY_BACKOFF_FACTOR * (2 ** (attempt - 1))


def get_with_retry(
    url: str,
    *,
    headers: dict[str, str] | None = None,
    timeout: int | float = 60,
    logger: logging.Logger,
    label: str,
) -> requests.Response:
    """Perform a GET request with explicit retries for transient failures."""
    last_error: Exception | None = None

    with requests.Session() as session:
        for attempt in range(1, RETRY_MAX_ATTEMPTS + 2):
            try:
                response = session.get(url, headers=headers, timeout=timeout)
                response.raise_for_status()
                return response
            except HTTPError as exc:
                last_error = exc
                status_code = exc.response.status_code if exc.response is not None else None
                if attempt > RETRY_MAX_ATTEMPTS or status_code not in RETRY_STATUS_CODES:
                    raise
            except (Timeout, RequestsConnectionError) as exc:
                last_error = exc
                if attempt > RETRY_MAX_ATTEMPTS:
                    raise
            except RequestException as exc:
                last_error = exc
                raise

            delay_seconds = _get_backoff_delay(attempt)
            logger.warning(
                "%s failed (attempt %d/%d): %s. Retrying in %.1fs",
                label,
                attempt,
                RETRY_MAX_ATTEMPTS + 1,
                last_error,
                delay_seconds,
            )
            time.sleep(delay_seconds)

    if last_error is not None:
        raise last_error
    raise RuntimeError(f"{label} failed without a captured error")


def classify_error(exc: Exception) -> tuple[str, bool, int | None]:
    """Classify extraction errors for consistent failure logs."""
    # Typed checks for requests-based exceptions
    if isinstance(exc, Timeout):
        return "timeout", True, None
    if isinstance(exc, RequestsConnectionError):
        return "connection_error", True, None
    if isinstance(exc, HTTPError):
        status_code = exc.response.status_code if exc.response is not None else None
        retryable = status_code in RETRY_STATUS_CODES if status_code is not None else False
        return "http_error", retryable, status_code
    if isinstance(exc, RequestException):
        return "request_exception", True, None

    # Fallback heuristics for non-requests errors (e.g. wbgapi)
    name = exc.__class__.__name__.lower()
    message = str(exc).lower()
    if "timeout" in name or "timeout" in message or "timed out" in message:
        return "timeout", True, None
    if "connection" in name or "connection" in message:
        return "connection_error", True, None
    if "http" in name or "status" in message:
        return "http_error", True, None
    return exc.__class__.__name__, False, None


def retry_callable(
    operation,
    *,
    logger: logging.Logger,
    label: str,
    attempt_timeout_seconds: int | float | None = None,
):
    """Run an operation with exponential backoff retry and optional per-attempt timeout."""
    last_error: Exception | None = None

    for attempt in range(1, RETRY_MAX_ATTEMPTS + 2):
        try:
            if attempt_timeout_seconds is not None:
                executor = ThreadPoolExecutor(max_workers=1)
                future = executor.submit(operation)
                try:
                    return future.result(timeout=attempt_timeout_seconds)
                except FuturesTimeoutError:
                    future.cancel()
                    raise TimeoutError(
                        f"{label} attempt timed out after {attempt_timeout_seconds}s"
                    )
                finally:
                    executor.shutdown(wait=False, cancel_futures=True)
            else:
                return operation()
        except Exception as exc:
            last_error = exc
            if attempt > RETRY_MAX_ATTEMPTS:
                break

            sleep_seconds = _get_backoff_delay(attempt)
            logger.warning(
                "%s failed (attempt %d/%d): %s. Retrying in %.1fs",
                label,
                attempt,
                RETRY_MAX_ATTEMPTS + 1,
                exc,
                sleep_seconds,
            )
            time.sleep(sleep_seconds)

    raise RuntimeError(f"{label} failed after {RETRY_MAX_ATTEMPTS + 1} attempts") from last_error


def write_json_log(path: Path, payload: dict) -> None:
    """Persist a structured JSON run log."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as file_handle:
        json.dump(payload, file_handle, indent=2)