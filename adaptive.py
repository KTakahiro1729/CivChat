"""Delayed innovation semantics, immutable origin snapshots, deterministic gates.

Declared treatment content of the adaptive timing mode: a held
request is not inert while it waits for interpretation. prepare()
seeds a provisional phenomenon and immediately applies its
post-season pressure to the actor's bias, before any semantic
resolution. An adaptive-vs-immediate comparison therefore
contrasts not only *when* a request is interpreted but also
whether this provisional phenomenon and bias pressure exist at
all; the pre-resolution behaviour change is part of the adaptive
treatment as designed, and effect claims must be read that way.
"""
from pathlib import Path
from copy import deepcopy
import hashlib,json,os,tempfile,shutil
import dynamics,phenomena

def enabled(w):return dynamics.enabled(w)
def mode(w):return w.get('innovation_timing','adaptive')
def configure(w,timing='adaptive'):
    if timing not in ('adaptive','immediate'):raise ValueError('invalid timing')
    w['adaptive_version']=1;w['innovation_timing']=timing;w['social_dynamics_version']=1

def file_digest(path):
    digest=hashlib.sha256()
    with path.open('rb') as source:
        for chunk in iter(lambda:source.read(1024*1024),b''):
            digest.update(chunk)
    return digest.hexdigest()

def serialize_origin(w, *, as_bytes=True):
    # The top-level encoder is intentionally equivalent to json.dumps(w,...).
    # Record byte locations of complete request and period fields while writing.
    raw=bytearray(b'{');ranges={}
    for n,(key,value) in enumerate(w.items()):
        if n:raw.extend(b',')
        start=len(raw)
        raw.extend(json.dumps(key,ensure_ascii=False,separators=(',',':')).encode())
        raw.extend(b':')
        raw.extend(json.dumps(value,ensure_ascii=False,separators=(',',':')).encode())
        if key in ('requests','period'):ranges[key]=[start,len(raw)]
    raw.extend(b'}')
    return (bytes(raw) if as_bytes else raw),ranges


def capture(root,w,p,qs):
    if not qs:return
    if root is None:raise ValueError('v6 creation requires a run directory')
    # Observational claims are deliberately absent from creation inputs and their hashes.
    if 'opaque_interpretations' in w:w={k:v for k,v in w.items() if k!='opaque_interpretations'}
    raw,ranges=serialize_origin(w,as_bytes=False)
    digest=hashlib.sha256(raw).hexdigest()
    d=Path(root)/'origins'/digest
    if not d.exists():
        tmp=d.with_name(d.name+'.tmp');tmp.mkdir(parents=True,exist_ok=True)
        import chunk_storage
        chunk_storage.write(tmp/'world.json',raw,digest=digest)
        if p:p.export(tmp/'physics',compact=True)
        files={str(f.relative_to(tmp)):file_digest(f) for f in tmp.rglob('*') if f.is_file()}
        (tmp/'manifest.json').write_text(json.dumps(dict(period=w['period'],sha256=digest,requests=[q['id'] for q in qs],files=files,json_ranges=ranges),ensure_ascii=False))
        tmp.rename(d)
    for q in qs:q['origin_snapshot']=digest


def origin_format(directory,manifest):
    import origin_archive
    version=manifest.get('origin_format',1)
    if type(version) is not int or version not in (1,2):
        raise ValueError('unknown origin format')
    # A v2 origin cannot be downgraded by altering its outer metadata.
    if (directory/origin_archive.FILE).is_file()!=(version==2):
        raise ValueError('origin format mismatch')
    return version


def read_fields(directory,manifest,digest,fields=None,*,verified=None):
    import origin_archive
    return origin_archive.read(directory,digest,fields,verified=verified,scope=manifest['requests'])


def is_origin(q):
    digest=q.get('origin_snapshot','')
    return isinstance(digest,str) and len(digest)==64 and all(c in '0123456789abcdef' for c in digest)

