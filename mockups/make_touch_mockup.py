from PIL import Image, ImageDraw, ImageFont, ImageFilter
import math

W, H = 3300, 2200
BG = (15, 17, 22)
PANEL = (24, 27, 34)
WHITE = (245, 247, 250)
MUTED = (168, 176, 190)
CYAN = (77, 208, 225)
AMBER = (255, 200, 87)
MAGENTA = (255, 107, 157)
RED = (255, 90, 95)
GREEN = (138, 226, 52)
ORANGE = (255, 155, 84)
BLUE = (110, 190, 255)

FONT_W3 = "/System/Library/Fonts/Hiragino Sans GB.ttc"
def font(size, weight=0):
    return ImageFont.truetype(FONT_W3, size, index=weight)

F_TITLE = font(58, 2)
F_SUB = font(28, 0)
F_H2 = font(36, 2)
F_H3 = font(30, 2)
F_BODY = font(27, 0)
F_BODY_B = font(27, 2)
F_SMALL = font(23, 0)
F_TINY = font(20, 0)
F_NUM = font(28, 2)
F_ICON = font(38, 2)

img = Image.new("RGB", (W, H), BG)
d = ImageDraw.Draw(img)

def text(x, y, s, f, fill=WHITE, anchor="la", stroke=0, stroke_fill=(0,0,0)):
    d.text((x, y), s, font=f, fill=fill, anchor=anchor, stroke_width=stroke, stroke_fill=stroke_fill)

def text_size(s, f):
    b = d.textbbox((0,0), s, font=f)
    return b[2]-b[0], b[3]-b[1]

def panel(x,y,w,h,r=24, fill=(20,23,29), outline=(55,62,76), width=2):
    d.rounded_rectangle([x,y,x+w,y+h], radius=r, fill=fill, outline=outline, width=width)

def badge(x,y,n,color,r=26, f=F_NUM):
    d.ellipse([x-r,y-r,x+r,y+r], fill=color, outline=(10,12,16), width=3)
    text(x, y-2, str(n), f, (12,14,18), anchor="mm")

def label_box(x,y,lines,color=WHITE, f=F_BODY, pad=12, maxw=None, anchor="la"):
    # lines: list of strings, optional color per line? keep one
    widths=[]; heights=[]
    for ln in lines:
        w,h=text_size(ln,f); widths.append(w); heights.append(h)
    bw=max(widths)+pad*2
    bh=sum(heights)+pad*2+(len(lines)-1)*6
    bx=x
    if anchor=="ra": bx=x-bw
    elif anchor=="ma": bx=x-bw/2
    d.rounded_rectangle([bx,y,bx+bw,y+bh], radius=12, fill=(10,12,16,225), outline=color, width=2)
    cy=y+pad
    for ln,h in zip(lines,heights):
        text(bx+pad, cy, ln, f, color)
        cy+=h+6
    return (bx,y,bx+bw,y+bh)

def tip(x,y,label,color,f=F_BODY_B,anchor="la"):
    w,h=text_size(label,f)
    pad=8
    bx=x if anchor=="la" else x-w-pad*2
    d.rounded_rectangle([bx,y,bx+w+pad*2,y+h+pad*2], radius=9, fill=(10,12,16,220), outline=color, width=2)
    text(bx+pad,y+pad,label,f,color)

