"""Bereavement and inheritance: bond depth to the dead decides who grieves, who inherits, and a decaying mourning state."""
from affect_dynamics import VECTORS,DIMS
THRESHOLD=.5   # minimum depth to count as bereaved
DECAY=.85      # mourning retained per quarter (about 0.52 after 4 quarters, 0.27 after 8)
def depth(w,dead,k):
    """How close k was to dead: mean(trust,affinity) of the stronger tie direction, +.3 family, +.2 spouse/parent/child. Not capped."""
    best=0.
    for key,kin in ((dead+':'+k,False),(k+':'+dead,True)):
        t=w['ties'].get(key)
        if t:best=max(best,(t['trust']+t['affinity'])/2+(.3 if t['kind']=='family' else 0))
    a,b=w['actors'].get(dead,{}),w['actors'].get(k,{})
    if a.get('spouse')==k or dead in b.get('parents',[]) or k in a.get('parents',[]):best+=.2
    return best
def bereaved(w,dead,live):
    """Living people tied to the dead with depth >= THRESHOLD, regardless of where they live: [(k,depth)]."""
    out=[]
    for k in sorted(set(w.get('neighbors',{}).get(dead,[]))|{x[:-len(dead)-1] for x in w['ties'] if x.endswith(':'+dead)}):
        b=w['actors'].get(k)
        if b and b['type']=='person' and live(b):
            d=depth(w,dead,k)
            if d>=THRESHOLD:out.append((k,d))
    return out
def mourn(w,dead,live):
    """Add to each bereaved person's mourning level (capped at 1)."""
    for k,d in bereaved(w,dead,live):
        m=w.setdefault('mourning',{});level=level_of(w,k)
        m[k]=dict(level=min(1.,level+min(1.,d)*.5),period=w['period'],of=(m.get(k,{}).get('of',[])+[dead])[-4:])
def mourn_parents(w,parents,dead=None):
    """A minor died: each living parent grieves at full depth (children have no ties of their own).

    When the caller knows the dead minor's id it is appended to the
    mourning record's `of` list, as mourn() does for adult deaths, so
    the cause of a parent's mourning stays traceable.
    """
    for k in parents:
        m=w.setdefault('mourning',{})
        of=m.get(k,{}).get('of',[])
        if dead is not None:of=(of+[dead])[-4:]
        m[k]=dict(level=min(1.,level_of(w,k)+.5),period=w['period'],of=of)
def level_of(w,k):
    m=w.get('mourning',{}).get(k)
    return m['level']*DECAY**max(0,w['period']-m['period']) if m else 0.
def vector(w,k):
    """Mourning as a sadness-shaped affect vector, added to the person's affect snapshot."""
    l=level_of(w,k)
    return {d:l*c for d,c in zip(DIMS,VECTORS['悲しみ'])} if l>.01 else None
