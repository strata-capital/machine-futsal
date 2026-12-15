"""Causal initial models. Parameters are provisional, not validated superiority."""
from collections import defaultdict
from functools import lru_cache
from math import comb, exp, isfinite
from statistics import mean

def poisson(mu):
    if not isfinite(mu) or not 0 < mu <= 30:
        raise ValueError("invalid goal rate")
    p = exp(-mu)
    values = [p]
    for k in range(1, 150):
        p *= mu / k
        values.append(p)
        if k > mu and p < 1e-14:
            break
    total = sum(values)
    return [p / total for p in values]

def goal_probabilities(home, away):
    a, b = poisson(home), poisson(away)
    h = sum(p * sum(b[:i]) for i, p in enumerate(a))
    d = sum(x*y for x,y in zip(a,b))
    return h, d, max(0., 1-h-d)

def set_scores(p, target):
    if not 0 < p < 1 or target < 2:
        raise ValueError("invalid set format")
    out = []
    for side, q in enumerate((p, 1-p)):
        for loser in range(target-1):
            out.append((side, target+loser, comb(target+loser-1,loser)*q**target*(1-q)**loser))
    tie = comb(2*(target-1),target-1)*(p*(1-p))**(target-1)
    for k in range(100):
        out.extend(((0,2*target+2*k,tie*p*p),(1,2*target+2*k,tie*(1-p)**2)))
        tie *= 2*p*(1-p)
        if tie < 1e-13:
            break
    return out

@lru_cache(maxsize=128)
def total_distribution(p, best_of=5, target=25, deciding=15):
    if best_of not in (3,5) or deciding < 2 or target < 2:
        raise ValueError("unsupported format")
    need = best_of//2+1
    ordinary, final = set_scores(p,target),set_scores(p,deciding)
    states = {(0,0,0):1.}
    totals = defaultdict(float)
    while states:
        nxt = defaultdict(float)
        for (h,a,total),mass in states.items():
            for side,points,weight in final if h == a == need-1 else ordinary:
                hh,aa=h+(side==0),a+(side==1)
                if hh==need or aa==need:
                    totals[total+points]+=mass*weight
                else:
                    nxt[hh,aa,total+points]+=mass*weight
        states=nxt
    norm=sum(totals.values())
    return tuple(sorted((k,v/norm) for k,v in totals.items()))

def over_line(distribution, minimum):
    if not 0 < minimum < 1 or not distribution:
        raise ValueError("invalid selection policy")
    tail=0.
    for total,p in reversed(distribution):
        tail+=p
        if tail>=minimum:
            return total-.5, min(tail,1-1e-12)
    raise ValueError("incomplete distribution")

def history_for(fixture, history, as_of):
    return [r for r in history if r["scope"]==fixture["scope"]
            and r["start"]<as_of and r["observed"]<=as_of
            and r["status"]=="finished"]

def team_games(team, rows, window=12):
    return sorted((r for r in rows if team in (r["home_id"],r["away_id"])),
                  key=lambda r:r["start"])[-window:]

def team_rates(team, rows, prior, window=12, prior_strength=4.):
    games=team_games(team,rows,window)
    scored,conceded=[],[]
    for r in games:
        h,a=r["regulation"]
        if team!=r["home_id"]:
            h,a=a,h
        scored.append(h)
        conceded.append(a)
    n=len(games)
    return (sum(scored)+prior_strength*prior)/(n+prior_strength),(sum(conceded)+prior_strength*prior)/(n+prior_strength),n

def predict(f, history, as_of, minimum, offset=0., *, window=12, prior_strength=None, target_selection=None, target_line=None):
    from .calibration import adjust
    if f["start"]<=as_of or f["status"]!="notstarted":
        return {"reason":"FIXTURE_NOT_PREMATCH"}
    rows=history_for(f,history,as_of)
    h,a=f["home_id"],f["away_id"]
    if not team_games(h,rows) or not team_games(a,rows):
        return {"reason":"NO_USABLE_TEAM_EVIDENCE"}
    if f["variant"]=="volleyball":
        def points(team):
            won=total=0
            for r in team_games(team,rows,window):
                for x,y in r["sets"]:
                    won+=x if team==r["home_id"] else y
                    total+=x+y
            strength=50. if prior_strength is None else prior_strength
            return (won+strength/2)/(total+strength)
        p=round(max(.05,min(.95,(points(h)+1-points(a))/2)),4)
        dist=total_distribution(p,f["best_of"],f["target"],f["deciding"])
        line,raw=over_line(dist,adjust(minimum,-offset)) if target_line is None else (target_line,sum(w for x,w in dist if x>target_line))
        prob=adjust(raw,offset)
        return {"selection":"OVER","line":line,"probability":prob,
                "raw_probability":raw,"expected":sum(x*w for x,w in dist),"rally_probability":p,
                "market":"GAME_TOTAL_OVER","model":"set-distribution-v1"}
    usable=[r for r in rows if r["regulation"] is not None]
    if not team_games(h,usable) or not team_games(a,usable):
        return {"reason":"NO_REGULATION_HISTORY"}
    prior=max(.15,mean((r["regulation"][0]+r["regulation"][1])/2 for r in usable))
    strength=4. if prior_strength is None else prior_strength
    ha,hd,hn=team_rates(h,usable,prior,window,strength)
    aa,ad,an=team_rates(a,usable,prior,window,strength)
    hp,draw,ap=goal_probabilities(min(30,max(.01,(ha+ad)/2)),
                                 min(30,max(.01,(aa+hd)/2)))
    selection,prob=(h,hp) if hp>=ap else (a,ap)
    if target_selection is not None:
        selection,prob=(h,hp) if target_selection==h else (a,ap)
    raw=prob
    prob=adjust(raw,offset)
    forecast={"selection":selection,"line":None,"probability":prob,
              "raw_probability":raw,"draw":draw,"samples":[hn,an],"market":"MATCH_WINNER",
              "model":"regulation-goals-v1"}
    if prob<minimum:
        forecast["reason"]="BELOW_PROBABILITY_FLOOR"
    return forecast

def outcome(f, prediction):
    if f["status"]=="canceled":
        return {"won":None,"void":True,"void_reason":"SOURCE_CANCELED"}
    if f["status"]!="finished":
        return None
    if prediction["market"]=="GAME_TOTAL_OVER":
        if not f["sets"]:
            return None
        total=sum(x+y for x,y in f["sets"])
        return {"won":total>prediction["line"],"actual_value":total}
    if f["regulation"] is None:
        return None
    h,a=f["regulation"]
    winner=f["home_id"] if h>a else f["away_id"] if a>h else None
    return {"won":winner==prediction["selection"],"winner_id":winner}
