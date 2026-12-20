# SPDX-License-Identifier: AGPL-3.0-or-later
"""Check both build paths with synthetic archives, without contacting GitHub."""
from contextlib import redirect_stdout
import hashlib
import io
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "upstream"))
import fetch_server as fetch


def archive():
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w:gz") as tar:
        for name, payload in (("./terracotta-server", b"test executable"), ("./other", b"omit")):
            info = tarfile.TarInfo(name)
            info.size = len(payload)
            tar.addfile(info, io.BytesIO(payload))
    return data.getvalue()


class BuildTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.enterContext(redirect_stdout(io.StringIO()))

    def test_verified_local_file_precedes_download(self):
        data = archive()
        (self.root / "terracotta-server-linux-x86_64.tar.gz").write_bytes(data)
        expected = hashlib.sha256(data).hexdigest()
        with (patch.dict(fetch.TARGETS, {"amd64": ("x86_64", expected)}),
              patch.object(fetch, "download") as download):
            self.assertEqual(fetch.get_binary("amd64", self.root), b"test executable")
            download.assert_not_called()
        self.assertFalse((self.root / "other").exists())

    def test_arm64_download_uses_correct_asset(self):
        data = archive()
        expected = hashlib.sha256(data).hexdigest()
        with (patch.dict(fetch.TARGETS, {"arm64": ("aarch64", expected)}),
              patch.object(fetch, "download", return_value=data) as download):
            self.assertEqual(fetch.get_binary("arm64", self.root), b"test executable")
            download.assert_called_once_with("terracotta-server-linux-aarch64.tar.gz")

    def test_reject_corrupt_local_file_before_extraction(self):
        (self.root / "terracotta-server-linux-x86_64.tar.gz").write_bytes(b"invalid")
        with (patch.object(fetch, "download") as download, patch.object(tarfile, "open") as unpack,
              self.assertRaisesRegex(ValueError, "SHA-256 mismatch")):
            fetch.get_binary("amd64", self.root)
        download.assert_not_called()
        unpack.assert_not_called()

    def test_transient_errors_are_retried_with_a_limit(self):
        with (patch.object(fetch, "urlopen", side_effect=TimeoutError) as request,
              patch.object(fetch.time, "sleep") as delay, self.assertRaises(TimeoutError)):
            fetch.download("test.tar.gz")
        self.assertEqual(request.call_count, 3)
        self.assertEqual(delay.call_count, 2)

    def test_missing_assets_are_not_retried(self):
        missing = HTTPError("https://example.invalid", 404, "missing", None, None)
        with (patch.object(fetch, "urlopen", side_effect=missing) as request,
              self.assertRaises(HTTPError)):
            fetch.download("test.tar.gz")
        self.assertEqual(request.call_count, 1)

    def test_unsupported_architecture_never_downloads(self):
        with patch.object(fetch, "download") as download, self.assertRaises(ValueError):
            fetch.get_binary("unsupported", self.root)
        download.assert_not_called()


if __name__ == "__main__":
    unittest.main()
