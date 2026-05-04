"""
Phase 1 error-handling test suite.

Tests retry logic, error classification, and task-level failure behaviour
using mocks — no network access required.

Run:  python -m pytest phase1/test_error_handling.py -v
  or: python -m unittest phase1.test_error_handling -v
"""

from __future__ import annotations

import json
import logging
import unittest
from pathlib import Path
from unittest.mock import MagicMock, Mock, patch

import requests
from requests.exceptions import ConnectionError as RequestsConnectionError
from requests.exceptions import HTTPError, Timeout

from extraction_utils import (
    RETRY_MAX_ATTEMPTS,
    classify_error,
    get_with_retry,
    retry_callable,
)

logger = logging.getLogger("phase1.test")

TOTAL_ATTEMPTS = RETRY_MAX_ATTEMPTS + 1  # initial + retries


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _make_response(status_code: int = 200, body: str = "ok") -> requests.Response:
    resp = requests.Response()
    resp.status_code = status_code
    resp._content = body.encode()
    return resp


def _make_http_error(status_code: int) -> HTTPError:
    resp = _make_response(status_code)
    return HTTPError(response=resp)


def _mock_get_response(status_code: int = 200) -> MagicMock:
    """Return a MagicMock that behaves like a Response from session.get().
    If status_code >= 400 then .raise_for_status() raises HTTPError."""
    m = MagicMock()
    m.status_code = status_code
    if status_code >= 400:
        m.raise_for_status.side_effect = _make_http_error(status_code)
    else:
        m.raise_for_status.return_value = None
    return m


# ===================================================================
# 1. classify_error
# ===================================================================
class TestClassifyError(unittest.TestCase):

    def test_timeout(self):
        t, retryable, status = classify_error(Timeout("read timed out"))
        self.assertEqual(t, "timeout")
        self.assertTrue(retryable)
        self.assertIsNone(status)

    def test_connection_error(self):
        t, retryable, _ = classify_error(RequestsConnectionError("refused"))
        self.assertEqual(t, "connection_error")
        self.assertTrue(retryable)

    def test_http_500_retryable(self):
        t, retryable, status = classify_error(_make_http_error(500))
        self.assertEqual(t, "http_error")
        self.assertTrue(retryable)
        self.assertEqual(status, 500)

    def test_http_502_retryable(self):
        _, retryable, status = classify_error(_make_http_error(502))
        self.assertTrue(retryable)
        self.assertEqual(status, 502)

    def test_http_429_retryable(self):
        _, retryable, status = classify_error(_make_http_error(429))
        self.assertTrue(retryable)
        self.assertEqual(status, 429)

    def test_http_404_not_retryable(self):
        t, retryable, status = classify_error(_make_http_error(404))
        self.assertEqual(t, "http_error")
        self.assertFalse(retryable)
        self.assertEqual(status, 404)

    def test_http_403_not_retryable(self):
        _, retryable, status = classify_error(_make_http_error(403))
        self.assertFalse(retryable)
        self.assertEqual(status, 403)

    def test_generic_timeout_heuristic(self):
        t, retryable, _ = classify_error(RuntimeError("operation timed out"))
        self.assertEqual(t, "timeout")
        self.assertTrue(retryable)

    def test_generic_connection_heuristic(self):
        t, retryable, _ = classify_error(OSError("Connection reset by peer"))
        self.assertEqual(t, "connection_error")
        self.assertTrue(retryable)

    def test_unknown_error(self):
        t, retryable, status = classify_error(ValueError("bad data"))
        self.assertEqual(t, "ValueError")
        self.assertFalse(retryable)
        self.assertIsNone(status)


