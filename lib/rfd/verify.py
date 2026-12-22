# RvtFamilyDowngrade - measure a family in every type, and compare the rebuilt family with the original.
# fingerprint() runs inside a transaction that is always rolled back, so it never changes the family.
import Autodesk.Revit.DB as DB
from Autodesk.Revit.DB import *
from .common import ensure_db_names as _edn
_edn(globals(), __file__)

MAX_TYPES = 25
VOL_REL, VOL_ABS = 0.01, 1e-3      # 1 % or 0.001 ft3
BOX_REL, BOX_ABS = 0.005, 0.005    # 0.5 % or 0.005 ft (about 1.5 mm)
PAR_REL, PAR_ABS = 0.001, 1e-6


def _visible(e):
    p = e.get_Parameter(BuiltInParameter.IS_VISIBLE_PARAM)
    try:
        return p is None or p.AsInteger() != 0 or p.IsReadOnly
    except Exception:
        return True


def _solids(geom, out):
    if geom is None:
        return
    for g in geom:
        if isinstance(g, Solid):
            if g.Volume > 0:
                out.append(g)
        elif isinstance(g, GeometryInstance):
            _solids(g.GetInstanceGeometry(), out)


def measure(doc):
    opt = Options()
    opt.DetailLevel = ViewDetailLevel.Fine
    vol = 0.0
    bmin = bmax = None
    count = 0
    for e in FilteredElementCollector(doc).WhereElementIsNotElementType().ToElements():
        if isinstance(e, GenericForm):
            # an undeletable form is the stand-in host block of a face-based template (never loaded into projects)
            if not e.IsSolid or not _visible(e) or not DocumentValidation.CanDeleteElement(doc, e.Id):
                continue
        elif isinstance(e, GeomCombination):
            pass        # solids joined or cut by voids: the result lives here, the members return nothing
        elif not isinstance(e, FamilyInstance):
            continue
        sol = []
        try:
            _solids(e.get_Geometry(opt), sol)
        except Exception:
            continue
        if not sol:
            continue
        count += 1
        for s in sol:
            vol += s.Volume
            # tight box from the tessellated edges (Solid.GetBoundingBox is loose and differs by version)
            try:
                for ed in s.Edges:
                    for q in ed.Tessellate():
                        if bmin is None:
                            bmin = [q.X, q.Y, q.Z]; bmax = [q.X, q.Y, q.Z]
                        else:
                            if q.X < bmin[0]: bmin[0] = q.X
                            if q.Y < bmin[1]: bmin[1] = q.Y
                            if q.Z < bmin[2]: bmin[2] = q.Z
                            if q.X > bmax[0]: bmax[0] = q.X
                            if q.Y > bmax[1]: bmax[1] = q.Y
                            if q.Z > bmax[2]: bmax[2] = q.Z
            except Exception:
                pass
    conns = []
    for ce in FilteredElementCollector(doc).OfClass(ConnectorElement):
        c = {'domain': str(ce.Domain)}
        for nm in ('Radius', 'Width', 'Height'):
            try:
                c[nm.lower()] = round(getattr(ce, nm), 6)
            except Exception:
                pass
        try:
            o = ce.Origin
            c['origin'] = [round(o.X, 4), round(o.Y, 4), round(o.Z, 4)]
        except Exception:
            pass
        conns.append(c)
    conns.sort(key=lambda c: (c['domain'], c.get('origin', [0, 0, 0])))
    params = {}
    fm = doc.FamilyManager
    ft = fm.CurrentType
    if ft is not None:
        for p in fm.Parameters:
            try:
                if p.StorageType == StorageType.Double:
                    v = ft.AsDouble(p)
                elif p.StorageType == StorageType.Integer:
                    v = ft.AsInteger(p)
                else:
                    continue
                if v is not None:
                    params[p.Definition.Name] = v
            except Exception:
                pass
    return {'volume': round(vol, 6), 'solids': count, 'bbox': [bmin, bmax], 'connectors': conns, 'params': params}


def fingerprint(doc, strict=False):
    """Measure the family in each of its types (up to MAX_TYPES). Each type is measured in its own
    transaction that is rolled back, so one type that fails to regenerate cannot spoil the next. Changes nothing."""
    fm = doc.FamilyManager
    types = [t for t in fm.Types]
    res = {}
    if not types:
        t = DB.Transaction(doc, 'RFD measure')
        t.Start()
        try:
            doc.Regenerate()
            res['(default)'] = measure(doc)
        finally:
            t.RollBack()
    for ft in types[:MAX_TYPES]:
        name = ft.Name
        t = DB.Transaction(doc, 'RFD measure')
        if strict:
            from . import txn as _txn
            h = _txn.RollbackOnError()
            o = t.GetFailureHandlingOptions()
            o.SetFailuresPreprocessor(h)
            o.SetClearAfterRollback(True)
            t.SetFailureHandlingOptions(o)
        t.Start()
        try:
            fm.CurrentType = ft
            doc.Regenerate()
            res[name] = measure(doc)
            if strict:
                # would Revit accept this type? (a rolled-back transaction never reports it)
                st = t.Commit()
                if st != TransactionStatus.Committed:
                    res[name] = {'error': 'Revit refuses this type: %s' % ('; '.join(h.errors) or st), 'refused': True}
        except Exception as ex:
            res[name] = {'error': str(ex).split('\n')[0]}
        finally:
            if t.HasStarted() and not t.HasEnded():
                t.RollBack()
    return {'types': res, 'types_total': len(types)}


