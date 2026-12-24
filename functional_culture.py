"""Branch-local, observed artifact dependencies. No global technology unlock."""
import re

import econ_base

INSTRUCTION = ('functional_artifacts は発案時点に本人が知る実在の成果物。'
               '必要なら schema 2 の各 rule に artifact_inputs=[{"source":"創発ID","kind":"品種"}] を指定できる。'
               '実践者がその成果物を所有・取得している場合にだけ実行される。'
               '再利用条件であり消費はしない。必要な場合だけ指定し、架空の依存先を作らない。')
LIMIT=12

def enabled(w):
    return w.get('functional_culture_version')==1

def configure(w):
    if not w.get('adaptive_version'):
        raise ValueError('functional culture requires v6')
    w['functional_culture_version']=1

def valid_source(source):
    return isinstance(source,str) and re.fullmatch(r'[0-9]+:[A-Za-z0-9]+',source) is not None

def validate_inputs(rows):
    import reforms
    if not isinstance(rows,list) or len(rows)>8:
        raise ValueError('artifact_inputs must contain at most eight prerequisites')
    seen=set()
    for row in rows:
        if not isinstance(row,dict) or set(row)!={'source','kind'} or not valid_source(row['source']) or not isinstance(row['kind'],str) or row['kind'] not in reforms.RECIPES:
            raise ValueError('invalid artifact prerequisite')
        key=row['source'],row['kind']
        if key in seen:raise ValueError('duplicate artifact prerequisite')
        seen.add(key)

def requirements(spec):
    return [row for rule in spec.get('rules',[]) for row in rule.get('artifact_inputs',[])]

def validate_origin(w,q,rows):
    if not rows:return
    if not enabled(w) or q is None:
        raise ValueError('artifact dependency requires functional culture and a frozen request')
    known={(o['source'],o['kind']) for o in q['view'].get('functional_artifacts',[])}
    if any((r['source'],r['kind']) not in known for r in rows):
        raise ValueError('artifact dependency not known at innovation origin')

def access(a,k,oid,o):
    parts=econ_base.holding_parts(a,k,o)
    return parts['inventory']>0 or parts['owner_stock']>0

def view(w,k):
    a=w['actors'][k];slots={};out=[]
    for oid in reversed(a['known_objects']):
        o=w['objects'].get(oid)
        if not o or 'innovation_artifact' not in o:continue
        source=o['innovation_artifact']['source'];key=(source,o['kind'])
        usable=access(a,k,oid,o)
        if key in slots:
            i=slots[key]
            if not usable or out[i]['usable']:continue
        elif len(out)<LIMIT:
            i=len(out);slots[key]=i;out.append(None)
        else:continue
        out[i]=dict(id=oid,source=source,kind=o['kind'],topic=o['topic'],usable=usable)
        if len(out)==LIMIT and all(x['usable'] for x in out):break
    return out

def resolve(w,k,rows):
    """Resolve only the acting subject's local knowledge, never world objects."""
    a=w['actors'][k]
    needed={(x['source'],x['kind']) for x in rows};found={}
    for oid in reversed(a['known_objects']):
        o=w['objects'].get(oid)
        if not o or 'innovation_artifact' not in o:continue
        key=o['innovation_artifact']['source'],o['kind']
        if key in needed and key not in found and access(a,k,oid,o):
            found[key]=oid
            if len(found)==len(needed):break
    if len(found)!=len(needed):return None
    return [found[x['source'],x['kind']] for x in rows]

def produced(w,api,k,oid,source,inputs):
    if not enabled(w) or not valid_source(source):return
    w['objects'][oid]['innovation_artifact']=dict(source=source,inputs=list(inputs))
    api.log(w,'innovation_artifact_created',actor=k,object=oid,innovation=source,inputs=list(inputs))
