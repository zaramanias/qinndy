"""Optional measured table frame; no OCR changes, interpolation or nearest prices."""
import re
from statistics import median


def cx(b):return b['x']+b['width']/2

def cy(b):return b['y']+b['height']/2


def measured_orientation(observations,anchor):
    """Consensus of token baselines *within* >=3 independent nearby observations.

    Text membership comes from Vision, not from pairing names with prices.
    Reject weak span, nonlinear token baselines and inconsistent slopes.
    """
    # Limit consensus to the same measured table, never across footer/header blocks.
    headers=[b for b in observations if re.search(r'\b(?:descripcion|descripci[oó]n|articulo|art[ií]culo)\b',b['text'],re.I) and cy(b)>cy(anchor)]
    if not headers:return None
    top=min(cy(b) for b in headers)
    stops=[b for b in observations if cy(b)<cy(anchor) and re.match(r'^(?:base\b|total\b|subtotal\b|iva\b|efectivo\b)',b['text'],re.I)]
    bottom=max((cy(b) for b in stops),default=cy(anchor)-.14)
    estimates=[]
    for b in observations:
        if not bottom<cy(b)<top:continue
        if abs(cy(b)-cy(anchor))>.14 or abs(cx(b)-cx(anchor))>.22:continue
        # Only product-like observations with an explicit quantity prefix.
        if not re.match(r'^\d+\s+\S',b['text']):continue
        ts=[t for t in b.get('tokens',[]) if any(c.isalpha() for c in t['text'])]
        if len(ts)<3:continue
        xs=[cx(t) for t in ts];ys=[cy(t) for t in ts]
        if max(xs)-min(xs)<.08:continue
        mx=sum(xs)/len(xs);my=sum(ys)/len(ys)
        slope=sum((x-mx)*(y-my) for x,y in zip(xs,ys))/sum((x-mx)**2 for x in xs)
        residual=max(abs(y-my-slope*(x-mx)) for x,y in zip(xs,ys))
        if residual>.15*median(t['height'] for t in ts) or abs(slope)>.15:continue
        estimates.append((b['source_index'],slope,residual))
    if len(estimates)<3:return None
    slope=median(s for _,s,_ in estimates)
    # Every supporting observation must agree; do not select a convenient subset.
    if max(abs(s-slope) for _,s,_ in estimates)>.012 or abs(slope)<.003:return None
    return dict(slope=slope,support=[dict(source_index=i,slope=s,residual=r) for i,s,r in estimates])


def transform(b,slope):
    # Measured frame only, preserve RAW bbox and height. No mutation of OCR data.
    return dict(b,y=b['y']-slope*cx(b))


def measured_columns(observations,desc,ph,th,left,row_test):
    """Two nonoverlapping observed amount bands with repeated row support.

    Headers must intersect their own band. No numeric parsing/arithmetic is used
    to choose boundaries and no singleton price determines a column.
    """
    top=min(cy(desc),cy(ph),cy(th))
    below=[b for b in observations if cy(b)<top]
    stops=[b for b in below if re.match(r'^(?:base\b|total\b|subtotal\b|importe a\b|efectivo\b|iva\b)',b['text'],re.I)]
    bottom=max((cy(b) for b in stops),default=top-.25)
    numbers=[]
    for b in below:
        if cy(b)<=bottom:continue
        if not re.fullmatch(r'[•\s]*\d+[.,]\d{2}',b['text']):continue
        for t in b.get('tokens',[]):
            if re.fullmatch(r'\d+[.,]\d{2}',t['text']) and t['x']>=left:
                numbers.append(dict(t,source_index=b['source_index']))
    if len(numbers)<4:return None
    numbers.sort(key=lambda t:t['x'])
    clusters=[]
    for t in numbers:
        if not clusters or t['x']>max(x['x']+x['width'] for x in clusters[-1]):clusters.append([t])
        else:clusters[-1].append(t)
    if len(clusters)!=2:return None
    a,b=clusters
    def bounds(c):return min(t['x'] for t in c),max(t['x']+t['width'] for t in c)
    al,ar=bounds(a);bl,br=bounds(b)
    if len(a)<2 or len(b)<2 or bl-ar<.5*median(t['height'] for t in numbers):return None
    if not (max(al,ph['x'])<min(ar,ph['x']+ph['width']) and max(bl,th['x'])<min(br,th['x']+th['width'])):return None
    # Repeated one-to-one measured rows across the two bands, not closest tokens.
    pairs=[]
    for x in a:
        ys=[y for y in b if row_test(x,y)]
        if len(ys)==1 and sum(row_test(z,ys[0]) for z in a)==1:pairs.append((x,ys[0]))
    if len(pairs)<2:return None
    if not any(not row_test(pairs[0][0],p[0]) for p in pairs[1:]):return None
    return dict(split=(ar+bl)/2,bands=[[al,ar],[bl,br]],support=[[x['source_index'],y['source_index']] for x,y in pairs],bottom=bottom)
