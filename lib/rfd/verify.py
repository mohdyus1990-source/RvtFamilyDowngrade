# RvtFamilyDowngrade - measure a family in every type, and compare the rebuilt family with the original.
# fingerprint() runs inside a transaction that is always rolled back, so it never changes the family.
import Autodesk.Revit.DB as DB
from Autodesk.Revit.DB import *
from .common import ensure_db_names as _edn
_edn(globals(), __file__)

MAX_TYPES = 25
# 3: read errors are recorded (unread_params, geom_unread), join/cut members (combo_sets), connector roll (xdir).
# A package measured with an older schema cannot show that nothing was unreadable, so it is never a clean verdict.
SCHEMA = 3
VOL_REL, VOL_ABS = 0.002, 1e-5    # 0.2 %, or 0.00001 ft3 for very small families (the floor must not hide a missing cut)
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
    geom_unread = 0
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
            geom_unread += 1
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
                geom_unread += 1        # the box is incomplete: an edge could not be read
    conns = []
    for ce in FilteredElementCollector(doc).OfClass(ConnectorElement):
        c = {'domain': str(ce.Domain)}
        # a size that cannot be read is recorded as unread; whether it applies depends on the shape (see compare)
        for nm in ('Radius', 'Width', 'Height'):
            try:
                c[nm.lower()] = round(getattr(ce, nm), 6)
            except Exception:
                c.setdefault('unread', []).append(nm.lower())
        try:
            o = ce.Origin
            c['origin'] = [round(o.X, 4), round(o.Y, 4), round(o.Z, 4)]
        except Exception:
            pass
        # a value that cannot be read is left out, and the comparison then reports it as NOT CHECKED
        try:
            z = ce.CoordinateSystem.BasisZ
            c['normal'] = [round(z.X, 4), round(z.Y, 4), round(z.Z, 4)]
        except Exception:
            pass
        try:
            x = ce.CoordinateSystem.BasisX     # roll about the connector axis (matters for a non-round profile)
            c['xdir'] = [round(x.X, 4), round(x.Y, 4), round(x.Z, 4)]
        except Exception:
            pass
        try:
            c['shape'] = str(ce.Shape)
        except Exception:
            pass
        try:
            c['system'] = str(ce.SystemClassification)
        except Exception:
            pass
        for bip in ('RBS_PIPE_FLOW_DIRECTION_PARAM', 'RBS_DUCT_FLOW_DIRECTION_PARAM'):
            try:
                fp = ce.get_Parameter(getattr(BuiltInParameter, bip))
                if fp is not None and fp.HasValue:
                    c['flow'] = fp.AsInteger()
            except Exception:
                pass
        conns.append(c)
    conns.sort(key=lambda c: (c['domain'], c.get('origin', [0, 0, 0])))
    nested = []
    for fi in FilteredElementCollector(doc).OfClass(FamilyInstance):
        try:
            t = fi.GetTransform()
            nested.append({'family': fi.Symbol.Family.Name, 'type': fi.Symbol.Name, 'mirrored': bool(fi.Mirrored),
                           'origin': [round(t.Origin.X, 4), round(t.Origin.Y, 4), round(t.Origin.Z, 4)],
                           'bx': [round(t.BasisX.X, 4), round(t.BasisX.Y, 4), round(t.BasisX.Z, 4)],
                           'bz': [round(t.BasisZ.X, 4), round(t.BasisZ.Y, 4), round(t.BasisZ.Z, 4)]})
        except Exception as ex:
            nested.append({'error': str(ex).split('\n')[0]})
    nested.sort(key=lambda n: (n.get('family', ''), n.get('origin', [0, 0, 0])))
    params = {}
    texts = {}
    unread_params = []
    fm = doc.FamilyManager
    ft = fm.CurrentType
    if ft is not None:
        for p in fm.Parameters:
            try:
                if p.StorageType == StorageType.Double:
                    v = ft.AsDouble(p)
                elif p.StorageType == StorageType.Integer:
                    v = ft.AsInteger(p)
                elif p.StorageType == StorageType.String:
                    texts[p.Definition.Name] = ft.AsString(p) or ''
                    continue
                else:
                    continue
                if v is not None:
                    params[p.Definition.Name] = v
            except Exception:
                try:
                    unread_params.append(p.Definition.Name)
                except Exception:
                    unread_params.append('?')
    return {'volume': round(vol, 6), 'solids': count, 'bbox': [bmin, bmax], 'connectors': conns, 'nested': nested,
            'params': params, 'texts': texts, 'unread_params': unread_params, 'geom_unread': geom_unread}


