#!/usr/bin/env python3
"""Small-signal model used to choose the #1068 R_CZ candidates. Not evidence.

Fits a two-node loop (error-amplifier output, VOUT) to archived fleet PM, crossover
and DC gain at tt / 27 C / 3.30 V, then predicts PM for the candidate networks.
Pure algebra, no simulator. Needs numpy and scipy:
    uv run --no-project --with numpy --with scipy python sim/bin/rcz-followon-1068-model.py
"""

import json
from pathlib import Path
import numpy as np
from scipy.optimize import least_squares
W=str(Path(__file__).resolve().parents[1]/'loop-gain'/'diagnostics')+'/'
R=5.78e3  # ohm per um
Cc=150e-12
LOADS=['0mA','10uA','30uA','100uA','300uA','1mA','50mA']
RL={'0mA':1e12,'10uA':180e3,'30uA':60e3,'100uA':18e3,'300uA':6e3,'1mA':1800,'50mA':36}
CO={'0.33u':0.33e-6,'4.7u':4.7e-6}
RFB=3.1e6
def net(n):  # (R1,R2,Cb)
    return {'base':(52*R,0,0),'shelf':(26*R,806*R,18e-12),'x16':(832*R,0,0),'x2':(104*R,0,0),'x05':(26*R,0,0)}[n]
data=[]
for d,n in (('baseline','base'),('shelf','shelf')):
    for c in CO:
        for l in LOADS:
            r=json.load(open(W+f'20261221-150121-05f0458-rcz-shelf/responses/tt__{d}__{c}_10m_{l}/klt.stdout'))
            m={x['name']:x.get('value') for x in r['corners'][0]['measurements']}
            data.append((net(n),c,l,m['pm'],m['fc'],m['dc']))
for c,l,pm,fc in (('0.33u','0mA',65,332),('4.7u','0mA',60.1,56),('0.33u','1mA',9.5,58967),('4.7u','1mA',30.8,14573),('0.33u','50mA',10.1,175855),('4.7u','50mA',10.8,46777)):
    data.append((net('x16'),c,l,pm,fc,None))
for c,l,n,pm in (('0.33u','50mA','x05',79),('0.33u','1mA','x05',90.1),('4.7u','50mA','x05',87.8),('4.7u','1mA','x05',33.9),('0.33u','50mA','x2',23.7),('0.33u','1mA','x2',53.3),('4.7u','50mA','x2',54.5),('4.7u','1mA','x2',72.1)):
    data.append((net(n),c,l,pm,None,None))
def unpack(p):
    gm1,Ro1,Cg,Cgd,Cp,wp=10**p[:6]
    return gm1,Ro1,Cg,Cgd,Cp,wp,10**p[6:13],10**p[13:20]
def lg(p,netw,c,l,f):
    gm1,Ro1,Cg,Cgd,Cp,wp,gm2,ro=unpack(p); i=LOADS.index(l)
    s=2j*np.pi*f
    R1,R2,Cb=netw
    Z=R1+(R2/(1+s*R2*Cb) if R2 else 0)+1/(s*Cc)
    Y=1/Z
    go=1/ro[i]+1/RL[l]+1/RFB
    Co=CO[c]; Ye=1/(0.010+1/(s*Co))
    a=1/Ro1+s*(Cg+Cgd)+Y; b=-(s*Cgd+Y)
    cc=gm2[i]-(s*Cgd+Y); d=go+Ye+s*(Cgd+Cp)+Y
    ig=gm1/(1+s/wp)
    vo=(-cc*ig)/(a*d-b*cc)
    return -(2/3)*vo
F=np.logspace(-1,8,900)
def pmfc(p,netw,c,l):
    T=lg(p,netw,c,l,F); mag=np.abs(T)
    idx=np.where((mag[:-1]>=1)&(mag[1:]<1))[0]
    if not len(idx): return 0,1,mag[0]
    k=idx[0]; t=np.log(mag[k])/(np.log(mag[k])-np.log(mag[k+1]))
    ph=np.unwrap(np.angle(T))
    pm=180+np.degrees(ph[k]+t*(ph[k+1]-ph[k]))
    return pm,F[k]*(F[k+1]/F[k])**t,mag[0]
def res(p):
    out=[]
    for netw,c,l,pm,fc,dc in data:
        P,Fc,D=pmfc(p,netw,c,l)
        out.append((P-pm)/8)
        out.append(np.log(Fc/fc)/0.15 if fc else 0)
        out.append(np.log(D/dc)/0.05 if dc else 0)
    return np.array(out)
p0=np.log10([5e-6,1.3e8/100,20e-12,2e-12,10e-12,2*np.pi*1e6]+[2e-5,1e-4,3e-4,8e-4,2e-3,5e-3,8e-2]+[3e6,1e6,4e5,1.5e5,5e4,2e4,300])
sol=least_squares(res,p0,bounds=(p0-3,p0+3),max_nfev=300,x_scale=0.3)
p=sol.x
err=[abs(pmfc(p,n,c,l)[0]-pm) for n,c,l,pm,fc,dc in data]
print(f'fit cost {sol.cost:.1f}; PM error median {np.median(err):.1f} mean {np.mean(err):.1f} max {max(err):.1f} deg over {len(data)} archived points')

# Per-condition correction: mean measured-minus-model PM of the baseline and shelf rows.
measured={(c,l,n):pm for n,c,l,pm,fc,dc in data[:28]}
designs={'baseline':(52,0,0),'shelf':(26,806,18),'c143':(39,104,27),'c286':(78,208,27)}
print('Predicted PM (deg), corrected. 10 mohm ESR.')
print('| C_OUT / load | ' + ' | '.join(designs) + ' | correction |')
print('|---|' + '---:|'*(len(designs)+1))
for c in CO:
    for l in LOADS:
        off=np.mean([measured[c,l,net(n)]-pmfc(p,net(n),c,l)[0] for n in ('base','shelf')])
        cells=[pmfc(p,(a*R,b*R,cb*1e-12),c,l)[0]+off for a,b,cb in designs.values()]
        print(f'| {c}F / {l} | ' + ' | '.join(f'{x:.0f}' for x in cells) + f' | {off:+.0f} |')
