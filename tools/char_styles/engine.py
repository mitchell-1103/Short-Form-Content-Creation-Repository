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
def pose(t):
    """joints in 1080x1920 coords; figure faces right"""
    walk_end=2.0
    x0,x1=250,400
    moving=t<walk_end
    hx=x0+(x1-x0)*ease(t/walk_end) if moving else x1
    ph=t*2*math.pi*1.5 if moving else 0
    gy=1340; L=175  # leg segment
    bob=abs(math.sin(ph))*10 if moving else 0
    hip=(hx,gy-2*L+30-bob)
    def leg(p):
        a=math.sin(p)*0.55 if moving else 0.0
        thigh=a; knee=max(0,-math.sin(p+0.8))*0.9 if moving else 0
        k=(hip[0]+math.sin(thigh)*L, hip[1]+math.cos(thigh)*L)
        f=(k[0]+math.sin(thigh-knee)*L*0.95, k[1]+math.cos(thigh-knee)*L*0.95)
        if not moving: f=(hip[0]+(30 if p else -10),gy-4); k=((hip[0]+f[0])/2+10,(hip[1]+f[1])/2)
        return k,f
    legs=[leg(ph),leg(ph+math.pi) if moving else leg(1)]
    sh=(hip[0]+6,hip[1]-230)
    head=(sh[0]+10,sh[1]-78)
    # arms
    point=ease((t-2.3)/0.6)
    def arm(p,pointing):
        if pointing:
            ang=-0.25-0.15*math.sin(t*3)*point  # raised toward chart
            ang=math.pi/2-0.35
            ang0=math.sin(p)*0.5
            a=ang0*(1-point)+ (1.15)*point
            el=(sh[0]+math.sin(a)*105, sh[1]+math.cos(a)*105)
            a2=a*(1-0.0)+0.0
            hand=(el[0]+math.sin(a+ (0.25 if point>0.5 else 0.3)*point)*110, el[1]+math.cos(a+0.25*point)*110-point*60)
            return el,hand
        a=math.sin(p)*0.5
        el=(sh[0]+math.sin(a)*100, sh[1]+math.cos(a)*100)
        return el,(el[0]+math.sin(a+0.3)*100, el[1]+math.cos(a+0.3)*100)
    arms=[arm(ph+math.pi if moving else 0,False), arm(ph,True)]
    return dict(hip=hip,sh=sh,head=head,legs=legs,arms=arms,gy=gy,point=point)

CH=(560,520,925,1090)  # chart board box
PRICE=[]
def chart_progress(t): return ease((t-2.8)/2.6)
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
    d.ellipse([(hx+22)*S,(hy-8)*S,(hx+36)*S,(hy+6)*S],fill=ST["palette"]["ink"])  # eye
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
    d.ellipse([(hx+24)*S,(hy-10)*S,(hx+36)*S,(hy+2)*S],fill=white)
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

if __name__=="__main__":
    style,niche,outdir=sys.argv[1],sys.argv[2],sys.argv[3]
    load(style,niche); fn={"flat":flat,"glow":glow}[ST["kind"]]
    ff=subprocess.Popen(["ffmpeg","-y","-loglevel","error","-f","rawvideo","-pix_fmt","rgb24","-s",f"{W}x{H}","-r",str(FPS),"-i","-","-c:v","libx264","-pix_fmt","yuv420p","-crf","18",f"{outdir}/{style}__{niche}.mp4"],stdin=subprocess.PIPE)
    n=int(DUR*FPS)
    for i in range(n):
        im=fn(i/FPS); ff.stdin.write(im.tobytes())
        if i in (15,45,75,110,170): im.save(f"/home/user/work/{style}_{i}.png")
    ff.stdin.close(); ff.wait()
