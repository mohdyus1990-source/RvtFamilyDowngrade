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
# counts of what a pass made, carried from the pass before the join into the final report
RAW_KEYS = ('locks_ok', 'dims_ok', 'labels_ok', 'angles_ok', 'eq_ok', 'sketch_ok', 'sketch_direct', 'twins_ok')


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
    """A face that a cut leaves on a solid is a face of the void, seen from the other side. Only the voids of
    the join / cut group the face belonged to are searched (every void when the package does not say), and
    two voids with a face at that place mean no answer."""
    o = X(r['origin']); n = X(r['normal'])
    opt = Options(); opt.ComputeReferences = True
    group = _combo_forms(b, r)
    hits = []
    for el in (group if group is not None else list((b.form_map or {}).values())):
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
                if lat < 1e-3:
                    hits.append(f)
    if len(hits) > 1:
        _note(b, 'face', '%d void faces lie at the same place, so which one a constraint belongs to is not known' % len(hits))
        return None
    return hits[0] if hits else None


def _cyl_face(b, r, joined_only=False):
    """The rebuilt curved face that matches an exported one: same radius, axis direction and a shared point.
    Searched in the form it was on, or in the joined solids that hold a member of its join / cut group. Two
    such faces at the same place mean no answer."""
    cy = r['cyl']
    pt = X(r['origin']); ax = X(cy['axis']).Normalize()
    opt = Options(); opt.ComputeReferences = True
    els = []
    group = _combo_forms(b, r) if r.get('combo') else None
    if not r.get('combo') and r.get('elem_id') in (b.form_map or {}):
        els.append(b.form_map[r['elem_id']])
    elif not joined_only:
        els.extend(group if group is not None else (b.form_map or {}).values())
    want = None
    if group is not None:
        want = set()
        for el in group:
            try:
                want.add(eid(el.Id))
            except Exception:
                pass
    for gc in FilteredElementCollector(b.doc).OfClass(GeomCombination):
        if want is not None:
            try:
                if not any(eid(m.Id) in want for m in gc.AllMembers):
                    continue
            except Exception:
                continue
        els.append(gc)
    hits = []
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
                if dist < 1e-4:
                    hits.append(f)
    if len(hits) > 1:
        _note(b, 'face', '%d curved faces lie at the same place, so which one a constraint belongs to is not known' % len(hits))
        return None
    return hits[0] if hits else None


def _level(doc, r=None, b=None):
    """The level an exported reference was on. With one level in the rebuilt family that is it (checked against
    the exported elevation when there is one). With several, the one at the exported elevation; if that cannot
    tell, none."""
    lvs = list(FilteredElementCollector(doc).OfClass(Level))
    if not lvs:
        return None
    elev = (r or {}).get('elev')
    if elev is not None:
        try:
            same = [lv for lv in lvs if abs(lv.Elevation - elev) < 1e-6]
        except Exception:
            same = []
        if len(same) == 1:
            return same[0]
        if b is not None:
            _note(b, 'level', 'a constraint was on a level at elevation %.4f ft; the rebuilt family has %d level(s) there'
                  % (elev, len(same)))
        return None
    if len(lvs) == 1:
        return lvs[0]
    if b is not None:
        _note(b, 'level', 'a constraint was on a level; the rebuilt family has %d levels and the package does not say which' % len(lvs))
    return None


def resolve(b, r, joined_only=False):
    doc = b.doc
    t = r.get('t')
    if t == 'rp':
        rp = b.rp_map.get(r['elem_id'])
        return rp.GetReference() if rp else None
    if t == 'level':
        lv = _level(doc, r, b)
        return lv.GetPlaneReference() if lv else None
    if t == 'refline':
        mc = b.rl_map.get(r['elem_id'])
        if mc is None:
            return None
        if r.get('end') is not None:
            # the end is found by position: a rebuilt reference line can run the other way
            g = mc.GeometryCurve
            src = None
            for rl in b.D.get('ref_lines') or []:
                if rl.get('id') == r['elem_id']:
                    src = rl.get('curve')
            if not src or 'p0' not in src:
                _note(b, 'end', 'the package does not hold the ends of a reference line, so the end a constraint is on '
                                'was taken by its number, not its place')
                return g.GetEndPointReference(r['end'])
            k = end_index(src, g, r['end'])
            if k is None:
                _note(b, 'end', 'which end of a rebuilt reference line a constraint belongs to could not be told')
                return None
            return g.GetEndPointReference(k)
        return mc.GeometryCurve.Reference
    if t == 'sketch':
        mc = _sketch_curve(b, r)
        if mc is None:
            return None
        return _curve_ref(b, r, mc)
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
            # only the solids of the combination the face belonged to, and exactly one face: two faces at the
            # same place are not told apart by position alone
            f = _strict_face(b, r, _combo_forms(b, r))
            if f is None and not joined_only and not getattr(b, '_face_ambiguous_now', False):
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
        f = _strict_face(b, r, [el])
        return f.Reference if f is not None else None
    return None


