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


def _label_param(b, name):
    return b.param(name) if hasattr(b, 'param') else b.fm.get_Parameter(name)


def _host_ids(b):
    """Ids, in the original, of the stand-in host block of a face-based template (not exported)."""
    ids = b.D.get('template_host_form_ids')
    if ids is not None:
        return set(ids)
    if not b.D.get('template_host_forms_skipped'):
        return set()
    return None         # older package: only a count was recorded


def _is_host_ref(b, r):
    if r.get('t') != 'face' or r.get('combo') or r.get('elem_id') in b.form_data:
        return False
    ids = _host_ids(b)
    if ids is None:
        known = set(f['id'] for f in b.D.get('forms', []))
        return r.get('elem_id') not in known
    return r.get('elem_id') in ids


def _host_forms(b):
    out = []
    for f in FilteredElementCollector(b.doc).OfClass(GenericForm):
        try:
            if not DocumentValidation.CanDeleteElement(b.doc, f.Id):
                out.append(f)
        except Exception:
            pass
    return out


def alive_count(b):
    n = 0
    for c in getattr(b, 'created_constraints', []):
        if b.doc.GetElement(ElementId(c[0])) is not None:
            n += 1
    return n


def _void_face(b, r):
    """A face that a cut leaves on a solid is a face of the void, seen from the other side."""
    o = X(r['origin']); n = X(r['normal'])
    opt = Options(); opt.ComputeReferences = True
    best = None
    for el in (b.form_map or {}).values():
        try:
            if el.IsSolid:
                continue
            ge = el.get_Geometry(opt)
        except Exception:
            continue
        for g in ge or []:
            if not isinstance(g, Solid):
                continue
            for f in g.Faces:
                if not isinstance(f, PlanarFace) or f.FaceNormal.Negate().DotProduct(n) < 0.999:
                    continue
                if abs((o - f.Origin).DotProduct(f.FaceNormal)) > 1e-4:
                    continue
                ir = f.Project(o)
                lat = ir.Distance if ir is not None else 1e3
                if lat < 1e-3 and (best is None or lat < best[0]):
                    best = (lat, f)
    return best[1] if best is not None else None


def _cyl_face(b, r, joined_only=False):
    """The rebuilt curved face that matches an exported one: same radius, axis direction and a shared point."""
    cy = r['cyl']
    pt = X(r['origin']); ax = X(cy['axis']).Normalize()
    opt = Options(); opt.ComputeReferences = True
    els = []
    if not r.get('combo') and r.get('elem_id') in (b.form_map or {}):
        els.append(b.form_map[r['elem_id']])
    elif not joined_only:
        els.extend((b.form_map or {}).values())
    for gc in FilteredElementCollector(b.doc).OfClass(GeomCombination):
        els.append(gc)
    best = None
    for el in els:
        try:
            ge = el.get_Geometry(opt)
        except Exception:
            continue
        if ge is None:
            continue
        for g in ge:
            if not isinstance(g, Solid):
                continue
            for f in g.Faces:
                if not isinstance(f, CylindricalFace):
                    continue
                try:
                    if abs(f.get_Radius(0).GetLength() - cy['radius']) > 1e-4 or abs(abs(f.Axis.DotProduct(ax)) - 1) > 1e-4:
                        continue
                    ir = f.Project(pt)
                    dist = ir.Distance if ir is not None else 1e3
                except Exception:
                    continue
                if dist < 1e-4 and (best is None or dist < best[0]):
                    best = (dist, f)
    return best[1] if best is not None else None


def _level(doc):
    for lv in FilteredElementCollector(doc).OfClass(Level):
        return lv
    return None


def resolve(b, r, joined_only=False):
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
    if t == 'face' and r.get('cyl'):
        f = _cyl_face(b, r, joined_only)
        return f.Reference if f is not None else None
    if t == 'face':
        if r.get('combo'):
            f = b.find_face(X(r['origin']), X(r['normal']), None, tol=1e-4)
            if f is None and not joined_only:
                f = _void_face(b, r)
            return f.Reference if f is not None else None
        el = b.form_map.get(r['elem_id'])
        if el is None:
            if _is_host_ref(b, r):
                # the same face on the host block that the older template brings itself
                hf = _host_forms(b)
                f = b.find_face(X(r['origin']), X(r['normal']), hf, tol=1e-4) if hf else None
                return f.Reference if f is not None else None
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
        elif r.get('t') == 'face' and r.get('cyl'):
            try:
                arcn.append(X(r['cyl']['axis']).Normalize())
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
            continue            # an arc lock made edge-on is accepted by Revit but does not hold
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


