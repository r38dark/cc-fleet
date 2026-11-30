import os
import shutil
import tempfile
import unittest
from unittest import mock

TMP = tempfile.mkdtemp(prefix="ccrb_")
os.environ["CC_LIMITS_BASE"] = os.path.join(TMP, "base")
os.environ["CC_LIMITS_PROFILES"] = os.path.join(TMP, "profiles")
os.makedirs(os.environ["CC_LIMITS_BASE"])

import cc_limits as L  # noqa: E402  (после подмены путей)
import pause_ctl  # noqa: E402

class PauseState(unittest.TestCase):
    def test_api_pause_reports_remote_flag(self):
        for active in (True, False):
            with mock.patch.object(pause_ctl, "level_state", return_value={"level": "hard", "pause": {"active": False}}), \
                    mock.patch.object(pause_ctl, "_remote_active", return_value=active):
                d = L.pause_state()
            self.assertTrue(d["ok"])
            self.assertEqual(d["level"], "hard")  # сам уровень не меняется: по нему решает автовозврат
            self.assertIs(d["remote"], active)


def tearDownModule():
    shutil.rmtree(TMP, True)


if __name__ == "__main__":
    unittest.main()
