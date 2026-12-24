import gzip
import tempfile
import unittest
from pathlib import Path

import checkpoint_storage
import chunk_storage


class CodecLevelTests(unittest.TestCase):
    def test_chunked_checkpoint_round_trip(self):
        raw = b'[' + b'{"value":"original"},' * 16000 + b'{"value":"last"}]'
        updated = raw.replace(b'"last"', b'"next"')
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            first = root / 'season-000001' / 'world.json'
            second = root / 'season-000002' / 'world.json'
            first.parent.mkdir()
            second.parent.mkdir()

            manifest = chunk_storage.write(first, raw)
            self.assertGreater(len(manifest['chunks']), 1)
            self.assertEqual(chunk_storage.read(first), raw)

            chunk_storage.write(second, updated, previous=first)
            self.assertEqual(chunk_storage.read(second), updated)

    def test_reuses_level_three_blob(self):
        raw = b'{"value":"legacy"}'
        legacy = gzip.compress(raw, compresslevel=3, mtime=0)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            key = chunk_storage.sha(raw)
            blob = chunk_storage.blob(root, key)
            blob.parent.mkdir()
            blob.write_bytes(legacy)
            path = root / 'season-000001' / 'world.json'
            path.parent.mkdir()

            manifest = chunk_storage.write(path, raw)
            self.assertEqual(manifest['chunks'], [key])
            self.assertEqual(blob.read_bytes(), legacy)
            self.assertEqual(chunk_storage.read(path), raw)

    def test_new_blobs_use_level_three(self):
        raw = b'[' + b'{"value":"original"},' * 16000 + b'{"value":"last"}]'
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            path = root / 'season-000001' / 'world.json'
            path.parent.mkdir()
            manifest = chunk_storage.write(path, raw)
            for key in manifest['chunks']:
                blob = chunk_storage.blob_bytes(root, key)
                self.assertEqual(
                    blob,
                    gzip.compress(gzip.decompress(blob),
                                  compresslevel=3, mtime=0))
            self.assertEqual(chunk_storage.read(path), raw)

    def test_compressed_checkpoint_round_trip(self):
        raw = b'{"value":"checkpoint"}'
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'world.json'
            checkpoint_storage.write_bytes(path, raw, compress=True)
            self.assertTrue(checkpoint_storage.compressed(path).is_file())
            self.assertEqual(checkpoint_storage.read_bytes(path), raw)

    def test_compacted_checkpoint_round_trip(self):
        raw = b'{"value":"checkpoint"}'
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'world.json'
            path.write_bytes(raw)
            checkpoint_storage.compact_file(path)
            self.assertFalse(path.exists())
            self.assertTrue(checkpoint_storage.compressed(path).is_file())
            self.assertEqual(checkpoint_storage.read_bytes(path), raw)
