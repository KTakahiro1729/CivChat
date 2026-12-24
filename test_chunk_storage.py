import gzip
import hashlib
import json
import os
import shutil
import tempfile
import unittest
import unittest.mock
from pathlib import Path

import chunk_storage as cs
import checkpoint_storage as old
import adaptive
import event_codec
import event_journal
import life_timeline
import sqlite3


class ChunkTests(unittest.TestCase):
    def test_dedup_insertion_and_independent_fork(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)/'source';root.mkdir()
            dest=Path(temp)/'branch';dest.mkdir()
            a=root/'season-000001-a';a.mkdir()
            b=root/'season-000002-b';b.mkdir()
            rows=[{'id':i,'content':hashlib.sha256(str(i).encode()).hexdigest()} for i in range(20000)]
            raw=json.dumps(rows,separators=(',',':')).encode()
            first=cs.write(a/'world.json',raw)
            second_raw=json.dumps([{'id':-1,'content':'new'},*rows],separators=(',',':')).encode()
            second=cs.write(b/'world.json',second_raw)
            self.assertGreater(len(set(first['chunks'])&set(second['chunks'])),len(first['chunks'])//2)
            self.assertEqual(old.read_bytes(b/'world.json'),second_raw)
            shutil.copytree(b,dest/b.name)
            cs.fork_chunks(root,dest,b.name)
            key=second['chunks'][-1]
            self.assertTrue(os.path.samefile(cs.blob(root,key),cs.blob(dest,key)))
            shutil.rmtree(root)
            self.assertEqual(old.read_bytes(dest/b.name/'world.json'),second_raw)

    def test_migrate_origin_and_legacy_manifest(self):
        with tempfile.TemporaryDirectory() as temp:
            r=Path(temp);f=r/'season-000001-a';f.mkdir()
            (r/'LATEST').write_text(f.name)
            q={'id':'q','period':1,'view':{'name':'人物'}}
            raw=json.dumps({'period':1,'requests':[q]}).encode()
            digest=cs.sha(raw)
            origin=r/'origins'/digest;origin.mkdir(parents=True)
            gz=origin/'world.json.gz';gz.write_bytes(gzip.compress(raw))
            manifest={'sha256':digest,'requests':['q'],'files':{'world.json.gz':cs.sha(gz.read_bytes())}}
            (origin/'manifest.json').write_text(json.dumps(manifest))
            self.assertEqual(cs.migrate(r)['files'],1)
            self.assertFalse(gz.exists())
            self.assertEqual(adaptive.origin(r,dict(q,origin_snapshot=digest),True)['period'],1)
            self.assertEqual(cs.migrate(r)['files'],0)
            blob=cs.blob(r,cs.manifest(origin/'world.json')['chunks'][0])
            blob.chmod(0o644);blob.write_bytes(gzip.compress(b'corrupt'))
            with self.assertRaises(ValueError):
                adaptive.origin(r,dict(q,origin_snapshot=digest),True)

    def test_manifest_v2_sizes_and_located_range_read(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)/'source';root.mkdir()
            a=root/'season-000001-a';a.mkdir()
            rows=[{'id':i,'content':hashlib.sha256(str(i).encode()).hexdigest()} for i in range(20000)]
            raw=json.dumps(rows,separators=(',',':')).encode()
            cs.write(a/'world.json',raw)
            info=cs.manifest(a/'world.json')
            self.assertEqual(info['version'],2)
            self.assertEqual(len(info['sizes']),len(info['chunks']))
            self.assertEqual(sum(info['sizes']),info['bytes'])
            for key,size in zip(info['chunks'],info['sizes']):
                self.assertEqual(len(gzip.decompress(cs.blob_bytes(root,key))),size)
            # A range inside the first chunk reads back exactly.
            self.assertEqual(cs.read_ranges(a/'world.json',{'head':(0,100)},info['sha256']),
                             {'head':raw[:100]})
            # Corrupting a chunk no requested range touches is not detected
            # by the located read (the accepted trade-off), but a full read
            # still detects it.
            starts=[];pos=0
            for size in info['sizes']:
                starts.append(pos);pos+=size
            far=next(i for i,s in enumerate(starts) if s>=100 and i>0)
            blob=cs.blob(root,info['chunks'][far]);blob.chmod(0o644)
            blob.write_bytes(gzip.compress(b'corrupt'))
            self.assertEqual(cs.read_ranges(a/'world.json',{'head':(0,100)},info['sha256']),
                             {'head':raw[:100]})
            with self.assertRaises(ValueError):
                cs.read(a/'world.json')
            # Corrupting a chunk a range overlaps is detected.
            blob=cs.blob(root,info['chunks'][0]);blob.chmod(0o644)
            blob.write_bytes(gzip.compress(b'corrupt'))
            with self.assertRaises(ValueError):
                cs.read_ranges(a/'world.json',{'head':(0,100)},info['sha256'])

    def test_manifest_v1_range_read_still_verifies_everything(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)/'source';root.mkdir()
            a=root/'season-000001-a';a.mkdir()
            rows=[{'id':i,'content':hashlib.sha256(str(i).encode()).hexdigest()} for i in range(20000)]
            raw=json.dumps(rows,separators=(',',':')).encode()
            cs.write(a/'world.json',raw)
            # Downgrade the manifest to version 1 (same chunks, no sizes).
            info=cs.manifest(a/'world.json')
            legacy=dict(version=1,bytes=info['bytes'],sha256=info['sha256'],chunks=info['chunks'])
            ref=cs.reference(a/'world.json');ref.chmod(0o644)
            ref.write_bytes(json.dumps(legacy,separators=(',',':')).encode())
            self.assertEqual(cs.read_ranges(a/'world.json',{'head':(0,100)},info['sha256']),
                             {'head':raw[:100]})
            # A chunk far from the range is still verified under version 1.
            blob=cs.blob(root,info['chunks'][-1]);blob.chmod(0o644)
            blob.write_bytes(gzip.compress(b'corrupt'))
            with self.assertRaises(ValueError):
                cs.read_ranges(a/'world.json',{'head':(0,100)},info['sha256'])

    def test_v2_verified_cache_covers_touched_chunks(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)/'source';root.mkdir()
            a=root/'season-000001-a';a.mkdir()
            rows=[{'id':i,'content':hashlib.sha256(str(i).encode()).hexdigest()} for i in range(20000)]
            raw=json.dumps(rows,separators=(',',':')).encode()
            cs.write(a/'world.json',raw)
            info=cs.manifest(a/'world.json')
            verified={}
            first=cs.read_ranges(a/'world.json',{'head':(0,100)},info['sha256'],verified=verified)
            self.assertTrue(verified)
            # Cache reuse re-hashes compressed bytes only: no decoding.
            with unittest.mock.patch('chunk_storage.gzip.decompress',
                                     side_effect=AssertionError('redundant decode')):
                self.assertEqual(
                    cs.read_ranges(a/'world.json',{'head':(0,100)},info['sha256'],verified=verified),
                    first)
            # Changing a chunk the cached fields rest on invalidates the proof.
            blob=cs.blob(root,info['chunks'][0]);blob.chmod(0o644)
            blob.write_bytes(gzip.compress(b'corrupt'))
            with self.assertRaises(ValueError):
                cs.read_ranges(a/'world.json',{'head':(0,100)},info['sha256'],verified=verified)

    def test_capture_origin_new_format(self):
        with tempfile.TemporaryDirectory() as temp:
            r=Path(temp);q={'id':'q','period':1,'view':{}}
            w={'period':1,'requests':[q]}
            adaptive.capture(r,w,None,[q])
            self.assertEqual(adaptive.origin(r,q,True)['period'],1)

    def test_event_codec_and_migration(self):
        with tempfile.TemporaryDirectory() as temp:
            r=Path(temp);(r/'LATEST').write_text('one')
            payload=json.dumps(dict(id=1,period=1,kind='life_choice',actor='A',parents=['B'],detail='漢字'*300),ensure_ascii=False)
            self.assertEqual(event_codec.decode(event_codec.encode(payload)),payload)
            with sqlite3.connect(r/'events.sqlite') as db:
                db.executescript('CREATE TABLE segments(checkpoint TEXT,parent TEXT,segment TEXT,first_id INTEGER,last_id INTEGER); CREATE TABLE events(segment TEXT,id INTEGER,period INTEGER,kind TEXT,payload TEXT);')
                db.execute("INSERT INTO segments VALUES ('one','','g',1,1)")
                db.execute("INSERT INTO events VALUES ('g',1,1,'life_choice',?)",(payload,))
            before=life_timeline.rows(r,'B')
            result=event_codec.migrate(r)
            self.assertEqual(result['compressed_rows'],1)
            self.assertEqual(before,life_timeline.rows(r,'B'))
            self.assertEqual(event_journal.query(r)['events'],before)
            self.assertEqual(event_codec.migrate(r)['compressed_rows'],0)


class PackTests(unittest.TestCase):
    def _store(self,temp):
        root=Path(temp)/'source';root.mkdir()
        a=root/'season-000001-a';a.mkdir();b=root/'season-000002-b';b.mkdir()
        rows=[{'id':i,'content':hashlib.sha256(str(i).encode()).hexdigest()} for i in range(20000)]
        raw=json.dumps(rows,separators=(',',':')).encode()
        raw2=json.dumps([{'id':-1,'content':'new'},*rows],separators=(',',':')).encode()
        cs.write(a/'world.json',raw);cs.write(b/'world.json',raw2)
        return root,a,b,raw,raw2

    def test_pack_roundtrip_digest_and_mixed_hot_writes(self):
        with tempfile.TemporaryDirectory() as temp:
            root,a,b,raw,raw2=self._store(temp)
            import storage_profile
            before={'world':storage_profile.logical_digest(json.loads(raw2))}
            loose_before=sum(1 for p in (root/'chunks').iterdir() if p.is_file())
            self.assertGreater(loose_before,2)
            result=cs.pack_loose(root,max_pack_bytes=512*1024)
            self.assertEqual(result['loose_remaining'],0)
            self.assertGreaterEqual(result['packs'],2)  # cap forces several packs
            files_after=sum(1 for p in (root/'chunks').rglob('*') if p.is_file())
            self.assertLess(files_after,loose_before)
            # Logical content and digest are identical after packing.
            self.assertEqual(cs.read(a/'world.json'),raw)
            self.assertEqual(cs.read(b/'world.json'),raw2)
            self.assertEqual(storage_profile.logical_digest(json.loads(cs.read(b/'world.json'))),before['world'])
            self.assertEqual(cs.migrate_packs(root,dry_run=True)['blobs'],0)
            # Hot path still writes loose; mixed packed+loose store reads back.
            c=root/'season-000003-c';c.mkdir()
            raw3=json.dumps([{'id':-2,'content':'hot'}],separators=(',',':')).encode()
            cs.write(c/'world.json',raw3,previous=b/'world.json')
            self.assertEqual(cs.read(c/'world.json'),raw3)
            self.assertEqual(cs.read(b/'world.json'),raw2)

    def test_fork_from_packed_store_is_self_contained_and_shared(self):
        with tempfile.TemporaryDirectory() as temp:
            root,a,b,raw,raw2=self._store(temp)
            cs.pack_loose(root)
            dest=Path(temp)/'branch';dest.mkdir()
            shutil.copytree(b,dest/b.name)
            cs.fork_chunks(root,dest,b.name)
            # Pack-granularity sharing: the dest pack is the same inode.
            src_pack=next((root/'chunks'/'packs').iterdir())
            self.assertTrue(os.path.samefile(src_pack,dest/'chunks'/'packs'/src_pack.name))
            self.assertEqual(cs.referenced_keys(root,b.name),cs.referenced_keys(dest,b.name))
            shutil.rmtree(root)
            self.assertEqual(old.read_bytes(dest/b.name/'world.json'),raw2)

    def test_failed_pack_publishes_no_index_and_keeps_loose(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)/'source';root.mkdir()
            pool=root/'chunks';pool.mkdir()
            # A loose blob whose content does not hash to its name:
            # sealing it must fail verification.
            key=hashlib.sha256(b'expected raw').hexdigest()
            stored=gzip.compress(b'other raw')
            (pool/key).write_bytes(stored)
            with self.assertRaisesRegex(ValueError,'pack verification failed'):
                cs.pack_loose(root)
            # The index must not point at the unverified pack, and the
            # loose file must still be there and readable. Compare with
            # the bytes actually written: regenerating gzip data here
            # would embed a new header timestamp.
            self.assertNotIn(key,cs.pack_index(root))
            self.assertTrue((pool/key).is_file())
            self.assertEqual(cs.blob_bytes(root,key),stored)

    def test_pack_replaces_corrupt_same_size_pack_file(self):
        with tempfile.TemporaryDirectory() as temp:
            root,a,b,raw,raw2=self._store(temp)
            pool=root/'chunks'
            loose=sorted(p.name for p in pool.iterdir()
                         if p.is_file() and cs.HASH.fullmatch(p.name))
            # Reproduce pack_loose's grouping for the default cap: one
            # group, pack id from the concatenated sorted keys, payload
            # from the loose bytes in the same order.
            payload=b''.join((pool/k).read_bytes() for k in loose)
            pack_id=hashlib.sha256(''.join(loose).encode()).hexdigest()
            packs=pool/'packs';packs.mkdir()
            corrupt=packs/(pack_id+'.pack')
            corrupt.write_bytes(b'\x00'*len(payload))
            result=cs.pack_loose(root)
            self.assertGreater(result['blobs'],0)
            self.assertEqual(corrupt.read_bytes(),payload)
            self.assertEqual(cs.read(a/'world.json'),raw)
            self.assertEqual(cs.read(b/'world.json'),raw2)

    def test_orphan_pack_is_ignored_and_reclaimed(self):
        with tempfile.TemporaryDirectory() as temp:
            root,a,b,raw,raw2=self._store(temp)
            cs.pack_loose(root)
            orphan=root/'chunks'/'packs'/('0'*64+'.pack')
            orphan.write_bytes(b'never published')
            self.assertEqual(cs.read(b/'world.json'),raw2)  # no index entry -> ignored
            self.assertEqual(cs.reclaim_orphans(root),1)
            self.assertFalse(orphan.exists())
            self.assertEqual(cs.read(b/'world.json'),raw2)


    def _packed_key(self, root, b):
        index = cs.pack_index(root)
        return sorted(index)[0]

    def _write_index(self, root, entries):
        cs._index_cache.clear()
        (root/'chunks'/'pack_index.json').write_text(json.dumps(dict(version=1, entries=entries)))

    def test_blob_exists_is_false_when_pack_file_is_missing(self):
        # Review 89: an index entry alone must not count as existence.
        with tempfile.TemporaryDirectory() as temp:
            root,a,b,raw,raw2=self._store(temp)
            cs.pack_loose(root)
            key=self._packed_key(root,b)
            self.assertTrue(cs.blob_exists(root,key))
            for pack in (root/'chunks'/'packs').iterdir():
                pack.chmod(0o644); pack.unlink()
            self.assertFalse(cs.blob_exists(root,key))
            # The previous-checkpoint reuse in write() must not publish a
            # new checkpoint over missing chunks: it re-stores them loose.
            c=root/'season-000003-c';c.mkdir()
            cs.write(c/'world.json',raw2,previous=b/'world.json')
            self.assertEqual(cs.read(c/'world.json'),raw2)

    def test_blob_bytes_falls_back_to_loose_when_pack_is_missing(self):
        # Review 90: a surviving loose copy is used when the pack cannot
        # be read, instead of failing outright.
        with tempfile.TemporaryDirectory() as temp:
            root,a,b,raw,raw2=self._store(temp)
            cs.pack_loose(root)
            key=self._packed_key(root,b)
            compressed=cs.blob_bytes(root,key)
            saved={k:cs.blob_bytes(root,k) for k in cs.manifest(b/'world.json')['chunks']}
            for pack in (root/'chunks'/'packs').iterdir():
                pack.chmod(0o644); pack.unlink()
            for k,data in saved.items():
                loose=cs.blob(root,k); loose.write_bytes(data); loose.chmod(0o444)
            self.assertEqual(cs.blob_bytes(root,key),compressed)
            self.assertEqual(cs.read(b/'world.json'),raw2)

    def test_blob_bytes_falls_back_to_loose_when_pack_is_truncated(self):
        with tempfile.TemporaryDirectory() as temp:
            root,a,b,raw,raw2=self._store(temp)
            cs.pack_loose(root)
            key=self._packed_key(root,b)
            compressed=cs.blob_bytes(root,key)
            pack_id=cs.pack_index(root)[key][0]
            pack=root/'chunks'/'packs'/(pack_id+'.pack')
            pack.chmod(0o644); pack.write_bytes(pack.read_bytes()[:1])
            loose=cs.blob(root,key); loose.write_bytes(compressed); loose.chmod(0o444)
            self.assertEqual(cs.blob_bytes(root,key),compressed)

    def test_decompress_chunk_enforces_limit_during_expansion(self):
        # Review 174: the size limit applies while decompressing, not
        # only after the whole payload has been expanded.
        self.assertEqual(cs.decompress_chunk(gzip.compress(b'x'*cs.MAX)), b'x'*cs.MAX)
        with self.assertRaises(ValueError):
            cs.decompress_chunk(gzip.compress(b'x'*(cs.MAX+1)))
        with self.assertRaises(ValueError):
            cs.decompress_chunk(gzip.compress(b'0'*(64*1024*1024)))
        # And through the public read path.
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)/'source';root.mkdir()
            a=root/'season-000001-a';a.mkdir()
            big=b'y'*(cs.MAX+1); key=cs.sha(big)
            blob=cs.blob(root,key); blob.parent.mkdir(exist_ok=True)
            blob.write_bytes(gzip.compress(big))
            info=dict(version=1,bytes=len(big),sha256=cs.sha(big),chunks=[key])
            cs.reference(a/'world.json').write_text(json.dumps(info))
            with self.assertRaises(ValueError):
                cs.read(a/'world.json')

    def test_pack_index_rejects_pack_id_outside_pack_directory(self):
        # Review 175: a pack id is a content hash; traversal values are
        # rejected when the index is loaded, before any path is built.
        with tempfile.TemporaryDirectory() as temp:
            root,a,b,raw,raw2=self._store(temp)
            cs.pack_loose(root)
            key=self._packed_key(root,b)
            entry=list(cs.pack_index(root)[key])
            for bad in ('../../secret','..','not-a-hash',''):
                entry[0]=bad
                self._write_index(root,{key:entry})
                with self.assertRaises(ValueError, msg=bad):
                    cs.pack_index(root)
            cs._index_cache.clear()

    def test_pack_index_rejects_oversized_entry_length(self):
        # Review 176 (the part that held): the read length named by an
        # index entry has an upper bound.
        with tempfile.TemporaryDirectory() as temp:
            root,a,b,raw,raw2=self._store(temp)
            cs.pack_loose(root)
            key=self._packed_key(root,b)
            entry=list(cs.pack_index(root)[key]); entry[2]=cs.MAX_BLOB+1
            self._write_index(root,{key:entry})
            with self.assertRaises(ValueError):
                cs.pack_index(root)
            cs._index_cache.clear()

    def test_blob_bytes_rejects_entry_range_beyond_pack_file(self):
        # Review 176: an offset/length pair pointing past the end of the
        # pack file is an error, not a short or silent read.
        with tempfile.TemporaryDirectory() as temp:
            root,a,b,raw,raw2=self._store(temp)
            cs.pack_loose(root)
            key=self._packed_key(root,b)
            entry=list(cs.pack_index(root)[key]); entry[1]=10**9
            self._write_index(root,{key:entry})
            with self.assertRaises(ValueError):
                cs.blob_bytes(root,key)
            cs._index_cache.clear()
