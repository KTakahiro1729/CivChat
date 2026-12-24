"""Unit tests for .github/scripts/sim_fingerprint.py.

Covered: the final checkpoint is taken from LATEST (the finalized
checkpoint), not from the last season directory name, and the chunk
listing hash covers chunk contents, not just their paths.
"""
import importlib.util
import tempfile
import unittest
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "sim_fingerprint",
    Path(__file__).parent / ".github" / "scripts" / "sim_fingerprint.py")
fp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fp)


class FinalCheckpointTests(unittest.TestCase):
    def test_latest_wins_over_last_directory_name(self):
        # Review 115: an uncommitted season directory left by an
        # interrupted write must not become the fingerprint target.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "season-000001-aaaaaaaa").mkdir()
            (root / "season-000002-bbbbbbbb").mkdir()
            (root / "LATEST").write_text("season-000001-aaaaaaaa\n")
            self.assertEqual(fp.final_checkpoint_name(str(root)),
                             "season-000001-aaaaaaaa")

    def test_fallback_without_latest(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "season-000001-aaaaaaaa").mkdir()
            (root / "season-000002-bbbbbbbb").mkdir()
            self.assertEqual(fp.final_checkpoint_name(str(root)),
                             "season-000002-bbbbbbbb")

    def test_no_seasons(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(fp.final_checkpoint_name(tmp))


class ChunkListingTests(unittest.TestCase):
    def test_content_change_changes_listing_hash(self):
        # Review 116: same name, same size, different content.
        with tempfile.TemporaryDirectory() as tmp:
            chunks = Path(tmp) / "chunks"
            chunks.mkdir()
            target = chunks / "a.bin"
            target.write_bytes(b"xxxx")
            before = fp.chunk_listing(tmp)
            target.write_bytes(b"yyyy")
            after = fp.chunk_listing(tmp)
            self.assertEqual(before["count"], after["count"])
            self.assertEqual(before["total_bytes"], after["total_bytes"])
            self.assertNotEqual(before["listing_sha256"],
                                after["listing_sha256"])

    def test_same_content_same_hash(self):
        with tempfile.TemporaryDirectory() as tmp:
            chunks = Path(tmp) / "chunks"
            chunks.mkdir()
            (chunks / "a.bin").write_bytes(b"data")
            self.assertEqual(fp.chunk_listing(tmp), fp.chunk_listing(tmp))


if __name__ == "__main__":
    unittest.main()