# ===================================================================
# 2. get_with_retry
# ===================================================================
class TestGetWithRetry(unittest.TestCase):

    @patch("phase1.extraction_utils.time.sleep")
    def test_success_on_first_try(self, mock_sleep):
        with patch("phase1.extraction_utils.requests.Session") as MockSess:
            sess = MockSess.return_value.__enter__.return_value
            sess.get.return_value = _mock_get_response(200)

            resp = get_with_retry("https://x.com", logger=logger, label="t")
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(sess.get.call_count, 1)
            mock_sleep.assert_not_called()

    @patch("phase1.extraction_utils.time.sleep")
    def test_timeout_then_success(self, mock_sleep):
        with patch("phase1.extraction_utils.requests.Session") as MockSess:
            sess = MockSess.return_value.__enter__.return_value
            sess.get.side_effect = [
                Timeout("read timed out"),
                _mock_get_response(200),
            ]
            resp = get_with_retry("https://x.com", logger=logger, label="t")
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(sess.get.call_count, 2)
            mock_sleep.assert_called_once()

    @patch("phase1.extraction_utils.time.sleep")
    def test_timeout_exhausts_all_attempts(self, mock_sleep):
        with patch("phase1.extraction_utils.requests.Session") as MockSess:
            sess = MockSess.return_value.__enter__.return_value
            sess.get.side_effect = Timeout("timeout")

            with self.assertRaises(Timeout):
                get_with_retry("https://x.com", logger=logger, label="t")
            self.assertEqual(sess.get.call_count, TOTAL_ATTEMPTS)

    @patch("phase1.extraction_utils.time.sleep")
    def test_connection_error_retries(self, mock_sleep):
        with patch("phase1.extraction_utils.requests.Session") as MockSess:
            sess = MockSess.return_value.__enter__.return_value
            sess.get.side_effect = [
                RequestsConnectionError("refused"),
                RequestsConnectionError("refused"),
                _mock_get_response(200),
            ]
            resp = get_with_retry("https://x.com", logger=logger, label="t")
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(sess.get.call_count, 3)

    @patch("phase1.extraction_utils.time.sleep")
    def test_http_500_retries_then_succeeds(self, mock_sleep):
        with patch("phase1.extraction_utils.requests.Session") as MockSess:
            sess = MockSess.return_value.__enter__.return_value
            sess.get.side_effect = [
                _mock_get_response(500),
                _mock_get_response(200),
            ]
            resp = get_with_retry("https://x.com", logger=logger, label="t")
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(sess.get.call_count, 2)

    @patch("phase1.extraction_utils.time.sleep")
    def test_http_404_fails_immediately(self, mock_sleep):
        """Non-retryable HTTP error should NOT retry."""
        with patch("phase1.extraction_utils.requests.Session") as MockSess:
            sess = MockSess.return_value.__enter__.return_value
            sess.get.return_value = _mock_get_response(404)

            with self.assertRaises(HTTPError):
                get_with_retry("https://x.com", logger=logger, label="t")
            self.assertEqual(sess.get.call_count, 1)
            mock_sleep.assert_not_called()

    @patch("phase1.extraction_utils.time.sleep")
    def test_http_403_fails_immediately(self, mock_sleep):
        with patch("phase1.extraction_utils.requests.Session") as MockSess:
            sess = MockSess.return_value.__enter__.return_value
            sess.get.return_value = _mock_get_response(403)

            with self.assertRaises(HTTPError):
                get_with_retry("https://x.com", logger=logger, label="t")
            self.assertEqual(sess.get.call_count, 1)


# ===================================================================
# 3. retry_callable (used by World Bank)
# ===================================================================
class TestRetryCallable(unittest.TestCase):

    @patch("phase1.extraction_utils.time.sleep")
    def test_success_first_try(self, mock_sleep):
        op = Mock(return_value="data")
        result = retry_callable(op, logger=logger, label="test")
        self.assertEqual(result, "data")
        self.assertEqual(op.call_count, 1)
        mock_sleep.assert_not_called()

    @patch("phase1.extraction_utils.time.sleep")
    def test_fail_then_succeed(self, mock_sleep):
        op = Mock(side_effect=[RuntimeError("fail"), "data"])
        result = retry_callable(op, logger=logger, label="test")
        self.assertEqual(result, "data")
        self.assertEqual(op.call_count, 2)

    @patch("phase1.extraction_utils.time.sleep")
    def test_all_attempts_exhausted(self, mock_sleep):
        op = Mock(side_effect=RuntimeError("always fails"))
        with self.assertRaises(RuntimeError) as ctx:
            retry_callable(op, logger=logger, label="test_op")
        self.assertIn("test_op failed after", str(ctx.exception))
        self.assertEqual(op.call_count, TOTAL_ATTEMPTS)

    @patch("phase1.extraction_utils.time.sleep")
    def test_timeout_per_attempt_exhausts_retries(self, mock_sleep):
        """Operation that hangs should be killed by attempt timeout."""
        import threading

        blocker = threading.Event()

        def slow_op():
            blocker.wait(5)  # truly blocks, unaffected by mock
            return "never"

        with self.assertRaises(RuntimeError) as ctx:
            retry_callable(
                slow_op,
                logger=logger,
                label="slow_op",
                attempt_timeout_seconds=0.3,
            )
        self.assertIn("slow_op failed after", str(ctx.exception))
        blocker.set()  # unblock leftover threads

    @patch("phase1.extraction_utils.time.sleep")
    def test_timeout_then_success(self, mock_sleep):
        """First attempt times out, second succeeds immediately."""
        import threading

        blocker = threading.Event()
        call_count = {"n": 0}

        def sometimes_slow():
            call_count["n"] += 1
            if call_count["n"] == 1:
                blocker.wait(5)  # first call truly blocks
            return "success"

        result = retry_callable(
            sometimes_slow,
            logger=logger,
            label="flaky_op",
            attempt_timeout_seconds=0.3,
        )
        self.assertEqual(result, "success")
        blocker.set()  # unblock leftover thread

    @patch("phase1.extraction_utils.time.sleep")
    def test_backoff_increases(self, mock_sleep):
        op = Mock(side_effect=[RuntimeError("1"), RuntimeError("2"), "ok"])
        retry_callable(op, logger=logger, label="test")

        delays = [call.args[0] for call in mock_sleep.call_args_list]
        self.assertEqual(len(delays), 2)
        self.assertGreater(delays[1], delays[0])


