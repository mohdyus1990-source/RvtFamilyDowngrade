# RvtFamilyDowngrade - shared helpers (geometry <-> JSON, ids).
# Works in Revit 2023-2027 under pyRevit CPython 3 (pythonnet).
import math
from Autodesk.Revit.DB import XYZ, Line, Arc, Ellipse, HermiteSpline, CurveArray, CurveArrArray

VERSION = '0.2.2-beta'


def eid(x):
    """Integer value of an ElementId on any Revit version (2023 has no .Value)."""
    try:
        return x.Value
    except AttributeError:
        return x.IntegerValue


def xyz(p):
    return [p.X, p.Y, p.Z]


def X(v):
    return XYZ(v[0], v[1], v[2])


def safe_name(n):
    return ''.join(ch if (ch.isalnum() or ch in ' -_') else '_' for ch in n).strip()


def curve_js(c):
    d = {'type': c.GetType().Name, 'bound': bool(c.IsBound)}
    if isinstance(c, Line):
        if c.IsBound:
            d['p0'] = xyz(c.GetEndPoint(0)); d['p1'] = xyz(c.GetEndPoint(1))
        else:
            d['origin'] = xyz(c.Origin); d['dir'] = xyz(c.Direction)
    elif isinstance(c, Arc):
        if c.IsBound:
            d['p0'] = xyz(c.GetEndPoint(0)); d['p1'] = xyz(c.GetEndPoint(1)); d['pm'] = xyz(c.Evaluate(0.5, True))
        d['center'] = xyz(c.Center); d['radius'] = c.Radius
        d['xdir'] = xyz(c.XDirection); d['ydir'] = xyz(c.YDirection); d['normal'] = xyz(c.Normal)
    elif isinstance(c, Ellipse):
        d['center'] = xyz(c.Center); d['rx'] = c.RadiusX; d['ry'] = c.RadiusY
        d['xdir'] = xyz(c.XDirection); d['ydir'] = xyz(c.YDirection)
        if c.IsBound:
            d['p0'] = xyz(c.GetEndPoint(0)); d['p1'] = xyz(c.GetEndPoint(1))
            d['t0'] = c.GetEndParameter(0); d['t1'] = c.GetEndParameter(1)
    else:
        pts = []
        for p in c.Tessellate():
            pts.append(xyz(p))
        d['pts'] = pts
    return d


def mk_curve(d):
    t = d['type']
    if t == 'Line':
        if d.get('bound', True) and 'p0' in d:
            return Line.CreateBound(X(d['p0']), X(d['p1']))
        return Line.CreateUnbound(X(d['origin']), X(d['dir']))
    if t == 'Arc':
        if d.get('bound') and 'p0' in d:
            return Arc.Create(X(d['p0']), X(d['p1']), X(d['pm']))
        return Arc.Create(X(d['center']), d['radius'], 0.0, 2 * math.pi, X(d['xdir']), X(d['ydir']))
    if t == 'Ellipse' and 'p0' in d:
        return Ellipse.CreateCurve(X(d['center']), d['rx'], d['ry'], X(d['xdir']), X(d['ydir']), d['t0'], d['t1'])
    pts = d.get('pts')
    if pts:
        if len(pts) == 2:
            return Line.CreateBound(X(pts[0]), X(pts[1]))
        from System.Collections.Generic import List
        L = List[XYZ]()
        for p in pts:
            L.Add(X(p))
        return HermiteSpline.Create(L, False)
    raise Exception('cannot build curve %s' % t)


def curve_arr(loop):
    ca = CurveArray()
    for c in loop:
        ca.Append(mk_curve(c))
    return ca


def curve_arr_arr(loops):
    caa = CurveArrArray()
    for lp in loops:
        caa.Append(curve_arr(lp))
    return caa


def ensure_db_names(g, path):
    """Under the CPython engine `from Autodesk.Revit.DB import *` can leave names out (seen with XYZ, Line,
    FilteredElementCollector). Fill every capitalised name the module uses from Autodesk.Revit.DB."""
    import re
    import Autodesk.Revit.DB as _DB
    try:
        with open(path, encoding='utf-8') as fh:
            src = fh.read()
    except Exception:
        return
    import builtins
    for nm in set(re.findall(r'\b([A-Z][A-Za-z0-9]+)\b', src)):
        if nm not in g and not hasattr(builtins, nm):     # never shadow a Python built-in such as Exception
            v = getattr(_DB, nm, None)
            if v is not None:
                g[nm] = v
