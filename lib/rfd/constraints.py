# RvtFamilyDowngrade - rebuild locks, labelled dimensions and angle rigs from the exported dimensions.
# Sketch-internal dimensions (constraints inside a profile sketch) are not rebuilt: the sketch geometry
# comes across as drawn, so it does not flex.
import math
import Autodesk.Revit.DB as DB
from Autodesk.Revit.DB import *
from .common import X, mk_curve, eid
from . import txn

KINDS_OK = ('rp', 'level', 'refline', 'inst', 'face')


def _level(doc):
    for lv in FilteredElementCollector(doc).OfClass(Level):
        return lv
    return None


def resolve(b, r):
    doc = b.doc
    t = r.get('t')
    if t == 'rp':
        rp = b.rp_map.get(r['elem_id'])
        return rp.GetReference() if rp else None
    if t == 'level':
        lv = _level(doc)
        return lv.GetPlaneReference() if lv else None
    if t == 'refline':
        mc = b.rl_map.get(r['elem_id'])
        if mc is None:
            return None
        if r.get('end') is not None:
            return mc.GeometryCurve.GetEndPointReference(r['end'])
        return mc.GeometryCurve.Reference
    if t == 'inst':
        fi = b.inst_map.get(r['elem_id'])
        if fi is None:
            return None
        lst = fi.GetReferences(getattr(FamilyInstanceReferenceType, r['kind']))
        if r.get('name') and r['name'] not in ('Reference Plane', ''):
            ref = fi.GetReferenceByName(r['name'])
            if ref is not None:
                return ref
        if r['index'] < lst.Count:
            return lst[r['index']]
        return None
    if t == 'face':
        el = b.form_map.get(r['elem_id'])
        if el is None:
            return None
        f = b.find_face(X(r['origin']), X(r['normal']), [el], tol=1e-4)
        return f.Reference if f is not None else None
    return None


def _new_id(b, r):
    t = r.get('t')
    if t == 'rp' and r['elem_id'] in b.rp_map:
        return eid(b.rp_map[r['elem_id']].Id)
    if t == 'level':
        lv = _level(b.doc)
        return eid(lv.Id) if lv else None
    return None


def _normal_of(b, r):
    if r.get('t') == 'rp' and r['elem_id'] in b.rp_map:
        return b.rp_map[r['elem_id']].Normal
    if r.get('t') == 'face':
        return X(r['normal'])
    if r.get('t') == 'level':
        return XYZ.BasisZ
    return None


def _views_for(b, dim):
    out = []
    if dim.get('view'):
        for v in b.views():
            if v.Name == dim['view'] and (not dim.get('view_type') or str(v.ViewType) == dim['view_type']):
                out.append(v)
    n = None
    for r in dim['refs']:
        n = n or _normal_of(b, r)
    for v in b.views():
        if v in out:
            continue
        if n is not None and abs(v.ViewDirection.DotProduct(n)) > 0.01:
            continue
        out.append(v)
    for v in b.views():
        if v not in out:
            out.append(v)
    return out


def _dim_line(dim):
    c = dim.get('curve')
    if not c:
        return None
    if c['type'] == 'Line':
        if c.get('bound') and 'p0' in c:
            return Line.CreateBound(X(c['p0']), X(c['p1']))
        o = X(c['origin']); d = X(c['dir'])
        return Line.CreateBound(o, o + d)
    return mk_curve(c)


def _angle_dir(b, r, center):
    if r.get('t') == 'rp' and r['elem_id'] in b.rp_map:
        return b.rp_map[r['elem_id']].Direction
    if r.get('t') == 'refline' and r['elem_id'] in b.rl_map:
        c = b.rl_map[r['elem_id']].GeometryCurve
        p0 = c.GetEndPoint(0); p1 = c.GetEndPoint(1)
        far = p0 if (p0 - center).GetLength() > (p1 - center).GetLength() else p1
        return (far - center).Normalize()
    return None


def _try(b, fn):
    return txn.run(b.doc, 'RFD constraint', fn)