def _curve_matches(c, g):
    """Is the rebuilt curve g the exported curve c?"""
    if c.get('type') == 'Arc':
        if not isinstance(g, Arc):
            return False
        if 'p0' in c:
            return _same_curve(c, g) and 'pm' in c and g.Evaluate(0.5, True).DistanceTo(X(c['pm'])) < 1e-5
        # a full circle: same centre, radius and plane. Revit stores a rebuilt profile circle as two half
        # arcs, so a half arc of that circle matches too.
        try:
            return (abs(g.Radius - c['radius']) < 1e-5 and g.Center.DistanceTo(X(c['center'])) < 1e-5
                    and abs(abs(g.Normal.DotProduct(X(c['normal']).Normalize())) - 1) < 1e-5)
        except Exception:
            return False
    if c.get('type') == 'Line':
        return isinstance(g, Line) and 'p0' in c and _same_curve(c, g)
    return False


def _sketch_curve(b, r):
    found = _sketch_curves(b, r, first=True)
    return found[0] if found else None


def _sketch_curves(b, r, first=False):
    """The rebuilt curves that match an exported curve reference (a circle can be two half arcs). With a form recorded, its
    sketches are searched. Without one (a model line, or the picked path of a sweep) every path sketch and
    every free line is searched: a picked path is rebuilt as the sweep's own path sketch."""
    c = r.get('curve') or {}
    out = []
    if c.get('type') not in ('Line', 'Arc'):
        return out
    pools = []
    el = (b.form_map or {}).get(r.get('form'))
    if el is not None:
        pools.append((el, [r.get('sketch_attr') or 'Sketch']))
    elif r.get('form') is None:
        for f in (b.form_map or {}).values():
            pools.append((f, ['PathSketch']))
    for el, attrs in pools:
        for attr in attrs:
            try:
                sk = getattr(el, attr)
                ids = sk.GetAllElements() if sk is not None else []
            except Exception:
                continue
            for i in ids:
                e = b.doc.GetElement(i)
                try:
                    g = e.GeometryCurve
                except Exception:
                    continue
                if g is not None and _curve_matches(c, g):
                    out.append(e)
                    if first:
                        return out
    if r.get('form') is None and not out:
        for e in (getattr(b, 'free_map', None) or {}).values():
            try:
                g = e.GeometryCurve
            except Exception:
                continue
            if g is not None and _curve_matches(c, g):
                out.append(e)
                if first:
                    return out
    return out


def _direct_sketch(b, dim, rep, is_eq):
    """Rebuild a lock or dimension on a profile curve with a reference to the curve itself, as in the
    original. Returns True when it was made."""
    if dim['class'] not in ('Dimension', 'LinearDimension', 'RadialDimension'):
        return False
    refs = []
    for r in dim['refs']:
        if r.get('t') not in KINDS_OK and r.get('t') != 'sketch':
            return False
        refs.append(resolve(b, r))
    if None in refs:
        return False
    fc = b.doc.FamilyCreate
    label = _label_param(b, dim['label']) if dim.get('label') else None
    if dim['class'] == 'RadialDimension':
        return _radial(b, dim, refs, label, rep)
    if len(refs) < 2:
        return False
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