def param_facts(doc):
    """Per parameter: shared GUID, formula, reporting, instance/type. Read once per family."""
    out = {}
    for p in doc.FamilyManager.Parameters:
        d = {}
        try:
            d['instance'] = bool(p.IsInstance)
            d['reporting'] = bool(p.IsReporting)
            d['formula'] = p.Formula
            d['shared'] = bool(p.IsShared)
            d['guid'] = str(p.GUID) if p.IsShared else None
            d['builtin'] = str(p.Definition.BuiltInParameter) != 'INVALID'
        except Exception as ex:
            d['error'] = str(ex).split('\n')[0]
        out[p.Definition.Name] = d
    return out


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
    try:
        facts = param_facts(doc)
    except Exception:
        facts = None
    combos = []
    combo_sets = []
    try:
        for gc in FilteredElementCollector(doc).OfClass(GeomCombination):
            combos.append(gc.AllMembers.Size)
            ids = []
            for m in gc.AllMembers:
                try:
                    ids.append(int(m.Id.Value))
                except Exception:
                    ids.append(int(m.Id.IntegerValue))
            combo_sets.append(sorted(ids))
        combos.sort()
        combo_sets.sort()
    except Exception:
        combos = None
        combo_sets = None
    return {'types': res, 'types_total': len(types), 'param_facts': facts, 'combos': combos, 'combo_sets': combo_sets, 'schema': SCHEMA}


def norm_formula(f):
    """A formula for comparison: spacing around operators does not matter, but quoted text and spaces inside
    a name do, so they are kept."""
    f = f or ''
    out = []
    i = 0
    ops = '+-*/^(),<>='
    while i < len(f):
        ch = f[i]
        if ch == '"':
            j = f.find('"', i + 1)
            j = len(f) - 1 if j < 0 else j
            out.append(f[i:j + 1]); i = j + 1
            continue
        if ch.isspace():
            k = i
            while k < len(f) and f[k].isspace():
                k += 1
            prev = out[-1][-1] if out else ''
            nxt = f[k] if k < len(f) else ''
            if prev and nxt and prev not in ops and nxt not in ops:
                out.append(' ')        # a space inside a name, or between two words
            i = k
            continue
        out.append(ch); i += 1
    return ''.join(out)


def _close(a, b, rel, ab):
    return abs(a - b) <= max(ab, rel * max(abs(a), abs(b)))


def _size(bb):
    if not bb or bb[0] is None:
        return None
    return [bb[1][i] - bb[0][i] for i in range(3)]


WORDING = {'PASS': 'All supported checks passed.',
           'WARNING': 'Family rebuilt, but manual review is required.',
           'FAIL': 'Critical differences found. Do not use in a project.',
           'NOT CHECKED': 'Verification incomplete or unavailable.'}
# things this version never checks: listed in every result so that PASS is not read as "everything"
NEVER_CHECKED = ['materials and appearance', 'visibility by view and detail level', 'subcategories',
                 'symbolic lines and 2D detail', 'behaviour when connected to pipes, ducts or cables in a project',
                 'how each shape changes when a parameter is edited by hand (only the saved types are compared)',
                 'the automatic sketch dimensions of the original, which are not rebuilt (a free end of a reference line may follow a different reference)']


def old_schema_of(fp):
    return fp.get('schema', 1) < 2


def overall(results):
    """FAIL beats NOT CHECKED beats WARNING beats PASS. Nothing tested is never PASS."""
    res = ['WARNING' if r == 'WARN' else r for r in results]
    if not res:
        return 'NOT CHECKED'
    for k in ('FAIL', 'NOT CHECKED', 'WARNING'):
        if k in res:
            return k
    return 'PASS' if all(r == 'PASS' for r in res) else 'NOT CHECKED'


def driving_params(D):
    """Parameters that drive geometry: dimension labels, and parameters linked to an element or a nested
    family. A wrong value in one of these changes the product, so it is a FAIL, not a note."""
    out = set()
    for d in D.get('dimensions', []):
        if d.get('label'):
            out.add(d['label'])
    for key in ('forms', 'nested_instances', 'connectors'):
        for e in D.get(key, []):
            for a in e.get('assoc') or []:
                if a.get('family_param'):
                    out.add(a['family_param'])
    return sorted(out)


def _issue(issues, sev, what, action):
    issues.append({'severity': sev, 'what': what, 'action': action})


def _vec_close(a, b, tol):
    return all(abs(a[i] - b[i]) <= tol for i in range(3))


A_GEOM = 'Do not use this type. Open the rebuilt family, compare it with the original and fix the shape by hand.'
A_CONN = 'Do not connect services to it. Fix the connector in the family editor to match the original.'
A_PARAM = 'Add or correct this parameter in the rebuilt family before using it.'
A_DRIVE = 'The shape will not follow this parameter. Add the dimension and label again in the family editor.'
A_REVIEW = 'Open the rebuilt family and check this item by eye before using it.'
A_EXPORT = 'Export the family again with the current version of the add-in, then rebuild.'


