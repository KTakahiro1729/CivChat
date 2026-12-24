import gzip
import random
import tempfile
import unittest
from pathlib import Path

import chunk_storage as storage
import engine
import play
import world_parts
from fast_storage import dumps, loads


class WorldParts(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.first = self.root / 'one' / 'world.json'
        self.second = self.root / 'two' / 'world.json'
        self.first.parent.mkdir()
        self.second.parent.mkdir()

    def test_nested(self):
        big = {f'k{i}': 'x' * 2000 for i in range(300)}
        items = list(big.values())
        for state in [big, items, {'nested': [big, {'items': items}]}, None, True, 42, '雪']:
            self.assertEqual(loads(b''.join(world_parts.parts(state))), state)

    def test_reuse(self):
        state = {'big': {f'k{i}': 'x' * 2000 for i in range(300)}, 'period': 1}
        changed = {'big': dict(state['big'], k100='y' * 2000), 'period': 2}

        def shared(write, encode):
            before = set(write(self.first, encode(state))['chunks'])
            after = set(write(self.second, encode(changed), previous=self.first)['chunks'])
            self.assertEqual(loads(storage.read(self.first)), state)
            self.assertEqual(loads(storage.read(self.second)), changed)
            return len(before & after) / len(after)

        structural = shared(storage.write_parts, lambda obj: list(world_parts.parts(obj)))
        self.assertGreater(structural, 0.8)
        self.assertGreater(structural, shared(storage.write, dumps))

    def test_empty_and_tiny(self):
        self.assertEqual(b''.join(world_parts.parts({})), b'{}')
        for parts in [[], [b'', b'']]:
            self.assertEqual(storage.write_parts(self.first, parts)['chunks'], [])
            self.assertEqual(storage.read(self.first), b'')
        storage.write_parts(self.first, [b'{', b'}'])
        self.assertEqual(storage.read(self.first), b'{}')

    def boundary_parts(self):
        prefix = b'a' * (storage.MIN - 1)
        full = b'b' * storage.MAX
        return [prefix, full, b'!', full + b'c']

    def test_chunk_sizes(self):
        rng = random.Random(42)
        sizes = rng.choices([1, 100, 5000, 40000, 300000, 600000], k=50)
        for parts in [self.boundary_parts(), [b'x' * size for size in sizes]]:
            info = storage.write_parts(self.first, parts)
            pool = storage.root_for(self.first) / 'chunks'
            for key in info['chunks']:
                raw = gzip.decompress((pool / key).read_bytes())
                self.assertLessEqual(len(raw), storage.MAX)

    def test_limits(self):
        parts = self.boundary_parts()
        prefix, full = parts[:2]
        info = storage.write_parts(self.first, parts)
        self.assertEqual(info['chunks'], list(map(storage.sha, [prefix, full, b'!', full, b'c'])))
        self.assertEqual(storage.read(self.first), b''.join(parts))
        self.assertEqual(storage.read_ranges(self.first, {'first': (0, 1)}, info['sha256']), {'first': b'a'})

    def test_write_parts_accepts_iterator(self):
        parts = [b'{"a":', b'1}']
        info = storage.write_parts(self.first, iter(parts))
        self.assertTrue(info['chunks'])
        self.assertEqual(storage.read(self.first), b''.join(parts))

    def test_large_dict_with_integer_keys_roundtrips(self):
        state = {i: 'x' * 1000 for i in range(300)}
        joined = b''.join(world_parts.parts(state))
        self.assertEqual(loads(joined), {str(i): v for i, v in state.items()})

    def test_corrupt_blob_is_not_carried_into_new_checkpoint(self):
        parts = [b'a' * storage.MIN, b'b']
        storage.write_parts(self.first, parts)
        info = storage.manifest(self.first)
        blob = storage.blob(self.root, info['chunks'][0])
        blob.chmod(0o644)
        blob.write_bytes(gzip.compress(b'corrupt'))
        # Rewriting the same content repairs the loose blob instead of
        # reusing the corrupt one for the new checkpoint.
        storage.write_parts(self.second, parts, previous=self.first)
        self.assertEqual(storage.read(self.second), b''.join(parts))

    def test_reuse_plain_manifest(self):
        parts = [b'a' * storage.MIN, b'b']
        old = storage.write(self.first, b''.join(parts))
        self.assertEqual(storage.write_parts(self.second, parts, previous=self.first), old)
        self.assertEqual(storage.reference(self.first).read_bytes(), storage.reference(self.second).read_bytes())

    def test_play(self):
        world = engine.init(40001, 1000)
        world.update(request=None, choices=[], reports=[{}], responses=[], runner='CivChatLive1', phase='ready')
        play.commit(self.root, world, None)
        restored, _ = play.read(self.root)
        self.assertEqual(restored, loads(dumps(world)))