def arrow(p0,p1,color,width=5,head=14,dash=None):
    x0,y0=p0; x1,y1=p1
    if dash:
        dist=math.hypot(x1-x0,y1-y0); n=max(1,int(dist//dash[1]))
        for i in range(0,n,2):
            a=i/n; b=min((i+1)/n,1)
            d.line([x0+(x1-x0)*a,y0+(y1-y0)*a,x0+(x1-x0)*b,y0+(y1-y0)*b], fill=color, width=width)
    else:
        d.line([x0,y0,x1,y1], fill=color, width=width)
    ang=math.atan2(y1-y0,x1-x0)
    for s in (-1,1):
        a=ang+s*math.radians(28)
        d.line([x1,y1,x1-head*math.cos(a),y1-head*math.sin(a)], fill=color, width=width)

# ---------- header ----------
text(60, 38, "VERA20K · iPad 触摸界面示意", F_TITLE, WHITE)
text(62, 112, "横屏 · 无持久覆盖层 · 编组/命令走原版 UI · 图中标注仅为说明", F_SUB, MUTED)

# ---------- game panel ----------
GX, GY, GW, GH = 60, 170, 2360, 1640
src = Image.open("reunion-lite/docs/vera20k-mission.png").convert("RGB")
crop = src.crop((100, 121, 1725, 1381)).resize((GW, GH), Image.LANCZOS)
mask = Image.new("L", (GW, GH), 0)
ImageDraw.Draw(mask).rounded_rectangle([0,0,GW,GH], radius=26, fill=255)
img.paste(crop, (GX, GY), mask)
d.rounded_rectangle([GX,GY,GX+GW,GY+GH], radius=26, outline=(80,90,110), width=3)

# coordinate helper for game-local -> canvas
def gp(x,y): return (GX+x, GY+y)

# safe area
d.rounded_rectangle([GX+8,GY+8,GX+GW-8,GY+GH-8], radius=22, outline=(255,255,255,50), width=2)
d.line([GX,GY+24,GX+GW,GY+24], fill=(255,255,255,45), width=1)
d.line([GX,GY+GH-22,GX+GW,GY+GH-22], fill=(255,255,255,45), width=1)
text(GX+18, GY+2, "safe area", F_TINY, (220,225,235,170))

# ---------- no persistent overlay: game UI is untouched ----------

# ---------- gesture markers ----------
# 1 box select
bx,by,bw,bh=760,700,340,240
d.rounded_rectangle([GX+bx,GY+by,GX+bx+bw,GY+by+bh], radius=4, outline=CYAN, width=4)
for i in range(0,bw,26):
    d.line([GX+bx+i,GY+by,GX+bx+min(i+14,bw),GY+by], fill=(10,12,16), width=5)
    d.line([GX+bx+i,GY+by+bh,GX+bx+min(i+14,bw),GY+by+bh], fill=(10,12,16), width=5)
badge(GX+bx,GY+by,1,CYAN)
tip(GX+bx, GY+by-56, "框选", CYAN)

# 2 tap
cx,cy=700,430
d.ellipse([GX+cx-46,GY+cy-46,GX+cx+46,GY+cy+46], outline=WHITE, width=4)
d.ellipse([GX+cx-6,GY+cy-6,GX+cx+6,GY+cy+6], fill=WHITE)
badge(GX+cx+52,GY+cy-52,2,WHITE)
tip(GX+cx+92, GY+cy-42, "点选", WHITE)

# 3 two-finger pan
p1=(1100,760); p2=(1200,820); p3=(1140,900); p4=(1240,960)
for p in (p1,p2):
    d.ellipse([GX+p[0]-22,GY+p[1]-22,GX+p[0]+22,GY+p[1]+22], fill=(255,255,255,70), outline=AMBER, width=3)
arrow(gp(*p1), gp(*p3), AMBER, 4, 12)
arrow(gp(*p2), gp(*p4), AMBER, 4, 12)
for p in (p3,p4):
    d.ellipse([GX+p[0]-22,GY+p[1]-22,GX+p[0]+22,GY+p[1]+22], outline=AMBER, width=3)
badge(GX+p1[0]-52,GY+p1[1]-52,3,AMBER)
tip(GX+p4[0]+16, GY+p4[1]-12, "平移", AMBER)

# 4 pinch
q1=(1400,600); q2=(1530,600)
for p in (q1,q2):
    d.ellipse([GX+p[0]-22,GY+p[1]-22,GX+p[0]+22,GY+p[1]+22], fill=(255,255,255,70), outline=MAGENTA, width=3)
arrow(gp(*q1), gp(q1[0]-70,q1[1]), MAGENTA, 4, 12)
arrow(gp(*q2), gp(q2[0]+70,q2[1]), MAGENTA, 4, 12)
badge(GX+q1[0]-52,GY+q1[1]-52,4,MAGENTA)
tip(GX+q2[0]+20, GY+q2[1]-36, "缩放", MAGENTA)

# 5 long press enemy
ex,ey=500,1000
d.ellipse([GX+ex-58,GY+ey-58,GX+ex+58,GY+ey+58], outline=RED, width=5)
d.ellipse([GX+ex-70,GY+ey-70,GX+ex+70,GY+ey+70], outline=(255,90,95,120), width=2)
badge(GX+ex-70,GY+ey-70,5,RED)
tip(GX+ex+80, GY+ey-52, "强制攻击", RED)

# 6 long press ground
gx,gy=1000,1180
d.ellipse([GX+gx-54,GY+gy-54,GX+gx+54,GY+gy+54], outline=WHITE, width=4)
badge(GX+gx+56,GY+gy-56,6,WHITE)
tip(GX+gx+92, GY+gy-40, "右键", WHITE)

# 7 three-finger tap = pause (no UI)
t1=(780,560); t2=(840,560); t3=(900,560)
for p in (t1,t2,t3):
    d.ellipse([GX+p[0]-26,GY+p[1]-26,GX+p[0]+26,GY+p[1]+26], outline=BLUE, width=4)
    d.ellipse([GX+p[0]-7,GY+p[1]-7,GX+p[0]+7,GY+p[1]+7], fill=BLUE)
badge(GX+t1[0]-58,GY+t1[1]-58,7,BLUE)
tip(GX+t3[0]+70, GY+t3[1]-30, "三指轻点 = 暂停", BLUE)

# 8 two-finger double tap = trainer bar
u1=(1200,1320); u2=(1260,1320)
for p in (u1,u2):
    d.ellipse([GX+p[0]-26,GY+p[1]-26,GX+p[0]+26,GY+p[1]+26], outline=GREEN, width=4)
    d.ellipse([GX+p[0]-7,GY+p[1]-7,GX+p[0]+7,GY+p[1]+7], fill=GREEN)
text(GX+1230, GY+1270, "×2", font(30,2), GREEN, anchor="mm")
badge(GX+u1[0]-58,GY+u1[1]-58,8,GREEN)
tip(GX+u2[0]+28, GY+u2[1]-30, "双指双击 = 训练器", GREEN)

# 9 two-finger drag over sidebar = build-slot scroll
v1=(1870,860); v2=(1930,860)
for p in (v1,v2):
    d.ellipse([GX+p[0]-24,GY+p[1]-24,GX+p[0]+24,GY+p[1]+24], fill=(255,255,255,55), outline=ORANGE, width=4)
badge(GX+v1[0]-56,GY+v1[1]-56,9,ORANGE)
arrow((GX+1900,GY+800),(GX+1900,GY+700),ORANGE,4,12)
arrow((GX+1900,GY+920),(GX+1900,GY+1020),ORANGE,4,12)
tip(GX+1680, GY+760, "双指拖动 = 建造槽滚动", ORANGE, anchor="ra")

# ---------- legend panel ----------
LX,LY,LW,LH=2460,170,780,1850
panel(LX,LY,LW,LH,r=26, fill=(18,21,27), outline=(65,72,88), width=2)
text(LX+28,LY+20,"手势与系统动作",F_H2,WHITE)
text(LX+28,LY+64,"没有常驻按钮/面板；游戏 UI 保持原样",F_SMALL,MUTED)
y=LY+108

def legend_row(n,color,title,desc):
    global y
    badge(LX+42,y+18,n,color,r=20,f=font(22,2))
    text(LX+78,y,title,F_BODY_B,WHITE)
    text(LX+78,y+34,desc,F_SMALL,MUTED)
    y+=84

legend_row(1,CYAN,"单指拖动","框选；起点在单位上则拖动指令")
legend_row(2,WHITE,"单指点按","左键：选择 / 确认 / 建造")
legend_row(3,AMBER,"双指拖动","平移地图，跟手，无惯性")
legend_row(4,MAGENTA,"双指捏合","以双指中点为锚缩放")
legend_row(5,RED,"长按敌方","强制攻击 = Ctrl+左键")
legend_row(6,WHITE,"长按空地/己方","右键：移动 / 取消 / 上下文菜单")
legend_row(7,BLUE,"三指轻点","暂停/Esc；不占用单指/双指手势")
legend_row(8,GREEN,"双指双击","显示/隐藏训练器栏；默认隐藏")
legend_row(9,ORANGE,"双指拖动（侧栏）","建造槽滚动；方向与手指一致")

y+=8
d.line([LX+28,y,LX+LW-28,y], fill=(60,68,82), width=1); y+=18
text(LX+28,y,"系统动作（无界面）",F_H3,WHITE); y+=46

def system_row(title,desc):
    global y
    d.ellipse([LX+34,y+10,LX+44,y+20], fill=BLUE)
    text(LX+56,y,title,F_BODY_B,WHITE)
    text(LX+56,y+24,desc,F_SMALL,MUTED)
    y+=62

system_row("暂停 / Esc","三指同时轻点；移动/缩放即取消")
system_row("训练器","双指双击切换显示/隐藏；默认隐藏")
system_row("键盘","聊天/命名时自动唤起软键盘，无按钮")
system_row("编队/建造/命令","全部使用原版底栏、侧栏、雷达")
system_row("建造槽溢出","双指在侧栏拖动滚动；不改造型/不覆盖")

y+=8
d.line([LX+28,y,LX+LW-28,y], fill=(60,68,82), width=1); y+=18
text(LX+28,y,"冲突处理",F_H3,WHITE); y+=46
for s in [
    "长按先命中敌方 → 强制攻击；否则 → 右键",
    "三指轻点：三指 <250ms、总位移 <10pt；第三指落下取消双指手势",
    "双指双击：两次都 <200ms、位移 <8pt；第一次不动作",
    "第二指落下 → 取消框选，转双指平移/缩放",
    "双指拖动起点在侧栏 → 建造槽滚动；否则 → 地图平移",
    "切后台/系统手势取消 → 释放合成按键",
    "训练器显示时优先命中面板；隐藏时触摸回到游戏",
    "无持久覆盖层，不挡侧栏/雷达/底栏",
]:
    d.ellipse([LX+34,y+10,LX+44,y+20], fill=BLUE)
    text(LX+56,y,s,F_SMALL,WHITE)
    y+=38

# ---------- bottom notes ----------
NX,NY,NW,NH=60,1848,2360,286
panel(NX,NY,NW,NH,r=22, fill=(18,21,27), outline=(65,72,88), width=2)
text(NX+24,NY+16,"原则与取舍",F_H3,WHITE)
lines=[
    ("原则", "零持久覆盖层：不挡侧栏、雷达、底栏；编组、建造、命令全部走原版 UI；建造槽溢出用双指在侧栏滚动。"),
    ("系统", "三指轻点 = 暂停/Esc；双指双击 = 训练器栏显隐（默认隐藏）；键盘自动唤起；不常驻任何按钮。"),
    ("渲染", "游戏层宽 1920（High）/ 1280（Low），纵向按屏幕比例（本机 1920×1334 / 1280×889）→ 2360×1640 等比放大；标注不参与缩放。"),
]
yy=NY+62
for k,v in lines:
    text(NX+24,yy,k,F_BODY_B,BLUE)
    text(NX+92,yy,v,F_SMALL,WHITE)
    yy+=58
text(NX+24,NY+250,"说明：图中手势标注只用于解释，不是实际覆盖层；实际游戏画面不显示这些标注。",F_TINY,MUTED)

img.save("mockups/ipad-touch-ui.png", quality=95)
print("saved", img.size)
