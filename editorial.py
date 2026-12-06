"""Editorial layouts shared by vertical clips and their carousel cards."""
from dataclasses import dataclass
import functools
import math
import os
from pathlib import Path
import random
import re

from PIL import Image, ImageColor, ImageDraw, ImageFont

from editor import VISUAL_KINDS, OPTICAL, circle_groups
import optic_demo
import phone_demo
import stick_actor
import new_channel

_INSTANCE = new_channel.local()


PALETTES = {
    'paper': ('#f1efe8', '#191b2e', '#3536a2', '#595a70', '#c6c3db', '#22244c', '#d0c9ff'),
    'night': ('#121525', '#faf8ef', '#c6ffaf', '#b6bdd2', '#394569', '#1c284b', '#c6ffaf'),
}
WHITE = '#faf8f1'
STAGE_MUTED = '#bac2dc'
STAGE_RULE = '#455276'
FONT_DIR = Path(os.environ.get('WINDIR', 'C:/Windows')) / 'Fonts'
_NUMBER = re.compile(r'([+−-]?(?:[0-9]{1,3}(?: [0-9]{3})+|[0-9]+)(?:[.,][0-9]+)?)\s*([%₽A-Za-zА-Яа-яЁё.]*)')


@functools.lru_cache(220)
def typeface(size, face):
    files = {'display': 'bahnschrift.ttf', 'body': 'segoeui.ttf',
             'semibold': 'seguisb.ttf', 'mono': 'consola.ttf'}
    font_name = files[face]
    try:
        font = ImageFont.truetype(str(FONT_DIR / font_name), size)
        if face == 'display':
            font.set_variation_by_name('Bold')
        return font
    except (OSError, AttributeError):
        return ImageFont.truetype(str(FONT_DIR / 'segoeuib.ttf'), size)


def lines_for(text, font, width):
    rows = []
    line = ''
    for word in _words(text):
        trial = f'{line} {word}' if line else word
        if font.getlength(trial) <= width:
            line = trial
            continue
        if line:
            rows.append(line)
        line = ''
        for char in word:
            if line and font.getlength(line + char) > width:
                rows.append(line)
                line = ''
            line += char
    if line:
        rows.append(line)
    return rows


def _words(text):
    return re.split(r'[ \t\r\n]+', text.strip(' \t\r\n')) if text else []


def type_block(draw, text, box, maximum, fill, face='display', *, center=False, gap=1.12):
    x, y, right, bottom = box
    text = re.sub(r'(?<=\d) (?=\d{3}\b|₽)', '\u00a0', text)
    if face == 'display' and any(char in text for char in '−∑√∞≤≥≠∂≃≈→←↔'):
        face = 'semibold'
    words = _words(text)
    for size in range(maximum, 11, -2):
        font = typeface(size, face)
        if size > 13 and any(font.getlength(word) > right - x for word in words):
            continue
        lines = lines_for(text, font, right - x)
        step = round(size * gap)
        if len(lines) * step <= bottom - y:
            break
    start = y + ((bottom - y - len(lines) * step) / 2 if center else 0)
    for i, line in enumerate(lines):
        draw.text(((x + right) / 2 if center else x, start + i * step),
                  line, font=font, fill=fill, anchor='mt' if center else 'lt')


def clean_visual(visual):
    """Historical or manually authored scenes can have no visual brief."""
    if not isinstance(visual, dict) or visual.get('kind') not in VISUAL_KINDS:
        return None
    items = visual.get('items')
    if not isinstance(items, list) or not all(isinstance(item, str) for item in items):
        return None
    kind = visual['kind']
    limit = 4 if kind == 'tiles' else 3
    items = [' '.join(item.split())[:45] for item in items[:limit] if item.strip()]
    if not items or (kind == 'circles' and not circle_groups(items)) or (kind == 'tiles' and len(items) != 4):
        return None
    caption = visual.get('caption')
    if kind == 'trend' and not _trend_values(items):
        kind = 'sequence'
    return kind, items, ' '.join(caption.split())[:70] if isinstance(caption, str) else ''


def _trend_values(items):
    if len(items) not in (2, 3):
        return None
    matches = [_NUMBER.fullmatch(item) for item in items]
    if not all(matches) or len({match[2].casefold() for match in matches}) != 1:
        return None
    values = [float(match[1].replace(' ', '').replace(',', '.').replace('−', '-')) for match in matches]
    return values if any(values) else None