def _radial(b, dim, refs, label, rep):
    """A radius dimension on a circle or arc of a profile (how a round profile is driven by a parameter).
    A full circle is rebuilt by Revit as two half arcs: each half gets the dimension."""
    if len(refs) != 1 or (dim.get('label') and label is None):
        return False
    r = dim['refs'][0]
    arcs = _sketch_curves(b, r) if r.get('t') == 'sketch' else []
    if not arcs:
        return False
    made = []
    for mc in arcs:
        try:
            g = mc.GeometryCurve
            if not isinstance(g, Arc):
                return False
            pt = g.Evaluate(0.5, True) if g.IsBound else g.Center + g.XDirection.Multiply(g.Radius)
            nrm = g.Normal
        except Exception:
            return False
        ok = False
        for v in b.views():
            if abs(abs(v.ViewDirection.DotProduct(nrm)) - 1) > 1e-6:
                continue            # only a view that looks straight at the circle

            def mk(v=v, mc=mc, pt=pt):
                dm = b.doc.FamilyCreate.NewRadialDimension(v, mc.GeometryCurve.Reference, pt)
                if label is not None:
                    dm.FamilyLabel = label
                elif dim.get('locked'):
                    dm.IsLocked = True
                return dm
            res, err = _try(b, mk)
            if res is not None:
                made.append(res); ok = True
                break
        if not ok:
            break
    if len(made) != len(arcs):
        # all or nothing: half a circle on a parameter is worse than none
        ids = [m.Id for m in made]
        if ids:
            txn.run(b.doc, 'RFD constraint', lambda: [b.doc.Delete(i) for i in ids] and True)
        return False
    for res in made:
        _record(b, res, label is not None, False)
    rep['dims_ok'] += 1
    if label is not None:
        rep['labels_ok'] += 1
    rep['sketch_ok'] = rep.get('sketch_ok', 0) + 1
    rep['sketch_direct'] = rep.get('sketch_direct', 0) + 1
    return True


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
    """Register a rebuilt constraint. The id and whether it is a driver are recorded first; the optional
    details (label name, what it touches) can fail without the constraint going unprotected."""
    try:
        cid = eid(el.Id)
    except Exception:
        b.unregistered = getattr(b, 'unregistered', 0) + 1
        return
    name = False
    if labelled:
        name = 'labelled or EQ dimension'
        try:
            lab = el.FamilyLabel
            name = lab.Definition.Name if lab is not None else 'EQ centring dimension'
        except Exception:
            pass
    refs = set()
    try:
        for r in el.References:
            refs.add(eid(r.ElementId))
    except Exception:
        pass
    b.created_constraints.append((cid, name, refs, converted))
    b.created_src[cid] = getattr(b, '_cur_dim', None)


def _drop_autos(b, ids):
    """Delete the plain dimensions that stand in for automatic sketch dimensions, and nothing else: if Revit
    would delete any other element with them, the whole deletion is rolled back. Returns (result, error)."""
    def drop():
        allowed = set(ids)
        for i in ids:
            if b.doc.GetElement(ElementId(i)) is None:
                continue
            for k in b.doc.Delete(ElementId(i)):
                if eid(k) not in allowed:
                    raise Exception('removing an automatic dimension would also delete another element')
        return True
    return txn.run(b.doc, 'RFD constraint', drop)


def audit(b, rep):
    """After a step that can delete elements: every rebuilt constraint must still exist. A missing driver
    or EQ is a loss (FAIL), a missing plain lock a lost lock. The losses are kept on the builder, one per
    rebuilt id, and written into whichever report is passed in, exactly once per report. So a loss found
    during the pass before the join is still in the final report."""
    log = getattr(b, 'loss_log', None)
    if log is None:
        log = b.loss_log = {}
    for cid, labelled, refs, conv in getattr(b, 'created_constraints', []):
        if cid in log or b.doc.GetElement(ElementId(cid)) is not None:
            continue
        if cid in getattr(b, 'removed_by_repair', set()):
            log[cid] = ('repair', labelled)
        elif labelled == 'EQ centring dimension':
            log[cid] = ('eq', labelled)
        elif labelled:
            log[cid] = ('driver', labelled)
        else:
            log[cid] = ('lock', labelled)
    done = rep.setdefault('loss_ids', [])
    for cid in sorted(log):
        if cid in done:
            continue
        done.append(cid)
        kind, name = log[cid]
        if kind == 'eq':
            rep.setdefault('eq_lost', []).append('equal (EQ) dimension: made, then deleted by Revit during a later step')
            rep['eq_ok'] = max(0, rep.get('eq_ok', 0) - 1)
            rep['dims_ok'] = max(0, rep.get('dims_ok', 0) - 1)
        elif kind == 'driver':
            rep.setdefault('driving_lost', []).append('%s (made, then deleted by Revit during a later step)' % name)
            rep['labels_ok'] = max(0, rep.get('labels_ok', 0) - 1)
            rep['dims_ok'] = max(0, rep.get('dims_ok', 0) - 1)
        elif kind == 'lock':
            rep['locks_lost'] = rep.get('locks_lost', 0) + 1
            rep['locks_ok'] = max(0, rep.get('locks_ok', 0) - 1)


