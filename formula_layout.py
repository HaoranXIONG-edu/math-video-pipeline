# Adapted from AMC10 formula_layout.py; see PROVENANCE.json.
"""Baseline-aligned fraction and radical boxes, using the lesson's exact fonts."""
import re, math
from functools import lru_cache
from PIL import Image, ImageDraw

FONT = None
SCALE = 3
MATH = re.compile(r'[A-Za-z0-9πλΔ△√⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁽⁾ᵏ₀₁₂₃₄₅₆₇₈₉|_{}+−\-×÷·=<>≤≥±:.() /]+')


def join(boxes):
    if not boxes:
        return Image.new('RGBA', (1, 1)), 0
    baseline = max(b for _, b in boxes)
    below = max(im.height-b for im, b in boxes)
    out = Image.new('RGBA', (sum(im.width for im, _ in boxes), baseline+below))
    x = 0
    for im, b in boxes:
        out.alpha_composite(im, (x, baseline-b)); x += im.width
    return out, baseline


def literal(s, size, color):
    # Same fonts and baseline as prose; superscripts have their own smaller glyphs.
    from typography import glyphs
    gs = glyphs(s, size)
    widths = [max(1, math.ceil(ImageDraw.Draw(Image.new('L',(1,1))).textlength(c,font=f))) for c,f,*_ in gs]
    out = Image.new('RGBA', (max(1,sum(widths)), size*2))
    d = ImageDraw.Draw(out); x = 0; base = round(size*1.15)
    for (c,f,over,dy,*_), w in zip(gs,widths):
        d.text((x,base+dy),c,font=f,fill=color,anchor='ls')
        if over: d.line((x,base-size*.88,x+w,base-size*.88),fill=color,width=max(1,size//30))
        x += w
    bbox = out.getbbox()
    if not bbox: return Image.new('RGBA',(max(1,sum(widths)),1)), 0
    return out.crop((0,bbox[1],out.width,bbox[3])), base-bbox[1]


def outer(s):
    if not s.startswith('(') or not s.endswith(')'): return False
    depth=0
    for i,c in enumerate(s):
        depth += (c=='(')-(c==')')
        if depth==0 and i<len(s)-1: return False
    return depth==0


def expression(s, size, color, strip=False):
    s=s.strip()
    if strip and outer(s): s=s[1:-1].strip()
    depth=0; cuts=[]
    for i,c in enumerate(s):
        if c=='(': depth+=1
        elif c==')': depth-=1
        elif depth==0 and c in '=<>≤≥:+−-' and (i>0 or c in '=<>≤≥:'):
            cuts.append(i)
    if cuts:
        parts=[]; start=0
        for i in cuts:
            parts.extend([expression(s[start:i],size,color), literal(' '+s[i]+' ',size,color)]); start=i+1
        parts.append(expression(s[start:],size,color))
        return join(parts)
    # A product of fractions must stay on one mathematical axis, not nest
    # everything before the last slash into that slash's numerator.
    depth=0; fraction_seen=False; products=[]
    for i,c in enumerate(s):
        depth+=(c=='(')-(c==')')
        if depth==0 and c=='/': fraction_seen=True
        if depth==0 and c in '×÷' and fraction_seen: products.append(i)
    if products:
        parts=[]; start=0
        for i in products:
            parts.extend([expression(s[start:i],size,color),literal(' '+s[i]+' ',size,color)])
            start=i+1
        parts.append(expression(s[start:],size,color))
        return join(parts)
    depth=0; slash=-1
    for i,c in enumerate(s):
        depth+=(c=='(')-(c==')')
        if depth==0 and c=='/': slash=i
    if slash>=0:
        child=max(12,round(size*.80))
        num,nb=expression(s[:slash],child,color,True)
        den,db=expression(s[slash+1:],child,color,True)
        pad=max(3,round(size*.12)); gap=max(3,round(size*.10)); rule=max(2,round(size*.045))
        w=max(num.width,den.width)+2*pad
        out=Image.new('RGBA',(w,num.height+den.height+2*gap+rule))
        out.alpha_composite(num,((w-num.width)//2,0))
        line=num.height+gap
        ImageDraw.Draw(out).rectangle((0,line,w-1,line+rule-1),fill=color)
        out.alpha_composite(den,((w-den.width)//2,line+rule+gap))
        return out, round(line+rule/2+size*.27)
    parts=[]; start=0; i=0
    while i<len(s):
        if s[i]=='(':
            k=i+1; depth=1
            while k<len(s) and depth:
                depth+=(s[k]=='(')-(s[k]==')'); k+=1
            if '/' in s[i:k] or '√' in s[i:k]:
                if i>start: parts.append(literal(s[start:i],size,color))
                parts.extend([literal('(',size,color),expression(s[i+1:k-1],size,color),literal(')',size,color)])
                i=k; start=k; continue
            i=k; continue
        if s[i]=='√':
            if i>start: parts.append(literal(s[start:i],size,color))
            j=i+1
            if j<len(s) and s[j]=='(':
                k=j+1; depth=1
                while k<len(s) and depth:
                    depth+=(s[k]=='(')-(s[k]==')'); k+=1
                content=s[j+1:k-1]
            else:
                m=re.match(r'[0-9]+|[A-Za-zπλ](?:[⁰¹²³⁴⁵⁶⁷⁸⁹]+)?',s[j:])
                k=j+len(m[0]) if m else j+1; content=s[j:k]
            rad,base=expression(content,size,color)
            gap=max(3,round(size*.10)); rw=round(size*.63); top=gap
            out=Image.new('RGBA',(rw+rad.width+gap,rad.height+gap*2))
            out.alpha_composite(rad,(rw,top+gap))
            d=ImageDraw.Draw(out); thickness=max(2,round(size*.045))
            # A continuous radical stroke joins the full-width vinculum.
            yy=out.height-2
            d.line([(0,round(yy*.58)),(round(rw*.22),round(yy*.49)),(round(rw*.48),yy),(rw-2,top),(out.width-1,top)],fill=color,width=thickness,joint='curve')
            parts.append((out,base+top+gap)); i=k; start=k
        else: i+=1
    if start<len(s): parts.append(literal(s[start:],size,color))
    return join(parts) if parts else literal(s,size,color)


@lru_cache(maxsize=4096)
def formula(s, size, color):
    im,b=expression(s,size*SCALE,color)
    w=max(1,round(im.width/SCALE)); h=max(1,round(im.height/SCALE))
    return im.resize((w,h),Image.Resampling.LANCZOS), b/SCALE


def spans(value):
    if value == 'V = 底面积 × 高 / 3':
        yield 0,len(value),value
        return
    for m in MATH.finditer(value):
        s=m[0]; stripped=s.strip()
        if ('/' in s or '√' in s) and re.search(r'[A-Za-z0-9πλ]',s):
            left=len(s)-len(s.lstrip()); right=len(s.rstrip())
            yield m.start()+left,m.start()+right,stripped