def origin(root,q,verify_files=False,cache=None):
    if not is_origin(q):raise ValueError('not a v6 origin snapshot')
    d=Path(root)/'origins'/q['origin_snapshot']
    key=(str(d.resolve()),verify_files)
    if cache is not None and key in cache:
        w,manifest,index=cache[key]
    else:
        manifest=json.loads((d/'manifest.json').read_text())
        if origin_format(d,manifest)==2:
            w=read_fields(d,manifest,q['origin_snapshot'])
        else:
            from checkpoint_storage import read_bytes
            raw=read_bytes(d/'world.json')
            if hashlib.sha256(raw).hexdigest()!=q['origin_snapshot']:raise ValueError('origin checksum mismatch')
            w=json.loads(raw)
        index={x['id']:x for x in w['requests']}
        if cache is not None:cache[key]=(w,manifest,index)
    if manifest['sha256']!=q['origin_snapshot'] or q['id'] not in manifest['requests']:raise ValueError('origin manifest mismatch')
    if verify_files:
        for name,digest in manifest['files'].items():
            # Migrated legacy archives retain the original manifest. The raw
            # world digest has already been verified above, and each chunk too.
            if name=='world.json.gz' and not (d/name).exists() and (d/'world.json.chunks').is_file():
                continue
            f=(d/name).resolve()
            if not f.is_relative_to(d.resolve()) or file_digest(f)!=digest:raise ValueError('origin component mismatch')
    old=index.get(q['id'])
    if old is None:raise ValueError('origin request missing')
    # Invariant fields of a request at capture time are id, actor,
    # period and view (status and later fields legitimately move).
    # All four are checked; a snapshot whose actor was rewritten
    # is not the origin of this request.
    if old['view']!=q['view'] or w['period']!=q['period'] or old.get('actor')!=q.get('actor'):raise ValueError('origin mismatch')
    return w


def verify_origins(root, requests, *, verified=None):
    """Frozen-request validation without materializing unrelated world history.

    Range hints are generated by capture from complete top-level fields; the
    full content hash and every chunk are still checked for v1. V2 authenticates
    only the requested fields; use origin() for a full world scan. Legacy manifests and
    full origin inspection use the original decoder.
    """
    from collections import defaultdict
    import chunk_storage
    groups=defaultdict(list)
    for q in requests:
        if not is_origin(q):raise ValueError('not a v6 origin snapshot')
        groups[q['origin_snapshot']].append(q)
    for digest,qs in sorted(groups.items()):
        d=Path(root)/'origins'/digest
        manifest=json.loads((d/'manifest.json').read_text())
        if origin_format(d,manifest)==2:
            frozen=read_fields(d,manifest,digest,('requests','period'),verified=verified)
            index={q['id']:q for q in frozen['requests']}
            for q in qs:
                old=index.get(q['id'])
                if (manifest['sha256']!=digest or q['id'] not in manifest['requests']
                    or old is None or old['view']!=q['view'] or old.get('actor')!=q.get('actor') or frozen['period']!=q['period']):
                    raise ValueError('origin mismatch')
            continue
        ranges=manifest.get('json_ranges')
        # Preserve checkpoint_storage's precedence during legacy migration.
        if (not isinstance(ranges,dict) or set(ranges)!={'requests','period'}
            or (d/'world.json').is_file() or (d/'world.json.gz').is_file()
            or not chunk_storage.reference(d/'world.json').is_file()):
            cache={}
            for q in qs:origin(root,q,cache=cache)
            continue
        fields=chunk_storage.read_ranges(d/'world.json',ranges,digest,verified=verified)
        period=json.loads(b'{'+fields['period']+b'}')
        frozen=json.loads(b'{'+fields['requests']+b'}')
        if set(period)!={'period'} or set(frozen)!={'requests'}:raise ValueError('origin projection mismatch')
        index={q['id']:q for q in frozen['requests']}
        for q in qs:
            old=index.get(q['id'])
            if (manifest['sha256']!=digest or q['id'] not in manifest['requests']
                or old is None or old['view']!=q['view'] or old.get('actor')!=q.get('actor') or period['period']!=q['period']):
                raise ValueError('origin mismatch')


def mark_blocked(w,rid,reason):
    q=next(q for q in w['requests'] if q['id']==rid and q['status']=='held')
    if not isinstance(reason,str) or not reason.strip():raise ValueError('reason required')
    q['blocked_reason']=reason

def trigger(w,q):
    if q.get('blocked_reason'):return 'unsupported_effect'
    if mode(w)=='immediate':return 'immediate'
    f=phenomena.state(w)['items'][q['provisional']]
    hist=f['history']
    if w.get('emergence_version'):
        # Timing of interpretation is separate from eventual significance.
        # Even extinct/quiet processes retain their origin for the batch.
        if w['period']>=q['deadline']:return 'deadline'
        return None
    if not f['members'] or f['status']=='extinct':return 'expired'
    if w['period']>=q['deadline']:
        if f['status']=='dormant' and len(hist)>=2 and all(x['strength']<.025 for x in hist[-2:]):return 'expired'
        return 'deadline'
    if f['strength']>=.65:return 'high_impact'
    if len(f['members'])>=12 or (len(hist)>=2 and hist[-1]['strength']-hist[-2]['strength']>=.16):return 'surge'
    return None