class BatchedSyncTests(unittest.TestCase):
    def _raw(self):
        return json.dumps(
            [{'id':i,'content':hashlib.sha256(str(i).encode()).hexdigest()}
             for i in range(20000)],separators=(',',':')).encode()

    def _counting_fsync(self):
        calls=[]
        real=os.fsync
        def counting(fd):
            calls.append(fd)
            return real(fd)
        return calls,unittest.mock.patch('chunk_storage.os.fsync',counting)

    def test_one_syncfs_after_all_blobs_before_manifest(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)/'source';root.mkdir()
            a=root/'season-000001-a';a.mkdir()
            raw=self._raw()
            flushed=[]
            def fake_syncfs():
                def run(fd):
                    # Every blob is already in place, and no manifest
                    # naming them exists yet, when the flush runs.
                    flushed.append(sorted(p.name for p in (root/'chunks').iterdir()))
                    self.assertFalse(cs.reference(a/'world.json').exists())
                return run
            calls,patch=self._counting_fsync()
            with unittest.mock.patch.object(cs,'_syncfs',fake_syncfs),patch:
                info=cs.write(a/'world.json',raw)
            self.assertEqual(len(flushed),1)
            self.assertEqual(set(flushed[0]),set(info['chunks']))
            # Blob writes did not fsync individually; only the manifest
            # and directory syncs remain, far fewer than the blob count.
            self.assertLess(len(calls),len(info['chunks']))
            self.assertEqual(set(info),{'version','bytes','sha256','chunks','sizes'})
            self.assertEqual(cs.read(a/'world.json'),raw)

    def test_without_syncfs_blobs_fsync_individually(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)/'source';root.mkdir()
            a=root/'season-000001-a';a.mkdir()
            raw=self._raw()
            calls,patch=self._counting_fsync()
            with unittest.mock.patch.object(cs,'_syncfs',lambda:None),patch:
                info=cs.write(a/'world.json',raw)
            self.assertGreaterEqual(len(calls),len(info['chunks']))
            self.assertEqual(cs.read(a/'world.json'),raw)

    def test_failed_syncfs_falls_back_to_per_blob_fsync(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)/'source';root.mkdir()
            a=root/'season-000001-a';a.mkdir()
            raw=self._raw()
            def failing(fd):
                raise OSError('syncfs failed')
            calls,patch=self._counting_fsync()
            with unittest.mock.patch.object(cs,'_syncfs',lambda:failing),patch:
                info=cs.write(a/'world.json',raw)
            self.assertGreaterEqual(len(calls),len(info['chunks']))
            self.assertEqual(cs.read(a/'world.json'),raw)

    def test_reused_manifest_flushes_before_publishing(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)/'source';root.mkdir()
            a=root/'season-000001-a';a.mkdir()
            b=root/'season-000002-b';b.mkdir()
            raw=self._raw()
            cs.write(a/'world.json',raw)
            flushed=[]
            def fake_syncfs():
                return lambda fd:flushed.append(fd)
            with unittest.mock.patch.object(cs,'_syncfs',fake_syncfs):
                info=cs.write(b/'world.json',raw,previous=a/'world.json')
            self.assertEqual(len(flushed),1)
            self.assertEqual(cs.read(b/'world.json'),raw)
            self.assertEqual(info['sha256'],cs.sha(raw))

    def test_per_blob_environment_restores_old_form(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)/'source';root.mkdir()
            a=root/'season-000001-a';a.mkdir()
            raw=self._raw()
            flushed=[]
            calls,patch=self._counting_fsync()
            with unittest.mock.patch.object(cs,'_syncfs',lambda:flushed.append),\
                    unittest.mock.patch.dict(os.environ,{'CIVCHAT_CHUNK_SYNC':'per-blob'}),patch:
                info=cs.write(a/'world.json',raw)
            self.assertEqual(flushed,[])
            self.assertGreaterEqual(len(calls),len(info['chunks']))
            self.assertEqual(cs.read(a/'world.json'),raw)

    def test_chunks_minimum_is_128kib_except_tail(self):
        self.assertEqual(cs.CHUNK_MIN,128*1024)
        rows=[{'id':i,'content':hashlib.sha256(str(i).encode()).hexdigest()} for i in range(20000)]
        raw=json.dumps(rows,separators=(',',':')).encode()
        pieces=list(cs.chunks(raw))
        self.assertEqual(b''.join(pieces),raw)
        self.assertGreater(len(pieces),1)
        for piece in pieces[:-1]:
            self.assertGreaterEqual(len(piece),cs.CHUNK_MIN)
            self.assertLessEqual(len(piece),cs.MAX)
        # A small input stays a single piece below the minimum.
        self.assertEqual(list(cs.chunks(b'{"a":1}')),[b'{"a":1}'])

    def test_part_chunks_grouping_threshold_stays_32kib(self):
        self.assertEqual(cs.MIN,32*1024)
        # Parts already past 32KiB are yielded one by one, not grouped up
        # to the 128KiB snapshot minimum.
        parts=[bytes([i])*40*1024 for i in range(4)]
        self.assertEqual(list(cs._part_chunks(parts)),parts)
        # Smaller parts group until the buffer reaches 32KiB.
        small=[bytes([i])*10*1024 for i in range(8)]
        grouped=list(cs._part_chunks(small))
        self.assertEqual([len(piece) for piece in grouped],[40*1024,40*1024])
        self.assertEqual(b''.join(grouped),b''.join(small))

    def test_manifest_written_with_old_boundaries_still_reads(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)/'source';root.mkdir()
            a=root/'season-000001-a';a.mkdir()
            rows=[{'id':i,'content':hashlib.sha256(str(i).encode()).hexdigest()} for i in range(20000)]
            raw=json.dumps(rows,separators=(',',':')).encode()
            # Write with the pre-change 32KiB snapshot minimum.
            with unittest.mock.patch.object(cs,'CHUNK_MIN',32*1024):
                old=cs.write(a/'world.json',raw)
            self.assertTrue(any(size<cs.CHUNK_MIN for size in old['sizes'][:-1]))
            # The new code reads the old-boundary manifest as-is.
            self.assertEqual(cs.read(a/'world.json'),raw)
            self.assertEqual(cs.read_ranges(a/'world.json',{'head':(0,100)},old['sha256']),
                             {'head':raw[:100]})

    def test_worker_default_is_eight_and_environment_still_overrides(self):
        import concurrent.futures
        real_executor=concurrent.futures.ThreadPoolExecutor
        seen=[]
        class RecordingExecutor(real_executor):
            def __init__(self,max_workers=None,*args,**kwargs):
                seen.append(max_workers)
                super().__init__(max_workers,*args,**kwargs)
        def run(env):
            seen.clear()
            with tempfile.TemporaryDirectory() as temp:
                root=Path(temp)/'source';root.mkdir()
                with unittest.mock.patch.object(concurrent.futures,'ThreadPoolExecutor',RecordingExecutor),\
                        unittest.mock.patch.dict(os.environ,env,clear=False):
                    if not env:
                        os.environ.pop('CIVCHAT_CHUNK_WORKERS',None)
                    keys=list(cs.store_parts(root,[b'{"a":1}',b'{"b":2}']))
                self.assertEqual(len(keys),2)
            return list(seen)
        self.assertEqual(run({}),[8])
        self.assertEqual(run({'CIVCHAT_CHUNK_WORKERS':'2'}),[2])
        self.assertEqual(run({'CIVCHAT_CHUNK_WORKERS':'99'}),[8])
        self.assertEqual(run({'CIVCHAT_CHUNK_WORKERS':'0'}),[1])


if __name__=='__main__':
    unittest.main()