def compare(ref, new, rename=None, driving=None, issues=None, not_checked=None, prename=None, combo_expected=None):
    """Compare the measured source family with the rebuilt one, type by type.
    Returns (checked_types, checked_connectors). Problems go to `issues`, anything that could not be
    compared goes to `not_checked` - it is never counted as passed."""
    issues = [] if issues is None else issues
    not_checked = [] if not_checked is None else not_checked
    driving = set(driving or [])
    prename = prename or {}
    rt, nt = ref.get('types') or {}, new.get('types') or {}
    if 'combos' in ref:
        if ref['combos'] is None or new.get('combos') is None:
            not_checked.append('Joined and cut geometry could not be read.')
        elif combo_expected is not None:
            # combo_expected: one entry per group of the original, {'ids': rebuilt member ids, 'base': members in
            # the original}. The rebuilt family must hold exactly these groups: which void cuts which solid.
            want = sorted(sorted(g['ids']) for g in combo_expected)
            base = sorted(g['base'] for g in combo_expected)
            got = new.get('combo_sets')
            src = sorted(sorted(g['src']) for g in combo_expected) if all('src' in g for g in combo_expected) else None
            if ref.get('combo_sets') is not None and src is not None and src != ref['combo_sets']:
                _issue(issues, 'FAIL', 'Join / cut geometry: the groups listed in the package are not the groups measured in the '
                       'original, so the rebuilt joins and cuts cannot be right.', A_EXPORT)
            elif ref.get('combo_sets') is None or src is None:
                not_checked.append('Joined and cut geometry: the members of each group in the original were not recorded. ' + A_EXPORT)
            elif base != ref['combos']:
                not_checked.append('Joined and cut geometry: the package lists groups of %s members, the measured original '
                                   'has %s. ' % (base, ref['combos']) + A_EXPORT)
            elif got is None:
                not_checked.append('Joined and cut geometry: group members could not be read after the rebuild.')
            elif got != want:
                _issue(issues, 'FAIL', 'Join / cut geometry differs: %d of %d group(s) of the original are not rebuilt with the '
                       'same members. A void may be cutting the wrong solid, or not cutting.'
                       % (len([g for g in want if g not in got]), len(want)), A_GEOM)
            else:
                extra = sum(len(g['ids']) - g['base'] for g in combo_expected)
                if extra:
                    _issue(issues, 'WARNING', 'Join / cut geometry: forms with separate profile loops were rebuilt as one form '
                           'per loop (%d more member(s)), each inside its original group.' % extra, A_REVIEW)
        elif ref['combos'] != new['combos']:
            _issue(issues, 'FAIL', 'Join / cut geometry differs: group sizes in the original are %s, in the rebuilt family %s. '
                   'A void may not be cutting.' % (ref['combos'], new['combos']), A_GEOM)
        elif ref['combos']:
            not_checked.append('Joined and cut geometry: group sizes match, but which solid each void cuts was not recorded.')
    elif not old_schema_of(ref):
        not_checked.append('Joined and cut geometry: not recorded in this package. ' + A_EXPORT)
    names_new = list(nt.keys())
    checked = 0
    conn_checked = 0
    old_schema = ref.get('schema', 1) < 2
    if 2 <= ref.get('schema', 1) < SCHEMA:
        not_checked.append('The package was measured by an earlier build that did not record values it could not read, '
                           'so a clean result cannot be confirmed. ' + A_EXPORT)
    if new.get('schema', SCHEMA) < SCHEMA:
        not_checked.append('The rebuilt family was measured without a record of unreadable values.')
    for side, fpx in (('package', ref), ('rebuilt family', new)):
        if fpx.get('schema', 1) > SCHEMA:
            not_checked.append('The %s was measured by a newer version of the add-in than this one. Update the add-in.' % side)
        elif fpx.get('schema', 1) == SCHEMA:
            for tn, tv in (fpx.get('types') or {}).items():
                if isinstance(tv, dict) and 'error' not in tv and ('unread_params' not in tv or 'geom_unread' not in tv):
                    not_checked.append('The %s has no record of unreadable values for type "%s".' % (side, tn if tn.strip() else '(unnamed type)'))
    if old_schema:
        not_checked.append('Connector direction, shape, system and flow, nested family positions, text values and '
                           'parameter GUID/formula/reporting: the package was exported by an older version. ' + A_EXPORT)
    for i, (name, r) in enumerate(rt.items()):
        shown = name if name.strip() else '(unnamed type)'
        n = nt.get((rename or {}).get(name, name))
        if n is None:
            n = nt.get(name)
        if n is None and name == '(default)' and len(rt) == 1 and len(nt) == 1:
            # the source had no named type at all; the rebuild always makes exactly one
            n = nt[names_new[0]]
        if n is None:
            _issue(issues, 'FAIL', 'Type "%s" is missing in the rebuilt family.' % shown, A_GEOM)
            continue
        if n.get('refused'):
            _issue(issues, 'FAIL', 'Type "%s": Revit cannot switch to it (%s).' % (shown, n['error']), A_GEOM)
            continue
        if 'error' in n:
            _issue(issues, 'FAIL', 'Type "%s" could not be measured in the rebuilt family (%s).' % (shown, n['error']), A_GEOM)
            continue
        if 'error' in r:
            not_checked.append('Type "%s": the original could not be measured at export (%s).' % (shown, r['error']))
            continue
        checked += 1
        # ---- geometry
        if not _close(r['volume'], n['volume'], VOL_REL, VOL_ABS):
            _issue(issues, 'FAIL', 'Type "%s": volume changed from %.4f to %.4f ft3.' % (shown, r['volume'], n['volume']), A_GEOM)
        rb, nb = r.get('bbox'), n.get('bbox')
        rs, ns = _size(rb), _size(nb)
        if rs and ns:
            for k, ax in enumerate('XYZ'):
                if not _close(rs[k], ns[k], BOX_REL, BOX_ABS):
                    _issue(issues, 'FAIL', 'Type "%s": overall size in %s changed from %.4f to %.4f ft.' % (shown, ax, rs[k], ns[k]), A_GEOM)
                elif abs(rb[0][k] - nb[0][k]) > BOX_ABS:
                    _issue(issues, 'FAIL', 'Type "%s": geometry moved %.4f ft along %s from the family origin.'
                           % (shown, nb[0][k] - rb[0][k], ax), A_GEOM)
        elif rs != ns:
            _issue(issues, 'FAIL', 'Type "%s": geometry is missing.' % shown, A_GEOM)
        elif not rs and r['volume'] == 0:
            not_checked.append('Type "%s": no solid geometry to compare (the family may be 2D or symbolic only).' % shown)
        elif not rs:
            not_checked.append('Type "%s": overall size could not be read, so shape and position are unverified.' % shown)
        if r.get('geom_unread') or n.get('geom_unread'):
            not_checked.append('Type "%s": the geometry of %d element(s) could not be read (original %d, rebuilt %d).'
                               % (shown, (r.get('geom_unread') or 0) + (n.get('geom_unread') or 0), r.get('geom_unread') or 0, n.get('geom_unread') or 0))
        for q in r.get('unread_params') or []:
            not_checked.append('Type "%s": value of "%s" could not be read from the original.' % (shown, q))
        for q in n.get('unread_params') or []:
            not_checked.append('Type "%s": value of "%s" could not be read after the rebuild.' % (shown, q))
        # ---- connectors
        rc, nc = r.get('connectors') or [], n.get('connectors') or []
        if len(rc) != len(nc):
            _issue(issues, 'FAIL', 'Type "%s": %d connector(s) in the original, %d after the rebuild.' % (shown, len(rc), len(nc)), A_CONN)
        else:
            for a, b in zip(rc, nc):
                at = 'connector at %s' % a.get('origin')
                bad = False
                if a.get('domain') != b.get('domain'):
                    _issue(issues, 'FAIL', 'Type "%s": %s changed kind (%s -> %s).' % (shown, at, a.get('domain'), b.get('domain')), A_CONN); bad = True
                # sizes: the ones the shape needs must be readable and positive on both sides
                need = {'Round': ('radius',), 'Rectangular': ('width', 'height'), 'Oval': ('width', 'height')}.get(a.get('shape'), ())
                for k in ('radius', 'width', 'height'):
                    av, bv = a.get(k), b.get(k)
                    a_ok = av is not None and av > 0
                    b_ok = bv is not None and bv > 0
                    if a_ok and b_ok:
                        if not _close(av, bv, PAR_REL, 1e-4):
                            _issue(issues, 'FAIL', 'Type "%s": %s %s changed from %.4f to %.4f ft.' % (shown, at, k, av, bv), A_CONN); bad = True
                    elif k in need or a_ok or b_ok:
                        side = 'the original' if not a_ok else 'the rebuilt family'
                        not_checked.append('Type "%s": %s %s could not be read from %s.' % (shown, at, k, side)); bad = True
                if a.get('shape') in ('Rectangular', 'Oval'):
                    if 'xdir' not in a or 'xdir' not in b:
                        not_checked.append('Type "%s": %s rotation about its axis could not be compared (%s).'
                                           % (shown, at, 'not recorded in this package' if 'xdir' not in a else 'unreadable after the rebuild')); bad = True
                    elif abs(sum(a['xdir'][i] * b['xdir'][i] for i in range(3))) < 0.999:
                        _issue(issues, 'FAIL', 'Type "%s": %s is rotated about its axis (width and height are swapped or turned).' % (shown, at), A_CONN); bad = True
                if 'origin' not in a:
                    not_checked.append('Type "%s": a connector position could not be read from the original.' % shown); bad = True
                elif 'origin' not in b:
                    _issue(issues, 'FAIL', 'Type "%s": %s position cannot be read after the rebuild.' % (shown, at), A_CONN); bad = True
                elif not _vec_close(a['origin'], b['origin'], 0.002):
                    _issue(issues, 'FAIL', 'Type "%s": %s moved to %s.' % (shown, at, b['origin']), A_CONN); bad = True
                for k, word in (('normal', 'points in a different direction'), ('shape', 'changed shape'),
                                ('system', 'changed system classification'), ('flow', 'changed flow direction')):
                    if k not in a:
                        # flow direction exists only on pipe and duct connectors
                        if k == 'flow' and a.get('domain') not in ('DomainPiping', 'DomainHvac'):
                            if 'flow' in b:
                                _issue(issues, 'FAIL', 'Type "%s": %s has a flow direction the original does not.' % (shown, at), A_CONN); bad = True
                            continue
                        if not old_schema:
                            not_checked.append('Type "%s": %s %s could not be read from the original.' % (shown, at, k))
                        bad = True      # an unread property is never counted as a verified connector
                        continue
                    if k not in b:
                        _issue(issues, 'FAIL', 'Type "%s": %s %s is missing after the rebuild.' % (shown, at, k), A_CONN); bad = True
                    elif (k == 'normal' and not _vec_close(a[k], b[k], 0.002)) or (k != 'normal' and a[k] != b[k]):
                        _issue(issues, 'FAIL', 'Type "%s": %s %s (%s -> %s).' % (shown, at, word, a[k], b[k]), A_CONN); bad = True
                if not bad:
                    conn_checked += 1
        # ---- nested instances
        if 'nested' in r:
            rn, nn = r['nested'], n.get('nested')
            if nn is None:
                not_checked.append('Type "%s": nested families could not be read after the rebuild.' % shown)
            elif len(rn) != len(nn):
                _issue(issues, 'FAIL', 'Type "%s": %d nested instance(s) in the original, %d after the rebuild.' % (shown, len(rn), len(nn)), A_GEOM)
            else:
                for a, b in zip(rn, nn):
                    if 'error' in a or 'error' in b:
                        not_checked.append('Type "%s": a nested instance could not be read.' % shown)
                        continue
                    who = 'nested "%s"' % a['family']
                    if a['family'] != b['family']:
                        _issue(issues, 'FAIL', 'Type "%s": %s was replaced by "%s".' % (shown, who, b['family']), A_GEOM)
                        continue
                    at = a['type'] if a['type'].strip() else a['family']
                    if b['type'] not in (a['type'], at):
                        _issue(issues, 'FAIL', 'Type "%s": %s uses type "%s" instead of "%s".' % (shown, who, b['type'], a['type']), A_GEOM)
                    if not _vec_close(a['origin'], b['origin'], 0.002):
                        _issue(issues, 'FAIL', 'Type "%s": %s moved from %s to %s.' % (shown, who, a['origin'], b['origin']), A_GEOM)
                    if not _vec_close(a['bz'], b['bz'], 0.002) or not _vec_close(a['bx'], b['bx'], 0.002) or a['mirrored'] != b['mirrored']:
                        _issue(issues, 'FAIL', 'Type "%s": %s is rotated or mirrored differently.' % (shown, who), A_GEOM)
        # ---- parameter values
        nfacts = new.get('param_facts')
        for p0, v in r.get('params', {}).items():
            p = prename.get(p0, p0)
            if p in (n.get('unread_params') or []):
                continue        # reported above
            if p not in n.get('params', {}):
                if nfacts is None:
                    not_checked.append('Type "%s": value of "%s" could not be read after the rebuild.' % (shown, p))
                elif p in nfacts:
                    # the parameter exists but has no value in this type (a missing parameter is reported below)
                    sev = 'FAIL' if (p0 in driving or p in driving) else 'WARNING'
                    _issue(issues, sev, 'Type "%s": parameter "%s" has no value, the original is %s.' % (shown, p, round(v, 5)),
                           A_PARAM if sev == 'FAIL' else A_REVIEW)
                continue
            w = n['params'][p]
            if not _close(float(v), float(w), PAR_REL, PAR_ABS):
                sev = 'FAIL' if (p0 in driving or p in driving) else 'WARNING'
                _issue(issues, sev, 'Type "%s": parameter "%s" is %s, the original is %s%s.'
                       % (shown, p, round(w, 5), round(v, 5), ' (this parameter drives geometry)' if sev == 'FAIL' else ''),
                       A_PARAM if sev == 'FAIL' else A_REVIEW)
        back = dict((v2, k2) for k2, v2 in prename.items())
        rfacts = ref.get('param_facts')
        for p, w in n.get('params', {}).items():
            p0 = back.get(p, p)
            if p0 in r.get('params', {}) or p0 in (r.get('unread_params') or []):
                continue
            if rfacts is not None and p0 in rfacts:
                # the parameter exists in the original but had no value in this type
                sev = 'FAIL' if (p0 in driving or p in driving) else 'WARNING'
                _issue(issues, sev, 'Type "%s": parameter "%s" is %s, the original has no value.' % (shown, p, round(float(w), 5)),
                       A_PARAM if sev == 'FAIL' else A_REVIEW)
        for p0, v in (r.get('texts') or {}).items():
            p = prename.get(p0, p0)
            w = (n.get('texts') or {}).get(p)
            if p in (n.get('unread_params') or []):
                continue        # reported above
            if w is None:
                if (v or '') and (nfacts is None or p in nfacts):
                    _issue(issues, 'WARNING', 'Type "%s": text parameter "%s" has no value, the original is "%s".' % (shown, p, v), A_REVIEW)
            elif (v or '') != (w or ''):
                _issue(issues, 'WARNING', 'Type "%s": text parameter "%s" differs.' % (shown, p), A_REVIEW)
    # ---- parameters as such (once per family)
    rf, nf = ref.get('param_facts'), new.get('param_facts')
    if rf and nf:
        for p0, a in rf.items():
            p = prename.get(p0, p0)
            b = nf.get(p)
            if b is None:
                if a.get('builtin'):
                    _issue(issues, 'WARNING', 'Built-in parameter "%s" does not exist in the older template.' % p, A_REVIEW)
                else:
                    _issue(issues, 'FAIL', 'Parameter "%s" is missing.' % p, A_PARAM)
                continue
            if 'error' in a or 'error' in b:
                not_checked.append('Parameter "%s" could not be read.' % p)
                continue
            if a.get('shared') and not b.get('shared') and b.get('builtin'):
                _issue(issues, 'FAIL', 'Shared parameter "%s" was not created: the older Revit template already has a built-in '
                       'parameter with this name, so its values went into the built-in one.' % p,
                       'Schedules and tags that use the shared parameter will be empty. Rename is not possible; '
                       'tell the people who schedule this family, or keep it in the newer Revit.')
            elif a.get('guid') != b.get('guid') or a.get('shared') != b.get('shared'):
                _issue(issues, 'FAIL', 'Parameter "%s": shared-parameter GUID differs (schedules and tags will not find it).' % p, A_PARAM)
            if a.get('instance') != b.get('instance'):
                if a.get('builtin'):
                    _issue(issues, 'WARNING', 'Built-in parameter "%s" is %s here, %s in the original (set by the older template).'
                           % (p, 'instance' if b.get('instance') else 'type', 'instance' if a.get('instance') else 'type'), A_REVIEW)
                else:
                    _issue(issues, 'FAIL', 'Parameter "%s" changed between instance and type.' % p, A_PARAM)
            if a.get('reporting') != b.get('reporting'):
                _issue(issues, 'FAIL', 'Parameter "%s": reporting setting differs.' % p, A_PARAM)
            fa = norm_formula(a.get('formula'))
            fb = norm_formula(b.get('formula'))
            if fa and not fb:
                _issue(issues, 'FAIL', 'Parameter "%s" lost its formula (%s).' % (p, a.get('formula')), A_PARAM)
            elif fa != fb:
                _issue(issues, 'WARNING', 'Parameter "%s": formula text differs (%s -> %s).' % (p, a.get('formula'), b.get('formula')), A_REVIEW)
    elif not old_schema:
        not_checked.append('Parameter GUID, formula, reporting and instance/type settings could not be read.')
    if ref.get('types_total', 0) > len(rt):
        not_checked.append('%d of %d types: only the first %d are compared.' % (ref['types_total'] - len(rt), ref['types_total'], len(rt)))
    return checked, conn_checked