def _note(b, key, text):
    """Something that could not be confirmed while rebuilding constraints (reported as NOT CHECKED)."""
    lst = getattr(b, 'unverified', None)
    if lst is None:
        lst = b.unverified = []
    item = (key, text)
    if item not in lst:
        lst.append(item)


def _combo_forms(b, r):
    """The rebuilt solids and voids of the join / cut group that an exported face belonged to, or None when
    the package does not say (then every form is searched)."""
    for cb in b.D.get('combinations') or []:
        if cb.get('id') == r.get('elem_id'):
            out = []
            for i in cb.get('members') or []:
                for el in [(b.form_map or {}).get(i)] + list((getattr(b, 'extra_forms', None) or {}).get(i, [])):
                    if el is not None:
                        out.append(el)
            return out or None
    return None


def _strict_face(b, r, elements):
    """The one rebuilt planar face at the exported place. With several faces there (two solids touching, or
    one inside another) the exported area decides; if it cannot, nothing is returned and the reference is
    reported as not confirmed."""
    b._face_ambiguous_now = False
    hits = []
    try:
        f = b.find_face(X(r['origin']), X(r['normal']), elements, tol=1e-4, hits=hits)
    except TypeError:
        return b.find_face(X(r['origin']), X(r['normal']), elements, tol=1e-4)
    if len(hits) <= 1:
        return f
    area = r.get('area')
    if area:
        same = []
        for h in hits:
            try:
                if abs(h.Area - area) <= max(1e-6, 1e-3 * area):
                    same.append(h)
            except Exception:
                pass
        if len(same) == 1:
            return same[0]
    b._face_ambiguous_now = True
    _note(b, 'face', '%d faces lie at the same place, so which one a constraint belongs to is not known' % len(hits))
    return None


def _new_id(b, r):
    t = r.get('t')
    if t == 'rp' and r['elem_id'] in b.rp_map:
        return eid(b.rp_map[r['elem_id']].Id)
    if t == 'level':
        lv = _level(b.doc, r)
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
        if 'radius' not in c or 'center' not in c or 'normal' not in c:
            return False
        return (abs(g.Radius - c['radius']) < 1e-5 and g.Center.DistanceTo(X(c['center'])) < 1e-5
                and abs(abs(g.Normal.DotProduct(X(c['normal']).Normalize())) - 1) < 1e-5)
    if c.get('type') == 'Line':
        return isinstance(g, Line) and 'p0' in c and _same_curve(c, g)
    return False


def _p3(p):
    return (p.X, p.Y, p.Z)


def _d3(a, c):
    return math.sqrt((a[0] - c[0]) ** 2 + (a[1] - c[1]) ** 2 + (a[2] - c[2]) ** 2)


def end_index(c, g, end, tol=1e-5):
    """Which end of the rebuilt curve g is end `end` of the exported curve c. Found by position: a rebuilt
    curve can run the other way. None when it cannot be told (a closed curve, or no end there)."""
    if end not in (0, 1) or 'p0' not in c or 'p1' not in c:
        return None
    want = tuple(c['p0'] if end == 0 else c['p1'])
    d0 = _d3(_p3(g.GetEndPoint(0)), want)
    d1 = _d3(_p3(g.GetEndPoint(1)), want)
    if d0 < tol and d1 >= tol:
        return 0
    if d1 < tol and d0 >= tol:
        return 1
    return None


