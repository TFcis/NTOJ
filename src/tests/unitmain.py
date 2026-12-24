import sys
import unittest
from types import SimpleNamespace


def main():
    # CI has no deployment config. Install test defaults before discovery.
    sys.modules.setdefault("config", SimpleNamespace(
        BASE_URL="/",
        SITE_TITLE="NTOJ Unit Test",
        can_see_code_user=[],
        lock_user_list=[],
    ))
    loader = unittest.TestLoader()
    unit_suite = loader.discover("tests/unit/services", pattern="test_*.py")
    return unittest.TextTestRunner().run(unit_suite)

