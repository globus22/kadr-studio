"""Procedural demonstrations for the three visual perception episodes."""
import math
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFont


_INK = '#121525'
_PAPER = '#faf8ef'
_LIME = '#c6ff89'
_VIOLET = '#af9aff'


def _ease(value):
    value = max(0, min(1, value))
    return value * value * (3 - 2 * value)


@lru_cache(maxsize=8)
def _font(size):
    return ImageFont.load_default(size=size)


def _race(d, step, t):
    # Each racer spans an even number of bars. Both edges therefore have
    # matching contrast, and the apparent change in speed is especially clear.
    bar = 30
    fade = _ease((t - .12) / .68) if step == 3 else float(step == 4)
    for i in range(18):
        base = 12 if i % 2 else 244
        tone = round(base + (127 - base) * fade)
        left = 30 + i * bar
        d.rectangle((left, 65, left + bar - 1, 455), fill=(tone, tone, tone))
    d.rectangle((29, 255, 571, 265), fill=_INK)
    progress = min(t / .75, 1) if step == 4 else t
    if step % 2:
        progress = 1 - progress
    x = 48 + round(progress * 384)
    edge = x + bar * 4
    for y, colour in ((162, '#25219a'), (358, '#fff231')):
        d.rectangle((x, y - 37, edge - 1, y + 37), fill=colour)
    if step >= 2:
        d.line((edge, 46, edge, 474), fill=_INK, width=8)
        d.line((edge, 46, edge, 474), fill=_LIME, width=4)
        for y, sign in ((49, 1), (471, -1)):
            d.polygon([(edge - 10, y), (edge + 10, y), (edge, y + sign * 13)], fill=_LIME)
    if step == 4 and t >= .75:
        for y in (162, 358):
            d.ellipse((edge - 9, y - 9, edge + 9, y + 9), fill=_LIME, outline=_INK, width=3)
        d.rounded_rectangle((258, 229, 342, 291), radius=17, fill=_LIME)
        d.text((300, 260), '=', font=_font(54), fill=_INK, anchor='mm')


def _grey(d, step, t):
    grey = (141, 141, 141)
    if step == 3:
        fade = _ease(t * 1.6)
    elif step == 4:
        fade = 1 - _ease(t * 2)
    else:
        fade = 0
    for i, base in enumerate((26, 247)):
        tone = round(base + (75 - base) * fade)
        left = 20 + 280 * i
        d.rectangle((left, 60, left + 279, 459), fill=(tone, tone, tone))
        center = left + 140
        d.ellipse((center - 84, 176, center + 84, 344), fill=grey)
        d.text((center, 30), 'AB'[i], font=_font(30), fill=_PAPER, anchor='mm')
        if step == 1:
            # Direct attention without introducing coloured edges on the discs.
            y = 492 + round(6 * math.cos(4 * math.pi * t))
            d.polygon([(center - 13, y + 8), (center + 13, y + 8), (center, y - 7)], fill=_LIME)
    bridge = 0
    if step == 2:
        bridge = _ease(t * 1.5)
    elif step == 3:
        bridge = 1
    elif step == 4:
        bridge = 1 - _ease((t - .52) * 2.5)
    if bridge:
        d.rectangle((160, 229, 160 + round(280 * bridge), 291), fill=grey)
    if step == 3 and fade == 1:
        d.text((300, 489), 'A = B', font=_font(32), fill=_LIME, anchor='mm')


def _point(angle, radius):
    radians = math.radians(angle)
    return (round(300 + radius * math.sin(radians)), round(260 - radius * math.cos(radians)))