def circle_cover(c, geoms, tol=1e-5):
    """Do the rebuilt curves make the whole exported circle c, once? True for one unbound circle, or for arcs
    on that circle that join end to end, do not overlap and add up to a full turn. Reading errors are raised."""
    if not geoms:
        return False
    if len(geoms) == 1 and not geoms[0].IsBound:
        return True
    cen = tuple(c['center']); n = tuple(c['normal']); R = c['radius']
    ln = math.sqrt(n[0] ** 2 + n[1] ** 2 + n[2] ** 2)
    if ln < 1e-12 or R < 1e-9:
        return False
    n = (n[0] / ln, n[1] / ln, n[2] / ln)
    a = (1.0, 0.0, 0.0) if abs(n[0]) < 0.9 else (0.0, 1.0, 0.0)
    u = (a[1] * n[2] - a[2] * n[1], a[2] * n[0] - a[0] * n[2], a[0] * n[1] - a[1] * n[0])
    lu = math.sqrt(u[0] ** 2 + u[1] ** 2 + u[2] ** 2)
    u = (u[0] / lu, u[1] / lu, u[2] / lu)
    v = (n[1] * u[2] - n[2] * u[1], n[2] * u[0] - n[0] * u[2], n[0] * u[1] - n[1] * u[0])
    two = 2 * math.pi
    atol = tol / R + 1e-9

    def ang(p):
        d = (p[0] - cen[0], p[1] - cen[1], p[2] - cen[2])
        if abs(math.sqrt(d[0] ** 2 + d[1] ** 2 + d[2] ** 2) - R) > tol:
            return None                 # not on the circle
        if abs(d[0] * n[0] + d[1] * n[1] + d[2] * n[2]) > tol:
            return None                 # not in its plane
        return math.atan2(d[0] * v[0] + d[1] * v[1] + d[2] * v[2], d[0] * u[0] + d[1] * u[1] + d[2] * u[2]) % two
    spans = []
    for g in geoms:
        if not g.IsBound:
            return False                # a whole circle and something else on it
        a0 = ang(_p3(g.GetEndPoint(0))); a1 = ang(_p3(g.GetEndPoint(1))); am = ang(_p3(g.Evaluate(0.5, True)))
        if a0 is None or a1 is None or am is None:
            return False
        L = (a1 - a0) % two
        if (am - a0) % two < L:
            start, length = a0, L       # runs anticlockwise from end 0 to end 1
        else:
            start, length = a1, two - L
        if length < atol:
            return False
        spans.append((start, length))
    if abs(sum(sp[1] for sp in spans) - two) > atol * len(spans):
        return False
    spans.sort()
    for i in range(len(spans)):
        end = spans[i][0] + spans[i][1]
        nxt = spans[(i + 1) % len(spans)][0] + (two if i == len(spans) - 1 else 0.0)
        if abs(end - nxt) > atol:
            return False                # a gap, or two arcs over the same part
    return True


def _js_same(a, c, tol=1e-5):
    """Two exported curves at the same place (either direction)."""
    if not a or not c or a.get('type') != c.get('type'):
        return False
    if 'p0' in a and 'p0' in c:
        f = _d3(a['p0'], c['p0']) < tol and _d3(a['p1'], c['p1']) < tol
        k = _d3(a['p0'], c['p1']) < tol and _d3(a['p1'], c['p0']) < tol
        if not (f or k):
            return False
        if a.get('type') == 'Arc':
            return 'pm' in a and 'pm' in c and _d3(a['pm'], c['pm']) < tol
        return True
    if 'p0' in a or 'p0' in c:
        return False
    try:
        return abs(a['radius'] - c['radius']) < tol and _d3(a['center'], c['center']) < tol
    except Exception:
        return False


def _picked(fd):
    """The exported picked path curves of a sweep or swept blend (empty when its path is its own sketch)."""
    out = []
    if fd.get('kind') == 'Sweep' and 'path_sketch' not in fd:
        for loop in fd.get('path_3d') or []:
            out.extend(loop)
    elif fd.get('selected_path') and not fd.get('PathSketch'):
        out.append(fd['selected_path'])
    return out


def _owner_curve(b, fd, c, unread):
    """The one curve of this sweep's rebuilt path sketch that is the exported curve c. None when the sweep was
    not rebuilt, the curve is not there, or it is there more than once."""
    el = (b.form_map or {}).get(fd.get('id'))
    if el is None:
        return None
    found = _pool(b, el, 'PathSketch', c, unread)
    return found[0] if len(found) == 1 else None


def _pool(b, el, attr, c, unread):
    """Curves of one rebuilt sketch that match the exported curve c. A curve that cannot be read is counted
    in `unread`: the match may then be incomplete."""
    out = []
    try:
        sk = getattr(el, attr)
    except AttributeError:
        return out                      # this kind of form has no such sketch
    except Exception:
        unread.append(attr)
        return out
    if sk is None:
        return out
    try:
        ids = list(sk.GetAllElements())
    except Exception:
        unread.append(attr)
        return out
    for i in ids:
        e = b.doc.GetElement(i)
        try:
            g = e.GeometryCurve
        except AttributeError:
            continue                    # not a curve (a dimension or plane inside the sketch)
        except Exception:
            unread.append(attr)
            continue
        if g is None:
            unread.append(attr)
            continue
        try:
            hit = _curve_matches(c, g)
        except Exception:
            unread.append(attr)
            continue
        if hit:
            out.append(e)
    return out


def _free_match(e, c, unread):
    try:
        g = e.GeometryCurve
        return g is not None and _curve_matches(c, g)
    except Exception:
        unread.append('line')
        return False


