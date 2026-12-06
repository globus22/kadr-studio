"""Original, animated diagrams for the three phone demonstrations."""
from functools import lru_cache
import math
import os
from pathlib import Path

from PIL import ImageDraw, ImageFont


INK = '#121525'
DEEP = '#212844'
VIOLET = '#b7a4ff'
CREAM = '#fff5dc'
LIME = '#c6ff93'
ORANGE = '#ffad6b'
MUTED = '#adb6d3'


@lru_cache(maxsize=32)
def _font(size):
    folder = Path(os.environ.get('WINDIR', 'C:/Windows')) / 'Fonts'
    return ImageFont.truetype(str(folder / 'segoeuib.ttf'), size)


def _text(d, x, y, value, size, color=CREAM):
    d.text((x, y), value, fill=color, font=_font(size), anchor='mm')


def _ease(u):
    u = min(1, max(0, u))
    return u * u * (3 - 2 * u)


def _disk(d, x, y, radius, color):
    d.ellipse((x-radius, y-radius, x+radius, y+radius), fill=color)


def _check(d, x, y, r):
    _disk(d, x, y, r, LIME)
    d.line([(x-r*.52,y), (x-r*.12,y+r*.39), (x+r*.56,y-r*.39)],
           fill=INK, width=max(3, round(r*.19)), joint='curve')


def _jumper(d, x, ground, lift, scale):
    """Feet progress from the ground to a tucked jump, then return."""
    def point(a, b):
        return round(x+a*scale), round(ground+(b-100*lift)*scale)

    def limb(points):
        d.line([point(a,b) for a,b in points], fill=INK,
               width=round(11*scale), joint='curve')

    shade = scale*(77-38*lift)
    d.ellipse((x-shade,ground-5,x+shade,ground+7), fill='#8d7aca')
    for side in (-1,1):
        limb([(0,-74), (side*(24+40*lift),-42-24*lift),
              (side*(32-4*lift),-6-26*lift), (side*47,-4-26*lift)])
        limb([(0,-136), (side*45,-104-65*lift), (side*83,-95-105*lift)])
    d.rounded_rectangle((*point(-25,-150),*point(25,-66)),radius=round(17*scale),
                        fill=INK)
    d.rounded_rectangle((*point(-18,-146),*point(18,-77)),radius=round(9*scale),
                        fill=LIME)
    cx, cy = point(0,-180)
    _disk(d,cx,cy,34*scale,INK)
    _disk(d,cx,cy,28*scale,CREAM)
    for dx in (-10,10):
        _disk(d,cx+dx*scale,cy-3*scale,3.5*scale,INK)
    d.arc((cx-11*scale,cy,cx+11*scale,cy+14*scale),10,170,fill=INK,width=3)


def _live(d, step, t):
    if step == 0:
        lift = math.sin(math.pi*min(1, .14 + t*1.25))
    elif step == 1:
        # The shutter fires at the landing. The peak lies 2/3 s earlier.
        progress = min(1,max(0,(t-1/18)*9/4))
        lift = math.sin(math.pi*progress)
    elif step == 2:
        lift = _ease(t*1.8)
    else:
        lift = 1
    d.rounded_rectangle((42,14,558,355),radius=37,fill=VIOLET)
    _disk(d,458,82,36,CREAM)
    d.polygon([(42,280),(150,197),(273,301),(440,190),(558,275),(558,309),(42,309)],fill='#9c88da')
    d.line((42,309,558,309),fill=INK,width=3)
    _jumper(d,300,309,lift,.88)
    if step == 0:
        _text(d,300,421,'Прыжок уже закончился',33)
        _text(d,300,471,'Можно вернуть кадр?',28,LIME)
        return
    if step == 4:
        _check(d,496,296,35+3*math.sin(math.pi*t))
        _text(d,300,421,'Поймали прыжок',38,LIME)
        _text(d,300,472,'Из той же Live Photo',26,MUTED)
        return
    d.line((70,427,530,427),fill='#586083',width=6)
    for i in range(13):
        x=70+i*460/12
        h=14 if i%6==0 else 6
        d.line((x,427-h,x,427+h),fill=CREAM,width=3)
    _text(d,70,472,'−1,5 с',25)
    _text(d,300,472,'Снимок',24)
    _text(d,530,472,'+1,5 с',25)
    cursor = (70+460*t if step==1 else 300-102*lift)
    if step>1:
        d.line((cursor,427,300,427),fill=LIME,width=6)
    d.rounded_rectangle((cursor-6,402,cursor+6,452),radius=6,fill=LIME)
    if step==3:
        _check(d,502,298,35)
    _text(d,300,378,('','До и после снимка','Листаем назад','Выбираем главный кадр')[step],25,LIME)


