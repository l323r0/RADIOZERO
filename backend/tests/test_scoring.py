import sys
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

import test_arc
import test_liquidsoap_api
import test_radio_master


if __name__ == "__main__":
    test_arc.run_all()
    test_liquidsoap_api.run_all()
    test_radio_master.run_all()