def _sketch_targets(b, r, unread=None):
    """(rebuilt curves for an exported curve reference, identity proven, an expected owner failed).

    With a form recorded, only that sketch of that form is searched: proven.
    Without one the reference was on a line outside the forms. Then, in this order and never mixed:
    1. By identity. The sweeps whose path element is this very line (path_src), and the rebuilt free line with
       this id. Each sweep must give exactly one curve. Proven.
    2. By descent, not proven. The line is not rebuilt (a line of a sketch that belongs to no form), but the
       package holds sweeps whose path was picked at exactly this place. Each must give exactly one curve.
    3. By position, not proven: every rebuilt path sketch and free line. Counts only if it is the only one.
    An owner that is expected and gives no curve, or several, fails the whole reference: there is no falling
    back to another curve at the same place."""
    c = r.get('curve') or {}
    if unread is None:
        unread = []
    if c.get('type') not in ('Line', 'Arc'):
        return [], False, False
    el = (b.form_map or {}).get(r.get('form'))
    if el is not None:
        return _pool(b, el, r.get('sketch_attr') or 'Sketch', c, unread), True, False
    if r.get('form') is not None:
        return [], False, False
    out = []; failed = False
    sid = r.get('elem_id')
    forms = b.D.get('forms') or []
    by_id = [fd for fd in forms if sid is not None and sid in (fd.get('path_src') or [])]
    fl = (getattr(b, 'free_map', None) or {}).get(sid)
    if by_id or fl is not None:
        for fd in by_id:
            one = _owner_curve(b, fd, c, unread)
            if one is None:
                failed = True
            else:
                out.append(one)
        if fl is not None:
            if _free_match(fl, c, unread):
                out.append(fl)
            else:
                failed = True
        # Identity found: nothing else is added. A sweep with another path element that lies at the same
        # place is a different element. Whether its path followed this line in the original is not
        # recorded, so it does not get the constraint; that it was left out is reported.
        for fd in forms:
            if fd not in by_id and any(_js_same(pc, c) for pc in _picked(fd)):
                _note(b, 'descent', 'a sweep path (form %s) lies on a constrained line (%s) but is a different element; '
                      'whether it followed that line in the original is not recorded, so the constraint was not copied to it'
                      % (fd.get('id'), sid))
        return out, True, failed
    # No identity. An inferred owner is used only when it is the only plausible one.
    by_geo = [fd for fd in forms if any(_js_same(pc, c) for pc in _picked(fd))]
    if by_geo:
        if len(by_geo) > 1:
            return [], False, True      # several independent sweeps were picked there: not resolved
        one = _owner_curve(b, by_geo[0], c, unread)
        if one is None:
            return [], False, True
        b._inferred = {'owner': 'sweep %s' % by_geo[0].get('id'), 'why': 'its path was picked at the place of the constrained line'}
        return [one], False, False
    for f in (b.form_map or {}).values():
        out.extend(_pool(b, f, 'PathSketch', c, unread))
    for e in (getattr(b, 'free_map', None) or {}).values():
        if _free_match(e, c, unread):
            out.append(e)
    if len(out) == 1:
        b._inferred = {'owner': 'the only rebuilt curve at that place', 'why': 'position'}
    return out, False, len(out) > 1


def _is_circle(r):
    c = r.get('curve') or {}
    return c.get('type') == 'Arc' and 'p0' not in c


def _whole_circle(b, r, found):
    """Are these rebuilt curves the exported full circle, whole and once (Revit stores a rebuilt profile circle
    as two half arcs)? Also asked of a single curve: one half arc is not the circle."""
    if not _is_circle(r) or r.get('end') is not None:
        return False
    try:
        return circle_cover(r.get('curve') or {}, [mc.GeometryCurve for mc in found])
    except Exception:
        return False


def _checked_targets(b, r):
    """Every rebuilt curve an exported curve reference belongs on, or [] when that cannot be established.
    All of them get the constraint (a circle is two half arcs; a line can be the path of several sweeps).
    What is not established is noted, and so is a binding that rests on position only."""
    unread = []
    b._inferred = None
    found, proven, failed = _sketch_targets(b, r, unread)
    if failed:
        _note(b, 'owner', 'a sweep path or line that a constraint belongs on was not found, or several could be it, '
                          'so the constraint was not put on another curve at the same place')
        return []
    if unread and found:
        # a curve that could not be read could be a second match, or part of the circle: what was found is
        # used, but it is not proven to be the only one
        _note(b, 'unread', '%d curve(s) could not be read where a constrained curve (%s) was looked for, so the curve '
              'that was found is not proven to be the only one' % (len(unread), r.get('elem_id')))
    if _is_circle(r):
        # a full circle: the rebuilt curves must be all of it, once - also when only one was found
        if not found or not proven or not _whole_circle(b, r, found):
            if unread:
                _note(b, 'circle', '%d curve(s) of a profile could not be read, so it is not known whether the whole '
                                   'circle that a constraint was on was rebuilt' % len(unread))
            elif len(found) > 1:
                _note(b, 'curve', '%d rebuilt curves lie where one constrained circle was and they are not the '
                                  'whole circle once' % len(found))
            return []
        return found
    if not found:
        return []
    if r.get('form') is not None:
        if len(found) != 1:
            _note(b, 'curve', '%d rebuilt curves lie where one constrained curve was, so which one a constraint '
                              'belongs to is not known' % len(found))
            return []
        return found
    if not proven:
        inf = getattr(b, '_inferred', None) or {}
        rec = {'constraint': getattr(b, '_cur_dim', None), 'reference': r.get('elem_id'), 'owner': inf.get('owner'), 'why': inf.get('why')}
        lst = getattr(b, 'inferred', None)
        if lst is None:
            lst = b.inferred = []
        if rec not in lst:
            lst.append(rec)
        _note(b, 'position', 'a constraint of the original was on a line that is not rebuilt (a line outside the '
                             'forms). It was put on the rebuilt curve at the same place; that this is the same '
                             'relationship is not confirmed')
    return found


