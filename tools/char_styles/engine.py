import math, sys, subprocess
from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageChops
W,H,FPS,S=1080,1920,30,2
import json, pathlib
HERE=pathlib.Path(__file__).resolve().parent
ST=NI=None
def load(style,niche):
    global ST,NI,PRICE,DUR
    ST=json.load(open(HERE/"styles"/f"{style}.json")); NI=json.load(open(HERE/"niches"/f"{niche}.json"))
    PRICE=NI["series"]; DUR=NI["duration_s"]
DUR=6.0
FONT="/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
# safe zone: x 65..929, y 250..1382
def ease(t): t=max(0,min(1,t)); return t*t*(3-2*t)
def smoother(t): t=max(0,min(1,t)); return t*t*t*(t*(6*t-15)+10)
def spring(u,w=14.0,z=0.55):
    """critically-gentle underdamped step: zero start velocity, small overshoot, settles"""
    if u<=0: return 0.0
    wd=w*math.sqrt(1-z*z)
    return 1-math.exp(-z*w*u)*(math.cos(wd*u)+z*w/wd*math.sin(wd*u))
def ik(a,b,l1,l2,pick):
    dx,dy=b[0]-a[0],b[1]-a[1]; d=min(math.hypot(dx,dy),l1+l2-1e-3); base=math.atan2(dy,dx)
    A=math.acos(max(-1,min(1,(l1*l1+d*d-l2*l2)/(2*l1*d))))
    c=[(a[0]+l1*math.cos(base+sg*A),a[1]+l1*math.sin(base+sg*A)) for sg in (-1,1)]
    k=max(c,key=pick)
    # keep the end at the true target distance
    return k,(a[0]+dx*d/max(1e-6,math.hypot(dx,dy)),a[1]+dy*d/max(1e-6,math.hypot(dx,dy)))
