# RvtFamilyDowngrade - rebuild locks, labelled dimensions and angle rigs from the exported dimensions.
# Sketch-internal dimensions (constraints inside a profile sketch) are not rebuilt: the sketch geometry
# comes across as drawn, so it does not flex.
import math
import Autodesk.Revit.DB as DB
from Autodesk.Revit.DB import *
from .common import X, mk_curve, eid
from . import txn
from .common import ensure_db_names as _edn
_edn(globals(), __file__)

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
    if t == 'sketch':
        mc = _sketch_curve(b, r)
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
        if r.get('combo'):
            f = b.find_face(X(r['origin']), X(r['normal']), None, tol=1e-4)
            return f.Reference if f is not None else None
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
    """Views to try, best first. A dimension to a reference line made in a view that looks along that line
    (the line is seen as a point) is created without error but can then block every type change, so those
    views are tried last. Among the rest, the view the original dimension lay in comes first."""
    dirs = []
    arcn = []       # an arc can only be aligned or dimensioned in a view that looks straight at its plane
    for r in dim['refs']:
        if r.get('t') == 'refline' and r.get('elem_id') in b.rl_map:
            try:
                c = b.rl_map[r['elem_id']].GeometryCurve
                dirs.append((c.GetEndPoint(1) - c.GetEndPoint(0)).Normalize())
                if isinstance(c, Arc):
                    arcn.append(c.Normal)
            except Exception:
                pass
        elif r.get('t') == 'sketch':
            try:
                sc = r.get('curve') or {}
                if sc.get('type') == 'Arc' and sc.get('normal'):
                    arcn.append(X(sc['normal']).Normalize())
                elif 'p0' in sc:
                    dirs.append((X(sc['p1']) - X(sc['p0'])).Normalize())
            except Exception:
                pass
    n = None
    for r in dim['refs']:
        n = n or _normal_of(b, r)
    c = dim.get('curve') or {}
    pt = c.get('origin') or c.get('p0') or c.get('center')
    pt = X(pt) if pt else None
    ddir = X(c['dir']) if c.get('dir') else None
    scored = []
    k = 0
    for v in b.views():
        vd = v.ViewDirection
        score = 0.0
        if any(abs(d.DotProduct(vd)) > 0.99 for d in dirs):
            score += 5000.0     # last resort: only when no other view can hold the dimension
        if any(abs(a.DotProduct(vd)) < 0.99 for a in arcn):
            score += 3000.0
        if not (dim.get('view') and v.Name == dim['view'] and (not dim.get('view_type') or str(v.ViewType) == dim['view_type'])):
            score += 1000.0
        if n is not None and abs(vd.DotProduct(n)) > 0.01:
            score += 100.0
        if ddir is not None and abs(vd.DotProduct(ddir)) > 0.01:
            score += 100.0
        if pt is not None:
            try:
                score += min(abs((pt - v.Origin).DotProduct(vd)), 50.0)
            except Exception:
                pass
        scored.append((score, k, v))
        k += 1
    scored.sort(key=lambda t: (t[0], t[1]))
    return [t[2] for t in scored]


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


def _same_curve(a, c, tol=1e-5):
    try:
        p0 = X(a['p0']); p1 = X(a['p1'])
    except Exception:
        return False
    if not c.IsBound:
        return False
    q0 = c.GetEndPoint(0); q1 = c.GetEndPoint(1)
    return ((p0.DistanceTo(q0) < tol and p1.DistanceTo(q1) < tol) or
            (p0.DistanceTo(q1) < tol and p1.DistanceTo(q0) < tol))


def _sketch_curve(b, r):
    """The rebuilt profile curve that matches an exported sketch reference, or None."""
    el = (b.form_map or {}).get(r.get('form'))
    c = r.get('curve') or {}
    if el is None or 'p0' not in c:
        return None
    try:
        sk = getattr(el, r.get('sketch_attr') or 'Sketch')
        ids = sk.GetAllElements()
    except Exception:
        return None
    for i in ids:
        e = b.doc.GetElement(i)
        try:
            g = e.GeometryCurve
        except Exception:
            continue
        if g is None or not _same_curve(c, g):
            continue
        if c.get('type') == 'Arc':
            if not isinstance(g, Arc) or 'pm' not in c or g.Evaluate(0.5, True).DistanceTo(X(c['pm'])) > 1e-5:
                continue
        elif not isinstance(g, Line):
            continue
        return e
    return None