def not_checked(report, reason):
    """The measurements are unavailable. Failures already recorded while rebuilding still count: the result
    is FAIL when there are any, otherwise NOT CHECKED."""
    return verdict(report, None, None, note=reason)


def verdict(report, ref, new, rename=None, note=None):
    """Sets report['verify']. FAIL = a critical difference. NOT CHECKED = something could not be verified
    (never PASS when no type was tested). WARNING = rebuilt, review needed. PASS = every supported check ran clean."""
    exp = report.get('expected') or {}
    issues, nc = [], []
    checked = conn_checked = 0
    if note:
        nc.append(note)
    elif not ref or not ref.get('types'):
        nc.append('No measurements of the original in this package (exported by v0.1). ' + A_EXPORT)
    elif not new or not new.get('types'):
        nc.append('The rebuilt family could not be measured.')
    else:
        checked, conn_checked = compare(ref, new, rename, report.get('driving_params'), issues, nc, report.get('param_rename'),
                                         combo_expected=report.get('combo_expected'))
    # ---- losses recorded while rebuilding (these do not depend on the measurements)
    for m in report.get('forms_fail', []):
        _issue(issues, 'FAIL', 'A solid or void was not rebuilt: %s' % m, A_GEOM)
    for m in report.get('deleted_on_commit', []):
        _issue(issues, 'FAIL', 'Revit deleted rebuilt elements because they failed to regenerate: %s' % m, A_GEOM)
    for m in report.get('combos_fail', []):
        _issue(issues, 'FAIL', 'Join / cut not rebuilt: %s' % m, A_GEOM)
    for m in report.get('nested_fail', []):
        _issue(issues, 'FAIL', 'Nested family not placed: %s' % m, A_GEOM)
    if not report.get('nested_fail') and report.get('nested_ok', 0) < report.get('nested_total', 0):
        _issue(issues, 'FAIL', 'Nested families placed: %d of %d.' % (report['nested_ok'], report['nested_total']), A_GEOM)
    for m in report.get('nested_type_subst', []):
        _issue(issues, 'FAIL', 'Wrong nested type: %s' % m, A_GEOM)
    for m in report.get('connectors_fail', []):
        _issue(issues, 'FAIL', 'Connector not rebuilt: %s' % m, A_CONN)
    if not report.get('connectors_fail') and report.get('connectors_ok', 0) < report.get('connectors_total', 0):
        _issue(issues, 'FAIL', 'Connectors rebuilt: %d of %d.' % (report['connectors_ok'], report['connectors_total']), A_CONN)
    for m in report.get('arrays_driven', []):
        _issue(issues, 'FAIL', 'An array whose number of members follows "%s" was rebuilt as fixed copies. The count will not '
               'change with the parameter.' % m, 'Use this family only at its present size, or make the array again in the family editor.')
    if report.get('arrays_unknown'):
        nc.append('%d array(s) were rebuilt as fixed copies, and whether a parameter drives them is not known (not recorded, or it could not be read). ' % report['arrays_unknown'] + A_EXPORT)
    for m in report.get('params_fail', []):
        _issue(issues, 'FAIL', 'Parameter not created: %s' % m, A_PARAM)
    for m in report.get('assoc_fail', []):
        _issue(issues, 'FAIL', 'Parameter link not restored: %s' % m,
               'The element will not follow this parameter. Link it again in the family editor (the small button beside the property).')
    for m in report.get('formulas_fail', []):
        _issue(issues, 'FAIL', 'Formula not restored: %s' % m, A_PARAM)
    for m in report.get('values_fail', []):
        _issue(issues, 'WARNING', 'A value could not be set: %s' % m, A_REVIEW)
    c = report.get('constraints') or {}
    fx = report.get('flex') or {}
    for m in c.get('driving_lost', []):
        _issue(issues, 'FAIL', 'Driving dimension not rebuilt: %s' % m, A_DRIVE)
    for m in c.get('host_unverified', []):
        nc.append('Constraint to the host face of the template could not be rebuilt or confirmed: %s' % m)
    for m in c.get('unverified', []):
        nc.append('Not confirmed while rebuilding constraints: %s.' % m)
    for m in c.get('inferred', []):
        nc.append('Bound by inference, not identity: constraint %s, original reference %s -> %s (%s).'
                  % (m.get('constraint'), m.get('reference'), m.get('owner'), m.get('why')))
    if c.get('array_eq_unsure'):
        nc.append('%d equal (EQ) dimension(s) between some members of an array were not rebuilt; whether they did more than '
                  'the array itself is not known.' % c['array_eq_unsure'])
    if c.get('stand_ins'):
        _issue(issues, 'WARNING', 'The family was built twice. The build with %d stand-in(s) for the original\'s automatic sketch '
               'dimensions was kept (%s).' % (c.get('auto_ok', 0), c['stand_ins'].get('reason') or 'it was better'),
               'Flex the family (change each driving parameter) and check that the shape follows.')
    if c.get('auto_moved'):
        _issue(issues, 'WARNING', '%d automatic sketch dimension(s) of the original were left out because adding them '
               'moved geometry.' % c['auto_moved'], 'Flex the family (change each driving parameter) and check that the shape follows.')
    for m in report.get('formula_doubts', []):
        _issue(issues, 'WARNING', 'A formula could be read in two ways: %s.' % m,
               'Open Family Types and check that the values of this formula are right in every type.')
    for m in c.get('planes_failed', []):
        _issue(issues, 'FAIL', 'Reference plane not rebuilt: %s' % m, A_DRIVE)
    for m in c.get('auto_failed', []):
        nc.append('Automatic sketch dimensions were not all restored (%s), so how free ends follow the parameters is unverified.' % m)
    if c.get('array_dims_skipped'):
        _issue(issues, 'WARNING', '%d constraint(s) between the members of an array were not rebuilt (the array is fixed copies).' % c['array_dims_skipped'], A_REVIEW)
    if c.get('unregistered'):
        nc.append('%d rebuilt constraint(s) could not be registered, so their survival is unverified.' % c['unregistered'])
    if c.get('lost_on_join'):
        nc.append('%d rebuilt constraint(s) disappeared when solids were joined or cut, and which ones is not known.' % c['lost_on_join'])
    if c.get('auto_skipped'):
        _issue(issues, 'WARNING', '%d automatic sketch dimension(s) of the original could not be restored. A free end of a '
               'line may follow a different reference.' % c['auto_skipped'],
               'Flex the family (change each driving parameter) and check that the shape follows.')
    for m in c.get('eq_lost', []):
        _issue(issues, 'FAIL', 'Centring constraint not rebuilt: %s' % m,
               'The shape will grow to one side instead of staying centred. Add the EQ dimension again in the family editor.')
    for m in fx.get('eq_removed', []):
        _issue(issues, 'FAIL', 'Centring (EQ) constraint removed so the types could switch: %s' % m,
               'The shape will grow to one side instead of staying centred. Add the EQ dimension again in the family editor.')
    for m in fx.get('driving_removed', []):
        _issue(issues, 'FAIL', 'Driving dimension removed so the types could switch: %s' % m, A_DRIVE)
    for m in fx.get('types_refused', []):
        _issue(issues, 'FAIL', 'Revit refuses a type: %s' % m, A_GEOM)
    for m in fx.get('remove_failed', []):
        _issue(issues, 'WARNING', 'A blocking lock could not be removed: %s' % m, A_REVIEW)
    lost = c.get('locks_lost', 0) + fx.get('locks_removed', 0)
    if lost:
        _issue(issues, 'WARNING', '%d lock(s) were not rebuilt. Shapes held by them keep their size but may not follow the parameters.' % lost,
               'Flex the family (change each driving parameter) and check that the shape follows.')
    plain = c.get('sketch_skipped', 0) - len([m for m in c.get('driving_lost', []) if 'inside a sketch' in m])
    if plain > 0:
        _issue(issues, 'WARNING', '%d dimension(s) inside sketches were not rebuilt.' % plain,
               'Flex the family and check that each profile follows its parameters.')
    for m in report.get('limits', []):
        if not m.startswith('removed '):
            _issue(issues, 'WARNING', 'Rebuilt in a different way: %s' % m, A_REVIEW)
    for m in report.get('warnings', []):
        _issue(issues, 'WARNING', m, A_REVIEW)
    for m in report.get('export_warnings', []):
        _issue(issues, 'WARNING', 'Reported at export: %s' % m, A_REVIEW)
    if 'constraints' not in report:
        nc.append('Constraints were not rebuilt or not recorded, so locks and labels are unverified.')
    types_expected = exp.get('types', len((ref or {}).get('types') or {}))
    conn_expected = exp.get('connectors', report.get('connectors_total', 0)) * max(types_expected, 1)
    # coverage: every expected type and every connector in every type must have been verified
    if ref and ref.get('types') and new is not None:
        if checked < types_expected:
            nc.append('Types verified: %d of %d.' % (checked, types_expected))
        if conn_checked < conn_expected:
            nc.append('Connector checks verified: %d of %d (connectors x types).' % (conn_checked, conn_expected))
    fails = [i['what'] for i in issues if i['severity'] == 'FAIL']
    warns = [i['what'] for i in issues if i['severity'] == 'WARNING']
    if fails:
        result = 'FAIL'
    elif checked == 0 or nc:
        result = 'NOT CHECKED'
    elif warns:
        result = 'WARNING'
    else:
        result = 'PASS'
    report['verify'] = {'result': result, 'checked': checked, 'types_expected': types_expected,
                        'connectors_checked': conn_checked, 'connectors_expected': conn_expected,
                        'issues': issues, 'not_checked': nc, 'never_checked': NEVER_CHECKED,
                        'fails': fails, 'warns': warns}
    return report['verify']


