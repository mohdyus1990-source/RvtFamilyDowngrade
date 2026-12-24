# RvtFamilyDowngrade - rebuild one family in the OLDER Revit (2023-2024) from its exported JSON.
import os, math, tempfile, uuid
import Autodesk.Revit.DB as DB
from System.Collections.Generic import List
from Autodesk.Revit.DB import *
from Autodesk.Revit.DB.Plumbing import PipeSystemType
from Autodesk.Revit.DB.Mechanical import DuctSystemType
from Autodesk.Revit.DB.Electrical import ElectricalSystemType
from Autodesk.Revit.DB.Structure import StructuralType
from .common import eid, X, mk_curve, curve_arr, curve_arr_arr
from .common import ensure_db_names as _edn
_edn(globals(), __file__)

SKIP_INST = ('Offset from Host', 'Elevation from Level', 'Offset', 'Elevation', 'Host', 'Level')


def _base(type_id):
    return type_id.rsplit('-', 1)[0]


def find_spec(type_id):
    b = _base(type_id)
    for s in SpecUtils.GetAllSpecs():
        if _base(s.TypeId) == b:
            return s
    for s in [SpecTypeId.Boolean.YesNo, SpecTypeId.Int.Integer, SpecTypeId.String.Text, SpecTypeId.Reference.Material]:
        if _base(s.TypeId) == b:
            return s
    return ForgeTypeId(type_id)


def find_group(type_id):
    b = _base(type_id or '')
    if not b:
        return ForgeTypeId('')
    for g in ParameterUtils.GetAllBuiltInGroups():
        if _base(g.TypeId) == b:
            return g
    return GroupTypeId.General


def find_unit(type_id):
    b = _base(type_id)
    for u in UnitUtils.GetAllUnits():
        if _base(u.TypeId) == b:
            return u
    return None


def _loop_bbox(loop):
    xs = []; ys = []; zs = []
    for c in loop:
        for k in ('p0', 'p1', 'center'):
            if k in c:
                xs.append(c[k][0]); ys.append(c[k][1]); zs.append(c[k][2])
        for p in c.get('pts', []):
            xs.append(p[0]); ys.append(p[1]); zs.append(p[2])
    if not xs:
        return None
    return (min(xs), min(ys), min(zs), max(xs), max(ys), max(zs))


def _inside(a, b, tol=1e-9):
    return all(a[i] >= b[i] - tol for i in range(3)) and all(a[i + 3] <= b[i + 3] + tol for i in range(3))


def _loop_groups(loops):
    """Outer loops, each with the loops whose box lies inside it (holes)."""
    boxes = [_loop_bbox(lp) for lp in loops]
    outer = []
    for i, bi in enumerate(boxes):
        if bi is None:
            continue
        host = False
        for j, bj in enumerate(boxes):
            if i != j and bj is not None and _inside(bi, bj) and not _inside(bj, bi):
                host = True
        if not host:
            outer.append(i)
    groups = []
    for i in outer:
        g = [loops[i]]
        for j, bj in enumerate(boxes):
            if j != i and j not in outer and bj is not None and _inside(bj, boxes[i]):
                g.append(loops[j])
        groups.append(g)
    return groups


def size_formula_matches(src, formula, times_two):
    """True when `formula` is exactly the parameter `src` times two (or divided by two). The name is matched
    as written - spaces and case count - so "Nominal Radius" never matches a formula on "NominalRadius"."""
    import re
    nm = r'(?:\[%s\]|%s)' % (re.escape(src), re.escape(src))
    if times_two:
        pats = [r'^\s*%s\s*\*\s*2\s*$' % nm, r'^\s*2\s*\*\s*%s\s*$' % nm]
    else:
        pats = [r'^\s*%s\s*/\s*2\s*$' % nm]
    return any(re.match(q, formula or '') for q in pats)


_OPS = set('+-*/^=<>(),[]"')


def _bare_ok(name):
    """Can this parameter name stand in a formula without brackets? Not when it contains an operator or is
    only a number: Revit itself writes such a name in square brackets."""
    if not name or any(ch in _OPS for ch in name):
        return False
    try:
        float(name)
        return False
    except ValueError:
        return True


def formula_tokens(f, names):
    """Split a formula into (kind, text, parameter name or None). The one reading used for both finding what
    a formula depends on and renaming. kind: 'quote' (text in double quotes: a value or a lookup column),
    'bracket' ([Name], always a parameter reference), 'number' (a literal with any unit after it), 'name'
    (a parameter written without brackets) and 'other'.
    - A name in brackets is matched exactly.
    - Without brackets only names made of letters, digits, spaces and the like are matched, longest first and
      as whole words. A name containing an operator, or that is only a number, never matches without brackets.
    - A number is a literal, and the word straight after it is its unit ("0 V", "10 mm"), not a parameter.
    - A double quote straight after a digit is an inch mark, not the start of quoted text."""
    names = sorted([n for n in names if _bare_ok(n)], key=lambda n: -len(n))
    wordch = lambda ch: ch.isalnum() or ch == '_'
    out = []
    i = 0
    L = len(f)
    while i < L:
        ch = f[i]
        if ch == '"':
            if i > 0 and f[i - 1].isdigit():
                out.append(('other', ch, None)); i += 1         # inches
                continue
            j = f.find('"', i + 1)
            j = L - 1 if j < 0 else j
            out.append(('quote', f[i:j + 1], None)); i = j + 1
            continue
        if ch == '[':
            j = f.find(']', i + 1)
            if j > 0:
                out.append(('bracket', f[i:j + 1], f[i + 1:j])); i = j + 1
                continue
        boundary = i == 0 or not wordch(f[i - 1])
        if boundary and (ch.isdigit() or (ch == '.' and i + 1 < L and f[i + 1].isdigit())):
            # a parameter name may start with a digit ("2nd Width"): a known name wins over a number
            hit = None
            for n in names:
                if f.startswith(n, i) and (i + len(n) == L or not wordch(f[i + len(n)])):
                    hit = n
                    break
            if hit is not None:
                out.append(('name', hit, hit)); i += len(hit)
                continue
            j = i
            while j < L and (f[j].isdigit() or f[j] == '.'):
                j += 1
            k = j
            while k < L and f[k] == ' ':
                k += 1
            m = k
            while m < L and (f[m].isalpha() or f[m] in "'\u00b0%\u00b2\u00b3"):
                m += 1
            # the unit: a word straight after the number - unless that word starts a longer known name
            unit_end = j
            if m > k:
                word_is_name = False
                for n in names:
                    if f.startswith(n, k) and (k + len(n) == L or not wordch(f[k + len(n)])) and len(n) > m - k:
                        word_is_name = True
                if not word_is_name:
                    unit_end = m
            out.append(('number', f[i:unit_end], None)); i = unit_end
            continue
        if boundary:
            hit = None
            for n in names:
                if f.startswith(n, i) and (i + len(n) == L or not wordch(f[i + len(n)])):
                    hit = n
                    break
            if hit is not None:
                out.append(('name', hit, hit)); i += len(hit)
                continue
        out.append(('other', ch, None)); i += 1
    return out