def _direct_sketch(b, dim, rep, is_eq):
    """Rebuild a lock or dimension on a profile curve with a reference to the curve itself, as in the
    original. Returns True when it was made."""
    if dim['class'] not in ('Dimension', 'LinearDimension'):
        return False
    refs = []
    for r in dim['refs']:
        if r.get('t') not in KINDS_OK and r.get('t') != 'sketch':
            return False
        refs.append(resolve(b, r))
    if None in refs or len(refs) < 2:
        return False
    fc = b.doc.FamilyCreate
    label = b.fm.get_Parameter(dim['label']) if dim.get('label') else None
    if dim.get('label') and label is None:
        return False
    align = dim['class'] == 'Dimension' and len(refs) == 2 and dim.get('locked') and not label
    ln = None
    if not align:
        ln = _dim_line(dim)
        if ln is None or not isinstance(ln, Line):
            return False
    for v in _views_for(b, dim):
        if align:
            def mk(v=v):
                a = fc.NewAlignment(v, refs[0], refs[1])
                a.IsLocked = True
                return a
        else:
            vd = v.ViewDirection
            dvec = ln.Direction
            if abs(dvec.DotProduct(vd)) > 1e-6:
                continue
            o0 = ln.GetEndPoint(0)
            o0 = o0 - vd.Multiply((o0 - v.Origin).DotProduct(vd))
            l2 = Line.CreateBound(o0, o0 + dvec)

            def mk(v=v, l2=l2):
                ra = ReferenceArray()
                for r in refs:
                    ra.Append(r)
                dm = fc.NewDimension(v, l2, ra)
                if is_eq:
                    dm.AreSegmentsEqual = True
                if label is not None:
                    dm.FamilyLabel = label
                elif dim.get('locked') and dm.NumberOfSegments == 0:
                    dm.IsLocked = True
                return dm
        res, err = _try(b, mk)
        if res is not None:
            _record(b, res, label is not None or is_eq, False)
            if align:
                rep['locks_ok'] += 1
            else:
                rep['dims_ok'] += 1
                if is_eq:
                    rep['eq_ok'] += 1
                if label is not None:
                    rep['labels_ok'] += 1
            rep['sketch_ok'] = rep.get('sketch_ok', 0) + 1
            rep['sketch_direct'] = rep.get('sketch_direct', 0) + 1
            return True
    return False


def _sketch_to_face(b, r):
    """A lock to a profile sketch line of an extrusion becomes a lock to the side face built from that line:
    the family editor allows that outside sketch mode (Align + lock on a face), and the profile follows."""
    fd = b.form_data.get(r.get('form'))
    c = r.get('curve') or {}
    if fd is None or fd.get('kind') != 'Extrusion' or r.get('sketch_attr') != 'Sketch' or c.get('type') != 'Line':
        return None
    if 'p0' not in c or r.get('end') is not None:
        return None
    pl = fd['sketch']['plane']
    n = X(pl['normal']).Normalize()
    p0 = X(c['p0']); p1 = X(c['p1'])
    d = (p1 - p0)
    if d.GetLength() < 1e-9:
        return None
    d = d.Normalize()
    mid = (p0 + p1).Multiply(0.5) + n.Multiply((fd.get('start', 0.0) + fd.get('end', 0.0)) / 2.0)
    side = n.CrossProduct(d).Normalize()
    for nn in (side, side.Negate()):
        f = b.find_face(mid, nn, [b.form_map[r['form']]], tol=1e-4)
        if f is not None:
            return {'t': 'face', 'elem_id': r['form'], 'origin': [mid.X, mid.Y, mid.Z], 'normal': [nn.X, nn.Y, nn.Z]}
    return None


def _convert_sketch_refs(b, dim):
    """Returns a copy of dim with every sketch reference turned into a face reference, or None."""
    if b.form_map is None:
        return None
    out = dict(dim)
    refs = []
    for r in dim['refs']:
        if r.get('t') == 'sketch':
            if r.get('form') not in b.form_map:
                return None
            fr = _sketch_to_face(b, r)
            if fr is None:
                return None
            refs.append(fr)
        else:
            refs.append(r)
    out['refs'] = refs
    return out


def _record(b, el, labelled, converted=False):
    try:
        refs = set()
        for r in el.References:
            refs.add(eid(r.ElementId))
        name = None
        if labelled:
            try:
                name = el.FamilyLabel.Definition.Name
            except Exception:
                name = 'EQ centring dimension'
        b.created_constraints.append((eid(el.Id), name if labelled else False, refs, converted))
        b.created_src[eid(el.Id)] = getattr(b, '_cur_dim', None)
    except Exception:
        pass


