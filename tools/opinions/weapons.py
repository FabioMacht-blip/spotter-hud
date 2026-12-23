"""New weapon finder against the old one: single looks, weights, and the app's decision within 8 s. 
w = before, w2 = now, h = the finder that searches by words; simulates the looks of WeaponEvidence.swift on stored single looks.
Usage: weapons.py <folder with crops/, res/ and rough/>, next to looks/0 and looks/1"""
import json,sys,numpy as np
base=sys.argv[1]; rows={}
for sp in ("validation","test"):
    for r in json.load(open(f"{base}/crops/{sp}.json")): rows[r["file"]]=(sp,r)
L={}
for i in (0,1):
    for kind,v in json.load(open(f"looks/{i}/looks.json")).items(): L.setdefault(kind,{}).update(v)
print({k:{m:len(x) for m,x in v.items()} for k,v in L.items()})
E=[.05,.15,.3,.5,.7]; q=lambda s:np.histogram(s,[0]+E+[1.01])[0]
hs=json.load(open(base+"/res/yoloe-26l-seg.pt-gun/yoloe-26l-seg-gun.json"))
Hs={k:max([x[1] for x in hs[k] if any(z in x[0] for z in ("gun","rifle")) and (x[4]-x[2])*(x[5]-x[3])<.6],default=0) for k in rows}
Hr=json.load(open(base+"/rough/h.json"))["crop"]
I=[]
for kind,H in (("sharp",Hs),("rough",Hr)):
    for k,(sp,r) in rows.items():
        a={x[0] for x in r["arms"]}; g=1 if a&{"Rifle","Shotgun","Handgun"} else 0 if not a else None
        if g is not None: I.append((kind,"test" if sp=="test" else "choose",g,H[k],float(L[kind]["w"][k].get("0",0)),float(L[kind]["w2"][k].get("0",0))))
W={}
for m,c in (("h",3),("w",4),("w2",5)):
    llr=[]
    for kind in ("sharp","rough"):
        p,n=q([i[c] for i in I if i[0]==kind and i[1]=="choose" and i[2]]),q([i[c] for i in I if i[0]==kind and i[1]=="choose" and not i[2]])
        l=np.log(((p+.5)/(p.sum()+3))/((n+.5)/(n.sum()+3))); llr.append(l); print(m,kind,p,n,"llr",np.round(l,1))
    W[m]=np.minimum(5.2,np.mean(llr,0))
for m,c in (("w",4),("w2",5)):
    for t in (.15,.3,.5):
        print(m,f">={t}",{(k,s):f"{100*np.mean([i[c]>=t for i in I if i[0]==k and i[1]==s and i[2]]):.0f}%/{100*np.mean([i[c]>=t for i in I if i[0]==k and i[1]==s and not i[2]]):.1f}%" for k in ("sharp","rough") for s in ("choose","test")})
Wh=[-1.6,0,2.2,2.8,4.2,4.2]; Ww=[-1.2,.5,2.1,2.4,3.9,5.2]; N=30
w2=[round(float(x),1) for x in np.maximum.accumulate(W["w2"])]; w2[1]=max(w2[1],0); print("weights w2",w2)
def noisy(c,rng): x=np.maximum(0,c+rng.normal(0,1,c.shape)*(.35*c+.01)); return np.where(x<.05,0,np.minimum(x,.95))
h0=np.array([i[3] for i in I])
for name,col,ww,cap,both,T in [("old, now",4,Ww,9,0,4),("old, both",4,Ww,9,1,4),("old, cap 3.5",4,Ww,3.5,0,4)]+[(f"new{', both' if b else ''}{f', cap {c}' if c<9 else ''} T{T}",5,x,c,b,T) for x in (w2,) for c,b in ((9,0),(9,1),(3.5,0)) for T in (4,4.5,5)]+[("new, old weights",5,Ww,9,0,4),("new, old weights, both",5,Ww,9,1,4)]:
    rng=np.random.default_rng(5); H,Wv=[np.repeat(x[:,None],N,1) for x in (h0,np.array([i[col] for i in I]))]; sh=np.zeros_like(H); sw=np.zeros_like(H); hits=np.zeros_like(H); fh=np.zeros(H.shape,bool); fw=fh.copy(); t0=np.full(H.shape,np.nan); rate=2.4; ph=rng.integers(0,3,H.shape)
    for i in range(int(8*rate)):
        m=np.array(list("whc"))[(ph+i)%3]; ch,cw=noisy(H,rng),noisy(Wv,rng); f=.5**(1/rate/4)
        xh=np.where(m=="h",np.array(Wh)[np.searchsorted(E,ch,side="right")],0.); xw=np.where(m=="w",np.array(ww)[np.searchsorted(E,cw,side="right")],0.)
        if cap<9: sh=np.clip(sh*f+.6*xh,-2,cap); sw=np.clip(sw*f+.6*xw,-2,cap); s=np.clip(sh+sw,0,6)
        else: sh=np.clip(sh*f+.6*(xh+xw),0,6); s=sh
        z=s<=0; sh=np.where(z,0,sh); sw=np.where(z,0,sw); fh=(fh|(xh>0))&~z; fw=(fw|(xw>0))&~z
        hits=np.where(s>0,hits+((xh+xw)>0),0); ok=(fh&fw) if both else True
        d=(s>=T)&(hits>=2)&ok&np.isnan(t0); t0[d]=(i+1)/rate
    out=[]
    for p in (("sharp","choose"),("rough","choose"),("sharp","test"),("rough","test")):
        a,b=[np.array([i[0]==p[0] and i[1]==p[1] and i[2]==g for i in I]) for g in (1,0)]
        out.append(f"{p[0]} {p[1][:4]} {np.mean(~np.isnan(t0[a])):4.0%} {np.nanmedian(t0[a]):.1f}s/{np.mean(~np.isnan(t0[b])):.1%}")
    print(f"{name:26} | "+" | ".join(out))