def _is_auto(dim):
    """An automatic sketch dimension of the original: Revit's own record of what each free end of a
    reference line is tied to. Positive evidence only: no view, read as unlocked (an
    unreadable lock state does not qualify), no label, not EQ, and at least one end on a reference line
    (two planes or levels alone are an ordinary dimension)."""
    if dim.get('label') or dim.get('locked') is not False or str(dim.get('equal')) == 'True' or dim.get('view') is not None:
        return False
    if dim.get('class') != 'LinearDimension' or len(dim.get('refs') or []) != 2:
        return False
    # Only ends of reference lines. A stand-in dimension on a profile curve was tried and withdrawn: on a
    # revolved profile it changed the size of the body.
    line_like = False
    for r in dim['refs']:
        if r.get('t') not in ('refline', 'rp', 'level'):
            return False
        if r.get('t') == 'refline':
            line_like = True
    return line_like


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


def _combo_face_dims(b):
    out = []
    for d in b.D.get('dimensions', []):
        if not (d.get('locked') or d.get('label') or str(d.get('equal')) == 'True'):
            continue
        if any(r.get('t') == 'face' and r.get('combo') for r in d['refs']):
            out.append(d)
    return out


def rebuild_before_join(b):
    """Make, before Join / Cut Geometry, the constraints whose face will not exist afterwards. Which ones is
    found by joining inside a group that is rolled back and looking for each face. Returns their ids."""
    b.created_constraints = []
    b.created_src = {}
    b.pre_built = set()
    cand = _combo_face_dims(b)
    combos = b.D.get('combinations') or []
    if not cand or not combos:
        return b.pre_built
    need = set()
    tg = DB.TransactionGroup(b.doc, 'RFD join probe')
    tg.Start()
    try:
        def probe():
            for cb in combos:
                arr = CombinableElementArray()
                for i in cb['members']:
                    for el in [b.form_map.get(i)] + list(b.extra_forms.get(i, [])):
                        if el is not None:
                            arr.Append(el)
                if arr.Size >= 2:
                    b.doc.CombineElements(arr)
            b.doc.Regenerate()
            return True
        res, err = txn.run(b.doc, 'RFD join probe', probe)
        if err is None:
            for d in cand:
                for r in d['refs']:
                    if r.get('t') == 'face' and r.get('combo') and resolve(b, r, joined_only=True) is None:
                        need.add(d['id'])
    finally:
        tg.RollBack()
    if need:
        rep = rebuild(b, only=need)
        for i in need:
            if i in b.created_src.values():
                b.pre_built.add(i)
        b.pre_rep = rep
    return b.pre_built


