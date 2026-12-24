"""Yearly deaths of minors (infants, children, teens). Worlds with w['minor_mortality'] only."""
# yearly death chance by age at the year end: (first age, chance). Design assumptions, not calibrated.
HAZARD=((0,.05),(1,.015),(5,.004))
def on(w):return w.get('minor_mortality')
def chance(age):return next(h for a,h in reversed(HAZARD) if age>=a)
def year(w,first_random,factor,pay,log,live,region_of,mourn=None):
    """Kill minors by age hazard x food factor. Returns {region: deaths}. Run before community.year ages the children."""
    out={}
    for cid,c in w['children'].items():
        if c.get('adult') or c.get('born')==w['period']:continue
        r=region_of(c['location'])
        if first_random(w,f'minor_death:{w["period"]}:{cid}')>=min(.5,chance(c['age'])*factor(w,r)):continue
        carers=[k for k in c['parents'] if k in w['actors'] and live(w['actors'][k])]
        # The whole balance leaves the dead minor's account: to a
        # surviving carer when there is one, otherwise to the
        # background sector -- the same sink society.inherit uses
        # for an adult estate with no taker (review110 B-15).
        # Leaving it in place stranded it where no one could reach
        # it and the money total still reconciled.
        if w['money'].get(cid,0)>0:pay(w,cid,carers[0] if carers else 'BACKGROUND',w['money'][cid],'子の遺産' if carers else '子の遺産の背景世帯移管')
        c['adult']='dead';c['died']=w['period']   # truthy: every "minor" filter skips it
        log(w,'death',actor=cid,age=c['age'],child=cid,parents=c['parents'])
        if mourn:mourn(carers,cid)
        out[r]=out.get(r,0)+1
    return out