def _is_auto(dim):
    """An automatic sketch dimension of the original: Revit's own record of what each free end of a
    reference line is tied to. It has no view, no lock and no label."""
    if dim.get('label') or dim.get('locked') or str(dim.get('equal')) == 'True' or dim.get('view') is not None:
        return False
    if dim.get('class') != 'LinearDimension' or len(dim.get('refs') or []) != 2:
        return False
    for r in dim['refs']:
        if r.get('t') not in ('refline', 'rp', 'level', 'sketch'):
            return False
    return True


def _plain_dim(b, dim):
    """Rebuild an automatic sketch dimension as an ordinary, unlocked dimension. It constrains nothing,
    but while it exists Revit does not tie that end to another reference (for example to a plane that a
    parameter moves, which then drags locked geometry and makes Revit refuse the type)."""
    refs = []
    for r in dim['refs']:
        refs.append(resolve(b, r))
    ln = _dim_line(dim)
    if None in refs or ln is None or not isinstance(ln, Line):
        return None
    for v in _views_for(b, dim):
        vd = v.ViewDirection
        dvec = ln.Direction
        if abs(dvec.DotProduct(vd)) > 1e-6:
            continue
        o0 = ln.GetEndPoint(0)
        o0 = o0 - vd.Multiply((o0 - v.Origin).DotProduct(vd))
        l2 = Line.CreateBound(o0, o0 + dvec)

        def mk(v=v, l2=l2):
            ra = ReferenceArray()
            for r in refs:
                ra.Append(r)
            return b.doc.FamilyCreate.NewDimension(v, l2, ra)
        res, err = _try(b, mk)
        if res is not None:
            return eid(res.Id)
    return None