def rebuild(b, only=None):
    if only is None and not hasattr(b, 'pre_built'):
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
    if only is not None:
        dims = [d for d in dims if d.get('id') in only]
    else:
        done_before = getattr(b, 'pre_built', set())
        if done_before:
            dims = [d for d in dims if d.get('id') not in done_before]
            pr = getattr(b, 'pre_rep', {})
            for k in ('locks_ok', 'dims_ok', 'labels_ok', 'angles_ok', 'eq_ok'):
                rep[k] += pr.get(k, 0)
            if pr.get('sketch_ok'):
                rep['sketch_ok'] = pr['sketch_ok']
            rep['before_join'] = len(done_before)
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
    late = b.late_planes() if hasattr(b, 'late_planes') and only is None else set()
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
    auto_peak = 0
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
                rep.setdefault('planes_failed', []).append(err)
            else:
                missing = [i for i in late if i not in b.rp_map]
                if missing:
                    rep.setdefault('planes_failed', []).append('%d plane(s) moved by a parameter were not created' % len(missing))
            rep['late_planes'] = len(late)
            continue
        b._cur_dim = dim.get('id')
        src_dim = dim
        if _is_auto(dim):
            made = _plain_dim(b, dim)
            if made is not None:
                autos_made.append((made, dim))
                auto_peak = max(auto_peak, len(autos_made))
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
        # a constraint between the members of an array: the array is rebuilt as fixed copies, so there is
        # nothing to hold. It is counted here and reported with the array itself.
        if b.D.get('arrays') and kinds and all(r.get('t') == 'other' and r.get('elem_class') == 'Group' for r in dim['refs']):
            rep['array_dims_skipped'] = rep.get('array_dims_skipped', 0) + 1
            continue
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
        # A constraint to the face-based template's stand-in host block is rebuilt on the host block of the
        # older template. If that cannot be done it is reported: a label or EQ as unverified, a lock as lost.
        on_host = any(_is_host_ref(b, r) for r in dim['refs'])
        refs = []
        for r in dim['refs']:
            refs.append(resolve(b, r))
        if None in refs and on_host:
            what = dim.get('label') or ('equal (EQ) dimension' if is_eq else 'lock')
            if dim.get('label') or is_eq:
                rep.setdefault('host_unverified', []).append('%s: the matching face of the template host was not found' % what)
            else:
                rep['locks_lost'] += 1
                rep['host_locks_lost'] = rep.get('host_locks_lost', 0) + 1
            continue
        if None in refs:
            rep['failed'].append('%s %s: reference not found (%s)' % (dim['class'], dim.get('label') or 'lock', kinds))
            if is_eq:
                rep['eq_lost'].append('equal (EQ) dimension: reference not found (%s)' % kinds)
            elif dim.get('label'):
                rep['driving_lost'].append('%s (reference not found)' % dim['label'])
            else:
                rep['locks_lost'] += 1
            continue
        label = _label_param(b, dim['label']) if dim.get('label') else None
        if dim.get('label') and label is None:
            rep['driving_lost'].append('%s (the parameter was not rebuilt)' % dim['label'])
            continue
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
            dres, derr = _drop_autos(b, gone)
            if derr is None:
                # removed: make this constraint again, then the automatic dimensions again
                rep['auto_ok'] = rep.get('auto_ok', 0) - len(autos_made)
                rep['auto_retries'] = rep.get('auto_retries', 0) + 1
                order.append(src_dim)
                for i, a in autos_made:
                    order.append(a)
                autos_made = []
                continue
            # they could not be removed (rolled back, so they are all still there): fall through and record
            # this constraint as not rebuilt
        if not done and on_host:
            what = dim.get('label') or ('equal (EQ) dimension' if is_eq else 'lock')
            if dim.get('label') or is_eq:
                rep.setdefault('host_unverified', []).append('%s: %s' % (what, err))
            else:
                rep['locks_lost'] += 1
                rep['host_locks_lost'] = rep.get('host_locks_lost', 0) + 1
            continue
        if not done:
            rep['failed'].append('%s %s: %s' % (dim['class'], dim.get('label') or ('lock' if dim.get('locked') else ''), err))
            if is_eq:
                rep['eq_lost'].append('equal (EQ) dimension: %s' % err)
            elif dim.get('label'):
                rep['driving_lost'].append('%s (%s)' % (dim['label'], err))
            else:
                rep['locks_lost'] += 1
    audit(b, rep)
    if getattr(b, 'unregistered', 0):
        rep['unregistered'] = b.unregistered
    if rep.get('auto_retries') and len(autos_made) < auto_peak:
        rep.setdefault('auto_failed', []).append('%d of %d restored after a retry' % (len(autos_made), auto_peak))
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


def _protected_ids(b, created):
    """Ids that a repair must never delete: labelled and EQ dimensions, and the family's own elements."""
    out = set()
    for cid, labelled, refs, conv in created:
        if labelled:
            out.add(cid)
    for mp in ('form_map', 'rp_map', 'rl_map', 'inst_map'):
        for v in (getattr(b, mp, None) or {}).values():
            try:
                out.add(eid(v.Id))
            except Exception:
                pass
    for lst in (getattr(b, 'extra_forms', None) or {}).values():
        for v in lst:
            try:
                out.add(eid(v.Id))
            except Exception:
                pass
    return out