def prepare(w,p,api,root):
    if not enabled(w):return
    qs=[q for q in w['requests'] if q['status']=='pending' and q['period']==w['period']]
    capture(root,w,p,qs)
    for q in qs:
        k=q['actor'];rid=q['id'];q['view']=deepcopy(q['view']);w['pending_actors'].pop(k);q['status']='held'
        q['deadline']=((q['period']+3)//4)*4
        if mode(w)=='adaptive':
            r=api.rng(w,'adaptive-origin:'+rid);amp=dynamics.magnitude(r)
            if w.get('emergence_version'):
                import emergence
                vec=emergence.vector(q['view'].get('opportunity_evidence',{}))
            else:vec={d:r.uniform(-1.,1.) for d in phenomena.DIMS}
            fid=phenomena.seed(w,k,'deferred_innovation',rid,vec,amp)
            q['provisional']=fid
            # Apply the origin's immediate post-season pressure during the next
            # decision opportunities, without waiting for one more season.
            ps=phenomena.state(w);f=ps['items'][fid]
            bias=ps['bias'].setdefault(k,phenomena.ZERO.copy())
            for d in phenomena.DIMS:bias[d]=max(-.35,min(.35,bias[d]+f['vector'][d]*amp*.25))
            api.log(w,'innovation_held',actor=k,request=rid,phenomenon=fid,amplitude=amp,_period=w['period'])
    for q in w['requests']:
        if q['status']!='held':continue
        reason=trigger(w,q)
        if reason=='expired':
            q.update(status='expired_uninterpreted',resolution_period=w['period'],gate_reason=reason)
            api.log(w,'innovation_expired',actor=q['actor'],request=q['id'],_period=w['period'])
        elif reason:
            q.update(status='ready_semantic',gate_reason=reason)
            api.log(w,'innovation_semantic_due',actor=q['actor'],request=q['id'],reason=reason,_period=w['period'])
    activate(w)
def activate(w):
    if not enabled(w):return None
    if any(q['status']=='pending' for q in w['requests']):return None
    q=next((q for q in w['requests'] if q['status']=='ready_semantic'),None)
    if q:
        q['status']='pending';w['pending_actors'][q['actor']]=q['id']
    return q
def decision(w,q):
    return dict(request=q['id'],period=w['period'],view=deepcopy(q['view']),votes=[],allowed=[],source='upper',local_choice='free_innovation')
def context(w,q):
    f=phenomena.state(w)['items'].get(q.get('provisional'))
    return dict(origin_period=q['period'],snapshot=q['origin_snapshot'],gate_reason=q['gate_reason'],deadline=q['deadline'],observed=deepcopy({k:f[k] for k in ('id','strength','peak','peak_members','status','history','vector')} if f else {}))
def resolved(w,q,row,api):
    q['resolution_period']=w['period']
    if q.get('provisional'):
        phenomena.annotate(w,q['provisional'],row['name'])
    import semantics
    semantics.assign(w,'innovation',q['id'],'name',row['name'],[q['origin_snapshot']])
    semantics.assign(w,'innovation',q['id'],'idea',row['idea'],[q['origin_snapshot']])
    rec=w['innovations'][-1];rec.update(origin_period=q['period'],origin_snapshot=q['origin_snapshot'])
    api.log(w,'innovation_semantic_resolved',actor=q['actor'],request=q['id'],origin_period=q['period'],_period=w['period'])
def audit(w,root=None):
    if not enabled(w):return
    implemented={i['id'] for i in w.get('innovations',[])}
    for q in w['requests']:
        if not is_origin(q):continue # legacy records, including v5.9 experimental snapshot paths
        assert q['deadline']>=q['period'] if 'deadline' in q else True
        if q.get('provisional'):assert q['provisional'] in phenomena.state(w)['items']
        if root is not None:assert (Path(root)/'origins'/q['origin_snapshot']/'manifest.json').is_file()
        if q['status']=='expired_uninterpreted':assert q['id'] not in implemented
    if w['period']%4==0:
        assert not any(q['status']=='held' and q['deadline']<=w['period'] for q in w['requests'])
