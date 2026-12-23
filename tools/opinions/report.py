"""Step 2 of look.py: how often is a find real, and what remains when the other finder has to agree? report.py <folder with the parts>"""
import json,sys
from pathlib import Path
from collections import defaultdict
R=[r for f in Path(sys.argv[1]).glob("*/part-*.json") for r in json.loads(f.read_text())]
g=lambda r:r["group"].split(":")[0]
n=defaultdict(int)
for r in R: n[g(r)]+=1
print(dict(n))
ROAD={"car","truck","bus","train","motorcycle","bicycle"}
def iou(a,b):
    w=min(a[0]+a[2],b[0]+b[2])-max(a[0],b[0]); h=min(a[1]+a[3],b[1]+b[3])-max(a[1],b[1])
    return 0 if w<=0 or h<=0 else w*h/(a[2]*a[3]+b[2]*b[3]-w*h)
cls={"car":{"Car","Taxi","Limousine","Van","Ambulance","Truck","Bus"},"train":{"Train"}}
for m in ("l","s","o2"):
    for kind,labs in (("train",{"train"}),("car",{"car","truck","bus"})):
        for t in (.3,.5,.7):
            fp=sum(any(d[0] in labs and d[1]>=t for d in r["whole"].get(m,[])) for r in R if g(r)=="scene")
            tru=[(r,b) for r in R if g(r) in ("train","car") for b in r["true"] if b[0] in cls[kind] and b[3]*b[4]>.01]
            hit=sum(any(d[0] in labs and d[1]>=t and iou(d[2],b[1:])>.4 for d in r["whole"].get(m,[])) for r,b in tru)
            print(f"{m:3} {kind:6} conf>={t}: false on {fp}/{n['scene']} scenes ({100*fp/max(1,n['scene']):.1f} %), real found {100*hit/max(1,len(tru)):.1f} % of {len(tru)}")
print("second opinion: finds of the first (>=thr), agreement of the other on an enlarged part")
for m in ("l","s"):
    for kind,labs in (("train",{"train"}),("car",{"car","truck","bus"})):
        for t in (.3,.5,.7):
            T,F=[],[]
            for r in R:
                for a in r["again"]:
                    if a[0]==m and a[1] in labs and a[2]>=t:
                        if g(r)=="scene": F.append(a[4])
                        elif any(b[0] in cls[kind] and iou(a[3],b[1:])>.4 for b in r["true"]): T.append(a[4])
            print(f"{m} {kind:6} >={t}: real {len(T)}, false {len(F)} | "+" ".join(f"agree>={q}: {100*sum(x>=q for x in T)/max(1,len(T)):.0f}%/{100*sum(x>=q for x in F)/max(1,len(F)):.0f}%" for q in (.05,.1,.2,.3,.5)))
print("firearms without a person")
for t in (.1,.15,.3,.5):
    for w in ("w","w2","h"):
        P,N=[],[]; np_,nn=0,0
        for r in R:
            b=[(d[1],d[3].get(w,0)) for d in r["weapon"] if d[1]>=t]
            if g(r)=="firearm": P.append(max([x[1] for x in b],default=-1))
            elif g(r) in ("scene","train","car"): N.append(max([x[1] for x in b],default=-1))
        print(f"h>={t} then {w:2}: "+" ".join(f">={q}: {100*sum(x>=q for x in P)/max(1,len(P)):.0f}%/{100*sum(x>=q for x in N)/max(1,len(N)):.1f}%" for q in (0,.05,.1,.2,.3,.5)), len(P),len(N))
print("false finds:",[(r["id"],r["group"][6:],k,d[0],d[1]) for r in R if g(r)=="scene" for k,v in r["whole"].items() for d in v if d[0] in ROAD and d[1]>=.5][:40])