# gait: feet are PLANTED in the world during stance, swing in an arc; step phase follows distance walked
T_IDLE,T_WALK,X0,X1,G_END=0.35,2.7,190.0,400.0,2.5
STEP=(X1-X0)/G_END
T_END=T_IDLE+T_WALK
T_POINT=3.35
def pose(t):
    gy=1340; L1,L2=178,172
    u=(t-T_IDLE)/T_WALK
    dist_f=smoother(u); g=G_END*dist_f
    hx=X0+(X1-X0)*dist_f
    dt=1/60; sp=(smoother((t+dt-T_IDLE)/T_WALK)-smoother((t-dt-T_IDLE)/T_WALK))/(2*dt)*(X1-X0)/T_WALK
    spn=min(1.0,abs(sp)/((X1-X0)/T_WALK*1.875))
    tw=max(0.0,t-T_END)
    breathe=math.sin(2*math.pi*t/3.4)
    sway=math.sin(math.pi*g)                      # one full sway per two steps
    hip_y=gy-343-9*spn*math.cos(2*math.pi*(g-0.5))-1.5*breathe*(1-spn)
    hip=(hx+7*sway*spn,hip_y)
    # settle after stopping (damped, with follow-through lag up the body)
    def settle(lag,amp): 
        v=max(0.0,tw-lag); return amp*math.exp(-3.6*v)*math.sin(10*v)
    feet=[]
    for off in (0,1):
        gf=g+off; k=math.floor(gf/2); c=gf/2-k
        Pk=X0+STEP*(0.5-off+2*k)
        if c<0.5: x,y=Pk,gy
        else:
            sw=(c-0.5)/0.5; e=(1-math.cos(math.pi*sw))/2
            x=Pk+2*STEP*e; y=gy-40*math.sin(math.pi*sw)
        if off==1 and t>=T_END:                    # the swinging foot finishes by planting beside the other
            if not hasattr(pose,'_f1'):
                gf=G_END+1; kk=math.floor(gf/2); cc=gf/2-kk; Pk=X0+STEP*(0.5-1+2*kk)
                sw=(cc-0.5)/0.5; ee=(1-math.cos(math.pi*sw))/2
                pose._f1=(Pk+2*STEP*ee,gy-40*math.sin(math.pi*sw))
            q=smoother(tw/0.45); x=pose._f1[0]+((X1-48)-pose._f1[0])*q; y=pose._f1[1]+(gy-pose._f1[1])*q
        feet.append((x,y))
    if t<T_IDLE:  # standing before the walk: feet on the ground either side of the hip
        feet=[(X0+STEP*0.5,gy),(X0-STEP*0.5,gy)]
    legs=[]
    for f in feet:
        k,ff=ik(hip,(f[0],f[1]),L1,L2,lambda p:p[0]-hip[0])      # knee points forward
        legs.append((k,(f[0],f[1])))
    # torso: slight forward lean while moving, breathing, settle with follow-through
    lean=7*spn+settle(0,8)
    sh=(hip[0]+lean-6*0+6,hip[1]-232-2.2*breathe)
    head=(sh[0]+10+0.8*lean*0+settle(0.09,9)+6*ease((t-T_POINT+0.5)/0.6),sh[1]-78+1.2*breathe+0.8*math.sin(1.3*t))
    nod=spring(t-(T_POINT+0.9)) if t>T_POINT+0.9 else 0
    head=(head[0],head[1]+2.5*math.sin(2*math.pi*(t-T_POINT)/2.2)*ease((t-T_POINT-0.8)/0.4))
    blink=(t%3.1)<0.14 or (t%4.7)<0.13
    # arms: swing opposite to the legs (damped, never robotic), then the near arm gestures at the chart
    def swing(foot):
        a=-(foot[0]-hip[0])/335.0*0.95
        return a
    arm_len=(112,116)
    def hand_walk(a,extra=0.0):
        a+=0.06*math.sin(1.1*t+extra)*(1-spn)+0.15*extra*0
        el=(sh[0]+math.sin(a)*arm_len[0],sh[1]+math.cos(a)*arm_len[0])
        return (sh[0]+math.sin(a+0.12)*(arm_len[0]+arm_len[1]-8),sh[1]+math.cos(a+0.12)*(arm_len[0]+arm_len[1]-8))
    pick_arm=lambda p:p[1]+0.55*(p[0]-sh[0])
    far=hand_walk(swing(feet[0]),1.7)
    k1,_=ik(sh,far,*arm_len,pick_arm); arm_far=(k1,far)
    near_rest=hand_walk(swing(feet[1]),0.3)
    tt=t-T_POINT
    ant=-0.20*math.sin(math.pi*max(0,min(1,(tt+0.28)/0.28))) if -0.28<tt<0 else 0   # small wind-up before the gesture
    raise_k=spring(tt-0.0) if tt>0 else 0
    tgt=(CH[0]+6+4*math.sin(2*math.pi*tt/1.9)*ease(tt-0.5),CH[1]+215-9*math.sin(2*math.pi*tt/2.3)*ease(tt-0.7))
    arc=-55*math.sin(math.pi*min(1,max(0,raise_k)))      # hand travels on an arc, not a straight line
    hand=(near_rest[0]+(tgt[0]-near_rest[0])*raise_k+ant*60,near_rest[1]+(tgt[1]-near_rest[1])*raise_k+arc+ant*-40)
    k2,_=ik(sh,hand,*arm_len,pick_arm); arm_near=(k2,hand)
    return dict(hip=hip,sh=sh,head=head,legs=legs,arms=[arm_far,arm_near],gy=gy,point=raise_k,blink=blink)

CH=(560,520,925,1090)  # chart board box
PRICE=[]
def chart_progress(t): return ease((t-3.75)/2.1)
def chart_pts(p):
    x0,y0,x1,y1=CH; n=len(PRICE)
    mn,mx=min(PRICE),max(PRICE)
    pts=[]
    for i,v in enumerate(PRICE):
        pts.append((x0+30+(x1-x0-60)*i/(n-1), y0+90+(y1-y0-170)*(1-(v-mn)/(mx-mn))))
    # partial polyline
    tot=p*(n-1); out=[]
    for i in range(n):
        if i<=tot: out.append(pts[i])
        elif i-1<tot:
            f=tot-(i-1); a,b=pts[i-1],pts[i]; out.append((a[0]+(b[0]-a[0])*f,a[1]+(b[1]-a[1])*f))
    return out