# ===================================================================
# 4. Task-level: task_1_2_rest_countries
# ===================================================================
class TestTask12RestCountries(unittest.TestCase):

    @patch("phase1.extraction_utils.time.sleep")
    @patch("phase1.extraction_utils.requests.Session")
    def test_returns_false_on_timeout(self, MockSession, mock_sleep):
        sess = MockSession.return_value.__enter__.return_value
        sess.get.side_effect = Timeout("read timed out")

        from phase1.task_1_2_rest_countries import task_1_2_rest_countries

        result = task_1_2_rest_countries()
        self.assertFalse(result)

        log_path = Path("data/raw/rest_countries/rest_countries_data_runlog.json")
        if log_path.exists():
            with log_path.open() as f:
                runlog = json.load(f)
            self.assertEqual(runlog["status"], "failed")
            self.assertEqual(runlog["error_type"], "timeout")
            self.assertTrue(runlog["is_retryable"])

    @patch("phase1.extraction_utils.time.sleep")
    @patch("phase1.extraction_utils.requests.Session")
    def test_returns_false_on_connection_error(self, MockSession, mock_sleep):
        sess = MockSession.return_value.__enter__.return_value
        sess.get.side_effect = RequestsConnectionError("refused")

        from phase1.task_1_2_rest_countries import task_1_2_rest_countries

        result = task_1_2_rest_countries()
        self.assertFalse(result)

    @patch("phase1.extraction_utils.time.sleep")
    @patch("phase1.extraction_utils.requests.Session")
    def test_returns_true_on_success(self, MockSession, mock_sleep):
        sess = MockSession.return_value.__enter__.return_value
        good = _mock_get_response(200)
        good.json.return_value = [{"name": {"common": "Test"}, "area": 100}]
        sess.get.return_value = good

        from phase1.task_1_2_rest_countries import task_1_2_rest_countries

        result = task_1_2_rest_countries()
        self.assertTrue(result)

        log_path = Path("data/raw/rest_countries/rest_countries_data_runlog.json")
        if log_path.exists():
            with log_path.open() as f:
                runlog = json.load(f)
            self.assertEqual(runlog["status"], "success")


# ===================================================================
# 5. Task-level: task_1_3_hdi
# ===================================================================
class TestTask13Hdi(unittest.TestCase):

    @patch("phase1.extraction_utils.time.sleep")
    @patch("phase1.extraction_utils.requests.Session")
    def test_returns_false_on_timeout(self, MockSession, mock_sleep):
        sess = MockSession.return_value.__enter__.return_value
        sess.get.side_effect = Timeout("read timed out")

        from phase1.task_1_3_hdi import task_1_3_hdi

        result = task_1_3_hdi()
        self.assertFalse(result)

        log_path = Path("data/raw/hdi/hdi_download_runlog.json")
        if log_path.exists():
            with log_path.open() as f:
                runlog = json.load(f)
            self.assertEqual(runlog["status"], "failed")
            self.assertEqual(runlog["error_type"], "timeout")


# ===================================================================
# 6. Task-level: task_1_1_world_bank
# ===================================================================
class TestTask11WorldBank(unittest.TestCase):

    @patch("phase1.extraction_utils.time.sleep")
    @patch("phase1.task_1_1_world_bank.wb.data.DataFrame")
    def test_returns_false_on_persistent_failure(self, mock_wb, mock_sleep):
        mock_wb.side_effect = RuntimeError("API unavailable")

        from phase1.task_1_1_world_bank import task_1_1_world_bank

        result = task_1_1_world_bank()
        self.assertFalse(result)

        log_path = Path("data/raw/world_bank/world_bank_data_runlog.json")
        if log_path.exists():
            with log_path.open() as f:
                runlog = json.load(f)
            self.assertEqual(runlog["status"], "failed")


if __name__ == "__main__":
    unittest.main()