def _sketch_curve(b, r):
    found = _checked_targets(b, r)
    return found[0] if found else None


def _twins(b, r):
    if r.get('t') != 'sketch':
        return []
    return _checked_targets(b, r)[1:]


def _curve_ref(b, r, mc):
    g = mc.GeometryCurve
    if r.get('end') is None:
        return g.Reference
    k = end_index(r.get('curve') or {}, g, r['end'])
    if k is None:
        _note(b, 'end', 'which end of a rebuilt curve a constraint belongs to could not be told')
        return None
    return g.GetEndPointReference(k)


def _direct_sketch(b, dim, rep, is_eq):
    """Rebuild a lock or dimension on a profile curve with a reference to the curve itself, as in the
    original. Returns True when it was made."""
    if dim['class'] not in ('Dimension', 'LinearDimension', 'RadialDimension'):
        return False
    for r in dim['refs']:
        if r.get('t') not in KINDS_OK and r.get('t') != 'sketch':
            return False
    label = _label_param(b, dim['label']) if dim.get('label') else None
    if dim['class'] == 'RadialDimension':
        return _radial(b, dim, label, rep)
    refs = []
    for r in dim['refs']:
        refs.append(resolve(b, r))
    if None in refs:
        return False
    fc = b.doc.FamilyCreate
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

    def make(refs):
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
                return res
        return None
    # One original constraint can need several rebuilt ones: a full circle is two half arcs, and a line can be
    # the path of several sweeps. They are made in one group that is undone unless every one of them exists:
    # a constraint on part of what the original held is worse than none, and would be counted as rebuilt.
    # References on the same original curve (its two ends) move to the same rebuilt curve together.
    sets = [refs]
    twins = [_twins(b, r) for r in dim['refs']]
    for j in range(max([len(t) for t in twins] + [0])):
        other = list(refs)
        for k in range(len(dim['refs'])):
            if j < len(twins[k]):
                other[k] = _curve_ref(b, dim['refs'][k], twins[k][j])
                if other[k] is None:
                    return False
        sets.append(other)
    tg = DB.TransactionGroup(b.doc, 'RFD curve constraint')
    tg.Start()
    made = []
    ok = True
    try:
        for rs in sets:
            res = make(rs)
            if res is None:
                ok = False
                break
            made.append((eid(res.Id), res))
        if ok:
            for cid, res in made:
                if b.doc.GetElement(ElementId(cid)) is None:
                    ok = False
    except Exception:
        ok = False
    if not ok:
        tg.RollBack()
        return False
    tg.Assimilate()
    for cid, res in made:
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
    if len(sets) > 1:
        rep['twins_ok'] = rep.get('twins_ok', 0) + len(sets) - 1
    return True