def rebuild(b):
    b.created_constraints = []
    b.created_src = {}
    rep = {'locks_ok': 0, 'dims_ok': 0, 'labels_ok': 0, 'angles_ok': 0, 'sketch_skipped': 0, 'other_skipped': 0, 'failed': [],
           # driving_lost: labelled dimensions (a parameter drove the geometry) that were not rebuilt -> FAIL
           # locks_lost: locked, unlabelled constraints that were not rebuilt -> WARNING
           # eq_lost: equal (EQ) dimensions, which keep geometry centred -> FAIL
           'driving_lost': [], 'locks_lost': 0, 'eq_lost': [], 'eq_ok': 0}
    doc = b.doc
    fc = doc.FamilyCreate
    fm = b.fm
    dims = b.D.get('dimensions', [])
    # locks first, labelled dimensions last
    order = []
    for d in dims:
        if not d.get('label') and str(d.get('equal')) != 'True' and not _is_auto(d):
            order.append(d)
    for d in dims:
        if not d.get('label') and str(d.get('equal')) == 'True':
            order.append(d)
    for d in dims:
        if d.get('label'):
            order.append(d)
    # The original's automatic sketch dimensions, after the real constraints and before the late planes:
    # they claim each free end before a plane that moves exists. If one of them then stops a later
    # label or lock from being made, they are all removed, that one is made, and they are made again.
    for d in dims:
        if _is_auto(d):
            order.append(d)
    # dimensions that end on a late plane (see Builder.late_planes) wait until every other constraint exists
    late = b.late_planes() if hasattr(b, 'late_planes') else set()
    if late:
        first = []; second = []
        for d in order:
            hit = False
            for r in d['refs']:
                if r.get('t') == 'rp' and r.get('elem_id') in late:
                    hit = True
            (second if hit else first).append(d)
        order = first + [None] + second
    autos_made = []
    retried = set()
    for dim in order:
        if dim is None:
            # Flex through every type first: Revit then ties each still-free end of a sketch or reference
            # line to the references that exist now, as it did when the original was drawn, instead of to
            # the late planes.
            cur = fm.CurrentType
            for ft in list(fm.Types):
                _switch_one(b, ft.Name)
            if cur is not None:
                _switch_one(b, cur.Name)
            res, err = txn.run(doc, 'RFD late planes', lambda: (b.build_ref_planes(create=True, only=late), doc.Regenerate(), True)[2])
            if err:
                rep['failed'].append('late reference planes: %s' % err)
            rep['late_planes'] = len(late)
            continue
        b._cur_dim = dim.get('id')
        src_dim = dim
        if _is_auto(dim):
            made = _plain_dim(b, dim)
            if made is not None:
                autos_made.append((made, dim))
            key = 'auto_ok' if made is not None else 'auto_skipped'
            rep[key] = rep.get(key, 0) + 1
            continue
        converted = False
        is_eq = str(dim.get('equal')) == 'True'
        kinds = []
        for r in dim['refs']:
            kinds.append(r.get('t'))
        if 'sketch' in kinds:
            if (dim.get('locked') or dim.get('label') or is_eq) and _direct_sketch(b, dim, rep, is_eq):
                continue
            conv = _convert_sketch_refs(b, dim) if (dim.get('locked') or dim.get('label') or is_eq) else None
            if conv is None or kinds.count('sketch') == len(kinds):
                rep['sketch_skipped'] += 1
                if is_eq:
                    rep['eq_lost'].append('equal (EQ) dimension inside a sketch')
                elif dim.get('label'):
                    rep['driving_lost'].append('%s (dimension inside a sketch)' % dim['label'])
                elif dim.get('locked'):
                    rep['locks_lost'] += 1
                continue
            dim = conv
            converted = True
            kinds = [r.get('t') for r in dim['refs']]
            rep.setdefault('sketch_ok', 0)
            rep['sketch_ok'] += 1
        bad = False
        for k in kinds:
            if k not in KINDS_OK:
                bad = True
        if bad or len(kinds) < 2:
            rep['other_skipped'] += 1
            if is_eq:
                rep['eq_lost'].append('equal (EQ) dimension: reference kind not supported (%s)' % kinds)
            elif dim.get('label'):
                rep['driving_lost'].append('%s (reference kind not supported: %s)' % (dim['label'], kinds))
            elif dim.get('locked'):
                rep['locks_lost'] += 1
            continue
        same_form = kinds.count('face') == len(kinds)
        if same_form and not dim.get('label') and not dim.get('locked') and not is_eq:
            rep['other_skipped'] += 1
            continue
        if not dim.get('label') and not dim.get('locked') and not is_eq:
            # an ordinary unlocked, unlabelled dimension only documents the geometry - nothing to rebuild
            rep['other_skipped'] += 1
            continue
        tmpl = True
        for r in dim['refs']:
            if _new_id(b, r) not in getattr(b, 'template_ids', set()):
                tmpl = False
        if tmpl and not dim.get('label') and not is_eq:
            rep.setdefault('template_skipped', 0)
            rep['template_skipped'] += 1
            continue
        if b.D.get('template_host_forms_skipped') and any(
                r.get('t') == 'face' and not r.get('combo') and r.get('elem_id') not in b.form_data for r in dim['refs']):
            # tied to the face-based template's stand-in host, which the older template brings itself
            rep.setdefault('template_skipped', 0)
            rep['template_skipped'] += 1
            continue
        refs = []
        for r in dim['refs']:
            refs.append(resolve(b, r))
        if None in refs:
            rep['failed'].append('%s %s: reference not found (%s)' % (dim['class'], dim.get('label') or 'lock', kinds))
            if is_eq:
                rep['eq_lost'].append('equal (EQ) dimension: reference not found (%s)' % kinds)
            elif dim.get('label'):
                rep['driving_lost'].append('%s (reference not found)' % dim['label'])
            else:
                rep['locks_lost'] += 1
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
                    _record(b, res, False, converted)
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
                    _record(b, res, label is not None, converted)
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
                    if is_eq:
                        dm.AreSegmentsEqual = True      # keeps the geometry centred, as in the original
                    if label is not None:
                        dm.FamilyLabel = label
                    elif dim.get('locked') and dm.NumberOfSegments == 0:
                        dm.IsLocked = True
                    return dm
                res, err = _try(b, mk)
                if res is not None:
                    _record(b, res, label is not None or is_eq, converted)
                    if is_eq:
                        rep['eq_ok'] += 1
                    rep['dims_ok'] += 1; done = True
                    if label is not None:
                        rep['labels_ok'] += 1
                    break
            else:
                err = 'dimension class %s not supported' % dim['class']
                break
        if not done and autos_made and src_dim.get('id') not in retried:
            retried.add(src_dim.get('id'))
            gone = [i for i, a in autos_made]
            txn.run(doc, 'RFD constraint', lambda: [doc.Delete(ElementId(i)) for i in gone] and True)
            rep['auto_ok'] = rep.get('auto_ok', 0) - len(autos_made)
            order.append(src_dim)
            for i, a in autos_made:
                order.append(a)
            autos_made = []
            continue
        if not done:
            rep['failed'].append('%s %s: %s' % (dim['class'], dim.get('label') or ('lock' if dim.get('locked') else ''), err))
            if is_eq:
                rep['eq_lost'].append('equal (EQ) dimension: %s' % err)
            elif dim.get('label'):
                rep['driving_lost'].append('%s (%s)' % (dim['label'], err))
            else:
                rep['locks_lost'] += 1
    return rep