def _trend_points(items, width, height):
    values = _trend_values(items)
    low, high = min(0, min(values)), max(0, max(values))
    chart_top, chart_bottom = 81, height - 61
    step = (width - 156) / (len(values) - 1)
    factor = (chart_bottom - chart_top) / (high - low)
    points = [(round(78 + i*step), round(chart_bottom - (value-low)*factor))
              for i, value in enumerate(values)]
    return points, round(chart_bottom + low*factor)


def _trend(draw, items, width, height, color):
    points, zero = _trend_points(items, width, height)
    draw.line((47, zero, width - 36, zero), fill=STAGE_RULE, width=1)
    draw.text((35, zero), '0', font=typeface(17,'mono'), fill=STAGE_MUTED, anchor='rm')
    for x, y in points:
        draw.line((x, y, x, zero), fill=STAGE_RULE, width=1)
    draw.line(points, fill='#8290b2', width=3, joint='curve')
    for i, ((x, y), label) in enumerate(zip(points, items)):
        adjacent = [points[j][1] for j in (i-1,i+1) if 0 <= j < len(points)]
        text_top = y + 12 if all(y > neighbor for neighbor in adjacent) else y - 46
        type_block(draw, label, (x - 73, text_top, x + 73, text_top + 34), 30,
                   WHITE, 'semibold', center=True, gap=1.0)
        draw.ellipse((x-6,y-6,x+6,y+6), fill='#1d2642', outline=color, width=1)


@functools.lru_cache(16)
def _surface(size, c0, c1, seed):
    """A subtle stationary grain keeps gradient ramps clean through H.264."""
    base, light = ImageColor.getrgb(c0), ImageColor.getrgb(c1)
    rng = random.Random(seed)
    width, height = (round(d / 4) for d in size)
    pixels = []
    for y in range(height):
        for x in range(width):
            distance = math.hypot(x / width - .77, (y / height - .12) * .75)
            value = max(0, 1 - distance * 1.35) ** 1.5
            grain = rng.randrange(-4, 5)
            pixels.append(tuple(max(0, min(255, round(a + (b - a) * value + grain)))
                                for a, b in zip(base, light)))
    texture = Image.new('RGB', (width, height))
    texture.putdata(pixels)
    return texture.resize(size, Image.Resampling.BICUBIC)


def _rule(draw, x, y, color):
    draw.line((x, y, x + 21, y), fill=color, width=3)


def _brand(draw, y, index, count, palette, topic):
    _, ink, accent, soft, grid, _, _ = palette
    draw.rounded_rectangle((57, y + 1, 89, y + 33), 6, fill=accent)
    mark = WHITE if palette[0] == PALETTES['paper'][0] else PALETTES['night'][0]
    draw.line((64, y + 15, 64, y + 9, 71, y + 9), fill=mark, width=2)
    draw.line((82, y + 19, 82, y + 25, 75, y + 25), fill=mark, width=2)
    draw.polygon(((70, y + 13), (70, y + 21), (78, y + 17)), fill=mark)
    brand = _INSTANCE['profile']['name'].upper() if _INSTANCE else 'КАДР'
    face = typeface(26, 'display')
    if _INSTANCE:
        topic = ''
        for size in range(26, 15, -1):
            face = typeface(size, 'display')
            if draw.textlength(brand, font=face) <= 362:break
        if draw.textlength(brand, font=face) > 362:
            while brand and draw.textlength(brand + '…', font=face) > 362:brand = brand[:-1]
            brand += '…'
    draw.text((102, y + 4), brand, font=face, fill=ink, anchor='lt')
    if topic:
        draw.line((190, y + 6, 190, y + 26), fill=grid, width=1)
        draw.text((204, y + 8), topic, font=typeface(19, 'semibold'), fill=soft, anchor='lt')
    segment = 112 / count
    for i in range(count):
        p0 = 491 + segment * i
        draw.line((p0, y + 15, p0 + segment - 4, y + 15),
                  fill=accent if i <= index else grid, width=3)


def _visual_background(box, palette, index):
    x, y, right, bottom = box
    size = right - x, bottom - y
    start, end = ('#14172f', '#45477a') if palette[0] == PALETTES['paper'][0] else ('#10182d', '#2a426a')
    stage = _surface(size, start, end, 305 + index % 2).copy()
    draw = ImageDraw.Draw(stage)
    for px in range(20, size[0] - 16, 20):
        for py in range(18, size[1] - 10, 20):
            draw.point((px, py), fill='#6c7696')
    return stage