def _wheel(d, step, t):
    # The sampled wheel advances by 40 degrees per exposure. On an unmarked
    # eight-spoke wheel the very same images also describe -5 degree steps.
    detail = step in (2, 3)
    angle = 40 * _ease((t - .14) / .55) if detail else 40 * int(t * 18)
    d.ellipse((93, 53, 507, 467), fill='#1d2340', outline='#434a70', width=9)
    d.ellipse((111, 71, 489, 449), outline=_VIOLET, width=8)
    if detail:
        for spoke in range(8):
            for radius in range(75, 192, 15):
                d.line((_point(45 * spoke, radius), _point(45 * spoke, radius + 6)),
                       fill='#818bb4', width=4)
    for i in range(8):
        theta = angle + i * 45
        marked = i == 0 and step in (1, 2, 4)
        colour = _LIME if marked else _PAPER
        d.line([(300, 260), _point(theta, 182)], fill=colour, width=10)
        x, y = _point(theta, 164)
        radius = 17 if marked else 8
        d.ellipse((x - radius, y - radius, x + radius, y + radius), fill=colour)
    radius = 69 if detail else 39
    d.ellipse((300 - radius, 260 - radius, 300 + radius, 260 + radius),
              fill=_INK, outline=_VIOLET, width=5)
    if not detail:
        d.ellipse((290, 250, 310, 270), fill=_VIOLET)
        return
    delta = 40 if step == 2 else -5
    if step == 3 and t < .69:
        return
    colour = _LIME if step == 2 else _VIOLET
    d.text((300, 259), f'{delta:+d}°', font=_font(40), fill=colour, anchor='mm')
    d.line((_point(0, 208), _point(0, 242)), fill=_PAPER, width=4)
    d.line((_point(delta, 208), _point(delta, 242)), fill=colour, width=4)
    d.arc((72, 32, 528, 488), start=min(delta, 0) - 90, end=max(delta, 0) - 90,
          fill=colour, width=5)
    back = delta - math.copysign(3.2, delta)
    d.polygon([_point(delta, 226), _point(back, 217), _point(back, 235)], fill=colour)


@lru_cache(maxsize=1)
def _sky():
    background = Image.new('RGB', (600, 520))
    sky = ImageDraw.Draw(background)
    for y in range(520):
        f = (y / 520) ** 2
        sky.line((0, y, 599, y), fill=(18 + int(125*f), 21 + int(71*f), 37 + int(143*f)))
    for i in range(82):
        x, y = (i * 173 + i*i * 31) % 599, (i * 59 + 21) % 367
        radius = int(i % 5 == 0)
        sky.ellipse((x-radius, y-radius, x+radius, y+radius), fill='#dad8ff')
    return background


