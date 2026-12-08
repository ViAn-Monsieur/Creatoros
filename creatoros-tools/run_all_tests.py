"""Run all CreatorOS FastAPI Tool Server unit tests."""

import unittest


def run_all_tests():
    loader = unittest.TestLoader()
    suite = loader.discover(
        start_dir="app/tools",
        pattern="test_*_router.py",
        top_level_dir=".",
    )
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    if not result.wasSuccessful():
        raise SystemExit(1)


if __name__ == "__main__":
    run_all_tests()