def _radial(b, dim, label, rep):
    """A radius dimension on a circle or arc of a profile (how a round profile is driven by a parameter).
    Revit stores a rebuilt profile circle as two half arcs, and each half needs the dimension. It is made
    only when the rebuilt arcs are proven to be the whole circle, once; all dimensions are made inside one
    group that is undone unless every one of them exists at the end. Returns True when it was made."""
    if len(dim['refs']) != 1 or (dim.get('label') and label is None):
        return False
    r = dim['refs'][0]
    if r.get('t') != 'sketch':
        return False
    c = r.get('curve') or {}
    what = dim.get('label') or 'radius dimension'
    unread = []
    arcs, proven, failed = _sketch_targets(b, r, unread)
    whole = False
    try:
        if failed or not proven:
            whole = False
        elif 'p0' in c:
            whole = len(arcs) == 1                  # an arc: exactly one rebuilt arc
        else:
            whole = circle_cover(c, [mc.GeometryCurve for mc in arcs])
    except Exception:
        unread.append('arc')
    if not whole:
        if unread:
            _note(b, 'circle', '%s: %d curve(s) of the profile could not be read, so it is not known whether the '
                               'whole circle was rebuilt' % (what, len(unread)))
        return False
    if unread:
        _note(b, 'unread', '%s: %d other curve(s) of the profile could not be read, so the circle that was found is not '
                           'proven to be the only curve there' % (what, len(unread)))
    tg = DB.TransactionGroup(b.doc, 'RFD radius')
    tg.Start()
    made = []
    ok = True
    try:
        for mc in arcs:
            g = mc.GeometryCurve
            pt = g.Evaluate(0.5, True) if g.IsBound else g.Center + g.XDirection.Multiply(g.Radius)
            nrm = g.Normal
            res = None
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
                    break
            if res is None:
                ok = False
                break
            made.append((eid(res.Id), res))
        if ok:
            for cid, res in made:
                if b.doc.GetElement(ElementId(cid)) is None:
                    ok = False
    except Exception:
        ok = False
    if not ok or len(made) != len(arcs):
        tg.RollBack()                   # all or nothing: half a circle on a parameter is worse than none
        return False
    tg.Assimilate()
    for cid, res in made:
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
    reps = None
    try:
        reps = sorted(r.ConvertToStableRepresentation(b.doc) for r in el.References)
    except Exception:
        pass
    if getattr(b, 'created_reps', None) is None:
        b.created_reps = {}
    b.created_reps[cid] = reps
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
    # And only a confirmed end (0 or 1): a reference to the whole line is not an end tie.
    line_like = False
    for r in dim['refs']:
        if r.get('t') not in ('refline', 'rp', 'level'):
            return False
        if r.get('t') == 'refline':
            if r.get('end') not in (0, 1):
                return False
            line_like = True
    return line_like


def positions(b):
    """Where everything is: ends of reference lines and free lines, reference planes, every sketch curve of
    every form, and connectors. Used to prove that adding a stand-in dimension moved nothing."""
    out = {}

    def add(key, c):
        if c is None:
            return
        if c.IsBound:
            out[key + (0,)] = _p3(c.GetEndPoint(0)); out[key + (1,)] = _p3(c.GetEndPoint(1))
            out[key + (2,)] = _p3(c.Evaluate(0.5, True))
        if isinstance(c, Arc) or not c.IsBound:
            # a circle has no ends: its centre, radius and plane are what can move
            out[key + (3,)] = _p3(c.Center)
            out[key + (4,)] = (c.Radius, 0.0, 0.0)
            out[key + (5,)] = _p3(c.Normal)
    for k, mc in (getattr(b, 'rl_map', None) or {}).items():
        add(('rl', k), mc.GeometryCurve)
    for k, mc in (getattr(b, 'free_map', None) or {}).items():
        add(('free', k), mc.GeometryCurve)
    for k, rp in (getattr(b, 'rp_map', None) or {}).items():
        out[('rp', k, 0)] = _p3(rp.BubbleEnd); out[('rp', k, 1)] = _p3(rp.FreeEnd)
    forms = list((getattr(b, 'form_map', None) or {}).items())
    for k, lst in (getattr(b, 'extra_forms', None) or {}).items():
        for j, el in enumerate(lst):
            forms.append(((k, j), el))
    for k, f in forms:
        for attr in ('Sketch', 'ProfileSketch', 'PathSketch', 'BottomSketch', 'TopSketch'):
            try:
                sk = getattr(f, attr)
            except Exception:
                continue
            if sk is None:
                continue
            for i in sk.GetAllElements():
                try:
                    g = b.doc.GetElement(i).GeometryCurve
                except AttributeError:
                    continue
                add(('sk', k, attr, eid(i)), g)
    for ce in FilteredElementCollector(b.doc).OfClass(ConnectorElement):
        out[('conn', eid(ce.Id))] = _p3(ce.Origin)
    return out


def moved(before, after, tol=1e-6):
    """Number of recorded points that are gone, new, or somewhere else."""
    n = 0
    for k in set(before) | set(after):
        if k not in before or k not in after or _d3(before[k], after[k]) > tol:
            n += 1
    return n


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
            b.doc.Regenerate()              # so that nothing from an earlier step is still pending
            before = positions(b)
            ra = ReferenceArray()
            for r in refs:
                ra.Append(r)
            dm = b.doc.FamilyCreate.NewDimension(v, l2, ra)
            b.doc.Regenerate()
            after = positions(b)
            n = moved(before, after)
            if n:
                b.auto_moved = getattr(b, 'auto_moved', 0) + 1
                kinds = sorted(set(str(k[0]) for k in set(before) | set(after)
                                   if k not in before or k not in after or _d3(before[k], after[k]) > 1e-6))
                b.auto_moved_what = sorted(set(getattr(b, 'auto_moved_what', []) + kinds))
                far = [_d3(before[k], after[k]) for k in before if k in after]
                b.auto_moved_max = max([getattr(b, 'auto_moved_max', 0.0)] + far)
                raise Exception('the stand-in dimension moved %d point(s)' % n)       # undone by the transaction
            return dm
        res, err = _try(b, mk)
        if res is not None:
            return eid(res.Id)
        if err and 'stand-in dimension moved' in err:
            return None
    return None