def _moon(d, step, t):
    if step == 3:
        positions = [(151, 253), (449, 253)]
    else:
        positions = [(300, (316, 316, 137, 0, 316)[step])]
    for i, (x, y) in enumerate(positions):
        high = step == 2 or (step == 3 and i == 1)
        color, shade = (_PAPER, '#e0dfd4') if high else ('#ffd085', '#eab472')
        d.ellipse((x-102, y-102, x+102, y+102), fill=color)
        for dx, dy, radius in ((-38,-26,36),(-7,-50,17),(38,-15,26),(49,18,14),
                               (13,26,18),(-27,53,10),(-44,-53,12),(22,55,8)):
            d.ellipse((x+dx-radius, y+dy-radius, x+dx+radius, y+dy+radius), fill=shade)
    for layer in range(2):
        for i in range(19):
            x = i * 34 - layer * 17
            height = (i * 83 + i*i * 11 + 41 * layer) % 103
            top = 411 - height + 55 * layer
            if 163 < x < 410 or step == 3:
                top = max(top, 428 - height//5 if step != 3 else 422)
            ink = ('#312e55', '#15192d')[layer]
            d.rectangle((x, top, x+35, 519), fill=ink)
            if i % 4 == 0:
                d.line((x+8, top-30, x+8, top), fill=ink, width=3)
                d.ellipse((x+6, top-33, x+10, top-29), fill='#ffc888')
            for k in range(2):
                for n in range(8):
                    if (k + i + n * 3) % 5 < 2:
                        d.rectangle((x+7+k*13, top+10+n*16, x+12+k*13, top+16+n*16),
                                    fill='#efc989' if (k+n+i) % 3 else '#958bc3')
    if step in (1, 2):
        for side in (-1, 1):
            for vertical in (-1, 1):
                x, y = 300+side*124, positions[0][1]+vertical*119
                d.line([(x-side*27, y), (x, y), (x, y-vertical*27)], fill=_LIME, width=4)
        d.text((70, 45), '1x', font=_font(35), fill=_LIME, anchor='mm')
    if step == 3:
        for x, y in positions:
            for side in (-1, 1):
                d.line((x+side*102, y-20, x+side*102, 393), fill=_LIME, width=3)
            d.line((x-102, 385, x-102+round(204*_ease(2*t)), 385), fill=_LIME, width=5)
        if t >= .45:
            d.text((300,253), '=', font=_font(51), fill=_LIME, anchor='mm')


def _pasta(d, step, t):
    # Integrate the tangent of a circular arc; bending keeps the strand length.
    bend = _ease(t * 1.55) if step in (0, 1, 4) else (0 if step == 3 else 1)
    release = _ease((t-.59) * 3.7) if step in (0, 4) else 0
    if step == 2:
        release = _ease(t*1.25)
    theta = max(.0001, 1.13 * bend)
    radius = 253 / theta
    breaks = [0, 100]
    if release > 0:
        breaks.insert(1, 50)
        if step == 0 and release > .22:
            breaks.insert(2, 74)
        if step == 2 and t > .76:
            breaks.insert(2, 74)
    for index, (a, b) in enumerate(zip(breaks, breaks[1:])):
        coords = []
        middle = (a + b) / 2
        for k in range(a, b+1):
            u = (k-50)/50
            x = 300 + radius*math.sin(u*theta)
            y = 262 - 92*bend + radius*(1-math.cos(u*theta))
            if release:
                x += (middle-50)*release*1.35
                y += release*(57 + (index % 2) * 74 - 45 * abs(u))
                if step == 2:
                    offset = abs(u) - .68*t
                    y += 25*math.exp(-60*offset**2)*math.cos(20*offset)
            coords.append((round(x), round(y)))
        d.line(coords, fill='#b87534', width=17, joint='curve')
        d.line([(x,y-3) for x,y in coords], fill='#ffda86', width=11, joint='curve')
        if release and step == 2 and t < .76:
            x,y = coords[min(len(coords)-1, round(abs(50-a-.68*t*50) if index==0 else .68*t*50))]
            d.ellipse((x-15,y-15,x+15,y+15), outline=_LIME, width=4)
        if release == 1 and step in (0, 4):
            x,y=coords[len(coords)//2]
            d.text((x, y-54), str(index+1), fill=_LIME, font=_font(39), anchor='mm')
    if step == 3:
        for x, direction in ((130, 1),(470,-1)):
            for j in range(20):
                angle = direction * (t*360 + j*12)
                px = x + round(43*math.cos(math.radians(angle)))
                py = 260 + round(99*math.sin(math.radians(angle)))
                r = 9 if j == 0 else 4
                d.ellipse((px-r,py-r,px+r,py+r), fill=_LIME if j == 0 else _VIOLET)
        for y in (106, 117):
            d.line([(230+k,y+round(3*math.sin(k*math.pi/16))) for k in range(33)], fill=_PAPER, width=3)
        d.text((319, 112), '360°', fill=_PAPER, font=_font(46),anchor='mm')
    if step in (0, 2, 4) and .01 < release < .42:
        for i in range(8):
            a = math.pi*i/4
            d.line([(300+round(r*math.cos(a)),190+round(r*math.sin(a))) for r in (25,46)],
                   fill=_LIME, width=4)


_TONES = ('#050510', '#4842a4', '#fffef7', '#f3d849')


@lru_cache(maxsize=1)
def _ring_plate():
    plate = Image.new('RGB', (600,520), _INK)
    d = ImageDraw.Draw(plate)
    for row in range(3):
        for column in range(3):
            x, y = 116 + 184*column, 88 + 172*row
            direction = 1 if (row+column)%2 else -1
            for r, n in ((83, 15), (64, 12), (45, 9), (26, 6)):
                for j in range(n*4):
                    d.pieslice((x-r,y-r,x+r,y+r), 90*j/n, 90*(j+1)/n, fill=_TONES[j*direction%4])
                d.ellipse((x-r+17, y-r+17, x+r-17, y+r-17), fill=_INK)
            d.ellipse((x-5,y-5,x+5,y+5), fill=_PAPER)
    return plate


def _rings(image, d, step):
    if step == 3:
        for j, color in enumerate(_TONES):
            left = 30 + j*135
            d.rectangle((left,152,left+134,361), fill=color)
            d.text((left+67,409),str(j+1),font=_font(33), fill=_PAPER,anchor='mm')
        d.rectangle((30,152,569,361), outline='#767da5', width=2)
        return
    image.paste(_ring_plate())
    if step == 2:
        for y in (88,260,432):
            for x in (116,300,484):
                d.line((x,y-85,x,y-41), fill=_INK,width=9)
                d.line((x,y-85,x,y-41), fill=_LIME,width=4)


def draw(image, key, step, t):
    """Paint one complete 600×520 frame in place at normalized scene time t."""
    d = ImageDraw.Draw(image)
    d.rectangle((0, 0, 599, 519), fill=_INK)
    if key == 'rings':
        _rings(image, d, step)
        return
    if key == 'moon':
        image.paste(_sky())
    {'race': _race, 'grey': _grey, 'wheel': _wheel, 'moon': _moon, 'pasta': _pasta}[key](
        d, step, max(0, min(t, 1)))