def price_now(p): 
    tot=p*(len(PRICE)-1); i=min(int(tot),len(PRICE)-2); f=tot-i
    return PRICE[i]+(PRICE[i+1]-PRICE[i])*f
def font(sz): return ImageFont.truetype(FONT,sz)
def sc(pts): return [(x*S,y*S) for x,y in pts]
def rr(d,box,r,fill=None,outline=None,width=1): d.rounded_rectangle([c*S for c in box],r*S,fill=fill,outline=outline,width=width*S)
def center_text(d,txt,cx,cy,sz,fill):
    f=font(sz*S); b=d.textbbox((0,0),txt,font=f); d.text((cx*S-(b[0]+b[2])/2,cy*S-(b[1]+b[3])/2),txt,font=f,fill=fill)

# ---------- FLAT VECTOR ----------
def flat(t):
    im=Image.new("RGB",(W*S,H*S),ST["palette"]["bg_top"]); d=ImageDraw.Draw(im)
    d.rectangle([0,1340*S,W*S,H*S],fill=ST["palette"]["floor"])           # floor
    d.rectangle([0,0,W*S,1340*S],fill=ST["palette"]["bg_top"])
    d.ellipse([W*S*0.62,200*S,W*S*1.15,520*S],fill=ST["palette"]["blob"])  # sun/window blob
    p=pose(t)
    # shadow
    d.ellipse([(p['hip'][0]-150)*S,1250*S,(p['hip'][0]+160)*S,1285*S],fill=ST["palette"]["shadow"])
    # board
    x0,y0,x1,y1=CH
    rr(d,(x0+8,y0+10,x1+8,y1+10),26,fill=ST["palette"]["board_edge"])
    rr(d,CH,26,fill=ST["palette"]["board"])
    d.rectangle([(x0+60)*S,y1*S,(x0+72)*S,1340*S],fill=ST["palette"]["board_leg"]); d.rectangle([(x1-72)*S,y1*S,(x1-60)*S,1340*S],fill=ST["palette"]["board_leg"])
    pr=chart_progress(t); pts=chart_pts(pr)
    for gy_ in (760,880,1000): d.line(sc([(x0+30,gy_),(x1-30,gy_)]),fill=ST["palette"]["grid"],width=4*S)
    if len(pts)>1:
        d.line(sc(pts),fill=ST["palette"]["line_down"],width=12*S,joint="curve")
        for q in (pts[0],pts[-1]): d.ellipse([(q[0]-9)*S,(q[1]-9)*S,(q[0]+9)*S,(q[1]+9)*S],fill=ST["palette"]["line_down"])
    center_text(d,f"{NI['value_prefix']}{price_now(pr):.0f}{NI['value_suffix']}",(x0+x1)/2-60,y0+45,54,ST["palette"]["ink"])
    rr(d,(x1-165,y0+18,x1-25,y0+72),27,fill=ST["palette"]["chip_down_bg"]); center_text(d,f"{(price_now(pr)/PRICE[0]-1)*100:+.1f}%",x1-95,y0+45,32,ST["palette"]["chip_down_fg"])
    # character: flat shapes
    q_=ST["palette"]; skin,shirt,pants,shoe,hair=q_["skin"],q_["shirt"],q_["pants"],q_["shoe"],q_["hair"]
    def limb(a,b,w,col):
        d.line(sc([a,b]),fill=col,width=w*S)
        for q in (a,b): d.ellipse([(q[0]-w/2)*S,(q[1]-w/2)*S,(q[0]+w/2)*S,(q[1]+w/2)*S],fill=col)
    far_leg,near_leg=p['legs'][1],p['legs'][0]
    for (k,f) in (far_leg,near_leg):
        limb(p['hip'],k,56,pants); limb(k,f,50,pants)
        d.ellipse([(f[0]-34)*S,(f[1]-16)*S,(f[0]+50)*S,(f[1]+24)*S],fill=shoe)
    limb(p['arms'][0][0],p['arms'][0][1],36,ST["palette"]["sleeve"]); limb(p['sh'],p['arms'][0][0],38,ST["palette"]["sleeve"])
    d.ellipse([(p['arms'][0][1][0]-20)*S,(p['arms'][0][1][1]-20)*S,(p['arms'][0][1][0]+20)*S,(p['arms'][0][1][1]+20)*S],fill=skin)
    rr(d,(p['sh'][0]-62,p['sh'][1]-30,p['sh'][0]+70,p['hip'][1]+50),48,fill=shirt)
    # tie
    d.polygon(sc([(p['sh'][0]+8,p['sh'][1]-24),(p['sh'][0]+32,p['sh'][1]-24),(p['sh'][0]+40,p['sh'][1]+120),(p['sh'][0]+20,p['sh'][1]+150),(p['sh'][0]+2,p['sh'][1]+120)]),fill=ST["palette"]["line_down"])
    e,h=p['arms'][1]
    limb(p['sh'],e,38,shirt); limb(e,h,34,shirt); d.ellipse([(h[0]-21)*S,(h[1]-21)*S,(h[0]+21)*S,(h[1]+21)*S],fill=skin)
    hx,hy=p['head']
    d.rectangle([(hx-16)*S,(hy+40)*S,(hx+16)*S,(hy+72)*S],fill=skin)
    d.ellipse([(hx-62)*S,(hy-62)*S,(hx+62)*S,(hy+62)*S],fill=skin)
    d.pieslice([(hx-66)*S,(hy-70)*S,(hx+62)*S,(hy+50)*S],170,360,fill=hair)
    d.ellipse([(hx+22)*S,(hy-8)*S,(hx+36)*S,(hy+6)*S],fill=ST["palette"]["ink"]) if not p["blink"] else d.line([(hx+20)*S,(hy)*S,(hx+38)*S,(hy)*S],fill=ST["palette"]["ink"],width=4*S)  # eye
    d.arc([(hx+14)*S,(hy+10)*S,(hx+52)*S,(hy+38)*S],20,150,fill="#8b4a3a",width=4*S)
    # headline
    center_text(d,NI["title"]["flat_vector"],(65+929)/2,300,40,ST["palette"]["ink"])
    center_text(d,NI["sample_tag"],(65+929)/2,1368,28,ST["palette"]["muted"])
    return im.resize((W,H),Image.LANCZOS)

