"""Local observed contacts support group-origin innovation, never omniscient trends.

Two modelling assumptions are deliberate and load-bearing:

- Each recorded contact snapshots the peer's occupation at contact time,
  so later displays never relabel a past contact with a current job (B8).
  Rows written before the snapshot existed fall back to the peer's
  current occupation.
- The contact memory is finite by design: only the last two periods and
  at most HISTORY_LIMIT most recent contacts are kept (B9). Detection
  therefore depends on contact order -- repeated contact with one peer
  can push older distinct peers out and defeat the distinct-peer
  threshold. This bounded memory is a model assumption, not a bug.
"""
from collections import defaultdict

HISTORY_LIMIT = 32

def _occupation(w,j):
    return w['actors'][j].get('occupation') or w['actors'][j]['name']

def record(w,a,b,kind):
    if a==b or w['actors'][a]['location']!=w['actors'][b]['location']:return
    for k,j in ((a,b),(b,a)):
        rows=w['actors'][k].setdefault('observed_contacts',[])
        rows.append(dict(period=w['period'],peer=j,activity=kind,
                         occupation=_occupation(w,j)))
        w['actors'][k]['observed_contacts']=[x for x in rows if x['period']>=w['period']-1][-HISTORY_LIMIT:]
def signals(w,k):
    a=w['actors'][k];groups=defaultdict(dict)
    for x in a.get('observed_contacts',[]):
        if x['period']>=w['period']-1:groups[x['activity']].setdefault(x['peer'],x.get('occupation'))
    return [dict(activity=kind,distinct_peers=len(js),peers=[dict(id=j,occupation=occupation if occupation is not None else _occupation(w,j)) for j,occupation in sorted(js.items())[:6]]) for kind,js in sorted(groups.items()) if len(js)>=2]
def context(w,k):
    a=w['actors'][k]
    occupations={x['peer']:x.get('occupation') for x in a.get('observed_contacts',[])}
    return dict(actor_type=a['type'],observed_patterns=signals(w,k),
      known_contacts=[dict(id=j,occupation=occupations[j] if occupations.get(j) is not None else _occupation(w,j),relationship=w['ties'][k+':'+j]['kind']) for j in list(dict.fromkeys(x['peer'] for x in a.get('observed_contacts',[])[-8:])) if k+':'+j in w['ties']])
def trigger(w,k,rng):
    a=w['actors'][k]
    if a.get('last_collective_request',-99)>=w['period']-3:return False
    patterns=signals(w,k)
    strong=any(x['distinct_peers']>=3 for x in patterns)
    if not strong:return False
    # A locally observed repeated practice can invite a collective proposal.
    return rng(w,f'collective-novelty:{w["period"]}:{k}').random()<(.16 if a['type']=='organization' else .08)