def rebuild(b):
    rep = {'locks_ok': 0, 'dims_ok': 0, 'labels_ok': 0, 'angles_ok': 0, 'sketch_skipped': 0, 'other_skipped': 0, 'failed': []}
    doc = b.doc
    fc = doc.FamilyCreate
    fm = b.fm
    dims = b.D.get('dimensions', [])
    # locks first, labelled dimensions last
    order = []
    for d in dims:
        if not d.get('label'):
            order.append(d)
    for d in dims:
        if d.get('label'):
            order.append(d)
    for dim in order:
        kinds = []
        for r in dim['refs']:
            kinds.append(r.get('t'))
        if 'sketch' in kinds:
            rep['sketch_skipped'] += 1
            continue
        bad = False
        for k in kinds:
            if k not in KINDS_OK:
                bad = True
        if bad or len(kinds) < 2:
            rep['other_skipped'] += 1
            continue
        same_form = kinds.count('face') == len(kinds)
        if same_form and not dim.get('label') and not dim.get('locked'):
            rep['other_skipped'] += 1
            continue
        if not dim.get('label') and not dim.get('locked'):
            # an ordinary unlocked, unlabelled dimension only documents the geometry - nothing to rebuild
            rep['other_skipped'] += 1
            continue
        tmpl = True
        for r in dim['refs']:
            if _new_id(b, r) not in getattr(b, 'template_ids', set()):
                tmpl = False
        if tmpl and not dim.get('label'):
            rep.setdefault('template_skipped', 0)
            rep['template_skipped'] += 1
            continue
        refs = []
        for r in dim['refs']:
            refs.append(resolve(b, r))
        if None in refs:
            rep['failed'].append('%s %s: reference not found (%s)' % (dim['class'], dim.get('label') or 'lock', kinds))
            continue
        label = fm.get_Parameter(dim['label']) if dim.get('label') else None
        err = 'no view'
        done = False
        for v in _views_for(b, dim):
            if dim['class'] == 'Dimension' and len(refs) == 2 and dim.get('locked') and not label:
                def mk(v=v):
                    a = fc.NewAlignment(v, refs[0], refs[1])
                    a.IsLocked = True
                    return a
                res, err = _try(b, mk)
                if res is not None:
                    rep['locks_ok'] += 1; done = True
                    break
            elif dim['class'] == 'AngularDimension':
                c = dim.get('curve') or {}
                center = X(c.get('center', [0, 0, 0])); radius = c.get('radius', 1.0)
                d1 = _angle_dir(b, dim['refs'][0], center)
                if d1 is None:
                    err = 'angle reference direction unknown'
                    break
                a1 = math.atan2(d1.Y, d1.X)
                val = dim.get('value') or 0.0
                for s0, s1 in ((a1, a1 + val), (a1 - val, a1), (a1 + math.pi, a1 + math.pi + val), (a1 + math.pi - val, a1 + math.pi)):
                    def mk(v=v, s0=s0, s1=s1):
                        arc = Arc.Create(center, radius, s0, s1, XYZ.BasisX, XYZ.BasisY)
                        ad = fc.NewAngularDimension(v, arc, refs[0], refs[1])
                        if label is not None:
                            ad.FamilyLabel = label
                        return ad
                    res, err = _try(b, mk)
                    if res is not None:
                        break
                if res is not None:
                    rep['angles_ok'] += 1; done = True
                    if label is not None:
                        rep['labels_ok'] += 1
                    break
            elif dim['class'] in ('LinearDimension', 'Dimension'):
                ln = _dim_line(dim)
                if ln is None:
                    err = 'no dimension line'
                    break
                if isinstance(ln, Line):
                    vd = v.ViewDirection
                    dvec = ln.Direction
                    if abs(dvec.DotProduct(vd)) > 1e-6:
                        err = 'dimension not in view %s' % v.Name
                        continue
                    o0 = ln.GetEndPoint(0)
                    o0 = o0 - vd.Multiply((o0 - v.Origin).DotProduct(vd))
                    ln = Line.CreateBound(o0, o0 + dvec)
                def mk(v=v, ln=ln):
                    ra = ReferenceArray()
                    for r in refs:
                        ra.Append(r)
                    dm = fc.NewDimension(v, ln, ra)
                    if label is not None:
                        dm.FamilyLabel = label
                    elif dim.get('locked') and dm.NumberOfSegments == 0:
                        dm.IsLocked = True
                    return dm
                res, err = _try(b, mk)
                if res is not None:
                    if dim.get('equal') == 'True':
                        rep.setdefault('eq_not_rebuilt', 0)
                        rep['eq_not_rebuilt'] += 1
                    rep['dims_ok'] += 1; done = True
                    if label is not None:
                        rep['labels_ok'] += 1
                    break
            else:
                err = 'dimension class %s not supported' % dim['class']
                break
        if not done:
            rep['failed'].append('%s %s: %s' % (dim['class'], dim.get('label') or ('lock' if dim.get('locked') else ''), err))
    return rep