def _switch_all(b):
    """Switch to every type and commit. Returns None, or (type name, failing element ids, error)."""
    fm = b.fm
    for ft in list(fm.Types):
        h = txn.RollbackOnError()

        def fn(ft=ft):
            fm.CurrentType = ft
            b.doc.Regenerate()
            return True
        res, err = txn.run(b.doc, 'RFD flex test', fn, h)
        if err:
            return ft.Name, h.failing, err
    return None


def _switch_one(b, tname):
    for ft in list(b.fm.Types):
        if ft.Name == tname:
            def fn(ft=ft):
                b.fm.CurrentType = ft
                b.doc.Regenerate()
                return True
            res, err = txn.run(b.doc, 'RFD flex test', fn, txn.RollbackOnError())
            return err
    return 'type not found'


def flex_repair(b, max_steps=40):
    """A rebuilt lock can over-constrain the family so Revit refuses some types. Remove the locks that
    take part in the failure (unlabelled first, newest first) until every type switches. Returns notes."""
    notes = []
    b.flex = {'driving_removed': [], 'locks_removed': 0, 'types_refused': [], 'remove_failed': []}
    created = list(getattr(b, 'created_constraints', []))
    start = b.fm.CurrentType
    for step in range(max_steps + 1):
        bad = _switch_all(b)
        if bad is None:
            break
        if step == max_steps:
            b.flex['types_refused'].append('%s: still refused after %d repairs' % (bad[0], max_steps))
            break
        tname, failing, err = bad
        cands = []
        for cid, labelled, refs, conv in reversed(created):
            if b.doc.GetElement(ElementId(cid)) is None:
                continue
            hit = cid in failing or bool(refs & failing)
            if hit:
                cands.append((not conv, labelled, cid))
        if not cands:
            # Revit did not name a rebuilt lock. Try each unlabelled lock in turn (inside a group that is
            # rolled back) and keep the first one whose removal lets this type switch.
            found = None
            pool = [c for c in reversed(created) if not c[1] and b.doc.GetElement(ElementId(c[0])) is not None]
            pool.sort(key=lambda c: not c[3])
            for cid, labelled, refs, conv in pool:
                tg = DB.TransactionGroup(b.doc, 'RFD lock trial')
                tg.Start()
                try:
                    txn.run(b.doc, 'RFD trial', lambda cid=cid: b.doc.Delete(ElementId(cid)) and True)
                    ok = _switch_one(b, tname) is None
                finally:
                    tg.RollBack()
                if ok:
                    found = cid
                    break
            if found is None:
                notes.append('type "%s" cannot be switched to: %s' % (tname, err))
                b.flex['types_refused'].append('%s: %s' % (tname, err))
                break
            cands = [(True, False, found)]
        # locks rebuilt from sketch lines first, then other unlabelled locks, labelled dimensions last
        cands.sort(key=lambda t: (t[0], bool(t[1])))     # t[1] is False or the label name
        _, labelled, cid = cands[0]
        res, e2 = txn.run(b.doc, 'RFD remove lock', lambda cid=cid: b.doc.Delete(ElementId(cid)))
        created = [c for c in created if c[0] != cid]
        if e2:
            b.flex['remove_failed'].append('%d: %s' % (cid, e2))
        elif labelled:
            b.flex['driving_removed'].append('%s (it blocked type "%s")' % (labelled, tname))
        else:
            b.flex['locks_removed'] += 1
        notes.append('removed %s %d: it blocked type "%s"' % ('labelled dimension' if labelled else 'lock', cid, tname))
    if start is not None:
        res, e3 = txn.run(b.doc, 'RFD restore type', lambda: setattr(b.fm, 'CurrentType', start) or True)
        if e3:
            notes.append('could not switch back to the starting type: %s' % e3)
    return notes