class Builder(object):
    PROBE_CONNECTOR = True

    def __init__(self, app, data, template, doc=None, generic_template=False):
        self.app = app
        self.D = data
        self.doc = doc if doc is not None else app.NewFamilyDocument(template)
        self.fm = self.doc.FamilyManager
        self.generic_template = generic_template
        self.rp_map = {}
        self.rl_map = {}
        self.form_map = {}
        self.form_data = {}
        self.extra_forms = {}
        self.free_map = {}
        self.inst_map = {}
        self.formulas = []
        self.report = {'family': data.get('family_name'), 'template': template, 'forms_ok': 0, 'forms_total': len(data['forms']),
                       'forms_fail': [], 'params_added': 0, 'formulas_fail': [], 'nested_ok': 0,
                       'nested_total': len(data['nested_instances']), 'connectors_ok': 0,
                       'connectors_total': len(data['connectors']), 'warnings': [], 'limits': [],
                       # critical losses, each one makes the check FAIL (never hidden in 'warnings')
                       'params_fail': [], 'assoc_fail': [], 'nested_fail': [], 'nested_type_subst': [],
                       'connectors_fail': [], 'values_fail': [], 'combos_fail': [], 'combos_ok': 0,
                       'combos_total': len(data.get('combinations') or []), 'param_rename': {}}

    def warn(self, m):
        self.report['warnings'].append(m)

    # ---------- views ----------
    def views(self):
        out = []
        for v in FilteredElementCollector(self.doc).OfClass(View):
            if not v.IsTemplate and v.ViewType in (ViewType.FloorPlan, ViewType.Elevation, ViewType.CeilingPlan, ViewType.Section):
                out.append(v)
        return out

    def plan(self):
        for v in self.views():
            if v.ViewType == ViewType.FloorPlan:
                return v
        return None

    def elev_for_dir(self, direction):
        for v in self.views():
            if v.ViewType == ViewType.Elevation and abs(abs(v.ViewDirection.DotProduct(direction)) - 1.0) < 1e-6:
                return v
        return None

    # ---------- family setup ----------
    def setup_family(self):
        doc = self.doc
        fam = doc.OwnerFamily
        try:
            if fam.FamilyCategory is None or fam.FamilyCategory.BuiltInCategory.ToString() != self.D['category_bic']:
                fam.FamilyCategory = Category.GetCategory(doc, getattr(BuiltInCategory, self.D['category_bic']))
        except Exception as ex:
            self.warn('category %s: %s' % (self.D.get('category'), ex))
        for k, v in self.D['family_flags'].items():
            try:
                p = fam.get_Parameter(getattr(BuiltInParameter, k))
                if p and not p.IsReadOnly and p.AsInteger() != v:
                    p.Set(v)
            except Exception as ex:
                self.warn('flag %s: %s' % (k, ex))
        u = find_unit(self.D['length_unit'])
        if u is not None:
            try:
                units = doc.GetUnits()
                units.SetFormatOptions(SpecTypeId.Length, FormatOptions(u))
                doc.SetUnits(units)
            except Exception as ex:
                self.warn('units: %s' % ex)

    # ---------- parameters & types ----------
    def _add_shared(self, pd):
        # One small shared-parameter file per GUID: the same name can come with different GUIDs
        # (manufacturer families often do), and one file cannot hold the same name twice.
        app = self.app
        old = app.SharedParametersFilename
        folder = os.path.join(tempfile.gettempdir(), 'rfd_shared_params')
        if not os.path.isdir(folder):
            os.makedirs(folder)
        tmp = os.path.join(folder, '%s.txt' % pd['guid'])
        open(tmp, 'w').close()
        app.SharedParametersFilename = tmp
        try:
            df = app.OpenSharedParameterFile()
            grp = df.Groups.Create('RFD')
            from System import Guid
            opt = ExternalDefinitionCreationOptions(pd['name'], find_spec(pd['spec']))
            opt.GUID = Guid(pd['guid'])
            ed = grp.Definitions.Create(opt)
            return self.fm.AddParameter(ed, find_group(pd['group']), pd['instance'])
        finally:
            try:
                app.SharedParametersFilename = old or ''
            except Exception:
                pass

    def _set_value(self, fp, v):
        fm = self.fm
        if v is None or fp.IsDeterminedByFormula:
            return
        if isinstance(v, dict):
            nm = v.get('elem')
            if not nm:
                return
            mid = None
            for m in FilteredElementCollector(self.doc).OfClass(Material):
                if m.Name == nm:
                    mid = m.Id
            if mid is None and v.get('class') == 'Material':
                mid = Material.Create(self.doc, nm)
            if mid is not None:
                fm.Set(fp, mid)
            return
        if fp.StorageType == StorageType.String:
            if v:
                fm.Set(fp, v)
        elif fp.StorageType == StorageType.Integer:
            fm.Set(fp, int(v))
        elif fp.StorageType == StorageType.Double:
            fm.Set(fp, float(v))

    def build_params(self):
        fm = self.fm
        fam_name = self.D.get('family_name') or 'Type 1'
        tnames = []
        for n in self.D['types']:
            tnames.append(n if n.strip() else fam_name)
        if not tnames:
            tnames = [fam_name]
        self.type_rename = {}
        for i in range(len(self.D['types'])):
            self.type_rename[self.D['types'][i]] = tnames[i]
        have = {}
        for t in fm.Types:
            have[t.Name] = t
        for n in tnames:
            if n not in have:
                have[n] = fm.NewType(n)
        existing = {}
        by_bip = {}
        for p in fm.Parameters:
            existing[p.Definition.Name] = p
            try:
                bip = str(p.Definition.BuiltInParameter)
                if bip != 'INVALID':
                    by_bip[bip] = p
            except Exception:
                pass
        plist = []
        self.param_by_src = {}
        self.src_param_names = set(pd['name'] for pd in self.D['parameters'])
        for pd in self.D['parameters']:
            fp = existing.get(pd['name'])
            if pd['builtin']:
                # built-in parameters are matched by their internal id: Revit renames them between versions
                if pd.get('bip') and pd['bip'] != 'INVALID':
                    fp = by_bip.get(pd['bip'])
                    if fp is not None and fp.Definition.Name != pd['name']:
                        self.report['param_rename'][pd['name']] = fp.Definition.Name
                elif fp is not None and str(fp.Definition.BuiltInParameter) == 'INVALID':
                    fp = None
            elif fp is not None and str(fp.Definition.BuiltInParameter) != 'INVALID':
                # the older template has a built-in parameter with this name: the family's own parameter
                # cannot share the name, so it is created as "<name> (family)" (a shared one keeps its GUID)
                fp = None
                alt = pd['name'] + ' (family)'
                try:
                    q = dict(pd); q['name'] = alt
                    if pd['shared'] and pd.get('guid'):
                        fp = self._add_shared(q)
                    else:
                        fp = fm.AddParameter(alt, find_group(pd['group']), find_spec(pd['spec']), pd['instance'])
                    self.report['params_added'] += 1
                    self.report['param_rename'][pd['name']] = alt
                    self.report['limits'].append('parameter "%s" is named "%s": Revit %s already has a built-in parameter '
                                                 'called "%s"' % (pd['name'], alt, self.app.VersionNumber, pd['name']))
                except Exception as ex:
                    self.report['params_fail'].append('%s: %s' % (pd['name'], str(ex).split('\n')[0]))
                    continue
                if pd['formula']:
                    self.formulas.append((fp, pd['formula']))
                plist.append((fp, pd))
                self.param_by_src[pd['name']] = fp
                continue
            if fp is not None and pd['builtin'] and fp.IsInstance != pd['instance']:
                try:
                    if pd['instance']:
                        fm.MakeInstance(fp)
                    else:
                        fm.MakeType(fp)
                except Exception as ex:
                    self.warn('built-in parameter %s could not be made %s' % (pd['name'], 'instance' if pd['instance'] else 'type'))
            if fp is None:
                if pd['builtin']:
                    continue
                try:
                    if pd['shared'] and pd.get('guid'):
                        fp = self._add_shared(pd)
                    else:
                        fp = fm.AddParameter(pd['name'], find_group(pd['group']), find_spec(pd['spec']), pd['instance'])
                    self.report['params_added'] += 1
                except Exception as ex:
                    self.report['params_fail'].append('%s: %s' % (pd['name'], str(ex).split('\n')[0]))
                    continue
            if pd['formula']:
                self.formulas.append((fp, pd['formula']))
            plist.append((fp, pd))
            self.param_by_src[pd['name']] = fp
        for i in range(len(self.D['types'])):
            src = self.D['types'][i]
            fm.CurrentType = have[tnames[i]]
            for fp, pd in plist:
                if pd['formula']:
                    continue
                try:
                    self._set_value(fp, pd['values'].get(src))
                except Exception as ex:
                    self.report['values_fail'].append('%s / %s: %s' % (tnames[i], pd['name'], str(ex).split('\n')[0]))
        cur = self.D.get('current_type')
        if cur is not None and cur in self.D['types']:
            fm.CurrentType = have[tnames[self.D['types'].index(cur)]]
        self.type_map = have

    def param(self, name):
        """The rebuilt parameter that stands for the original's parameter `name`. A parameter that had to be
        renamed here ("Voltage" -> "Voltage (family)") is found by its original name; a built-in of the older
        template that only shares the name is never returned in its place."""
        if name is None:
            return None
        if name in getattr(self, 'src_param_names', ()):
            return self.param_by_src.get(name)
        return self.fm.get_Parameter(name)

    def _formula_for_here(self, f):
        """Rewrite parameter names in a formula to the names used in the rebuilt family. Uses the same reading
        of the formula as formula_refs (formula_tokens), so what is renamed is exactly what is depended on."""
        ren = self.report.get('param_rename') or {}
        if not ren:
            return f, []
        out = []; used = []
        for kind, text, name in formula_tokens(f, self.src_param_names):
            if name is None or name not in ren:
                out.append(text)
                continue
            new = ren[name]
            used.append(name)
            if kind == 'bracket' or not _bare_ok(new):
                new = '[%s]' % new
            out.append(new)
        return ''.join(out), used

    def formula_refs(self, f):
        """Names of the original's parameters that a formula refers to."""
        out = set()
        for kind, text, name in formula_tokens(f, getattr(self, 'src_param_names', ())):
            if name is not None:
                out.add(name)
        return out

    def formula_doubts(self, f):
        """Places where a formula could be read two ways: text that spells a parameter name containing an
        operator ("Gross-Net") without brackets. Revit writes such a name in brackets, so the text is read as
        an expression; it is reported so a wrong order of formulas is not silent."""
        names = [n for n in getattr(self, 'src_param_names', ()) if any(ch in _OPS for ch in n)]
        out = []
        # text outside quotes, brackets and numbers; a name counts only as a whole word
        plain = ''.join(t if k not in ('quote', 'bracket', 'number') else '\x00' for k, t, n in formula_tokens(f, ()))
        wordch = lambda ch: ch.isalnum() or ch == '_'
        for n in names:
            i = plain.find(n)
            while i >= 0:
                before = i == 0 or not wordch(plain[i - 1])
                after = i + len(n) == len(plain) or not wordch(plain[i + len(n)])
                if before and after:
                    out.append(n)
                    break
                i = plain.find(n, i + 1)
        return out

    def formulas_in_order(self):
        """Formulas sorted so that a formula comes after the formulas it reads. Revit works a formula out when
        it is set and does not go back to one set earlier, so "Radius = Diameter / 2" set before the formula
        of Diameter stays at zero."""
        src_of = {}
        for nm, fp in getattr(self, 'param_by_src', {}).items():
            try:
                src_of[fp.Id] = nm
            except Exception:
                pass
        items = []
        for fp, f in self.formulas:
            try:
                nm = src_of.get(fp.Id) or fp.Definition.Name
            except Exception:
                nm = None
            items.append((nm, fp, f, self.formula_refs(f)))
        have = set(nm for nm, fp, f, refs in items)
        done = set(); out = []
        left = list(items)
        while left:
            ready = [t for t in left if not ((t[3] & have) - done - set([t[0]]))]
            if not ready:
                # Revit does not allow formulas that depend on each other in a circle, so this means the
                # formulas were read wrongly. Keep the original order for the rest and say so.
                self.report.setdefault('formula_doubts', []).append(
                    'the order of %d formula(s) could not be worked out (%s)' % (len(left), ', '.join(sorted(str(t[0]) for t in left))))
                ready = list(left)
            for t in ready:
                out.append((t[1], t[2])); done.add(t[0]); left.remove(t)
        for nm, fp, f, refs in items:
            for n in self.formula_doubts(f):
                self.report.setdefault('formula_doubts', []).append(
                    'formula of "%s" contains the text "%s", which is also the name of a parameter; it was read as an expression' % (nm, n))
        return out

    def set_formulas(self):
        from . import txn
        for fp, f0 in self.formulas_in_order():
            f, used = self._formula_for_here(f0)
            for a in used:
                self.report['limits'].append('formula of "%s" uses "%s", named "%s" here'
                                             % (fp.Definition.Name, a, self.report['param_rename'][a]))
            def fn(fp=fp, f=f):
                self.fm.SetFormula(fp, f)
                return True
            res, err = txn.run(self.doc, 'RFD formula', fn)
            if err:
                self.report['formulas_fail'].append('%s = %s (%s)' % (fp.Definition.Name, f, err))

    def import_size_tables(self, pkg_dir):
        if not self.D.get('size_tables'):
            return
        doc = self.doc
        try:
            FamilySizeTableManager.CreateFamilySizeTableManager(doc, doc.OwnerFamily.Id)
            mgr = FamilySizeTableManager.GetFamilySizeTableManager(doc, doc.OwnerFamily.Id)
            for st in self.D['size_tables']:
                # ImportSizeTable names the table after the file, so copy to <table name>.csv first
                src = os.path.join(pkg_dir, 'size_tables', st['file'])
                tmpdir = os.path.join(tempfile.gettempdir(), 'rfd_' + uuid.uuid4().hex)
                os.makedirs(tmpdir)
                dst = os.path.join(tmpdir, st['name'] + '.csv')
                with open(src, 'rb') as a, open(dst, 'wb') as b:
                    b.write(a.read())
                if not mgr.ImportSizeTable(doc, dst, FamilySizeTableErrorInfo()):
                    self.warn('size table %s not imported' % st['name'])
        except Exception as ex:
            self.warn('size tables: %s' % ex)

    # ---------- reference planes / lines ----------
    def build_ref_planes(self, create=True, only=None):
        # Two passes: create=False maps template planes only (before forms are sketched, so sketches can't
        # pick up automatic ties to planes that later move); create=True adds the family's own planes.
        doc = self.doc
        have = list(FilteredElementCollector(doc).OfClass(ReferencePlane))
        if not hasattr(self, 'template_ids'):
            self.template_ids = set()
            for rp in have:
                self.template_ids.add(eid(rp.Id))
            for lv in FilteredElementCollector(doc).OfClass(Level):
                self.template_ids.add(eid(lv.Id))
        plan = self.plan()
        for rd in self.D['ref_planes']:
            if rd['id'] in self.rp_map:
                continue
            if only is not None and rd['id'] not in only:
                continue
            n = X(rd['normal']); b = X(rd['bubble'])
            match = None
            for rp in have:
                if rp in self.rp_map.values():
                    continue
                if abs(abs(rp.Normal.DotProduct(n)) - 1) < 1e-6 and abs((rp.BubbleEnd - b).DotProduct(n)) < 1e-6:
                    if rp.Name == rd['name'] or rd['name'] == 'Reference Plane':
                        match = rp
                        break
            if match is None and not create:
                continue
            if match is None:
                d = X(rd['direction'])
                third = b + n.CrossProduct(d)
                cand_views = []
                if abs(n.Z) > 0.99:
                    ev = self.elev_for_dir(d)
                    if ev:
                        cand_views.append(ev)
                cand_views.append(plan)
                for v in self.views():
                    if v not in cand_views:
                        cand_views.append(v)
                last = None
                for v in cand_views:
                    st = DB.SubTransaction(doc); st.Start()
                    try:
                        match = doc.FamilyCreate.NewReferencePlane2(b, X(rd['free']), third, v)
                        st.Commit()
                        break
                    except Exception as ex:
                        st.RollBack(); last = ex; match = None
                if match is None:
                    self.warn('ref plane %s: %s' % (rd['name'], last))
                    continue
                if rd['name'] and rd['name'] != 'Reference Plane':
                    try:
                        match.Name = rd['name']
                    except Exception:
                        pass
                have.append(match)
            try:
                p = match.get_Parameter(BuiltInParameter.ELEM_REFERENCE_NAME)
                if p and rd['is_reference'] is not None and not p.IsReadOnly:
                    p.Set(rd['is_reference'])
                if rd.get('defines_origin') == 1:
                    q = match.get_Parameter(BuiltInParameter.DATUM_PLANE_DEFINES_ORIGIN)
                    if q and not q.IsReadOnly:
                        q.Set(1)
                if rd.get('pinned') and not match.Pinned:
                    match.Pinned = True
            except Exception:
                pass
            self.rp_map[rd['id']] = match

    def raw_plane(self, pd):
        return SketchPlane.Create(self.doc, Plane.CreateByOriginAndBasis(X(pd['origin']), X(pd['xvec']), X(pd['yvec'])))

    def sketch_plane(self, pd, raw=False):
        n = X(pd['normal']); o = X(pd['origin'])
        if raw or pd.get('name') in ('<not associated>', None):
            return self.raw_plane(pd)
        for rp in self.rp_map.values():
            if rp.Normal.DotProduct(n) > 1 - 1e-6 and abs((rp.BubbleEnd - o).DotProduct(n)) < 1e-6:
                try:
                    return SketchPlane.Create(self.doc, rp.Id)
                except Exception:
                    pass
        return self.raw_plane(pd)

    def plane_for_line(self, c):
        p0 = c.GetEndPoint(0)
        d = (c.GetEndPoint(1) - p0).Normalize()
        n = XYZ.BasisZ if abs(d.Z) < 0.99 else XYZ.BasisX
        n = (n - d.Multiply(n.DotProduct(d))).Normalize()
        return SketchPlane.Create(self.doc, Plane.CreateByNormalAndOrigin(n, p0))

    def late_planes(self):
        """Unnamed reference planes of the family that a parameter moves (a labelled dimension ends on
        them), plus planes locked onto those. They are made after every other lock exists: made earlier,
        Revit ties the still-unlocked sketches and reference lines to them (automatic sketch dimensions),
        and the plane then cannot move without breaking the locks added later."""
        if hasattr(self, 'late_ids'):
            return self.late_ids
        cand = set()
        for rd in self.D['ref_planes']:
            if rd['id'] not in self.rp_map and rd.get('name') in (None, '', 'Reference Plane'):
                cand.add(rd['id'])
        for nd in self.D.get('nested_instances', []):
            cand.discard(nd.get('host_id'))
        late = set()
        dims = self.D.get('dimensions', [])
        for d in dims:
            if d.get('label'):
                for r in d['refs']:
                    if r.get('t') == 'rp' and r.get('elem_id') in cand:
                        late.add(r['elem_id'])
        grew = True
        while grew:
            grew = False
            for d in dims:
                if d.get('label') or not d.get('locked') or len(d['refs']) != 2:
                    continue
                ids = [r.get('elem_id') for r in d['refs'] if r.get('t') == 'rp']
                if len(ids) == 2 and (ids[0] in late) != (ids[1] in late):
                    other = ids[1] if ids[0] in late else ids[0]
                    if other in cand:
                        late.add(other); grew = True
        self.late_ids = late
        return late

    def build_refs_in_order(self):
        """The family's own reference planes and reference lines, in the order they were first made
        (element id). Revit ties each new line to the nearest references that exist at that moment
        (automatic sketch dimensions); a plane that was added later in the original must also be added
        later here, or lines get tied to it and it cannot move without breaking the locks."""
        items = []
        for rd in self.D['ref_planes']:
            if rd['id'] not in self.rp_map and rd['id'] not in self.late_planes():
                items.append((rd['id'], 'rp'))
        for rl in self.D.get('ref_lines', []):
            items.append((rl['id'], 'rl'))
        items.sort()
        for i, kind in items:
            if kind == 'rp':
                self.build_ref_planes(create=True, only=set([i]))
            else:
                self.build_ref_lines(only=set([i]))
            self.doc.Regenerate()

    def build_ref_lines(self, only=None):
        for rl in self.D.get('ref_lines', []):
            if only is not None and rl['id'] not in only:
                continue
            st = DB.SubTransaction(self.doc); st.Start()
            try:
                c = mk_curve(rl['curve'])
                sp = self.raw_plane(rl['plane']) if rl.get('plane') else self.plane_for_line(c)
                mc = self.doc.FamilyCreate.NewModelCurve(c, sp)
                mc.ChangeToReferenceLine()
                self.associate(mc, rl['assoc'])
                st.Commit()
                self.rl_map[rl['id']] = mc
            except Exception as ex:
                st.RollBack()
                self.warn('reference line %s: %s' % (rl['id'], ex))

    def build_free_curves(self):
        styles = {}
        for gs in FilteredElementCollector(self.doc).OfClass(GraphicsStyle):
            styles[gs.Name] = gs
        # The element that is the picked path of a sweep is rebuilt as that sweep's path sketch. Rebuilding
        # it as a model line too would put a second, unconstrained line at the same place.
        path_ids = set()
        for fd in self.D.get('forms', []):
            path_ids.update(fd.get('path_src') or [])
        for fc in self.D.get('free_curves', []):
            if (fc.get('line_style') or '').startswith('<'):
                continue
            if fc.get('id') in path_ids:
                continue
            st = DB.SubTransaction(self.doc); st.Start()
            try:
                c = mk_curve(fc['curve'])
                sp = self.raw_plane(fc['plane']) if fc.get('plane') else self.plane_for_line(c)
                if fc['class'] == 'SymbolicCurve':
                    el = self.doc.FamilyCreate.NewSymbolicCurve(c, sp)
                else:
                    el = self.doc.FamilyCreate.NewModelCurve(c, sp)
                gs = styles.get(fc.get('line_style'))
                if gs is not None:
                    try:
                        el.LineStyle = gs
                    except Exception:
                        pass
                self.associate(el, fc['assoc'])
                st.Commit()
                self.free_map[fc['id']] = el
            except Exception as ex:
                st.RollBack()
                self.warn('line %s: %s' % (fc['id'], ex))

    # ---------- forms ----------
    def make_profile(self, sk, pt, mode):
        pp = sk['plane']
        if mode == 'world':
            return self.app.Create.NewCurveLoopsProfile(curve_arr_arr(sk['loops']))
        t = Transform.Identity
        xv = X(pp['xvec']); yv = X(pp['yvec'])
        if mode == 'local_swap':
            xv, yv = yv, xv
        t.BasisX = xv; t.BasisY = yv; t.BasisZ = xv.CrossProduct(yv); t.Origin = pt
        inv = t.Inverse
        caa = CurveArrArray()
        for lp in sk['loops']:
            ca = CurveArray()
            for cd in lp:
                ca.Append(mk_curve(cd).CreateTransformed(inv))
            caa.Append(ca)
        return self.app.Create.NewCurveLoopsProfile(caa)

    def volume(self, el):
        ge = el.get_Geometry(Options())
        v = 0.0
        if ge is None:
            return 0.0
        for g in ge:
            if isinstance(g, Solid):
                v += g.Volume
        return v

    def associate(self, el, assoc):
        for a in assoc:
            fp = self.param(a['family_param'])
            ep = None
            if a.get('bip') and a['bip'] != 'INVALID':
                try:
                    ep = el.get_Parameter(getattr(BuiltInParameter, a['bip']))
                except Exception:
                    ep = None
            if ep is None:
                ep = el.LookupParameter(a['elem_param'])
            if fp is None or ep is None:
                self.report['assoc_fail'].append('%s -> %s: parameter missing' % (a['elem_param'], a['family_param']))
                continue
            try:
                self.fm.AssociateElementParameterToFamilyParameter(ep, fp)
            except Exception as ex:
                if self._link_other_size(el, a, fp):
                    continue
                self.report['assoc_fail'].append('%s -> %s: %s' % (a['elem_param'], a['family_param'], str(ex).split('\n')[0]))

    def _link_other_size(self, el, a, fp):
        """Some Revit versions show a pipe connector by Diameter, others by Radius. When the original link
        (e.g. Radius -> Nominal Radius) is refused, link the other one to a parameter that is twice / half of it."""
        pairs = {'CONNECTOR_RADIUS': ('CONNECTOR_DIAMETER', '%s * 2', ' Diameter'),
                 'CONNECTOR_DIAMETER': ('CONNECTOR_RADIUS', '%s / 2', ' Radius')}
        if a.get('bip') not in pairs:
            return False
        other, form, suffix = pairs[a['bip']]
        ep = el.get_Parameter(getattr(BuiltInParameter, other))
        if ep is None or not self.fm.CanElementParameterBeAssociated(ep):
            return False
        src = a['family_param']
        here = fp.Definition.Name
        if not all(ch.isalnum() or ch in ' _' for ch in here):
            here = '[%s]' % here
        target = None
        # formulas are set at the end of the build, so match on the exported formulas
        for pd in self.D['parameters']:
            if size_formula_matches(src, pd.get('formula') or '', '* 2' in form) and bool(pd.get('instance')) == fp.IsInstance:
                target = self.param(pd['name'])
                if target is not None:
                    break
        if target is None:
            name = src.replace('Radius', 'Diameter') if suffix == ' Diameter' else src.replace('Diameter', 'Radius')
            if name == src or self.fm.get_Parameter(name) is not None:
                name = src + ' RFD' + suffix
            try:
                target = self.fm.AddParameter(name, fp.Definition.GetGroupTypeId(), fp.Definition.GetDataType(), fp.IsInstance)
                self.fm.SetFormula(target, form % here)
            except Exception:
                return False
        try:
            self.fm.AssociateElementParameterToFamilyParameter(ep, target)
        except Exception:
            return False
        self.report['limits'].append('connector %s linked through %s = %s (this Revit shows %s)' % (
            a['elem_param'], target.Definition.Name, form % here, ep.Definition.Name))
        return True

    def apply_common(self, el, fd):
        doc = self.doc
        if 'visibility' in fd:
            try:
                v = FamilyElementVisibility(FamilyElementVisibilityType.Model)
                vv = fd['visibility']
                v.IsShownInCoarse = vv['coarse']; v.IsShownInMedium = vv['medium']; v.IsShownInFine = vv['fine']
                v.IsShownInTopBottom = vv['top_bottom']; v.IsShownInFrontBack = vv['front_back']; v.IsShownInLeftRight = vv['left_right']
                el.SetVisibility(v)
            except Exception as ex:
                self.warn('visibility %s: %s' % (fd['id'], ex))
        if fd.get('subcategory'):
            try:
                cat = doc.OwnerFamily.FamilyCategory
                sub = None
                for sc in cat.SubCategories:
                    if sc.Name == fd['subcategory']:
                        sub = sc
                if sub is None:
                    sub = doc.Settings.Categories.NewSubcategory(cat, fd['subcategory'])
                el.Subcategory = sub
            except Exception as ex:
                self.warn('subcategory %s: %s' % (fd['subcategory'], ex))
        if fd.get('material'):
            try:
                mid = None
                for m in FilteredElementCollector(doc).OfClass(Material):
                    if m.Name == fd['material']:
                        mid = m.Id
                if mid is None:
                    mid = Material.Create(doc, fd['material'])
                el.get_Parameter(BuiltInParameter.MATERIAL_ID_PARAM).Set(mid)
            except Exception as ex:
                self.warn('material %s: %s' % (fd['material'], ex))
        if fd.get('visible') == 0:
            try:
                el.get_Parameter(BuiltInParameter.IS_VISIBLE_PARAM).Set(0)
            except Exception:
                pass
        self.associate(el, fd.get('assoc', []))

    def build_form(self, fd):
        fc = self.doc.FamilyCreate
        solid = fd.get('is_solid', True)
        k = fd['kind']
        if k == 'Extrusion':
            sk = fd['sketch']
            sp = self.sketch_plane(sk['plane'])
            # a very thin end value is refused as the initial depth: start with 1 ft, then set the offsets
            depth = fd['end'] if abs(fd['end']) > 0.01 else 1.0
            try:
                st = DB.SubTransaction(self.doc); st.Start()
                el = fc.NewExtrusion(solid, curve_arr_arr(sk['loops']), sp, depth)
                self.doc.Regenerate()
                st.Commit()
                els = [el]
            except Exception:
                if st.HasStarted() and not st.HasEnded():
                    st.RollBack()
                # side-by-side profiles that almost touch can fail in the older Revit as one sketch:
                # build each outer loop (with the loops inside it) as its own extrusion
                groups = _loop_groups(sk['loops'])
                if len(groups) < 2:
                    raise
                els = []
                for g in groups:
                    els.append(fc.NewExtrusion(solid, curve_arr_arr(g), sp, depth))
                self.extra_forms.setdefault(fd['id'], []).extend(els[1:])
                self.report['limits'].append('extrusion %s: %d side-by-side profiles built as %d extrusions'
                                             % (fd['id'], len(groups), len(groups)))
            for el in els:
                for a, b2 in (('StartOffset', 'EndOffset'), ('EndOffset', 'StartOffset')):
                    try:
                        setattr(el, a, fd['start'] if a == 'StartOffset' else fd['end'])
                        setattr(el, b2, fd['start'] if b2 == 'StartOffset' else fd['end'])
                        break
                    except Exception:
                        continue
            for el in els[1:]:
                self.apply_common(el, fd)
            return els[0]
        if k == 'Revolution':
            sk = fd['sketch']
            ax = mk_curve(fd['axis'])
            if not ax.IsBound:
                ax = Line.CreateBound(ax.Origin, ax.Origin + ax.Direction)
            return fc.NewRevolution(solid, curve_arr_arr(sk['loops']), self.sketch_plane(sk['plane']), ax,
                                    fd['start_angle'], fd['end_angle'])
        if k == 'Blend':
            return fc.NewBlend(solid, curve_arr(fd['top']['loops'][0]), curve_arr(fd['bottom']['loops'][0]),
                               self.sketch_plane(fd['bottom']['plane']))
        if k == 'Sweep':
            if 'profile_sketch' not in fd:
                raise Exception('sweep uses a profile family (%s) - not supported yet' % fd.get('profile_symbol'))
            if 'path_sketch' in fd:
                loops = fd['path_sketch']['loops']
                spds = [('ref', fd['path_sketch']['plane']), ('raw', fd['path_sketch']['plane'])]
            else:
                loops = fd['path_3d']
                spds = [('line', None)]
            curves = []
            for c in loops[0]:
                curves.append(mk_curve(c))
            pp = fd['profile_sketch']['plane']
            o = X(pp['origin']); nrm = X(pp['normal'])
            cands = []
            for i in range(len(curves)):
                c = curves[i]
                for loc, prm in [(ProfilePlaneLocation.Start, 0.0), (ProfilePlaneLocation.End, 1.0), (ProfilePlaneLocation.MidPoint, 0.5)]:
                    pt = c.Evaluate(prm, True)
                    tan = c.ComputeDerivatives(prm, True).BasisX.Normalize()
                    cands.append(((pt - o).GetLength() + abs(abs(tan.DotProduct(nrm)) - 1), i, loc, pt))
            cands.sort(key=lambda t: t[0])
            combos = []
            for sc, i, loc, pt in cands[:2]:
                for mode in ('local', 'local_swap', 'world'):
                    for spk, spd in spds:
                        combos.append((i, loc, pt, mode, spk, spd))

            def make(cb):
                i, loc, pt, mode, spk, spd = cb
                path = CurveArray()
                for cc in curves:
                    path.Append(cc)
                sp = self.plane_for_line(curves[0]) if spk == 'line' else self.sketch_plane(spd, raw=(spk == 'raw'))
                return fc.NewSweep(solid, path, sp, self.make_profile(fd['profile_sketch'], pt, mode), i, loc)
            best = None; last = None
            for cb in combos:
                st = DB.SubTransaction(self.doc); st.Start()
                try:
                    el = make(cb)
                    self.doc.Regenerate()
                    v = self.volume(el)
                    if best is None or v > best[0] * 1.0001:
                        best = (v, cb)
                except Exception as ex:
                    last = ex
                st.RollBack()
            if best is not None and best[0] > 1e-9:
                el = make(best[1])
                self.doc.Regenerate()
                return el
            raise Exception('sweep failed: %s' % last)
        if k == 'SweptBlend':
            if fd.get('PathSketch'):
                c = mk_curve(fd['PathSketch']['loops'][0][0])
                sp = self.sketch_plane(fd['PathSketch']['plane'])
            else:
                c = mk_curve(fd['selected_path'])
                sp = self.plane_for_line(c)
            ex = None
            for mode in ('local', 'local_swap', 'world'):
                st = DB.SubTransaction(self.doc); st.Start()
                try:
                    el = fc.NewSweptBlend(solid, c, sp, self.make_profile(fd['BottomSketch'], c.GetEndPoint(0), mode),
                                          self.make_profile(fd['TopSketch'], c.GetEndPoint(1), mode))
                    self.doc.Regenerate()
                    if self.volume(el) > 1e-9:
                        st.Commit()
                        return el
                    st.RollBack()
                except Exception as e2:
                    ex = e2
                    st.RollBack()
            if isinstance(c, Line):
                el = fc.NewBlend(solid, curve_arr(fd['TopSketch']['loops'][0]), curve_arr(fd['BottomSketch']['loops'][0]),
                                 self.sketch_plane(fd['BottomSketch']['plane']))
                self.warn('swept blend %s rebuilt as a blend' % fd['id'])
                return el
            raise Exception('swept blend failed: %s' % ex)
        raise Exception('unsupported form %s' % k)

    def build_combinations(self):
        """Join Geometry / Cut Geometry: without this a void is rebuilt but cuts nothing."""
        if self.D.get('combinations') is not None:
            self.report['combo_expected'] = []
        for cb in self.D.get('combinations') or []:
            st = DB.SubTransaction(self.doc); st.Start()
            try:
                arr = CombinableElementArray()
                n = 0
                split = 0
                for i in cb['members']:
                    els = [self.form_map.get(i)] + list(self.extra_forms.get(i, []))
                    split += len(els) - 1
                    for el in els:
                        if el is not None:
                            arr.Append(el); n += 1
                n -= split
                if n < len(cb['members']) or n < 2:
                    raise Exception('%d of %d members were rebuilt' % (n, len(cb['members'])))
                self.doc.CombineElements(arr)
                self.doc.Regenerate()
                st.Commit()
                self.report['combos_ok'] += 1
                ids = []
                for k in range(arr.Size):
                    ids.append(eid(arr.get_Item(k).Id))
                self.report.setdefault('combo_expected', []).append({'ids': sorted(ids), 'base': len(cb['members']),
                                                                    'src': sorted(cb['members'])})
            except Exception as ex:
                if st.HasStarted() and not st.HasEnded():
                    st.RollBack()
                self.report['combos_fail'].append('join/cut of forms %s: %s' % (cb['members'], str(ex).split('\n')[0]))

    def build_forms(self):
        for fd in self.D['forms']:
            st = DB.SubTransaction(self.doc); st.Start()
            try:
                el = self.build_form(fd)
                self.apply_common(el, fd)
                st.Commit()
                self.form_map[fd['id']] = el
                self.form_data[fd['id']] = fd
                self.report['forms_ok'] += 1
            except Exception as ex:
                st.RollBack()
                self.report['forms_fail'].append('%s %s: %s' % (fd['kind'], fd['id'], str(ex).split('\n')[0][:200]))

    # ---------- faces ----------
    def find_face(self, origin, normal, elements=None, tol=1e-4, near=0.0, hits=None):
        """The planar face at `origin` facing `normal`. With a list passed as `hits`, every face exactly there
        is collected in it (two solids can have a face at the same place) and the first is returned."""
        opt = Options(); opt.ComputeReferences = True
        best = None
        els = elements if elements is not None else list(self.form_map.values())
        geos = []
        seen = set()
        for el in els:
            if el is None:
                continue
            ge = el.get_Geometry(opt)
            has = False
            if ge is not None:
                for g in ge:
                    if isinstance(g, Solid) and g.Faces.Size:
                        has = True
            if has:
                geos.append(ge)
            else:
                # joined with others or cut by a void: the solid lives in the GeomCombination
                for gc in FilteredElementCollector(self.doc).OfClass(GeomCombination):
                    if eid(gc.Id) in seen:
                        continue
                    inside = False
                    for m in gc.AllMembers:
                        if m.Id == el.Id:
                            inside = True
                    if inside:
                        seen.add(eid(gc.Id))
                        geos.append(gc.get_Geometry(opt))
        for ge in geos:
            if ge is None:
                continue
            for g in ge:
                if not isinstance(g, Solid):
                    continue
                for f in g.Faces:
                    if not isinstance(f, PlanarFace) or f.FaceNormal.DotProduct(normal) < 0.999:
                        continue
                    off = abs((origin - f.Origin).DotProduct(f.FaceNormal))
                    ir = f.Project(origin - f.FaceNormal.Multiply((origin - f.Origin).DotProduct(f.FaceNormal)))
                    lat = ir.Distance if ir is not None else 1e3
                    if off < tol and lat < tol:
                        if hits is None:
                            return f
                        hits.append(f)
                        continue
                    if off < tol and (best is None or lat < best[0]):
                        best = (lat, f)
                    elif near and off + lat < near and (best is None or off + lat < best[0]):
                        best = (off + lat, f)
        if hits:
            return hits[0]
        return best[1] if best is not None else None

    # ---------- nested ----------
    def _sym(self, nd):
        fname = nd.get('variant_family') or nd['family']
        fam = None
        for f in FilteredElementCollector(self.doc).OfClass(Family):
            if f.Name == fname:
                fam = f
        if fam is None:
            return None
        sym = None
        first = None
        want = nd.get('type')
        alt = fname if not (want or '').strip() else want     # a blank type name is rebuilt under the family name
        for sid in fam.GetFamilySymbolIds():
            s = self.doc.GetElement(sid)
            if first is None:
                first = s
            if s.Name == want or s.Name == alt:
                sym = s
        if sym is None:
            # never swap in another type quietly: the instance would look right and be the wrong product
            sym = first
            if sym is None:
                return None
            self.report['nested_type_subst'].append('%s: type "%s" not found, "%s" used' % (fname, want, sym.Name))
        if not sym.IsActive:
            sym.Activate()
        return sym

    def _check(self, fi, bz, bx):
        self.doc.Regenerate()
        T = fi.GetTransform()
        return T.BasisZ.DotProduct(bz) > 0.999 and T.BasisX.DotProduct(bx) > 0.999

    def _place_on_ref(self, ref, o, bx, bz, sym):
        for rdir in (bx, bx.Negate()):
            st = DB.SubTransaction(self.doc); st.Start()
            try:
                fi = self.doc.FamilyCreate.NewFamilyInstance(ref, o, rdir, sym)
                if self._check(fi, bz, bx) and fi.get_BoundingBox(None) is not None:
                    st.Commit()
                    return fi
            except Exception:
                pass
            st.RollBack()
        return None

    def place_instance(self, nd, sym):
        doc = self.doc
        tr = nd['transform']
        o = X(tr['origin']); bx = X(tr['bx']); bz = X(tr['bz']); by = bz.CrossProduct(bx)
        hc = nd.get('host_class')
        fi = None
        if hc == 'ReferencePlane' and nd.get('host_id') in self.rp_map:
            fi = self._place_on_ref(self.rp_map[nd['host_id']].GetReference(), o, bx, bz, sym)
        elif hc == 'RefLine' and nd.get('host_id') in self.rl_map:
            # only the ':k:2' plane references of a reference line are safe; a failed placement on any other
            # reference empties the nested family's geometry in Revit 2024
            mc = self.rl_map[nd['host_id']]
            for k in (0, 1, 2, 3):
                ref = Reference.ParseFromStableRepresentation(doc, '%s:%d:2:SURFACE' % (mc.UniqueId, k))
                fi = self._place_on_ref(ref, XYZ(o.X, o.Y, mc.GeometryCurve.GetEndPoint(0).Z), bx, bz, sym)
                if fi is not None:
                    break
        elif nd.get('host_face_plane') and nd.get('host_id') in self.form_map:
            hp = nd['host_face_plane']
            f = self.find_face(X(hp['origin']), X(hp['normal']), [self.form_map[nd['host_id']]])
            if f is not None:
                fi = self._place_on_ref(f.Reference, o, bx, bz, sym)
        if fi is None and hc not in (None, 'Level'):
            self.warn('%s: original host (%s) not reproduced, placed free' % (nd['family'], hc))
        if fi is None:
            if abs(bz.Z - 1) < 1e-6:
                fi = doc.FamilyCreate.NewFamilyInstance(o, sym, StructuralType.NonStructural)
                ang = math.atan2(bx.Y, bx.X)
                if abs(ang) > 1e-9:
                    ElementTransformUtils.RotateElement(doc, fi.Id, Line.CreateBound(o, o + XYZ.BasisZ), ang)
            else:
                plan = self.plan()
                for a1, a2 in ((bx, by), (by, bx)):
                    st = DB.SubTransaction(doc); st.Start()
                    try:
                        rp = doc.FamilyCreate.NewReferencePlane2(o, o + a1, o + a2, plan)
                        rp.Name = 'RFD host %s' % nd['id']
                        rp.get_Parameter(BuiltInParameter.ELEM_REFERENCE_NAME).Set(14)
                        st.Commit()
                    except Exception:
                        st.RollBack()
                        continue
                    fi = self._place_on_ref(rp.GetReference(), o, bx, bz, sym)
                    if fi is not None:
                        break
                if fi is None:
                    raise Exception('tilted placement failed (family must be work-plane based)')
        for k, v in nd['inst_values'].items():
            if k in SKIP_INST:
                continue
            p = fi.LookupParameter(k)
            if p is not None and not p.IsReadOnly:
                try:
                    p.Set(v)
                except Exception as ex:
                    self.warn('%s: instance value %s not set: %s' % (nd['family'], k, str(ex).split('\n')[0]))
        doc.Regenerate()
        d = fi.GetTransform().Origin - o
        if d.GetLength() > 1e-6:
            ElementTransformUtils.MoveElement(doc, fi.Id, -d)
        if nd.get('mirrored') and not fi.Mirrored:
            self._mirror(fi, nd, o)
        return fi

    def _mirror(self, fi, nd, o):
        """Placed with the original X and Z axes, the instance's Y points the other way: mirror it across
        the plane through its origin with that Y as normal, which gives the original (mirrored) transform."""
        doc = self.doc
        want = X(nd['transform']['by'])
        st = DB.SubTransaction(doc); st.Start()
        try:
            ids = List[ElementId]()
            ids.Add(fi.Id)
            t = fi.GetTransform()
            ElementTransformUtils.MirrorElements(doc, ids, Plane.CreateByNormalAndOrigin(t.BasisY, t.Origin), False)
            doc.Regenerate()
            t2 = fi.GetTransform()
            if t2.BasisY.DotProduct(want) < 0.999 or t2.Origin.DistanceTo(o) > 1e-6:
                raise Exception('mirror did not land on the original transform')
            st.Commit()
        except Exception as ex:
            st.RollBack()
            self.report['limits'].append('%s: mirrored instance rebuilt as rotated (%s)' % (nd['family'], str(ex).split(chr(10))[0][:80]))

    def build_nested(self):
        for nd in self.D['nested_instances']:
            sym = self._sym(nd)
            if sym is None:
                self.report['nested_fail'].append('%s: family not loaded' % (nd.get('variant_family') or nd['family']))
                continue
            st = DB.SubTransaction(self.doc); st.Start()
            try:
                fi = self.place_instance(nd, sym)
                self.associate(fi, nd['assoc'])
                if nd.get('visibility'):
                    self.apply_common(fi, {'id': nd['id'], 'visibility': nd['visibility']})
                st.Commit()
                self.inst_map[nd['id']] = fi
                self.report['nested_ok'] += 1
            except Exception as ex:
                st.RollBack()
                self.report['nested_fail'].append('%s: %s' % (nd['family'], str(ex).split('\n')[0]))

    # ---------- connectors ----------
    def _new_connector(self, cd, ref):
        doc = self.doc
        if cd['domain'] == 'DomainPiping':
            return ConnectorElement.CreatePipeConnector(doc, getattr(PipeSystemType, cd['system'], PipeSystemType.Global), ref)
        if cd['domain'] == 'DomainHvac':
            return ConnectorElement.CreateDuctConnector(doc, getattr(DuctSystemType, cd['system'], DuctSystemType.Global),
                                                        getattr(ConnectorProfileType, cd['shape']), ref)
        if cd['domain'] == 'DomainElectrical':
            return ConnectorElement.CreateElectricalConnector(doc, getattr(ElectricalSystemType, cd['system']), ref)
        if cd['domain'] == 'DomainCableTrayConduit':
            return ConnectorElement.CreateConduitConnector(doc, ref)
        return None

    def build_connectors(self):
        doc = self.doc
        for cd in self.D['connectors']:
            origin = X(cd['origin']); normal = X(cd['normal'])
            face = self.find_face(origin, normal, near=0.1)
            ref = face.Reference if face is not None else None
            made = None
            if face is not None and self.PROBE_CONNECTOR:
                # Revit puts a connector at a point of its own choosing on the face. If that is not where the
                # original sits, the original was hosted differently: use a small hidden disk at the exact
                # point, locked to that face so it still moves with it.
                # (Made for real and deleted if wrong: rolling a sub-transaction back here breaks later references.)
                try:
                    made = self._new_connector(cd, ref)
                    doc.Regenerate()
                    if made is not None and made.Origin.DistanceTo(origin) > 0.002:
                        doc.Delete(made.Id)
                        doc.Regenerate()
                        made = None
                        ref = None
                except Exception:
                    made = None
            if ref is None:
                t = normal.CrossProduct(XYZ.BasisZ if abs(normal.Z) < 0.99 else XYZ.BasisX).Normalize()
                u = normal.CrossProduct(t)
                r = cd.get('radius') or 0.0
                if r <= 0:      # electrical connectors report -1
                    w, h = cd.get('width') or 0.0, cd.get('height') or 0.0
                    r = max(w, h) / 2.0 if max(w, h) > 0 else 0.1
                spl = SketchPlane.Create(doc, Plane.CreateByOriginAndBasis(origin, t, u))
                ca = CurveArray()
                ca.Append(Arc.Create(origin, r, 0, math.pi, t, u))
                ca.Append(Arc.Create(origin, r, math.pi, 2 * math.pi, t, u))
                caa = CurveArrArray(); caa.Append(ca)
                disk = doc.FamilyCreate.NewExtrusion(True, caa, spl, -1.0 / 256)
                disk.get_Parameter(BuiltInParameter.IS_VISIBLE_PARAM).Set(0)
                doc.Regenerate()
                opt = Options(); opt.ComputeReferences = True
                for g in disk.get_Geometry(opt):
                    if isinstance(g, Solid):
                        for f in g.Faces:
                            if isinstance(f, PlanarFace) and f.FaceNormal.DotProduct(normal) > 0.999:
                                ref = f.Reference
                locked = False
                if face is not None and abs((origin - face.Origin).DotProduct(face.FaceNormal)) < 1e-4:
                    for v in self.views():
                        if abs(v.ViewDirection.DotProduct(normal)) > 0.01:
                            continue
                        st = DB.SubTransaction(doc); st.Start()
                        try:
                            al = doc.FamilyCreate.NewAlignment(v, face.Reference, ref)
                            al.IsLocked = True
                            doc.Regenerate()
                            st.Commit()
                            locked = True
                            break
                        except Exception:
                            st.RollBack()
                self.report['limits'].append('connector at %s hosted on a hidden helper disk%s' % (
                    [round(v, 3) for v in cd['origin']], ' locked to the face behind it' if locked else ' (not locked: it will not move with the geometry)'))
            try:
                ce = made if made is not None else self._new_connector(cd, ref)
                if ce is None:
                    self.report['connectors_fail'].append('connector domain %s not supported' % cd['domain'])
                    continue
            except Exception as ex:
                self.report['connectors_fail'].append('connector at %s: %s' % ([round(v, 3) for v in cd['origin']], str(ex).split('\n')[0]))
                continue
            dv = origin - ce.Origin
            if dv.GetLength() > 1e-6:
                try:
                    ElementTransformUtils.MoveElement(doc, ce.Id, dv)
                except Exception as ex:
                    self.warn('connector could not be moved to its original position: %s' % str(ex).split('\n')[0])
            for nm, bip in (('radius', 'CONNECTOR_RADIUS'), ('width', 'CONNECTOR_WIDTH'), ('height', 'CONNECTOR_HEIGHT')):
                if cd.get(nm):
                    p = ce.get_Parameter(getattr(BuiltInParameter, bip))
                    if p is not None and not p.IsReadOnly:
                        try:
                            p.Set(cd[nm])
                        except Exception as ex:
                            self.warn('connector %s not set: %s' % (nm, str(ex).split('\n')[0]))
            for k, v in cd['params'].items():
                p = ce.LookupParameter(k)
                if p is None or p.IsReadOnly:
                    continue
                try:
                    if p.StorageType == StorageType.Double and isinstance(v, float):
                        p.Set(v)
                    elif p.StorageType == StorageType.Integer and isinstance(v, int):
                        p.Set(v)
                    elif p.StorageType == StorageType.String and v:
                        p.Set(v)
                except Exception as ex:
                    self.warn('connector parameter %s not set: %s' % (k, str(ex).split('\n')[0]))
            self.associate(ce, cd['assoc'])
            self.report['connectors_ok'] += 1