def same_array(D, dim):
    """Is every reference of this dimension a recorded member of one and the same array?"""
    ids = []
    for r in dim.get('refs') or []:
        if r.get('t') != 'other' or r.get('elem_class') != 'Group' or r.get('elem_id') is None:
            return False
        ids.append(r['elem_id'])
    if not ids:
        return False
    for a in D.get('array_info') or []:
        members = set(a.get('members') or [])
        if a.get('members_read') and members and all(i in members for i in ids):
            return True
    return False


def spans_array(D, dim):
    """Does this dimension run over every member of one array (the array's own equal spacing)?"""
    ids = set(r.get('elem_id') for r in dim.get('refs') or [])
    for a in D.get('array_info') or []:
        members = set(a.get('members') or [])
        if a.get('members_read') and members and ids == members:
            return True
    return False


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


def _allowed_hosts(b, r):
    """Ids of the rebuilt elements a face reference may be on after the join: the form it was on, the members
    of its join / cut group, and the joined solids that hold any of them."""
    els = []
    el = (b.form_map or {}).get(r.get('elem_id'))
    if el is not None:
        els.append(el)
    els.extend(_combo_forms(b, r) or [])
    ids = set()
    for el in els:
        try:
            ids.add(eid(el.Id))
        except Exception:
            pass
    if ids:
        try:
            for gc in FilteredElementCollector(b.doc).OfClass(GeomCombination):
                if any(eid(m.Id) in ids for m in gc.AllMembers):
                    ids.add(eid(gc.Id))
        except Exception:
            pass
    return ids


def ref_fits(b, r, host_id, g):
    """Is the read-back reference (element id, geometry) the rebuilt counterpart of exported reference r?
    Same kind, same element or join group, and for a face the same place."""
    t = r.get('t')
    if t == 'level':
        return host_id is not None and host_id == _new_id(b, r)
    if t == 'rp':
        rp = (getattr(b, 'rp_map', None) or {}).get(r.get('elem_id'))
        if rp is None or host_id != eid(rp.Id):
            return False
        for pd in b.D.get('ref_planes') or []:
            if pd.get('id') == r.get('elem_id') and pd.get('normal') and pd.get('bubble'):
                # the mapped plane must also lie where the original lay
                n = X(pd['normal'])
                if abs(abs(rp.Normal.DotProduct(n)) - 1) > 1e-6:
                    return False
                if abs((X(pd['bubble']) - rp.BubbleEnd).DotProduct(rp.Normal)) > 1e-5:
                    return False
        return True
    if t == 'refline':
        # the element only; which end is proven by the reference being the one the constraint was made with
        el = (getattr(b, 'rl_map', None) or {}).get(r.get('elem_id'))
        return el is not None and host_id == eid(el.Id)
    if t == 'face':
        if host_id not in _allowed_hosts(b, r):
            return False
        if r.get('cyl'):
            cy = r['cyl']
            try:
                if not (isinstance(g, CylindricalFace) and abs(g.get_Radius(0).GetLength() - cy['radius']) < 1e-4
                        and abs(abs(g.Axis.DotProduct(X(cy['axis']).Normalize())) - 1) < 1e-4):
                    return False
                # the axis must also be where it was: the exported point lies one radius from it
                ax = g.Axis.Normalize()
                d = X(r['origin']) - g.Origin
                off = (d - ax.Multiply(d.DotProduct(ax))).GetLength()
                if abs(off - cy['radius']) > 1e-4:
                    return False
                ir = g.Project(X(r['origin']))
                return ir is not None and ir.Distance < 1e-3
            except Exception:
                return False
        if not isinstance(g, PlanarFace):
            return False
        o = X(r['origin']); n = X(r['normal'])
        if not (abs(abs(g.FaceNormal.DotProduct(n)) - 1) < 1e-3 and abs((o - g.Origin).DotProduct(g.FaceNormal)) < 1e-4):
            return False
        try:
            ir = g.Project(o)           # on the bounded face, not only in its plane
            return ir is not None and ir.Distance < 1e-3
        except Exception:
            return False
    if t == 'inst':
        el = (getattr(b, 'inst_map', None) or {}).get(r.get('elem_id'))
        try:
            return el is not None and host_id == eid(el.Id)
        except Exception:
            return False
    if t == 'sketch':
        for mc in _checked_targets(b, r):
            try:
                if host_id == eid(mc.Id):
                    return True
            except Exception:
                pass
        return False
    return None             # a kind of reference that cannot be read back


