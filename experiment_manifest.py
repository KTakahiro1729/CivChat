"""Offline, byte-exact manifest of the files needed to resume a committed run.

Not a second checkpoint format. The ordinary loader remains authoritative.
Hash only at an explicit backup boundary, never in the seasonal hot path.

Guarantee scope (review包1 #19-#21, #24 -- stated here so the record and
the implementation cannot drift apart):

- The seal guarantees the byte-exact integrity, at seal time, of exactly
  the files listed in the manifest: the LATEST checkpoint tree, origins,
  evolution_rules, gate_inputs, events.sqlite, plan.json, the origin
  policy, event-archive blocks, referenced chunks and packs -- plus the
  two run-root sidecars that carry non-recomputable inputs, the gate
  decision log (gate_decisions.jsonl) and the not-yet-absorbed failed
  batch residuals (residual_failures.jsonl). Anything not listed is not
  covered; in particular, appending to the gate decision log after
  sealing invalidates the seal, which is the point of including it.
- The seal does NOT authenticate a caller-declared code revision: a
  revision passed in by the caller is stored verbatim and is not
  checked. When the caller declares none, seal() derives the revision
  from the working tree that contains this module and records it as
  derived; verify() then recomputes the current revision and refuses
  a mismatch, so a derived seal does bind the saved data to the code
  that sealed it (review3 G3 #109).
- The seal records what journal verification actually covered in its
  'journal' entry: 'verified' (lineage walked and the final sequence
  matched the checkpoint), 'empty_lineage' (a journal file exists but
  has no lineage for this checkpoint, so no sequence was checked), or
  'absent' (no events.sqlite at seal time and no event history ever
  existed). A run whose checkpoint records events (event_seq > 0) but
  whose events.sqlite is missing -- or which carries an event-archive
  marker without its events.sqlite -- is refused outright: history
  lost is not history absent (review3 G3 #110).
"""
import hashlib
import json
import re
import sqlite3
from pathlib import Path
import chunk_storage
import event_journal
import event_archive
import gate_log
import origin_archive
import residuals
import residuals

NAME = 'experiment-manifest.json'


def current_code_revision():
    """The revision of the code containing this module, or None.

    Read from the working tree via git; None when the code does not
    live in a git working tree (an installed copy), in which case no
    revision can be derived and none is claimed.
    """
    import subprocess
    try:
        out = subprocess.run(
            ['git', 'rev-parse', 'HEAD'],
            cwd=Path(__file__).resolve().parent,
            capture_output=True, text=True, timeout=10)
    except Exception:
        return None
    revision = out.stdout.strip()
    return revision if out.returncode == 0 and revision else None
MARKER = re.compile(r'season-[0-9]+(?:-[0-9a-f]+)?')


def marker(root):
    name = (root/'LATEST').read_text().strip()
    if not MARKER.fullmatch(name) or not (root/name).is_dir():
        raise ValueError('invalid checkpoint marker')
    if any((root/('events.sqlite'+suffix)).exists() for suffix in ('-journal','-wal','-shm')):
        raise ValueError('event journal is not idle; finish/recover the transaction first')
    return name


def files(root, name):
    # Historical checkpoint directories and orphan chunks are not needed by
    # play.read or run.fork. The SQLite file itself is retained byte-for-byte.
    selected = {root/'LATEST'}
    for directory in (root/name, root/'origins', root/'evolution_rules', root/'gate_inputs'):
        if directory.is_dir():
            if directory.is_symlink():raise ValueError('symlink in experiment inputs')
            for f in directory.rglob('*'):
                if f.is_symlink():raise ValueError('symlink in experiment inputs')
                if f.is_file() and '__pycache__' not in f.parts:selected.add(f)
    # The gate decision log and the unabsorbed failed-batch sidecar are
    # run-root files, not checkpoint files, but both carry inputs that
    # cannot be recomputed; sealing without them would let a restore
    # diverge while every sealed hash still matches (#19, #24).
    for filename in ('events.sqlite','plan.json',origin_archive.POLICY,
                     gate_log.NAME,residuals.FAILED_BATCH_FILE):
        if (root/filename).exists():selected.add(root/filename)
    # The failed-batch residual sidecar is absorbed into residual_log on
    # read and read back by observation, so a seal that omits it does not
    # reproduce the same residual observations (B7).
    if residuals.failed_path(root).exists():
        selected.add(residuals.failed_path(root))
    selected.update(event_archive.files(root))
    selected.update(chunk_storage.referenced(root,name))
    # Packed chunks are fingerprinted through their pack files + index
    # (the index names exactly which byte ranges belong to the run).
    packs_dir = root/'chunks'/'packs'
    if packs_dir.is_dir():
        selected.update(f for f in packs_dir.iterdir() if f.is_file())
    if chunk_storage._index_path(root).is_file():
        selected.add(chunk_storage._index_path(root))
    for f in selected:
        if not f.is_file() or f.is_symlink() or not f.resolve().is_relative_to(root):
            raise ValueError(f'missing or unsafe experiment file: {f}')
    return sorted(selected)