# ---------- GLOW SKETCH ----------
def glow(t):
    base=Image.new("RGB",(W*S,H*S),ST["palette"]["bg"])
    # spotlight cone on figure
    p=pose(t)
    spot=Image.new("L",(W*S,H*S),0); sd=ImageDraw.Draw(spot)
    cx=p['hip'][0]
    sd.polygon(sc([(cx-40,250),(cx+40,250),(cx+300,1262),(cx-300,1262)]),fill=60)
    sd.ellipse([(cx-300)*S,1235*S,(cx+300)*S,1290*S],fill=90)
    spot=spot.filter(ImageFilter.GaussianBlur(40*S))
    base=Image.composite(Image.new("RGB",base.size,ST["palette"]["spot"]),base,spot)
    line=Image.new("RGB",base.size,(0,0,0)); d=ImageDraw.Draw(line)
    def J(pts,col,w):
        d.line(sc(pts),fill=col,width=w*S,joint="curve")
        for q in (pts[0],pts[-1]): d.ellipse([(q[0]-w/2)*S,(q[1]-w/2)*S,(q[0]+w/2)*S,(q[1]+w/2)*S],fill=col)
    q_=ST["palette"]; cyan=tuple(q_["frame"]); pink=tuple(q_["accent_down"]); white=tuple(q_["figure"])
    x0,y0,x1,y1=CH
    # chart frame, drawn with sketch wobble
    rng=lambda i: math.sin(i*12.9898)*0.5
    J([(x0,y0),(x1,y0+3),(x1+2,y1),(x0+3,y1-2),(x0,y0)],cyan,5)
    for gy_ in (760,880,1000): J([(x0+30,gy_),(x1-30,gy_)],tuple(q_["grid"]),3)
    pr=chart_progress(t); pts=chart_pts(pr)
    if len(pts)>1: J(pts,pink,9)
    J([(x0+70,y1),(x0+70,1340)],cyan,5); J([(x1-70,y1),(x1-70,1340)],cyan,5)
    J([(cx-220,1262),(cx+260,1262)],tuple(q_["floor"]),4); J([(x0-20,1262),(x1+30,1262)],tuple(q_["floor"]),4)
    # figure
    for (k,f) in p['legs']: J([p['hip'],k,f,(f[0]+55,f[1]+4)],white,8)
    J([p['hip'],p['sh']],white,8)
    for (e,h) in p['arms']: J([p['sh'],e,h],white,8)
    hx,hy=p['head']
    d.ellipse([(hx-58)*S,(hy-58)*S,(hx+58)*S,(hy+58)*S],outline=white,width=8*S)
    (d.ellipse([(hx+24)*S,(hy-10)*S,(hx+36)*S,(hy+2)*S],fill=white) if not p['blink'] else d.line([(hx+22)*S,hy*S,(hx+38)*S,hy*S],fill=white,width=4*S))
    # glow = blurred copies added
    g1=line.filter(ImageFilter.GaussianBlur(ST["glow"]["blur_small"]*S)); g2=line.filter(ImageFilter.GaussianBlur(ST["glow"]["blur_big"]*S))
    out=ImageChops.add(base,ImageChops.add(g2,ImageChops.add(g1,line)))
    d2=ImageDraw.Draw(out)
    center_text(d2,f"{NI['value_prefix']}{price_now(pr):.0f}{NI['value_suffix']}",(x0+x1)/2,y0-60,64,tuple(q_["price"]))
    center_text(d2,f"{(price_now(pr)/PRICE[0]-1)*100:+.1f}%",(x0+x1)/2,y0-125,40,tuple(q_["chip"]))
    center_text(d2,NI["title"]["glow_sketch"],(65+929)/2,300,44,tuple(q_["title"]))
    center_text(d2,NI["sample_tag"],(65+929)/2,1368,28,tuple(q_["muted"]))
    # stars
    for i in range(40):
        sx=(i*397)%W; sy=(i*811)%1900; tw=0.5+0.5*math.sin(t*2+i)
        d2.ellipse([sx*S,sy*S,(sx+4)*S,(sy+4)*S],fill=(int(120*tw),int(140*tw),int(180*tw)))
    return out.resize((W,H),Image.LANCZOS)