def _frame_mark(draw, w, h, accent):
    for x, y, dx, dy in ((13, 13, 8, 8), (w-14,13,-8,8), (13,h-14,8,-8), (w-14,h-14,-8,-8)):
        draw.line((x+dx, y, x, y, x, y+dy), fill=accent, width=1)


def _pair(draw, items, width, height, color):
    items = items[:3]
    count = len(items)
    gap = 12
    margin = 27
    column = (width - 2 * margin - (count - 1) * gap) // count
    for idx, item in enumerate(items):
        x = margin + idx * (column + gap)
        label, divider, value = item.partition('|')
        value = (value if divider else label).strip()
        active = idx == count - 1
        doc = bool(divider and re.search(r'ОТЧ[ЕЁ]Т|ПИСЬМ|ДОКУМЕНТ|ДОГОВОР|ИСТОЧНИК|ОРИГИНАЛ', label.upper()))
        money = bool(re.search(r'\d\s*₽', value)) and len(value) <= 24
        chat = bool(divider and re.search(r'\bИИ\b|ЧАТ|ПРОМПТ|ЗАПРОС', label.upper()))
        frame_bottom = height - 39
        tint = color if active else STAGE_RULE
        if money:
            draw.rounded_rectangle((x, 58, x+column, frame_bottom), radius=12,
                                   fill='#dedaff' if active else '#f4f1e7', outline=tint, width=1)
            for py in (91, frame_bottom - 25):
                draw.ellipse((x+column-19,py-3,x+column-13,py+3), fill='#9595ab')
            draw.line((x + 16, frame_bottom-28, x + column - 26, frame_bottom-28), fill='#a7a5b9', width=1)
        elif doc:
            draw.rounded_rectangle((x, 58, x+column, frame_bottom), radius=7, fill='#f0ede3')
            draw.polygon(((x+column-24,58),(x+column,82),(x+column-24,82)), fill='#cfccd7')
            draw.line((x+16,frame_bottom-25,x+column-23,frame_bottom-25), fill='#c1bdc9', width=1)
        else:
            draw.rounded_rectangle((x, 58, x+column, frame_bottom), radius=10,
                                   fill='#212a4b' if active else '#191f39', outline=tint, width=1)
        if chat:
            draw.rounded_rectangle((x+10, 133, x+column-10, frame_bottom-18), 11, fill='#303d64')
            draw.polygon(((x+column-30,frame_bottom-23),(x+column-10,frame_bottom-23),
                          (x+column-10,frame_bottom-11)), fill='#303d64')
        if divider:
            type_block(draw, label.strip(), (x + 15, 78, x + column - 15, 123), 22,
                       '#343653' if money or doc else STAGE_MUTED, 'semibold')
            _rule(draw, x + 15, 122, '#6260aa' if money or doc else tint)
        type_block(draw, value,
                   (x + 15, 139 if divider else 74, x + column - 15, frame_bottom - (27 if money or doc or chat else 13)),
                   60 if money and count <= 2 else 43 if count <= 2 else 33,
                   '#202346' if money or doc else color if active and not chat else WHITE, center=True, gap=1.06)


def _opening_items(kind, items):
    if kind == 'comparison' and len(items) > 1:
        return items
    return ()


def _opening_rows(width, height, count):
    margin, gap = 22, 13
    step = (height - 2*margin + gap) // count
    return [(margin, margin+i*step, width-margin, margin+(i+1)*step-gap) for i in range(count)]


def _opening_pair(draw, items, width, height):
    for index, ((left, top, right, bottom), item) in enumerate(zip(_opening_rows(width,height,len(items)),items)):
        label, divider, value = item.partition('|')
        primary = index == len(items) - 1
        surface, ink, muted = ('#ece9f7','#222443','#464969') if primary else ('#243254',WHITE,'#d0d8ee')
        draw.rounded_rectangle((left,top,right,bottom), radius=12, fill=surface, outline=STAGE_RULE, width=1)
        x = left+17
        value_top = top+14
        if divider:
            type_block(draw, label, (x,top+11,right-17,top+38), 24, muted, 'semibold', gap=1.0)
            value_top = top+40
        type_block(draw, value if divider else label, (x,value_top,right-17,bottom-7),
                   57 if len(items) == 2 else 46, ink, 'semibold', gap=1.02)


