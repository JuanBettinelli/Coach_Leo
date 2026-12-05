import os
from unittest.mock import patch

from coach_analytics.server import intervals_credentials_available


def test_intervals_credentials_can_come_from_environment():
    with patch.dict(os.environ, {"INTERVALS_ICU_API_KEY": "configured"}, clear=True):
        assert intervals_credentials_available()


def test_missing_credentials_are_a_supported_first_run_state():
    with patch.dict(os.environ, {}, clear=True), patch("coach_analytics.server.shutil.which", return_value=None):
        assert not intervals_credentials_available()