def _delete_checked(b, cid, protected, name):
    """Delete one lock. Returns (ok, why, gone): gone is every id Revit deleted with it. Refused (and rolled
    back) when anything protected would go too."""
    box = {'gone': set()}

    def fn():
        gone = set()
        for i in b.doc.Delete(ElementId(cid)):
            gone.add(eid(i))
        if cid not in gone:
            raise Exception('the lock was not deleted')
        hit = gone & protected
        if hit:
            raise Exception('deleting it would also delete %d protected element(s)' % len(hit))
        box['gone'] = gone
        return True
    res, err = txn.run(b.doc, name, fn)
    ok = err is None and res is True
    return ok, err, (box['gone'] if ok else set())


def flex_repair(b, max_steps=40):
    """A rebuilt lock can over-constrain the family so Revit refuses some types. Only plain locks (no label,
    not EQ) may be removed, each one first tried inside a group that is rolled back. The whole repair is one
    group: if every type does not switch at the end, it is undone and all constraints stay as rebuilt.
    A labelled or EQ dimension is never removed. Returns notes."""
    notes = []
    b.flex = {'driving_removed': [], 'eq_removed': [], 'locks_removed': 0, 'types_refused': [], 'remove_failed': []}
    created = list(getattr(b, 'created_constraints', []))
    start = b.fm.CurrentType
    first = _switch_all(b)
    if first is not None and getattr(b, 'unregistered', 0):
        # a rebuilt constraint could not be registered, so it cannot be protected: no lock is removed
        b.flex['types_refused'].append('%s: %s' % (first[0], first[2]))
        notes.append('type "%s" cannot be switched to: %s (no repair: a constraint could not be registered)' % (first[0], first[2]))
    elif first is not None:
        protected = _protected_ids(b, created)
        plain_ids = set(c[0] for c in created if not c[1])
        removed = []
        last = first
        repaired = False
        tg = DB.TransactionGroup(b.doc, 'RFD repair')
        tg.Start()
        try:
            for step in range(max_steps):
                bad = _switch_all(b)
                if bad is None:
                    repaired = True
                    break
                last = bad
                tname, failing, err = bad
                alive = [c for c in reversed(created) if not c[1] and b.doc.GetElement(ElementId(c[0])) is not None]
                named = [c for c in alive if c[0] in failing or bool(c[2] & failing)]
                rest = [c for c in alive if c not in named]
                chosen = None
                for cand in named + rest:
                    g2 = DB.TransactionGroup(b.doc, 'RFD lock trial')
                    g2.Start()
                    try:
                        ok, why, gone = _delete_checked(b, cand[0], protected, 'RFD trial')
                        good = ok and _switch_one(b, tname) is None
                    finally:
                        g2.RollBack()
                    if good:
                        chosen = cand
                        break
                if chosen is None:
                    # no single lock frees this type: remove the newest plain lock Revit named and go on.
                    # Nothing is kept unless every type switches at the end.
                    for cand in named:
                        g2 = DB.TransactionGroup(b.doc, 'RFD lock trial')
                        g2.Start()
                        try:
                            ok, why, gone = _delete_checked(b, cand[0], protected, 'RFD trial')
                        finally:
                            g2.RollBack()
                        if ok:
                            chosen = cand
                            break
                if chosen is None:
                    break
                ok, why, gone = _delete_checked(b, chosen[0], protected, 'RFD remove lock')
                if not ok:
                    b.flex['remove_failed'].append('%d: %s' % (chosen[0], why))
                    break
                # every plain lock Revit deleted with it counts as removed
                for k in sorted(gone & plain_ids):
                    removed.append((k, tname))
                created = [c for c in created if c[0] not in gone]
            else:
                repaired = _switch_all(b) is None
        finally:
            if repaired:
                tg.Assimilate()
            else:
                tg.RollBack()
        if repaired:
            b.removed_by_repair = set(k for k, t in removed)
            b.flex['locks_removed'] = len(removed)
            for cid, tname in removed:
                notes.append('removed lock %d: it blocked type "%s"' % (cid, tname))
        else:
            b.flex['remove_failed'] = []
            b.flex['types_refused'].append('%s: %s' % (last[0], last[2]))
            notes.append('type "%s" cannot be switched to: %s (no lock was removed: no safe repair was found)' % (last[0], last[2]))
    if start is not None:
        res, e3 = txn.run(b.doc, 'RFD restore type', lambda: setattr(b.fm, 'CurrentType', start) or True)
        if e3:
            notes.append('could not switch back to the starting type: %s' % e3)
    return notes
