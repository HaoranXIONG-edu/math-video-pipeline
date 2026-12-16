# Adapted from AMC10 render_batch.py; see PROVENANCE.json.
import os, re
from functools import lru_cache
from PIL import Image, ImageDraw, ImageFont
from formula_layout import spans as formula_spans, formula
W,H=1280,720
INK='#25332F'; GREEN='#246448'; GOLD='#B18443'
@lru_cache(maxsize=128)
def font(size,kind='cn'):
 path=os.environ.get('DAILY_VIDEO_FONTS', '/System/Library/Fonts/Supplemental').rstrip('/')+'/'
 return ImageFont.truetype(path+('Songti.ttc' if kind=='cn' else 'STIXGeneral.otf' if kind=='sym' else 'Times New Roman Italic.ttf' if kind=='it' else 'Times New Roman.ttf'),size,index=6 if kind=='cn' else 0)
def glyphs(text,size):
 out=[];i=0
 while i<len(text):
  m=re.match(r'\\overline\{([^}]+)\}',text[i:])
  if m:
   for c in m[1]:out.append((c,font(size,'it'),True,0,i,i+len(m[0])))
   i+=len(m[0]);continue
  blank=re.match(r'_{2,}',text[i:])
  if blank:
   # A worksheet answer blank is not a run of subscript markers.
   for j in range(len(blank[0])):out.append(('_',font(size,'num'),False,0,i+j,i+j+1))
   i+=len(blank[0]);continue
  sub_grp=re.match(r'_\{([^}]+)\}',text[i:])
  if sub_grp:
   for sc in sub_grp[1]:
    skind='sym' if sc in '△Δ' else 'it' if sc.isascii() and sc.isalpha() else 'num'
    out.append((sc,font(round(size*.7),skind),False,round(size*.18),i,i+len(sub_grp[0])))
   i+=len(sub_grp[0]);continue
  if text[i]=='_' and i+1<len(text):
   out.append((text[i+1],font(round(size*.7),'it'),False,round(size*.18),i,i+2));i+=2;continue
  c=text[i]
  supers=dict(zip('⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁽⁾ᵏ','0123456789+-()k'))
  subs=dict(zip('₀₁₂₃₄₅₆₇₈₉','0123456789'))
  if c in supers:
   v=supers[c];out.append((v,font(round(size*.68),'it' if v.isalpha() else 'num'),False,-round(size*.34),i,i+1));i+=1;continue
  if c in subs:
   out.append((subs[c],font(round(size*.68),'num'),False,round(size*.18),i,i+1));i+=1;continue
  kind='it' if c.isascii() and c.isalpha() else 'num' if c.isascii() else 'sym' if c in '×−÷=+<>≤≥πλΔ√∶⊥⟂∥∽≌≅⇒→△∞∈' else 'cn'
  if c=='⟂':c='⊥'
  out.append((c,font(size,kind),False,0,i,i+1));i+=1
 return out
def items(value,size,color=INK):
 out=[];pos=0
 for a,b,s in formula_spans(value):
  out.extend((c,f,over,dy,i+pos,j+pos,None) for c,f,over,dy,i,j in glyphs(value[pos:a],size))
  pic,base=formula(s,size,color)
  out.append(('',None,False,0,a,b,(pic,base)));pos=b
 out.extend((c,f,over,dy,i+pos,j+pos,None) for c,f,over,dy,i,j in glyphs(value[pos:],size))
 return out

def item_width(d,g):return g[6][0].width if g[6] else d.textlength(g[0],font=g[1])
def tw(d,value,size):return sum(item_width(d,g) for g in items(value,size))
def text(d,x,y,value,size=24,color=INK,maxw=None,lineheight=34,highlights=(),active=0,targets=()):
 start=x;line=0;boxes=[]
 spans=[]
 for h in highlights[:active]:
  for m in re.finditer(re.escape(h),value):spans.append((m.start(),m.end()))
 goalspans=[(m.start(),m.end()) for h in targets for m in re.finditer(re.escape(h),value)]
 gs=items(value,size,color)
 for index,g in enumerate(gs):
  c,f,over,dy,a,b,picture=g
  if c=='\n':x=start;y+=lineheight;line+=1;continue
  width=item_width(d,g)
  word=lambda ch: bool(ch) and ch.isascii() and (ch.isalnum() or ch=='.')
  reserve=width
  if word(c) and (index==0 or not word(gs[index-1][0])):
   j=index;reserve=0
   while j<len(gs) and word(gs[j][0]):
    reserve+=item_width(d,gs[j]);j+=1
  elif index+1<len(gs) and gs[index+1][0] and gs[index+1][0] in '，。？！；：、）》？,.?!;:':
   reserve+=item_width(d,gs[index+1])
  if maxw and x>start and (x+reserve>start+maxw or x+width>start+maxw):
   x=start;y+=lineheight;line+=1
  if d.im.size==(W,H) and y+size>692:raise ValueError(f'Text overflows at {value}')
  low=y+size
  if picture:
   pic,base=picture;top=round(y+size*.88-base)
   d._image.paste(pic,(round(x),top),pic);low=max(low,top+pic.height)
  else:
   d.text((x,y+size*.88+dy),c,font=f,fill=color,anchor='ls')
   if over:d.line((x,y+1,x+width,y+1),fill=color,width=1)
  if any(a<end and b>beg for beg,end in spans):d.line((x,low+5,x+width+1,low+5),fill=GREEN,width=2)
  if any(a<end and b>beg for beg,end in goalspans):d.line((x,low+5,x+width+1,low+5),fill=GOLD,width=2)
  boxes.append((x,y,x+width,low));x+=width
 return line+1,boxes
def center(d,x,y,s,size=20,color=INK):text(d,x-tw(d,s,size)/2,y,s,size,color)
