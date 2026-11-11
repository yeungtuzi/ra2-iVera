from PIL import Image, ImageDraw, ImageFont

W, H = 3320, 2040
BG = (15, 17, 22)
PANEL = (20, 23, 29)
WHITE = (245, 247, 250)
MUTED = (166, 174, 188)
DIM = (118, 126, 140)
CYAN = (77, 208, 225)
AMBER = (255, 200, 87)
MAGENTA = (255, 107, 157)
RED = (255, 90, 95)
GREEN = (138, 226, 52)
BLUE = (110, 190, 255)
ORANGE = (255, 155, 84)

FONT = "/System/Library/Fonts/Hiragino Sans GB.ttc"
def f(size, weight=0):
    return ImageFont.truetype(FONT, size, index=weight)

F_TITLE = f(56, 2)
F_SUB = f(26, 0)
F_H2 = f(32, 2)
F_ROW = f(27, 2)
F_DESC = f(23, 0)
F_SMALL = f(21, 0)
F_CHIP = f(20, 2)
F_NOTE = f(20, 0)

img = Image.new("RGB", (W, H), BG)
d = ImageDraw.Draw(img)

def text(x, y, s, font, fill=WHITE, anchor="la"):
    d.text((x, y), s, font=font, fill=fill, anchor=anchor)

def tw(s, font):
    b = d.textbbox((0, 0), s, font=font)
    return b[2] - b[0]

# Title
text(60, 32, "VERA20K · iPad 操作说明", F_TITLE, WHITE)
text(62, 104, "屏幕内保持原版 UI；所有说明放在画面外，不覆盖任何游戏元素。", F_SUB, MUTED)

# Game screen, untouched
GX, GY, GW, GH = 60, 190, 2360, 1640
game = Image.open("mockups/ipad-ui-clean.png").convert("RGB")
mask = Image.new("L", (GW, GH), 0)
ImageDraw.Draw(mask).rounded_rectangle([0, 0, GW, GH], radius=20, fill=255)
img.paste(game.resize((GW, GH), Image.Resampling.LANCZOS), (GX, GY), mask)
d.rounded_rectangle([GX, GY, GX + GW, GY + GH], radius=20, outline=(75, 84, 100), width=3)
text(GX, GY - 34, "屏幕内：原版 VERA UI，无任何原生覆盖层", F_SMALL, DIM)

# Right panel
LX, LY, LW, LH = 2480, 190, 780, 1640
d.rounded_rectangle([LX, LY, LX + LW, LY + LH], radius=24, fill=PANEL, outline=(62, 70, 84), width=2)
text(LX + 28, LY + 20, "操作总览", F_H2, WHITE)
text(LX + 28, LY + 60, "手势在战术区/侧栏开始时自动区分", F_SMALL, MUTED)

y = LY + 104

def section(title, color):
    global y
    d.rounded_rectangle([LX + 28, y + 4, LX + 36, y + 30], radius=4, fill=color)
    text(LX + 48, y, title, F_H2, WHITE)
    y += 46

def row(chip, color, title, desc):
    global y
    cw = max(52, tw(chip, F_CHIP) + 18)
    d.rounded_rectangle([LX + 28, y + 4, LX + 28 + cw, y + 34], radius=9, fill=(30, 34, 44), outline=color, width=2)
    text(LX + 28 + cw / 2, y + 18, chip, F_CHIP, color, anchor="mm")
    text(LX + 28 + cw + 14, y + 1, title, F_ROW, WHITE)
    text(LX + 28 + cw + 14, y + 31, desc, F_DESC, MUTED)
    y += 62

section("战术区", CYAN)
row("1 指", CYAN, "点按", "左键：选择 / 确认 / 建造")
row("1 指", CYAN, "拖动", "框选；起点在单位上是拖动指令")
row("2 指", AMBER, "拖动", "平移地图，跟手，无惯性")
row("2 指", MAGENTA, "捏合", "以双指中点为锚缩放")
row("长按", RED, "敌方目标", "强制攻击 = Ctrl+左键")
row("长按", WHITE, "空地 / 己方", "右键：移动 / 取消 / 上下文")

section("侧栏", ORANGE)
row("2 指", ORANGE, "拖动建造槽", "滚动建造槽，一行一步；到顶/到底停住")
row("1 指", WHITE, "点按", "建造、修复、出售、雷达、编组全走原版 UI")

section("系统动作", BLUE)
row("3 指", BLUE, "轻点", "暂停 / Esc")
row("2 指", GREEN, "双击", "trainer bar 显示 / 隐藏（默认隐藏）")
row("—", MUTED, "键盘", "永不呼出：存档名、玩家名、种子名自动生成")

section("外接键鼠", GREEN)
row("键鼠", GREEN, "桌面一致", "Esc / 编组 / Ctrl / 方向键 / F 键")
row("鼠标", GREEN, "桌面一致", "左/右键、滚轮、边缘滚屏、框选")
row("指针", GREEN, "隐藏系统箭头", "保留游戏 mouse.shp；触摸仍可用")
row("调试", GREEN, "trainer 切换", "Ctrl+Alt+T 等同双指双击")

section("菜单 / 列表", BLUE)
row("1 指", WHITE, "拖动", "列表滚动；按钮、返回仍点原版 UI")
row("3 指", BLUE, "轻点", "返回 / 暂停；菜单里不弹键盘")

section("视觉边界", DIM)
row("—", DIM, "常驻覆盖层", "无按钮、无侧栏、无编队面板、无手势提示")
row("—", DIM, "原版 UI", "侧栏、雷达、底栏、编组、建造、命令全部保留")
row("—", DIM, "首次提示", "放在启动器里，不进入游戏画面")

# Footer under screen
text(GX, 1872, "渲染：1920 / 1280 宽，纵向按屏幕比例（本机约 1920×1334 / 1280×889），等比放大到 2360×1640；图上没有任何屏幕内标注。", F_NOTE, DIM)
text(GX, 1904, "存档名：任务名 + 26-11-11 14-10-26；Skirmish 玩家名自动生成；全程不弹键盘。", F_NOTE, DIM)
text(GX, 1936, "外接键鼠走 GameController 桥，与 Mac/PC 同一套合成事件；Cmd+Tab/Cmd+Q 等系统组合仍由 iPadOS 保留。", F_NOTE, DIM)

img.save("mockups/ipad-ui-with-legend.png", quality=95)
print(img.size)