def _path(draw, items, width, height, color):
    offset = 31
    row = (height - 60) // len(items)
    radius = 14
    rail = 43
    for idx, text in enumerate(items):
        y = offset + idx * row
        mid = y + row // 2
        if idx < len(items) - 1:
            draw.line((rail, mid + radius, rail, mid + row - radius), fill=STAGE_RULE, width=2)
        draw.ellipse((rail-radius,mid-radius,rail+radius,mid+radius), outline=color, fill='#1e2847', width=1)
        draw.text((rail, mid + 1), str(idx+1), font=typeface(16,'mono'), fill=color, anchor='mm')
        draw.rounded_rectangle((70, y + 5, width - 27, y + row - 5), 7,
                               fill='#202b4b', outline=STAGE_RULE, width=1)
        type_block(draw, text, (84, y + 10, width - 42, y + row - 9), 30, WHITE, 'semibold', center=True)


def _tile_boxes(width, height):
    left, top, gap = 26, 32, 12
    cell_width, cell_height = (width - 2*left - gap)//2, (height - 2*top - gap)//2
    for i in range(4):
        x = left + (i % 2) * (cell_width + gap)
        y = top + (i // 2) * (cell_height + gap)
        yield x, y, x + cell_width, y + cell_height


def _tiles(draw, items, width, height):
    for (x, y, right, lower), item in zip(_tile_boxes(width,height), items, strict=True):
        label, divider, value = item.partition('|')
        draw.rounded_rectangle((x,y,right,lower), 9, fill='#243254', outline=STAGE_RULE)
        if divider:
            type_block(draw, label, (x+9,y+8,right-9,y+30), 19, STAGE_MUTED, 'semibold', center=True)
        type_block(draw, value if divider else label, (x+9,y+(35 if divider else 9),right-9,lower-8),
                   31, WHITE, 'semibold', center=True)


def _circles(draw, items, width, height, tint):
    groups = circle_groups(items)
    side = (width - 54) / 2
    gap = 10
    available = height - 112
    scale = min((side-24)/max(d for _,d in groups),
                min((available-gap*(count-1))/(diameter*count) for count,diameter in groups))
    draw.line((width//2, 38, width//2, height-36), fill=STAGE_RULE, width=1)
    for i, (count, diameter) in enumerate(groups):
        center = 27 + side*(i+.5)
        size = diameter*scale
        y = 46 + (available-size*count-gap*(count-1))/2
        color = tint if i else '#afbddc'
        for _ in range(count):
            draw.ellipse((center-size/2,y,center+size/2,y+size), fill='#26375a', outline=color, width=3)
            draw.line((center-size/2+2,y+size/2,center+size/2-2,y+size/2), fill=color, width=2)
            y += size+gap
        type_block(draw, items[i], (round(center-side/2)+4,height-54,round(center+side/2)-4,height-17),
                   30, color, 'semibold', center=True)


def _map(draw, width, height, color, index):
    """An abstract graphic for legacy scenes with no author-provided visual."""
    for i in range(5):
        inset = 26 + 14*i
        shift = 22*i if index % 2 else 8*i
        draw.rounded_rectangle((inset+shift, 29+11*i, width-inset, height-27-11*i),
                               radius=18+9*i, outline=STAGE_RULE, width=1)
    midx, midy = width//2 + 6, height//2
    for i, (dx, dy) in enumerate(((-133,38),(-91,-64),(56,62),(126,-47))):
        draw.line((midx,midy,midx+dx,midy+dy), fill=STAGE_RULE, width=2)
        r = 6 if i % 2 else 4
        draw.ellipse((midx+dx-r,midy+dy-r,midx+dx+r,midy+dy+r), outline=color, width=2)
    draw.ellipse((midx-29,midy-29,midx+29,midy+29), outline=color, width=1)
    draw.ellipse((midx-7,midy-7,midx+7,midy+7), fill=color)


def _visual(scene, box, palette, index, *, opening=False):
    stage = _visual_background(box, palette, index)
    draw = ImageDraw.Draw(stage)
    w, h = stage.size
    color = palette[-1]
    brief = clean_visual(scene.get('visual'))
    if not brief:
        _map(draw, w, h, color, index)
    else:
        kind, items, note = brief
        content_h = h - (42 if note else 0)
        opening_items = _opening_items(kind, items) if opening else ()
        if opening_items:
            _opening_pair(draw, opening_items, w, content_h)
        elif kind == 'comparison' and len(items) >= 2:
            _pair(draw, items, w, content_h, color)
        elif kind == 'sequence':
            _path(draw, items, w, content_h, color)
        elif kind == 'tiles':
            _tiles(draw, items, w, content_h)
        elif kind == 'circles':
            _circles(draw, items, w, content_h, color)
        elif kind == 'trend':
            _trend(draw, items, w, content_h, color)
        elif kind == 'equation' and len(items) == 1 and items[0].count('=') == 1 and content_h >= 220:
            left, right = (part.strip() for part in items[0].split('=', 1))
            pivot = round(content_h * .53)
            type_block(draw, left, (37, 44, w-37, pivot), 62, WHITE, 'semibold', center=True)
            draw.line((w//2-31,pivot+4,w//2+31,pivot+4), fill=STAGE_RULE, width=1)
            type_block(draw, f'= {right}', (37, pivot+14, w-37, content_h-25),
                       86 if index == 0 else 74, color, 'semibold', center=True)
        else:
            for k in range(3):
                r = 86 + 28 * k
                draw.arc((w-113-r, 30-r, w-113+r, 30+r), 35, 178, fill=STAGE_RULE, width=1)
            if kind == 'quote':
                draw.text((28, 24), '«', font=typeface(62,'display'), fill=color, anchor='lt')
            elif kind in ('metric', 'equation'):
                _rule(draw, 39, 47, color)
            limit = {'metric': 150 if index == 0 else 115, 'equation': 65 if index == 0 else 58,
                     'quote': 57 if index == 0 else 49, 'spotlight': 65 if index == 0 else 57}.get(kind, 58)
            font = 'semibold' if kind == 'equation' else 'display'
            type_block(draw, '  →  '.join(items), (37, 68, w - 37, content_h - 36),
                       limit, color if kind in ('metric','equation') else WHITE, font, center=True)
        if note:
            draw.line((27, h-56, w-27, h-56), fill=STAGE_RULE, width=1)
            type_block(draw, note, (29, h-48, w-29, h-16), 21, STAGE_MUTED, 'body', center=True)
    _frame_mark(draw, w, h, color)
    return stage


def _background(palette, size):
    paper = palette[0] == PALETTES['paper'][0]
    end = '#deddf2' if paper else '#2c365c'
    return _surface(size, palette[0], end, 603).copy()


def _stage(image, scene, box, palette, index, *, opening=False):
    x, y, right, bottom = box
    left = x - 27
    stage = _visual_background((left,y,right,bottom), palette, index)
    guide = ImageDraw.Draw(stage)
    width, height = stage.size
    lane = stick_actor.LANE_WIDTH + (x - left)
    guide.line((16, height - 33, lane - 12, height - 33), fill=STAGE_RULE, width=2)
    guide.line((lane - 7, 16, lane - 7, height - 16), fill=STAGE_RULE, width=1)
    _frame_mark(guide, width, height, palette[-1])
    image.paste(stage, (left, y))
    panel = (left + lane, y, right, bottom)
    image.paste(_visual(scene, panel, palette, index, opening=opening), panel[:2])
    return panel


def demo_panel(items, progress):
    key, step = items
    canvas = Image.new('RGB', (600, 520), '#121525')
    painter = optic_demo if key in OPTICAL else phone_demo
    painter.draw(canvas, key, int(step), progress)
    return canvas


def demo_base(scene, index, count):
    im = Image.new('RGB', (720, 1280), '#121525')
    draw = ImageDraw.Draw(im)
    optical = scene['visual']['items'][0] in OPTICAL
    _brand(draw, 94, index, count, PALETTES['night'], 'Проверь глазами' if optical else 'Скрытые функции')
    type_block(draw, scene['headline'], (52, 152, 643, 329), 69, WHITE, gap=1.04, center=True)
    return im, (45, 337, 645, 857)


def scene_base(scene, index, count, palette, topic, *, hook=False):
    if scene.get('visual', {}).get('kind') == 'demo':
        return demo_base(scene, index, count)
    im = _background(palette, (720, 1280))
    d = ImageDraw.Draw(im)
    _, fg, accent, _, grid, _, _ = palette
    kind = (clean_visual(scene.get('visual')) or (None,))[0]
    if index == 0:
        paper = palette[0] == PALETTES['paper'][0]
        start, end = ('#17182e', '#474a79') if paper else ('#101527', '#273e63')
        im.paste(_surface((720, 797), start, end, 141), (0,0))
        _brand(d, 113, index, count, PALETTES['night'], topic)
        d.line((57, 162, 604, 162), fill='#7280a3', width=1)
        title = (57, 189, 612, 393)
        type_block(d, scene['headline'], title, 83, WHITE, gap=1.01)
        box = (57, 393, 604, 768)
    else:
        _brand(d, 124, index, count, palette, topic)
        d.line((57, 177, 604, 177), fill=grid, width=1)
        graphic_top = 445 if kind in ('equation', 'sequence') else 421
        type_block(d, scene['headline'], (57, 206, 609, graphic_top-24), 67, fg, gap=1.03)
        box = (57, graphic_top, 604, 789)
    panel = _stage(im, scene, box, palette, index, opening=index == 0 or hook)
    d.line((57, 815, 604, 815), fill=grid, width=1)
    d.rectangle((57, 838, 59, 954), fill=accent)
    return im, panel


def subtitle(layer, phrase, palette, *, demo=False):
    if demo:
        type_block(ImageDraw.Draw(layer), phrase, (156, 880, 629, 1050), 39, WHITE,
                   'semibold', gap=1.16, center=True)
        return
    # Allow a third line for a complete opening question at phone size.
    type_block(ImageDraw.Draw(layer), phrase, (76, 846, 601, 984), 38, palette[1], 'semibold', gap=1.2)


@dataclass(frozen=True)
class SceneReveals:
    patches: tuple = ()
    opening_count: int = 0
    fps: int = 30


def reveals(box, palette, index, brief, frames, fps, *, hook=False):
    """Snapshot only the regions needed to reveal successive evidence."""
    if not brief:
        return SceneReveals()
    kind, items, note = brief
    opening_items = _opening_items(kind, items) if index == 0 or hook else ()
    if opening_items:
        return SceneReveals(opening_count=len(opening_items), fps=fps)
    x, y, right, bottom = box
    width = right - x
    height = bottom - y - (42 if note else 0)
    regions = []
    first_contact = min(frames*.38, fps*stick_actor.FIRST_CONTACT.get(kind,.69))
    if kind == 'comparison' and len(items) > 1:
        gap = 12
        column = (width - 54 - (len(items)-1)*gap) // len(items)
        for i in range(1,len(items)):
            left = 26 + i*(column+gap)
            regions.append(((left,55,left+column+2,height-36), round(first_contact+(i-1)*fps*.17)))
    elif kind == 'sequence':
        row = (height - 60) // len(items)
        for i in range(1,len(items)):
            top = 31+i*row
            start = max(first_contact, frames*i/len(items) - fps*.15)
            regions.append(((25,top,width-24,top+row), round(start)))
    elif kind == 'equation' and len(items) == 1 and items[0].count('=') == 1 and height >= 220:
        pivot = round(height*.53)
        regions.append(((33,pivot+11,width-33,height-17),round(first_contact)))
    if not regions:
        return SceneReveals()
    background = _visual_background(box, palette, index)
    return SceneReveals(tuple((background.crop(region), (x+region[0],y+region[1]), start, round(fps*.35))
                              for region, start in regions))


def movement(layer, box, number, total, palette, brief, reveal=SceneReveals()):
    """Advance the visual focus without adding synthetic chart values."""
    x,y,right,bottom = box
    if brief and brief[0] == 'demo':
        progress = min(1, number / max(1, total-2))
        layer.paste(demo_panel(brief[1], progress), (x,y))
        stick_actor.render(layer, (158,858,640,1087), 'metric', number, total, '#c6ff89')
        return
    for backdrop, (left, top), start, duration in reveal.patches:
        if number < start:
            layer.paste(backdrop, (left, top))
        elif number < start + duration:
            factor = (number - start) / duration
            content = layer.crop((left, top, left+backdrop.width, top+backdrop.height))
            layer.paste(Image.blend(backdrop, content, factor), (left, top))
    kind = brief[0] if brief else None
    stick_actor.render(layer, box, kind, number, total, palette[-1])
    d = ImageDraw.Draw(layer)
    timing = min(1, (number + 1) / total)
    width = right - x
    length = round((width - 54) * timing)
    tint = palette[-1]
    d.line((x+27, bottom-9, x+27+length, bottom-9), fill=tint, width=2)
    if number < 20:
        extent = min(100, 23 + number * 4)
        d.line((x, y, x + extent, y), fill=tint, width=3)
        d.line((x, y, x, y + extent / 3), fill=tint, width=3)
    if not brief:
        focal_x, focal_y = x + width//2 + 6, (y+bottom)//2
        radius = 28 + 35 * (number % 82) / 81
        d.arc((focal_x-radius, focal_y-radius, focal_x+radius, focal_y+radius),
              number*3, number*3+84, fill=tint, width=2)
        return
    kind, items, note = brief
    content_height = bottom - y - (42 if note else 0)
    item_count = len(items)
    active = min(item_count-1, int(timing*item_count))
    if reveal.opening_count:
        rows = _opening_rows(width, content_height, reveal.opening_count)
        elapsed = number/reveal.fps
        target = min(reveal.opening_count-1, int((elapsed+.20)/.8))
        left, top, right, lower = rows[target]
        d.rounded_rectangle((x+left-4,y+top-4,x+right+4,y+lower+4), 15, outline=tint, width=4)
    elif kind == 'tiles':
        left, top, edge, lower = tuple(_tile_boxes(width,content_height))[active]
        d.rounded_rectangle((x+left,y+top,x+edge,y+lower), 9, outline=tint, width=3)
    elif kind == 'sequence':
        row = (content_height - 60) // item_count
        mid = y + 31 + active*row + row//2
        d.arc((x+24,mid-19,x+62,mid+19), 0, 359, fill=tint, width=2)
        d.line((x+74,mid+row//2-7,x+103,mid+row//2-7), fill=tint, width=2)
    elif kind == 'comparison' and item_count > 1:
        column = (width - 54 - (item_count - 1)*12) // item_count
        start = x + 27 + active*(column + 12)
        d.line((start + 15, y+61, start + column - 15, y+61), fill=tint, width=3)
    elif kind == 'trend':
        points, _ = _trend_points(items, width, content_height)
        contact = min(total*.38,30*stick_actor.FIRST_CONTACT[kind])
        phase = min(1,max(0,(number + 1 - contact) / min(total - contact,46))) * (item_count - 1)
        for i, (px, py) in enumerate(points):
            if i > phase:
                break
            center = (x+px,y+py)
            if i + 1 < item_count:
                nx, ny = points[i+1]
                part = min(1, phase-i)
                d.line((*center, x+px+round((nx-px)*part), y+py+round((ny-py)*part)), fill=tint, width=5)
            d.ellipse((center[0]-6,center[1]-6,center[0]+6,center[1]+6), fill=tint)
    elif kind == 'metric':
        length = min(86, round(86 * (1 - (1 - timing) ** 3)))
        d.line((x+39, y+47, x+39+length, y+47), fill=tint, width=3)


def card(palette, scene, headline, body, index, topic):
    if scene.get('visual', {}).get('kind') == 'demo':
        im = Image.new('RGB', (720,900), '#121525')
        draw = ImageDraw.Draw(im)
        _brand(draw, 35, index, 5, PALETTES['night'], '')
        type_block(draw, headline, (42,84,678,220), 54, WHITE, center=True)
        panel = demo_panel(scene['visual']['items'], .81)
        im.paste(panel.resize((528,458), Image.Resampling.LANCZOS), (96,222))
        type_block(draw, body, (48,686,672,870), 33, WHITE, 'body', center=True)
        return im.resize((1080,1350), Image.Resampling.LANCZOS)
    im = _background(palette, (720, 900))
    d = ImageDraw.Draw(im)
    _, fg, accent, muted, grid, _, _ = palette
    _brand(d, 52, index, 5, palette, topic)
    d.line((57, 106, 663, 106), fill=grid, width=1)
    type_block(d, headline, (57, 139, 654, 313), 64, fg, gap=1.07)
    box = (57, 322, 663, 647)
    panel = _stage(im, scene, box, palette, index)
    kind = (clean_visual(scene.get('visual')) or (None,))[0]
    stick_actor.render(im, panel, kind, 26, 120, palette[-1])
    d.line((57, 683, 663, 683), fill=grid, width=1)
    d.rectangle((57, 707, 59, 832), fill=accent)
    type_block(d, body, (78, 714, 661, 849), 34, fg, 'body', gap=1.2)
    d.text((663, 865), f'{index+1:02}/05', font=typeface(17, 'mono'), fill=muted, anchor='rt')
    return im.resize((1080,1350), Image.Resampling.LANCZOS)