def _close(a, b, rel, ab):
    return abs(a - b) <= max(ab, rel * max(abs(a), abs(b)))


def _size(bb):
    if not bb or bb[0] is None:
        return None
    return [bb[1][i] - bb[0][i] for i in range(3)]


def compare(ref, new, rename=None):
    """Returns (fails, warns, checked_types). Each message names the type and what differs."""
    fails, warns = [], []
    if not ref or not new:
        return fails, warns, 0
    rt, nt = ref['types'], new['types']
    names_new = list(nt.keys())
    checked = 0
    for i, (name, r) in enumerate(rt.items()):
        n = nt.get((rename or {}).get(name, name))
        if n is None:
            n = nt.get(name)
        if n is None and len(rt) == 1 and len(nt) == 1:
            n = nt[names_new[0]]
        if n is None:
            warns.append('type "%s" not found after rebuild' % name)
            continue
        if n.get('refused'):
            fails.append('type "%s": %s' % (name, n['error']))
            continue
        if 'error' in r or 'error' in n:
            warns.append('type "%s" could not be measured: %s' % (name, r.get('error') or n.get('error')))
            continue
        checked += 1
        if not _close(r['volume'], n['volume'], VOL_REL, VOL_ABS):
            fails.append('type "%s": volume %.4f -> %.4f ft3' % (name, r['volume'], n['volume']))
        rs, ns = _size(r['bbox']), _size(n['bbox'])
        if rs and ns:
            for k, ax in enumerate('XYZ'):
                if not _close(rs[k], ns[k], BOX_REL, BOX_ABS):
                    fails.append('type "%s": size %s %.4f -> %.4f ft' % (name, ax, rs[k], ns[k]))
        elif rs != ns:
            fails.append('type "%s": geometry missing' % name)
        rc, nc = r['connectors'], n['connectors']
        if len(rc) != len(nc):
            fails.append('type "%s": connectors %d -> %d' % (name, len(rc), len(nc)))
        else:
            for a, b in zip(rc, nc):
                for k in ('radius', 'width', 'height'):
                    if k in a and k in b and a[k] and not _close(a[k], b[k], PAR_REL, 1e-4):
                        fails.append('type "%s": connector %s %.4f -> %.4f ft' % (name, k, a[k], b[k]))
        for p, v in r['params'].items():
            if p not in n['params']:
                continue
            w = n['params'][p]
            if not _close(float(v), float(w), PAR_REL, PAR_ABS):
                warns.append('type "%s": parameter "%s" %s -> %s' % (name, p, round(v, 5), round(w, 5)))
    if ref.get('types_total', 0) > len(rt):
        warns.append('only the first %d of %d types were checked' % (len(rt), ref['types_total']))
    return fails, warns, checked


def verdict(report, ref, new, rename=None):
    """Sets report['verify'] = {result, checked, fails, warns}. Geometry or connector change = FAIL."""
    if not ref:
        report['verify'] = {'result': 'NOT CHECKED', 'checked': 0, 'fails': [],
                            'warns': ['package made by v0.1 - export again with v0.2 or later to check it']}
        return report['verify']
    fails, warns, checked = compare(ref, new, rename)
    if report.get('forms_fail'):
        fails.append('%d form(s) not rebuilt' % len(report['forms_fail']))
    if report.get('nested_ok', 0) < report.get('nested_total', 0):
        fails.append('nested families %d/%d' % (report['nested_ok'], report['nested_total']))
    c = report.get('constraints', {})
    if c.get('sketch_skipped'):
        warns.append('%d sketch dimension(s) not rebuilt: those shapes keep their size but will not flex' % c['sketch_skipped'])
    if c.get('failed'):
        warns.append('%d constraint(s) not rebuilt' % len(c['failed']))
    for m in report.get('warnings', []) + report.get('formulas_fail', []):
        warns.append(m)
    result = 'FAIL' if fails else ('WARN' if warns else 'PASS')
    report['verify'] = {'result': result, 'checked': checked, 'fails': fails, 'warns': warns}
    return report['verify']