def summary_data(summary):
    """The result as plain data for the result window and the short text: counts and one entry per item,
    critical differences first, then not-checked items, then review items."""
    res = summary.get('result', 'NOT CHECKED')
    if res not in WORDING:
        res = 'NOT CHECKED'
    tc = te = cc = ce = 0
    items = []
    multi = len(summary.get('families', {})) > 1
    for name, r in summary.get('families', {}).items():
        v = r.get('verify', {})
        tc += v.get('checked', 0); te += v.get('types_expected', 0)
        cc += v.get('connectors_checked', 0); ce += v.get('connectors_expected', 0)
        for i in v.get('issues', []):
            items.append({'severity': i['severity'], 'family': name, 'what': i['what'], 'action': i.get('action') or '',
                          'order': 0 if i['severity'] == 'FAIL' else 2})
        for m in v.get('not_checked', []):
            items.append({'severity': 'NOT CHECKED', 'family': name, 'what': m, 'action': '', 'order': 1})
    items.sort(key=lambda t: t['order'])
    return {'name': summary.get('root'), 'source': summary.get('source_revit'), 'target': summary.get('target_revit'),
            'result': res, 'wording': WORDING[res], 'multi': multi,
            'types': (tc, te), 'connectors': (cc, ce),
            'critical': len([i for i in items if i['order'] == 0]), 'review': len([i for i in items if i['order'] == 2]),
            'not_checked': len([i for i in items if i['order'] == 1]),
            'items': items, 'never_checked': list(NEVER_CHECKED),
            'master': summary.get('master'), 'report_path': summary.get('report_path')}


def summary_lines(summary, max_items=8):
    """The short, plain-English result for the user. Details stay in RFD_report.txt."""
    d = summary_data(summary)
    L = ['%s  (Revit %s -> %s)' % (d['name'], d['source'], d['target']), '', '%s - %s' % (d['result'], d['wording']), '']
    L.append('Family types tested: %d of %d' % d['types'])
    L.append('Connectors verified: %d of %d' % d['connectors'])
    L.append('Critical differences: %d    Review items: %d    Not checked: %d' % (d['critical'], d['review'], d['not_checked']))
    L.append('')
    for i in d['items'][:max_items]:
        L.append('[%s] %s: %s' % (i['severity'], i['family'], i['what']))
        if i['action']:
            L.append('   What to do: %s' % i['action'])
    if len(d['items']) > max_items:
        L.append('... and %d more (see the full report).' % (len(d['items']) - max_items))
    L.append('')
    L.append('Never checked by this version: ' + '; '.join(NEVER_CHECKED) + '.')
    return L
