"""Unsafe request origins must be rejected, including Origin: null/missing."""
import os
import asyncio
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from backend.server import valid_write_origin, reject_cross_origin_mutations
from backend.auth import session_password_version

class BrowserWriteSecurityTests(unittest.TestCase):
    def test_write_origin_must_match_exactly(self):
        allowed={"https://nam-qyn8.onrender.com"}
        self.assertTrue(valid_write_origin("https://nam-qyn8.onrender.com", None, allowed))
        self.assertTrue(valid_write_origin(None, "https://nam-qyn8.onrender.com/spending", allowed))
        for origin in ("https://evil.test", "null", "https://nam-qyn8.onrender.com.evil.test", ""):
            with self.subTest(origin=origin):
                self.assertFalse(valid_write_origin(origin, None, allowed))
        self.assertFalse(valid_write_origin(None, None, allowed))
        self.assertFalse(valid_write_origin(None, "https://evil.test/anything", allowed))

    def test_reward_tracker_routes_delegate_only_observation_posts(self):
        async def dispatch(method, path):
            request = SimpleNamespace(method=method, url=SimpleNamespace(path=path),
                                      headers={"origin": "chrome-extension://test"})
            async def next_handler(_request):
                return "delegated"
            return await reject_cross_origin_mutations(request, next_handler)

        for provider in ("grass", "pokeidle"):
            base = "/api/project-tracking/reward-tracker/" + provider
            self.assertEqual(asyncio.run(dispatch("POST", base + "/observe")), "delegated")
            for method, path in (("POST", base + "/pair"), ("PUT", base + "/observe"),
                                 ("POST", base + "/observe/extra")):
                self.assertEqual(asyncio.run(dispatch(method, path)).status_code, 403)
        self.assertEqual(asyncio.run(dispatch("POST", "/api/project-tracking/reward-tracker/unknown/observe")).status_code, 403)
        self.assertEqual(asyncio.run(dispatch("POST", "/api/project-tracking/bixberry/observe")), "delegated")

    def test_password_rotation_revokes_old_signature(self):
        with patch.dict(os.environ, {"SESSION_SECRET": "test-only-key-do-not-use-in-production"}):
            a=session_password_version("old-argon2-hash")
            b=session_password_version("new-argon2-hash")
            self.assertNotEqual(a,b)
            self.assertEqual(a,session_password_version("old-argon2-hash"))

if __name__ == "__main__": unittest.main()
