import unittest
from unittest.mock import patch

import verify_release as release

SHA = "a" * 40
HEALTH = {"git_sha": SHA, "status": "HEALTHY", "db_dialect": "postgresql",
          "db_table_count": 1, "live_trading_enabled": False}


class ReleaseTests(unittest.TestCase):
    def test_health_contract(self):
        with patch.object(release, "document", return_value=({}, HEALTH)):
            release.backend(SHA)
        for key, value in [("git_sha", SHA[:7]), ("git_sha", SHA[:7] + "b" * 33),
                           ("status", "DEGRADED"), ("db_dialect", "sqlite"),
                           ("db_table_count", 0), ("live_trading_enabled", True)]:
            with self.subTest(key=key), patch.object(
                release, "document", return_value=({}, {**HEALTH, key: value})
            ), self.assertRaises(release.ProbeError):
                release.backend(SHA)

    def test_superseded_push_stops(self):
        with patch.dict("os.environ", GITHUB_REPOSITORY="test/test"), patch.object(
            release.subprocess, "check_output", return_value="b" * 40
        ), self.assertRaises(release.ProbeError):
            release.current(SHA)

    def test_public_probes_fail_closed(self):
        engine = {"X-QuantPilot-Engine": "python-backend"}
        responses = [
            (200, {"X-QuantPilot-Build": SHA}, b"QuantPilot"),
            (200, engine, b'{"workbench_pulse":{}}'),
            (200, engine, b'{"counts":{}}'),
            (401, {}, b""),
            (302, {"Location": "https://quantpilot-curtainchris233.cloudflareaccess.com/cdn-cgi/access/login/site"}, b""),
            (200, {**engine, "X-QuantPilot-Compute-Status": "ok"}, b'{"success":true,"equity_curve":[1,2]}'),
        ]
        with patch.object(release, "fetch", side_effect=responses):
            release.website(SHA, release.SITE)
        for index, invalid in [
            (0, (308, responses[0][1], b"QuantPilot")),
            (0, (200, {"X-QuantPilot-Build": SHA[:7]}, b"QuantPilot")),
            (1, (200, {}, responses[1][2])),
            (2, (403, {}, b"")),
            (3, (200, {}, b"")),
            (4, (302, {"Location": "https://example.com/"}, b"")),
            (5, (200, responses[5][1], b'{"success":true,"equity_curve":[]}')),
        ]:
            cases = responses.copy()
            cases[index] = invalid
            with self.subTest(index=index), patch.object(
                release, "fetch", side_effect=cases
            ), self.assertRaises(release.ProbeError):
                release.website(SHA, release.SITE)


if __name__ == "__main__":
    unittest.main()