def _cat(d,x,y,k,t):
    def points(*pairs):
        return [(x+dx*k,y+dy*k) for dx,dy in pairs]

    for side in [-1,1]:
        d.polygon(points((side*104,-14),(side*100,-126),(side*25,-77)),fill=ORANGE)
        d.polygon(points((side*90,-63),(side*88,-103),(side*54,-73)),fill='#ce6549')
    d.ellipse(points((-111,-86),(111,91)),fill=ORANGE)
    for dx in (-24,0,24):
        d.polygon(points((dx-8,-81),(dx+8,-81),(dx,-43)),fill='#ba5b33')
    for side in (-1,1):
        cx=x+side*46*k
        if .43<t<.49:
            d.line((cx-13*k,y,cx+13*k,y),fill=INK,width=5)
        else:
            _disk(d,cx,y,15*k,INK)
            _disk(d,cx-3*k,y-5*k,4*k,CREAM)
        _disk(d,x+side*20*k,y+38*k,25*k,CREAM)
        for offset in (-10,10):
            d.line(points((side*66,32+offset),(side*138,35+offset*2)),fill=INK,width=3)
    d.polygon(points((-12,24),(12,24),(0,36)),fill=INK)


def _pin(d,x,y,r):
    d.polygon([(x-r*.86,y+r*.45),(x+r*.86,y+r*.45),(x,y+r*1.85)],fill=ORANGE)
    _disk(d,x,y,r,ORANGE)
    _disk(d,x,y,r*.39,INK)


def _gps(d,step,t):
    if step == 2:
        d.rounded_rectangle((42,26,558,386),radius=32,fill='#383e64')
        for x in (88,213,339,464):
            for y in (68,171,274):
                d.rounded_rectangle((x,y,x+55,y+60),radius=9,fill='#565b86')
        d.line([(51,259),(173,259),(303,152),(548,152)],fill=CREAM,width=15,joint='curve')
        d.line([(170,36),(170,257),(362,375)],fill=CREAM,width=12,joint='curve')
        d.line([(400,35),(400,382)],fill=CREAM,width=12)
        _disk(d,300,220,76+18*t,'#7165a6')
        _pin(d,300,160+5*math.sin(t*6.28),40)
        _text(d,300,445,'Место съёмки',36,LIME)
        _text(d,300,488,'Если оно записано в файле',23,MUTED)
        return
    if step==3:
        for i,label in enumerate(('Поделиться','Параметры','Геопозиция')):
            y=33+139*i
            active=t>=.19*i
            d.rounded_rectangle((54,y,546,y+110),radius=27,fill=DEEP,outline=LIME if active else '#495275',width=3)
            _text(d,235 if i==2 else 300,y+53,label,33)
            if i<2:
                d.polygon([(287,y+117),(313,y+117),(300,y+131)],fill=VIOLET)
        off=_ease((t-.42)*4)
        d.rounded_rectangle((393,338,509,393),radius=29,fill=LIME if off<.5 else '#68718d')
        _disk(d,480-off*58,365,21,INK if off<.5 else CREAM)
        _text(d,300,467,'Выключаем для отправки' if off<.5 else 'Геопозиция выключена',28,LIME)
        return
    d.rounded_rectangle((87,21,513,390),radius=30,fill=CREAM)
    d.rounded_rectangle((101,35,499,339),radius=21,fill=VIOLET)
    _cat(d,300,213,1.15,t)
    if step==0:
        _pin(d,459,80+5*math.sin(t*6.28),32)
        _text(d,300,451,'Где снято это фото?',37)
    elif step==1:
        _disk(d,447,357,34+7*math.sin(math.pi*t),LIME)
        _disk(d,447,357,29,INK)
        _text(d,447,355,'i',38,CREAM)
        _text(d,300,454,'Откройте сведения',34)
    else:
        _check(d,446,347,38)
        _text(d,300,442,'Копия без геометки',36,LIME)
        _text(d,300,484,'Само фото остаётся у вас',23,MUTED)