def fingerprint(root, name):
    rows={}
    for f in files(root,name):
        before=f.stat()
        with f.open('rb') as source:
            h=hashlib.sha256()
            for block in iter(lambda:source.read(1024*1024),b''):h.update(block)
            digest=h.hexdigest()
        after=f.stat()
        if (before.st_size,before.st_mtime_ns)!=(after.st_size,after.st_mtime_ns):
            raise ValueError(f'experiment changed during verification: {f}')
        rows[f.relative_to(root).as_posix()]={'bytes':after.st_size,'sha256':digest}
    if marker(root)!=name:raise ValueError('checkpoint changed during verification')
    return rows


def journal_check(root, name, sequence, world=None):
    """Full journal verification; returns what was actually covered.

    The returned status distinguishes a journal that was never there
    from one that exists but covers nothing (#21). A world carrying an
    event-archive marker without its events.sqlite has *lost* history
    and is refused, not classified as absent.
    """
    path=root/'events.sqlite'
    if not path.exists():
        if sequence:
            raise ValueError('event journal is missing but the '
                             'checkpoint records events; history is '
                             'lost, not absent')
        if world is not None and world.get('event_archive'):
            raise ValueError('event journal is missing but the world '
                             'carries an event archive marker; history '
                             'is lost, not absent')
        return {'status':'absent','segments':0,'sequence_checked':False}
    with sqlite3.connect(path.as_uri()+'?mode=ro',uri=True) as db:
        if db.execute('PRAGMA quick_check').fetchall()!=[('ok',)]:
            raise ValueError('SQLite integrity check failed')
        rows,_=event_journal.lineage(db,name)
        for left,right in zip(rows,rows[1:]):
            if left[3]+1!=right[2]:raise ValueError('journal lineage gap')
        for _,segment,first,last in rows:
            event_archive.check_coverage(root,db,segment,first,last,full=True)
        if rows and rows[-1][3]!=sequence:raise ValueError('journal sequence does not match checkpoint')
    if not rows:
        return {'status':'empty_lineage','segments':0,'sequence_checked':False}
    return {'status':'verified','segments':len(rows),'sequence_checked':True}


def seal(root, *, code_revision=None, loader=None):
    root=Path(root).resolve();name=marker(root)
    if not (root/'evolution_rules').is_dir():
        raise ValueError('seal an independent run with bundled evolution_rules')
    if loader is None:
        from run import load as loader
    w,_=loader(root)
    journal=journal_check(root,name,w['event_seq'],world=w)
    if code_revision is None:
        code_revision=current_code_revision()
        revision_basis=('derived from the working tree at seal time; '
                        'verify() checks it against the verifying code'
                        if code_revision is not None else
                        'not recorded: no revision could be derived '
                        'and the caller declared none')
    else:
        revision_basis=('caller-declared; not verified against '
                        'the code that ran or verifies this seal')
    data={'version':1,'checkpoint':name,'period':w['period'],'event_seq':w['event_seq'],
          'code_revision':code_revision,
          'code_revision_basis':revision_basis,
          'journal':journal,
          'files':fingerprint(root,name)}
    chunk_storage.atomic(root/NAME,json.dumps(data,ensure_ascii=False,indent=2).encode())
    chunk_storage.sync_dir(root)
    return data


def verify(root, *, loader=None):
    root=Path(root).resolve();name=marker(root)
    data=json.loads((root/NAME).read_bytes())
    if data.get('version')!=1 or data.get('checkpoint')!=name:
        raise ValueError('manifest does not match latest checkpoint')
    actual=fingerprint(root,name)
    if actual!=data.get('files'):
        expected=data.get('files',{})
        bad=sorted(k for k in set(actual)|set(expected) if actual.get(k)!=expected.get(k))
        raise ValueError('experiment manifest mismatch: '+', '.join(bad[:10]))
    if loader is None:
        from run import load as loader
    w,_=loader(root)
    if (w['period'],w['event_seq'])!=(data['period'],data['event_seq']):
        raise ValueError('manifest state mismatch')
    basis=data.get('code_revision_basis') or ''
    if data.get('code_revision') is not None and basis.startswith('derived'):
        current=current_code_revision()
        if current is not None and current!=data['code_revision']:
            raise ValueError('manifest code revision mismatch: sealed '
                             f"under {data['code_revision']}, verifying "
                             f'under {current}')
    journal=journal_check(root,name,w['event_seq'],world=w)
    recorded=data.get('journal')
    if recorded is not None and recorded!=journal:
        raise ValueError('manifest journal coverage mismatch: '
                         f'sealed {recorded}, now {journal}')
    if marker(root)!=name:raise ValueError('checkpoint changed during verification')
    return data
