"""Rule-based names: open-ended generation and uniqueness by rule (docs/decisions/naming-rules.md).
Off unless w['naming_rules'] is set in the world itself. The switch is
recorded in the world (A-05, 2026-12-21 review): it used to also read
the CIVCHAT_NAMING_RULES environment variable on every call, so the
same save with the same seed could diverge with the environment and
the condition was recorded nowhere."""
import re
import naming
NUM='二三四五六七八九十'
def on(w):return bool(w.get('naming_rules'))
def base(name):return re.sub('〔[^〕]*〕$','',name)
def parts(name):return base(name).split('・')
def ordinal(n):return NUM[n-2]+'世' if 2<=n<=10 else str(n)+'世'
def unique(name,used):
    """A name already taken gets a generation mark: ミラ・ヴァルド〔二世〕. Always terminates."""
    if name not in used:return name
    n=2
    while name+'〔'+ordinal(n)+'〕' in used:n+=1
    return name+'〔'+ordinal(n)+'〕'
# --- B: open-ended generation from the region's own phonology ---
MORA=re.compile('[ァ-ヶ][ャュョァィゥェォッー]*')
SUFFIX={'リュセ':'ヴァ','ネルヴァ':'ス','オルシア':'ネ','西海諸国':'ソン','北境諸邦':'ヴィク','南湾沿岸諸国':'ディ','東方その他':'ル'}
_M={}
def model(lib,region,kind):
    """Mora Markov model of the region's own given/family names: (starts, {prev: [next...]}, all)."""
    if (region,kind) not in _M:
        starts,trans,allm=[],{},[]
        for x in lib['regions'][region][kind]:
            m=MORA.findall(x);starts.append(m[0]);allm+=m
            for p,q in zip(m,m[1:]):trans.setdefault(p,[]).append(q)
        _M[(region,kind)]=(starts,trans,allm)
    return _M[(region,kind)]
def coin(lib,region,r,t,kind='given'):
    """A new name of 2-4 morae; era phonology t['phon'] (mora -> boost) tilts the choice."""
    starts,trans,allm=model(lib,region,kind);phon=t.get('phon',{})
    def pick(c):return r.choices(c,weights=[1+phon.get(m,0) for m in c])[0]
    for _ in range(3):
        m=[pick(starts)]
        for _ in range(r.choice((1,2,2,3))):m.append(pick(trans.get(m[-1]) or allm))
        name=''.join(m)
        if name not in lib['regions'][region][kind]:break
    return name
def surname(region,P,people,r):
    """Rule-derived surname, or None to use inherit/pool/lineage. House names (C): a parent's trade becomes the family name."""
    if P['house'] and r.random()<P['house']:
        stem=re.sub('(職人|学者|者|師|家|員)$','',people[0].get('occupation','') if people else '')[:4]
        if stem:return stem
    if P.get('surname_rule')=='patronym' and people:return parts(people[0]['name'])[0]+SUFFIX.get(region,'ソン')
    return None
# --- C: era phonology drift (called once a year) ---
def drift(w,lib):
    """Each year every region may favour one mora (new names lean to it); old favours fade. Stored in the region table as 'phon'."""
    import random
    for region in lib['regions']:
        t=naming.table(w,region,lib['regions'][region]);phon=t.setdefault('phon',{})
        for m in list(phon):
            phon[m]=round(phon[m]*.9,4)
            if phon[m]<.2:del phon[m]
        rr=random.Random(f"{w.get('seed',0)}:name-drift:{w.get('year',0)}:{region}")
        if rr.random()<t.get('drift',naming.NEW['drift']):
            m=rr.choice(sorted(set(model(lib,region,'given')[2])));phon[m]=min(4,phon.get(m,0)+1.5)