def zoom(im,t):
    """camera push-in on the chart once it starts drawing (niche-neutral: cx/cy/factor come from the style file)"""
    z=ST.get("zoom")
    if not z: return im
    k=1+(z["factor"]-1)*smoother((t-z["start_s"])/z["in_s"])
    if k<=1.0001: return im
    cw,ch=W/k,H/k
    cx=min(max(z["cx"],cw/2),W-cw/2); cy=min(max(z["cy"],ch/2),H-ch/2)
    return im.crop((int(cx-cw/2),int(cy-ch/2),int(cx+cw/2),int(cy+ch/2))).resize((W,H),Image.LANCZOS)

if __name__=="__main__":
    style,niche,outdir=sys.argv[1],sys.argv[2],sys.argv[3]
    load(style,niche); fn={"flat":flat,"glow":glow}[ST["kind"]]
    ff=subprocess.Popen(["ffmpeg","-y","-loglevel","error","-f","rawvideo","-pix_fmt","rgb24","-s",f"{W}x{H}","-r",str(FPS),"-i","-","-c:v","libx264","-pix_fmt","yuv420p","-crf","18",f"{outdir}/{style}__{niche}.mp4"],stdin=subprocess.PIPE)
    spd=ST.get("speed",1.0); n=int(DUR/spd*FPS)
    for i in range(n):
        ts=i/FPS*spd; im=zoom(fn(ts),ts); ff.stdin.write(im.tobytes())
        if i in (15,45,75,110,170): im.save(f"/home/user/work/{style}_{i}.png")
    ff.stdin.close(); ff.wait()