def _cup(d,x,y,k):
    d.ellipse((x-76*k,y+27*k,x+76*k,y+55*k),fill=INK)
    d.ellipse((x+28*k,y-29*k,x+83*k,y+20*k),outline=CREAM,width=round(13*k))
    d.rounded_rectangle((x-60*k,y-36*k,x+60*k,y+42*k),radius=round(24*k),fill=CREAM)
    d.ellipse((x-60*k,y-52*k,x+60*k,y-14*k),fill=CREAM)
    d.ellipse((x-51*k,y-45*k,x+51*k,y-19*k),fill='#74442f')


def _receipt(d,x,y,k,highlight):
    w,h=92*k,102*k
    d.rectangle((x-w,y-h,x+w,y+h),fill=CREAM)
    for i in range(10):
        left=x-w+i*w/5
        d.polygon([(left,y+h),(left+w/10,y+h-9*k),(left+w/5,y+h)],fill=DEEP)
    for dy in (-74,-56,25,62):
        d.line((x-68*k,y+dy*k,x+68*k,y+dy*k),fill='#bdb5a6',width=max(2,int(4*k)))
    if highlight:
        d.rectangle((x-73*k,y-40*k,x+73*k,y+10*k),fill=LIME)
    _text(d,x,y-17*k,'КОФЕ',round(37*k),INK)