def attached(b, rep):
    """After the join: a constraint made before it must still hold exactly what the original held. That it
    still exists does not prove that. Its references are read back and matched one to one against the
    references of the original constraint: none missing, none twice, none extra, each on the right element
    or join group and, for a face, at the right place. They must also be the same references it was made
    with. Whatever cannot be read back or matched is reported as not confirmed (NOT CHECKED) - also for a
    plain lock, and also when the reason is that the join removed the face."""
    src = {}
    for d in b.D.get('dimensions', []):
        src[d.get('id')] = d
    for cid, labelled, refs0, conv in list(getattr(b, 'created_constraints', [])):
        did = getattr(b, 'created_src', {}).get(cid)
        if did not in getattr(b, 'pre_built', set()):
            continue
        el = b.doc.GetElement(ElementId(cid))
        if el is None:
            continue                    # gone: the audit reports it
        what = labelled or 'lock'
        want = list((src.get(did) or {}).get('refs', []))
        try:
            now = list(el.References)
        except Exception:
            _note(b, 'attach', '%s: its references could not be read after the join' % what)
            continue
        if len(now) != len(want) or not now:
            _note(b, 'attach', '%s: the original had %d reference(s); after the join it has %d' % (what, len(want), len(now)))
            continue
        made = (getattr(b, 'created_reps', None) or {}).get(cid)
        if made is None:
            # no record of what it was made on: the element ids below cannot tell an end from the other end,
            # or one face of a solid from another at the same place
            _note(b, 'attach', '%s: what it was made on was not recorded, so that it still holds the same references is not confirmed' % what)
            continue
        try:
            cur = sorted(rf.ConvertToStableRepresentation(b.doc) for rf in now)
        except Exception:
            cur = None
        if cur != made:
            _note(b, 'attach', '%s: its references are not the ones it was made with before the join' % what)
            continue
        left = list(want)
        bad = None
        for rf in now:
            try:
                host = b.doc.GetElement(rf.ElementId)
                g = host.GetGeometryObjectFromReference(rf) if host is not None else None
                hid = eid(rf.ElementId)
            except Exception:
                host = None; g = None; hid = None
            if host is None:
                bad = 'an element it was made on is gone after the join'
                break
            hit = None
            unknown = False
            for r in left:
                if r.get('t') == 'face' and g is None:
                    continue
                fit = ref_fits(b, r, hid, g)
                if fit is None:
                    unknown = True
                if fit:
                    hit = r
                    break
            if hit is None:
                if g is None and any(r.get('t') == 'face' for r in left):
                    bad = ('it holds a face that the join removed, so what it is attached to cannot be read back; '
                           'only the saved types show that it works')
                elif unknown:
                    bad = 'one of its references is of a kind that cannot be read back'
                else:
                    bad = 'one of its references is missing, doubled or on a different element or place than in the original'
                break
            left.remove(hit)
        if bad:
            _note(b, 'attach', '%s: %s' % (what, bad))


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
            # What the pass before the join made is carried over as it was made, before any audit took a
            # loss off it. The audit at the end of this pass then takes each loss off exactly once. (What
            # that pass could not make is not carried: those constraints are tried again below.)
            pr = getattr(b, 'pre_raw', {})
            for k in RAW_KEYS:
                if pr.get(k):
                    rep[k] = rep.get(k, 0) + pr[k]
            rep['before_join'] = len(done_before)
            attached(b, rep)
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
        if _is_auto(dim) and not getattr(b, 'stand_ins', False):
            rep['auto_off'] = rep.get('auto_off', 0) + 1
            continue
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
        # Only when every reference is a recorded member of one and the same array, and never for a labelled
        # dimension: a parameter that drove the spacing is a lost driver.
        if kinds and not dim.get('label') and same_array(b.D, dim):
            if is_eq and not spans_array(b.D, dim):
                # an EQ over some of the members is not the array's own spacing: its purpose is not known
                rep['array_eq_unsure'] = rep.get('array_eq_unsure', 0) + 1
            else:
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
    if only is not None:
        b.pre_raw = dict((k, rep.get(k, 0)) for k in RAW_KEYS)
    audit(b, rep)
    if getattr(b, 'unregistered', 0):
        rep['unregistered'] = b.unregistered
    if getattr(b, 'auto_moved', 0):
        rep['auto_moved'] = b.auto_moved
        rep['auto_moved_what'] = getattr(b, 'auto_moved_what', [])
        rep['auto_moved_max_ft'] = getattr(b, 'auto_moved_max', 0.0)
    if getattr(b, 'unverified', None):
        rep['unverified'] = [t for k, t in b.unverified]
    if getattr(b, 'inferred', None):
        rep['inferred'] = list(b.inferred)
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
