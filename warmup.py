"""Prehistory warm-up: advance a throwaway copy of year 0 with emergence off, then
carry only institutions and ordinary norms into the real year-0 world.
Persons, money, ages, families, events and the RNG stream are NOT carried over."""
from copy import deepcopy

def advance_copy(w,p,years):
    import engine,adaptive,development_cycle as cycle,emotions
    if not w.get('adaptive_version'):adaptive.configure(w,'adaptive')
    cycle.configure(w,'off',require_review=False)
    if not emotions.enabled(w):emotions.initialize(w)
    # Docstring contract: emergence off. engine.step runs emergence
    # whenever emergence_version is present (novelty=False does not
    # stop it), and the copy may carry it from --mechanisms setup
    # recorded before warm-up, so drop it on the throwaway copy (A-08).
    w.pop('emergence_version',None)
    for _ in range(years*4):
        p,done=engine.step(w,p,novelty=False)
        if not done:raise ValueError('warm-up stopped at a gate')
    return w

def graft(w,warm):
    """Copy active institutions (members still alive at their site in w) and ordinary norms from warm into w."""
    import engine
    A=w['actors'];groups={};kept=0
    for rid,g in sorted(warm.get('institutions',{}).items()):
        if g.get('status','active')!='active':continue
        members=[m for m in g['members'] if m in A and engine.live(A[m]) and A[m]['location']==g['site']]
        if not members:continue
        n=deepcopy(g);n.update(members=members,founder=g['founder'] if g['founder'] in members else members[0],
                               formed=0,history=[],contributions={},inactive_seasons={})
        n.pop('phenomenon',None)
        groups[rid]=n;w['money'][n['account']]=0;kept+=1
    w['institutions']=groups
    norms=deepcopy(warm.get('ordinary_norms',{}));w['ordinary_norms']=norms
    w['marriage']=deepcopy(warm.get('marriage',{}))
    w['ordinary_coordination']={'sequence':warm.get('ordinary_coordination',{}).get('sequence',0),'last':{}}
    import civil_life
    held=0
    for k,a in A.items():
        b=warm['actors'].get(k,{}).get('life',{}).get('beliefs',{})
        if a['type']!='person' or not engine.live(a):continue
        civil_life.ensure(w,k,engine)  # same keyed init the first season would do
        for key,x in b.items():
            if key in norms:a['life']['beliefs'][key]=deepcopy(x);held+=1
    w['warmup']=dict(institutions=kept,norms=len(norms),beliefs=held,founded_in_warmup=len(warm.get('institutions',{})))
    return w['warmup']
