import sys
import unittest
from types import SimpleNamespace


def install_test_config():
    # CI has no deployment config. Install test defaults before discovery.
    sys.modules.setdefault("config", SimpleNamespace(
        BASE_URL="/",
        SITE_TITLE="NTOJ Unit Test",
        can_see_code_user=[],
        lock_user_list=[],
    ))


def main():
    install_test_config()
    loader = unittest.TestLoader()
    unit_suite = unittest.TestSuite(
        loader.discover(start_dir, pattern="test_*.py")
        for start_dir in ("tests/unit/services", "tests/unit/frontend")
    )
    return unittest.TextTestRunner().run(unit_suite)
