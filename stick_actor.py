"""Articulated Kadr performances using the original B5 neutral actor rig.

Neutral dimensions, rotation and two-bone IK ported to Pillow/Python from
kaomei/stickman-video-director, commit c39778a8cb77a30fe83b57db23711d1ba4850ab8,
examples/b5-mei-event-relay/mei-reference-rig.cjs. Poses, prop shapes and
portrait staging are authored here for the current editorial scenes.

MIT License

Copyright (c) 2026 Stickman Video Director contributors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""
import math

from PIL import ImageDraw


HEAD_RADIUS, HEAD_Y, NECK_Y, SHOULDER_Y = 60, -195, -130, -115
ARM, LEG = (86, 84), (80, 80)
BODY_STROKE, HEAD_STROKE, EYE_RADIUS, MOUTH_STROKE = 18, 11, 7, 7
FIRST_CONTACT = {'comparison': .66, 'trend': .63, 'equation': .72,
                 'sequence': .57, 'quote': .70, 'metric': .67, 'spotlight': .73}
LANE_WIDTH = 162


def _ramp(t, lo, hi):
    s = min(1, max(0, (t - lo) / (hi - lo)))
    return s * s * (3 - 2*s)


def _rotate(point, origin, degrees):
    angle = math.radians(degrees)
    c, s = math.cos(angle), math.sin(angle)
    x, y = point[0] - origin[0], point[1] - origin[1]
    return origin[0] + c*x - s*y, origin[1] + s*x + c*y


def _normal_frame(hip, lean, scale, head_counter):
    def world(point):
        x, y = point
        return _rotate((hip[0] + scale*x, hip[1] + scale*y), hip, lean)
    head_local = _rotate((0, HEAD_Y), (0, -135), head_counter)
    return world((0, SHOULDER_Y)), world((0, NECK_Y)), world(head_local), lean + head_counter


def _ik(start, end, lengths, scale, side):
    """Original circular-intersection inverse kinematics, clamped to reachable targets."""
    a, b = (part * scale for part in lengths)
    dx, dy = end[0] - start[0], end[1] - start[1]
    distance = max(.01, math.hypot(dx, dy))
    direction = (dx / distance, dy / distance) if dx or dy else (0, 1)
    d = min(a+b-.01, max(abs(a-b)+.01, distance))
    u, v = direction
    endpoint = (start[0] + d*u, start[1] + d*v)
    projection = (a*a-b*b+d*d)/(2*d)
    height = math.sqrt(max(0, a*a-projection*projection))
    joint = (start[0]+projection*u-height*v*side, start[1]+projection*v+height*u*side)
    return start, joint, endpoint


def _round_line(draw, points, color, width):
    width = max(1, round(width))
    draw.line(points, fill=color, width=width, joint='curve')
    radius = width / 2
    for x, y in (points[0], points[-1]):
        draw.ellipse((x-radius,y-radius,x+radius,y+radius), fill=color)


def _face(draw, head, angle, scale, line, beat, resting, time):
    x, y = head
    radius = HEAD_RADIUS*scale
    fill, ink = '#f3eee2', '#22263b'
    draw.ellipse((x-radius,y-radius,x+radius,y+radius), fill=fill, outline=line,
                 width=max(2,round(HEAD_STROKE*scale*.7)))

    def point(px, py):
        return _rotate((x+px*scale,y+py*scale),head,angle)

    look = 7*beat
    blink = (time+.82)%3.3 < .11
    for eye in (-17, 18):
        px, py = point(eye+look,-5+4*resting)
        r = EYE_RADIUS*scale*.65
        if blink:
            _round_line(draw,[(px-r,py),(px+r,py)],ink,max(1,r*.55))
        else:
            draw.ellipse((px-r,py-r*1.35,px+r,py+r*1.35), fill=ink)
        center = eye + look
        lift = 10*beat if eye > 0 else 3*beat
        _round_line(draw,[point(center-9,-22-lift),point(center,-28-lift),point(center+8,-22-lift)],ink,2*scale)

    if beat > .77 and resting < .45:
        cx, cy = point(8,19)
        draw.ellipse((cx-6*scale,cy-9*scale,cx+6*scale,cy+9*scale), outline=ink, width=2)
    else:
        _round_line(draw,[point(-8,21),point(4,24+4*resting),point(17,18+3*resting)],ink,MOUTH_STROKE*scale*.58)


def _paper(draw, grip, line, accent, tilt):
    x, y = grip
    points = [(-25,-17),(10,-17),(21,-7),(21,24),(-25,24)]
    corners = [_rotate((x+a,y+b),grip,tilt) for a,b in points]
    draw.polygon(corners, fill='#efebdf')
    _round_line(draw,corners+[corners[0]],line,2)
    for row, end in ((-4,9),(3,6),(11,10)):
        draw.line([_rotate((x-17,y+row),grip,tilt),_rotate((x+end,y+row),grip,tilt)],
                  fill='#505779' if row else accent,width=2)


def render(image, box, kind, number, total, accent, *, fps=30):
    """Look, plant a foot, touch the evidence, and hold for reading."""
    edge, top, _, bottom = box
    draw = ImageDraw.Draw(image)
    height = bottom-top
    t = number/fps
    contact = FIRST_CONTACT.get(kind, .69)
    t1 = min(contact, total/fps*.38)
    look = _ramp(t,.08,t1*.68)
    plant = _ramp(t,.05,t1*.90)
    reach = _ramp(t,t1*.37,t1)
    hold = _ramp(t,t1+.47,t1+1.47)
    scale = min(.66, (height-59)/418)
    floor = bottom-34
    anchor = edge-92
    hip = (anchor-18*(1-plant)+7*reach-6*hold,
           floor-146*scale+4*reach-3*hold)
    lean = -7+21*look-10*hold
    shoulder, neck, head, angle = _normal_frame(hip,lean,scale,-10*look+7*hold)
    trail = (anchor-34-11*(1-plant), floor)
    lead = (anchor+18+18*plant, floor-20*math.sin(math.pi*plant))
    fabric = '#ddddec'
    line = '#f5f4ed'
    for shoe, side, weight in ((trail,1,fabric),(lead,-1,line)):
        leg = _ik(hip,shoe,LEG,scale,side)
        _round_line(draw,leg,weight,BODY_STROKE*scale*.63)
        fx,fy = leg[-1]
        _round_line(draw,[(fx-5,fy),(fx+12,fy)],weight,7*scale)

    _round_line(draw,[hip,shoulder,neck],line,BODY_STROKE*scale*.68)
    office = kind in ('quote','comparison','spotlight',None)
    left = (shoulder[0]-40+10*reach,shoulder[1]+(46 if office else 63)-13*look)
    far_arm = _ik((shoulder[0]-6,shoulder[1]+4),left,ARM,scale,1)
    _round_line(draw,far_arm,fabric,BODY_STROKE*scale*.55)

    target_ratio = {'trend': .43, 'equation': .64, 'sequence': .43, 'metric': .54}.get(kind,.43)
    target_y = top+height*target_ratio
    if kind == 'sequence':
        second = _ramp(t,t1+.52,t1+1.02)
        third = _ramp(t,t1+1.1,t1+1.62)
        target_y += height*(.09*second+.055*third)
    elif kind == 'trend':
        target_y -= height*.07*_ramp(t,t1,t1+1.12)
    near = (shoulder[0]+22+(edge-10-shoulder[0]-22)*reach-24*hold,
            shoulder[1]+58+(target_y-shoulder[1]-58)*reach+28*hold)
    near_arm = _ik((shoulder[0]+7,shoulder[1]+3),near,ARM,scale,-1)
    _round_line(draw,near_arm,line,BODY_STROKE*scale*.61)
    _face(draw,head,angle,scale,line,look,hold,t)

    if office:
        _paper(draw,far_arm[-1],fabric,accent,-14+29*look-11*hold)
        fx,fy = far_arm[-1]
        draw.ellipse((fx-4,fy-4,fx+4,fy+4),fill=line)

    wrist = near_arm[-1]
    pen_tip = (wrist[0]+15+4*reach,wrist[1]-6*reach)
    _round_line(draw,[wrist,pen_tip],accent,3)
    if t1-.01 <= t <= t1+.32:
        # The contact cue is drawn at the hand and kept outside the evidence text.
        r = 3+17*_ramp(t,t1,t1+.28)
        tx,ty = pen_tip
        draw.arc((tx-r,ty-r,tx+r,ty+r),-80,77,fill=accent,width=2)