def _search(d,step,t):
    if step==3:
        _receipt(d,300,225,1.8,t>.18)
        _text(d,300,460,'Слово на чеке',36,LIME)
        return
    if step==0:
        _text(d,300,63,'Где чек из кофейни?',37)
    else:
        d.rounded_rectangle((56,18,544,105),radius=30,fill=CREAM)
        d.ellipse((85,41,116,72),outline=INK,width=5)
        d.line((112,68,128,84),fill=INK,width=6)
        value='кофе' if step==1 else '"кофе"'
        if step==2:
            value=value[:min(6,1+int(10*t))]
        _text(d,300,57,value,41,INK)
    if step==4:
        d.rounded_rectangle((43,142,278,400),radius=24,fill=DEEP)
        _receipt(d,160,271,1,True)
        d.rounded_rectangle((297,142,557,400),radius=24,fill=VIOLET)
        d.rounded_rectangle((319,222,535,400),radius=6,fill=CREAM)
        d.rectangle((340,280,430,400),fill=DEEP)
        d.rectangle((450,280,513,352),fill=DEEP)
        d.rounded_rectangle((315,193,539,259),radius=11,fill=LIME)
        _text(d,427,223,'КОФЕ',40,INK)
        _text(d,300,455,'И чек, и вывеска',35)
        return
    for i in range(4):
        x=171+(i%2)*259
        y=207+(i//2)*184
        color=(VIOLET,DEEP,ORANGE,'#7667b8')[i]
        d.rounded_rectangle((x-118,y-84,x+118,y+84),radius=21,fill=color)
        if i==1:
            _receipt(d,x,y,.73,step==2 and t>.48)
        else:
            _cup(d,x,y+5*math.sin(math.pi*(t+i/3)),1.05)
        if step==1 or (step==2 and i==1 and t>.48):
            d.rounded_rectangle((x-118,y-84,x+118,y+84),radius=21,outline=LIME,width=5)


def _clock(d, x, y, hour, t):
    _disk(d,x,y,79,CREAM)
    for i in range(12):
        a=i*math.pi/6
        _disk(d,x+67*math.sin(a),y-67*math.cos(a),3,INK)
    for a,length,width,color in [(0,55,6,INK),(hour*math.pi/6,39,9,INK),(t*math.pi,57,3,'#cd6039')]:
        d.line((x,y,x+length*math.sin(a),y-length*math.cos(a)),fill=color,width=width)
    _disk(d,x,y,6,INK)


def _time(d,step,t):
    if step in (1,2):
        _text(d,300,80,'Обычный текст' if step==1 else 'Формат «Дата»',36)
        d.rounded_rectangle((60,145,540,295),radius=36,fill=VIOLET)
        d.polygon([(80,254),(60,316),(151,279)],fill=VIOLET)
        _text(d,200,216,'Созвон в',37,INK)
        if step==2:
            d.rounded_rectangle((298,177,300+168*_ease(t*3),263),radius=12,fill=LIME)
        _text(d,380,216,'18:00',43,INK)
        if step==1:
            _text(d,300,390,'Все видят 18:00',35,LIME)
        else:
            _text(d,300,377,'Выберите дату и время',30,LIME)
            _text(d,300,432,'в своём часовом поясе',27,MUTED)
        return
    for x,place,hour,color in [(157,'Москва',18,VIOLET),(443,'Екатеринбург',20,LIME)]:
        d.rounded_rectangle((x-131,54,x+131,388),radius=32,fill=DEEP,outline=color,width=3)
        _text(d,x,100,place,27,color)
        _clock(d,x,221,hour,t)
        _text(d,x,337,f'{hour}:00',51,CREAM)
    label={0:'Когда подключаться?',3:'У каждого своё время',4:'Один и тот же созвон'}[step]
    _text(d,300,450,label,34,LIME)
    if step==4:
        _check(d,300,226,29+3*math.sin(t*math.pi))


def _robot(d,x,y,t):
    d.line((x,y-47,x,y-70),fill=VIOLET,width=5)
    _disk(d,x,y-72,9,LIME)
    d.rounded_rectangle((x-65,y-45,x+65,y+45),radius=27,fill=VIOLET)
    d.rounded_rectangle((x-49,y-27,x+49,y+17),radius=17,fill=INK)
    for side in (-1,1):
        _disk(d,x+side*21+5*math.sin(t*math.pi*2),y-5,8,LIME)


def _guest(d,step,t):
    _robot(d,100,245,t)
    _text(d,100,329,'Гостевой',23,VIOLET)
    _text(d,100,361,'бот',23,VIOLET)
    lines=[('Планы на вечер',0),('@бот, где кафе?',0),('Рядом с парком',1),('Открыто до 22',1),('Мои заметки',0)]
    for i,(label,level) in enumerate(lines):
        y=19+84*i
        x=201+level*43
        color=DEEP
        if i==1 and step>=1:
            color=LIME
        if level and step>=2 and t>=.18*(i-2):
            color=VIOLET
        if i in (0,4) and step==4:
            continue
        d.rounded_rectangle((x,y,578,y+68),radius=21,fill=color)
        if level:
            d.line([(222,173),(222,y+34),(243,y+34)],fill=VIOLET,width=4)
        if i in (0,4) and step>=3:
            for n in range(5):
                _disk(d,x+146+n*23,y+34,5,MUTED)
        else:
            _text(d,(x+578)/2,y+33,label,27,CREAM if color==DEEP else INK)
    if step in (1,2,3,4):
        d.line([(164,232),(177,232),(177,137),(201,137)],fill=LIME,width=4)
    _text(d,300,465,('Что видит гость?','Сообщение с упоминанием','И ответы на него',
                     'Остальные сообщения скрыты','Видна только эта ветка')[step],31,LIME)


def _suitcase(d,x,y,k):
    def box(left,top,right,bottom):
        return (x+k*left,y+k*top,x+k*right,y+k*bottom)
    d.rounded_rectangle(box(-42,-150,42,-87),radius=round(12*k),
                        outline=CREAM,width=round(10*k))
    for side in (-1,1):
        _disk(d,x+side*k*72,y+102*k,15*k,CREAM)
    d.rounded_rectangle(box(-111,-100,111,93),radius=round(28*k),fill=VIOLET)
    for offset in (-73,73):
        d.rounded_rectangle(box(offset-9,-100,offset+9,93),radius=round(4*k),fill='#674cb0')
    d.rounded_rectangle(box(-42,-58,42,-17),radius=round(8*k),fill=LIME)
    d.line(box(-25,-37,25,-37),fill=INK,width=round(6*k))


def _bag(d,step,t):
    if step==0:
        d.rounded_rectangle((16,343,584,398),radius=27,fill=DEEP)
        for i in range(10):
            _disk(d,46+(i*55+120*t)%510,370,14,MUTED)
        _suitcase(d,140+335*_ease(t),226,1)
        _text(d,300,458,'Чемодан в другом городе?',33)
    elif step==1:
        _suitcase(d,275,247,1.3)
        d.line((310,55,412,193),fill=CREAM,width=6)
        _disk(d,420,212,48+7*math.sin(math.pi*t),INK)
        _disk(d,420,212,42,LIME)
        _disk(d,420,212,19,INK)
        _text(d,300,448,'Метка Find Hub',35,LIME)
    elif step==2:
        _suitcase(d,181,230,.82)
        _pin(d,418,174+8*math.sin(math.pi*t),49)
        for j in range(5):
            _disk(d,293+14*j,204,4,LIME if j<7*t else MUTED)
        _text(d,300,377,'Скопируйте ссылку',34,LIME)
        _text(d,300,436,'На карте будет видна метка',27,MUTED)
    elif step==3:
        d.rounded_rectangle((52,111,207,333),radius=26,fill=DEEP,outline=VIOLET,width=4)
        _pin(d,130,190,32)
        d.line((108,309,152,309),fill=VIOLET,width=5)
        for n in range(7):
            _disk(d,228+n*20,217,5,LIME if n<t*10 else MUTED)
        d.polygon([(362,207),(441,188),(477,106),(501,106),(489,187),(554,205),
                   (554,229),(489,247),(501,328),(477,328),(441,246),(362,227)],fill=CREAM)
        _text(d,300,400,'Передайте ссылку',35,LIME)
        _text(d,300,452,'авиакомпании-партнёру',29)
    else:
        d.rounded_rectangle((127,42,473,354),radius=31,fill=CREAM)
        d.rounded_rectangle((127,42,473,118),radius=26,fill=VIOLET)
        for x in (188,412):
            d.rounded_rectangle((x-9,21,x+9,83),radius=7,fill=LIME)
        _text(d,300,220,'7',147,INK)
        _text(d,300,309,'дней',33,INK)
        d.rounded_rectangle((135,384,465,397),radius=6,fill=DEEP)
        d.rounded_rectangle((135,384,148+317*(1-t),397),radius=6,fill=LIME)
        _text(d,300,454,'Доступ можно закрыть раньше',29)


_DEMOS = {'live':_live, 'gps':_gps, 'search':_search, 'time':_time,
          'guest':_guest, 'bag':_bag}


def draw(image, key, step, t):
    """Paint a 600 × 520 panel. Time is the fraction of this shot."""
    canvas=ImageDraw.Draw(image)
    canvas.rectangle((0,0,599,519),fill=INK)
    _DEMOS[key](canvas,step,t)
