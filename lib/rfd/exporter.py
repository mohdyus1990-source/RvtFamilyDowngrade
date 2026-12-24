# RvtFamilyDowngrade - export a family (and its whole nested tree) to a version-neutral JSON package.
# Runs in the NEWER Revit (2025-2027). Never saves or changes the source family: nested families are
# opened as in-memory copies (EditFamily) and closed without saving.
import os, json, datetime
import Autodesk.Revit.DB as DB
from Autodesk.Revit.DB import *
from .common import VERSION, eid, xyz, curve_js, safe_name
from . import verify
from .common import ensure_db_names as _edn
_edn(globals(), __file__)

REF_KINDS = ['Left', 'CenterLeftRight', 'Right', 'Front', 'CenterFrontBack', 'Back', 'Bottom',
             'CenterElevation', 'Top', 'StrongReference', 'WeakReference']


def _plane_js(sp, name=None):
    pl = sp.GetPlane()
    return {'name': name if name is not None else sp.Name, 'origin': xyz(pl.Origin), 'normal': xyz(pl.Normal),
            'xvec': xyz(pl.XVec), 'yvec': xyz(pl.YVec)}


def _sketch_js(sk):
    loops = []
    for arr in sk.Profile:
        lp = []
        for c in arr:
            lp.append(curve_js(c))
        loops.append(lp)
    return {'plane': _plane_js(sk.SketchPlane), 'loops': loops}


class _Exporter(object):
    def __init__(self, doc, pkg_dir, name):
        self.template_host = 0
        self.doc = doc
        self.fm = doc.FamilyManager
        self.pkg_dir = pkg_dir
        self.name = name
        self.warn = []

    # ---------- element helpers ----------
    def assoc(self, el):
        out = []
        for p in el.Parameters:
            try:
                fp = self.fm.GetAssociatedFamilyParameter(p)
            except Exception:
                fp = None
            if fp is None:
                continue
            bip = None
            try:
                bip = str(p.Definition.BuiltInParameter)
            except Exception:
                pass
            out.append({'elem_param': p.Definition.Name, 'bip': bip, 'family_param': fp.Definition.Name})
        return out

    def common(self, el):
        doc = self.doc
        d = {'id': eid(el.Id), 'unique_id': el.UniqueId, 'assoc': self.assoc(el)}
        try:
            d['is_solid'] = bool(el.IsSolid)
        except Exception:
            pass
        try:
            sc = el.Subcategory
            d['subcategory'] = sc.Name if sc else None
        except Exception:
            pass
        try:
            v = el.GetVisibility()
            d['visibility'] = {'coarse': bool(v.IsShownInCoarse), 'medium': bool(v.IsShownInMedium),
                               'fine': bool(v.IsShownInFine), 'top_bottom': bool(v.IsShownInTopBottom),
                               'front_back': bool(v.IsShownInFrontBack), 'left_right': bool(v.IsShownInLeftRight)}
        except Exception:
            pass
        mp = el.get_Parameter(BuiltInParameter.MATERIAL_ID_PARAM)
        if mp and mp.AsElementId() != ElementId.InvalidElementId:
            me = doc.GetElement(mp.AsElementId())
            d['material'] = me.Name if me else None
        vp = el.get_Parameter(BuiltInParameter.IS_VISIBLE_PARAM)
        if vp:
            d['visible'] = vp.AsInteger()
        return d

    def face_plane(self, el, ref):
        try:
            g = el.GetGeometryObjectFromReference(ref)
        except Exception:
            return None
        if isinstance(g, PlanarFace):
            d = {'origin': xyz(g.Origin), 'normal': xyz(g.FaceNormal)}
            try:
                d['area'] = g.Area         # tells two faces at the same place apart
            except Exception:
                pass
            return d
        if isinstance(g, CylindricalFace):
            # a curved face (profile arc): found again by radius, axis and a point on it
            try:
                bb = g.GetBoundingBox()
                uv = UV((bb.Min.U + bb.Max.U) / 2.0, (bb.Min.V + bb.Max.V) / 2.0)
                return {'origin': xyz(g.Evaluate(uv)), 'normal': xyz(g.ComputeNormal(uv)),
                        'cyl': {'axis': xyz(g.Axis), 'center': xyz(g.Origin), 'radius': g.get_Radius(0).GetLength()}}
            except Exception:
                return None
        return None

    # ---------- sections ----------
    def family_info(self, data):
        doc = self.doc
        fam = doc.OwnerFamily
        data['category'] = fam.FamilyCategory.Name
        data['category_bic'] = fam.FamilyCategory.BuiltInCategory.ToString()
        try:
            data['placement_type'] = str(fam.FamilyPlacementType)
        except Exception:
            data['placement_type'] = None
        flags = {}
        for k in ['FAMILY_WORK_PLANE_BASED', 'FAMILY_ALWAYS_VERTICAL', 'FAMILY_SHARED', 'ROOM_CALCULATION_POINT',
                  'FAMILY_ALLOW_CUT_WITH_VOIDS', 'FAMILY_CONTENT_PART_TYPE']:
            try:
                p = fam.get_Parameter(getattr(BuiltInParameter, k))
                if p:
                    flags[k] = p.AsInteger()
            except Exception:
                pass
        data['family_flags'] = flags
        hp = fam.get_Parameter(BuiltInParameter.FAMILY_HOSTING_BEHAVIOR)
        data['hosting'] = hp.AsInteger() if hp else 0
        data['length_unit'] = doc.GetUnits().GetFormatOptions(SpecTypeId.Length).GetUnitTypeId().TypeId

    def parameters(self, data):
        fm = self.fm
        plist = list(fm.Parameters)
        params = []
        for p in plist:
            params.append({'name': p.Definition.Name, 'instance': bool(p.IsInstance), 'shared': bool(p.IsShared),
                           'guid': str(p.GUID) if p.IsShared else None, 'formula': p.Formula,
                           'reporting': bool(p.IsReporting), 'builtin': eid(p.Id) < 0,
                           'bip': str(p.Definition.BuiltInParameter),
                           'spec': p.Definition.GetDataType().TypeId, 'group': p.Definition.GetGroupTypeId().TypeId,
                           'storage': str(p.StorageType), 'values': {}})
        for t in fm.Types:
            for i in range(len(plist)):
                p = plist[i]
                if not t.HasValue(p):
                    continue
                st = p.StorageType
                if st == StorageType.Double:
                    v = t.AsDouble(p)
                elif st == StorageType.Integer:
                    v = t.AsInteger(p)
                elif st == StorageType.String:
                    v = t.AsString(p)
                elif st == StorageType.ElementId:
                    e = self.doc.GetElement(t.AsElementId(p))
                    v = {'elem': e.Name if e else None, 'class': e.GetType().Name if e else None}
                else:
                    v = None
                params[i]['values'][t.Name] = v
        data['types'] = [t.Name for t in fm.Types]
        data['current_type'] = fm.CurrentType.Name if fm.CurrentType else None
        data['parameters'] = params

    def ref_planes(self, data):
        rps = []
        for rp in FilteredElementCollector(self.doc).OfClass(ReferencePlane):
            ir = rp.get_Parameter(BuiltInParameter.ELEM_REFERENCE_NAME)
            do = rp.get_Parameter(BuiltInParameter.DATUM_PLANE_DEFINES_ORIGIN)
            rps.append({'id': eid(rp.Id), 'name': rp.Name, 'bubble': xyz(rp.BubbleEnd), 'free': xyz(rp.FreeEnd),
                        'normal': xyz(rp.Normal), 'direction': xyz(rp.Direction),
                        'is_reference': ir.AsInteger() if ir else None,
                        'defines_origin': do.AsInteger() if do else None, 'pinned': bool(rp.Pinned)})
        data['ref_planes'] = rps

    def _forms(self, cls):
        # A face-based template carries a stand-in host block that Revit never loads into projects and that
        # cannot be deleted. The older Revit's template has its own, so it is not exported.
        for e in FilteredElementCollector(self.doc).OfClass(cls):
            if not DocumentValidation.CanDeleteElement(self.doc, e.Id):
                self.template_host += 1
                if not hasattr(self, 'template_host_ids'):
                    self.template_host_ids = []
                self.template_host_ids.append(eid(e.Id))
                continue
            yield e

    def forms(self, data):
        doc = self.doc
        forms = []
        for e in self._forms(Extrusion):
            d = self.common(e); d['kind'] = 'Extrusion'; d['sketch'] = _sketch_js(e.Sketch)
            d['start'] = e.StartOffset; d['end'] = e.EndOffset
            forms.append(d)
        for e in self._forms(Revolution):
            d = self.common(e); d['kind'] = 'Revolution'; d['sketch'] = _sketch_js(e.Sketch)
            d['axis'] = curve_js(e.Axis.GeometryCurve); d['start_angle'] = e.StartAngle; d['end_angle'] = e.EndAngle
            forms.append(d)
        for e in self._forms(Blend):
            d = self.common(e); d['kind'] = 'Blend'
            try:
                d['bottom'] = _sketch_js(e.BottomSketch); d['top'] = _sketch_js(e.TopSketch)
                d['top_offset'] = e.TopOffset; d['bottom_offset'] = e.BottomOffset
            except Exception as ex:
                d['err'] = str(ex)
            forms.append(d)
        for e in self._forms(Sweep):
            d = self.common(e); d['kind'] = 'Sweep'
            try:
                if e.ProfileSketch is not None:
                    d['profile_sketch'] = _sketch_js(e.ProfileSketch)
            except Exception as ex:
                d['profile_sketch_err'] = str(ex)
            try:
                ps = e.ProfileSymbol
                if ps is not None and ps.Profile is not None and ps.Profile.FamilySymbol is not None:
                    sym = ps.Profile.FamilySymbol
                    d['profile_symbol'] = {'family': sym.Family.Name, 'type': sym.Name}
            except Exception:
                pass
            try:
                if e.PathSketch is not None:
                    d['path_sketch'] = _sketch_js(e.PathSketch)
            except Exception as ex:
                d['path_err'] = str(ex)
            try:
                p3 = e.Path3d
                if p3 is not None:
                    lps = []
                    src = []
                    for arr in p3.AllCurveLoops:
                        lp = []
                        for c in arr:
                            lp.append(curve_js(c))
                            try:
                                src.append(eid(c.Reference.ElementId))     # the path's own element
                            except Exception:
                                pass
                        lps.append(lp)
                    d['path_3d'] = lps
                    d['path_src'] = src
            except Exception:
                pass
            forms.append(d)
        for e in self._forms(SweptBlend):
            d = self.common(e); d['kind'] = 'SweptBlend'
            for nm in ['BottomSketch', 'TopSketch', 'PathSketch']:
                try:
                    sk = getattr(e, nm)
                    if sk is not None:
                        d[nm] = _sketch_js(sk)
                except Exception:
                    pass
            try:
                if e.SelectedPath is not None:
                    d['selected_path'] = curve_js(e.SelectedPath)
                    try:
                        d['path_src'] = [eid(e.SelectedPath.Reference.ElementId)]
                    except Exception:
                        pass
            except Exception:
                pass
            forms.append(d)
        unsupported = 0
        for cls in (FreeFormElement, DirectShape, ImportInstance):
            unsupported += FilteredElementCollector(doc).OfClass(cls).GetElementCount()
        if unsupported:
            self.warn.append('%d free-form / DirectShape / imported elements are not exported' % unsupported)
        data['forms'] = forms
        data['arrays'] = FilteredElementCollector(doc).OfClass(BaseArray).GetElementCount()
        # an array whose number of members is driven by a parameter: the count cannot follow it after the rebuild
        # state: 'driven' (a parameter sets the number of members), 'fixed', or 'unread' (could not be read:
        # never reported as fixed or as driven). members: the ids a dimension between its members refers to.
        info = []
        for ar in FilteredElementCollector(doc).OfClass(BaseArray):
            a = {'id': eid(ar.Id), 'state': 'unread', 'label': None, 'members': [], 'members_read': False}
            try:
                lab = ar.Label
                if lab is None:
                    a['state'] = 'fixed'
                else:
                    a['label'] = lab.Definition.Name
                    a['state'] = 'driven'
            except Exception:
                pass
            try:
                ids = []
                for getter in ('GetOriginalMemberIds', 'GetCopiedMemberIds'):
                    for i in getattr(ar, getter)():
                        ids.append(eid(i))
                a['members'] = ids
                a['members_read'] = True
            except Exception:
                pass
            info.append(a)
        data['array_info'] = info

    def curves(self, data):
        doc = self.doc
        in_sk = set()
        for skx in FilteredElementCollector(doc).OfClass(Sketch):
            try:
                for mid in skx.GetAllElements():
                    in_sk.add(eid(mid))
            except Exception:
                pass
        self.in_sketch = in_sk
        rls = []
        free = []
        for ce in FilteredElementCollector(doc).OfClass(CurveElement):
            is_rl = False
            try:
                is_rl = bool(ce.IsReferenceLine)
            except Exception:
                pass
            item = {'id': eid(ce.Id), 'class': ce.GetType().Name, 'assoc': self.assoc(ce),
                    'line_style': ce.LineStyle.Name if ce.LineStyle else None}
            try:
                item['curve'] = curve_js(ce.GeometryCurve)
                item['plane'] = _plane_js(ce.SketchPlane) if ce.SketchPlane else None
            except Exception:
                continue
            if is_rl:
                rls.append(item)
            elif eid(ce.Id) not in in_sk and ce.GetType().Name in ('ModelLine', 'ModelArc', 'ModelNurbSpline',
                                                                   'ModelEllipse', 'ModelHermiteSpline', 'SymbolicCurve'):
                free.append(item)
        data['ref_lines'] = rls
        data['free_curves'] = free
        self.ref_line_ids = set()
        for r in rls:
            self.ref_line_ids.add(r['id'])

    def inst_ref(self, fi, stable):
        for k in REF_KINDS:
            try:
                lst = fi.GetReferences(getattr(FamilyInstanceReferenceType, k))
            except Exception:
                continue
            for i in range(lst.Count):
                r = lst[i]
                if r.ConvertToStableRepresentation(self.doc) == stable:
                    nm = None
                    try:
                        nm = fi.GetReferenceName(r)
                    except Exception:
                        pass
                    return {'kind': k, 'index': i, 'name': nm}
        return None

    def sketch_owner(self):
        """sketch curve id -> (form id, sketch attribute), so a lock to a sketch line can be rebuilt."""
        if getattr(self, '_sk_owner', None) is None:
            m = {}
            for f in FilteredElementCollector(self.doc).OfClass(GenericForm):
                for attr in ('Sketch', 'ProfileSketch', 'PathSketch', 'BottomSketch', 'TopSketch'):
                    try:
                        sk = getattr(f, attr)
                    except Exception:
                        continue
                    if sk is None:
                        continue
                    try:
                        for i in sk.GetAllElements():
                            m[eid(i)] = (eid(f.Id), attr)
                    except Exception:
                        pass
            self._sk_owner = m
        return self._sk_owner

    def ref_desc(self, r):
        doc = self.doc
        e = doc.GetElement(r.ElementId)
        stable = r.ConvertToStableRepresentation(doc)
        d = {'stable': stable, 'elem_id': eid(r.ElementId), 'elem_class': e.GetType().Name if e else None}
        if e is None:
            d['t'] = 'other'
        elif isinstance(e, ReferencePlane):
            d['t'] = 'rp'
        elif isinstance(e, Level):
            d['t'] = 'level'
            try:
                d['elev'] = e.Elevation
            except Exception:
                pass
        elif isinstance(e, CurveElement) and eid(e.Id) in self.ref_line_ids:
            d['t'] = 'refline'
            d['end'] = 0 if stable.endswith('/0') else (1 if stable.endswith('/1') else None)
        elif isinstance(e, CurveElement):
            d['t'] = 'sketch'
            own = self.sketch_owner().get(eid(e.Id))
            if own:
                d['form'], d['sketch_attr'] = own
            try:
                d['curve'] = curve_js(e.GeometryCurve)
            except Exception:
                pass
            d['end'] = 0 if stable.endswith('/0') else (1 if stable.endswith('/1') else None)
        elif isinstance(e, FamilyInstance):
            d['t'] = 'inst'
            info = self.inst_ref(e, stable)
            if info:
                d.update(info)
            else:
                d['t'] = 'other'
        elif isinstance(e, GenericForm):
            fp = self.face_plane(e, r)
            if fp:
                d['t'] = 'face'
                d.update(fp)
            else:
                d['t'] = 'other'
        elif isinstance(e, GeomCombination):
            # a face of solids that are joined or cut by a void: found again by its position
            fp = self.face_plane(e, r)
            if fp:
                d['t'] = 'face'
                d['combo'] = True
                d.update(fp)
            else:
                d['t'] = 'other'
        else:
            d['t'] = 'other'
        return d

    def combinations(self, data):
        """Solids joined together and solids cut by voids (Join Geometry / Cut Geometry in the family editor)."""
        out = []
        for gc in FilteredElementCollector(self.doc).OfClass(GeomCombination):
            ids = []
            for m in gc.AllMembers:
                ids.append(eid(m.Id))
            out.append({'id': eid(gc.Id), 'members': ids})
        data['combinations'] = out

    def nested(self, data):
        doc = self.doc
        nested = []
        for fi in FilteredElementCollector(doc).OfClass(FamilyInstance):
            loc = fi.Location
            d = self.common(fi)
            tr = fi.GetTransform()
            sp = fi.Symbol.Family.get_Parameter(BuiltInParameter.FAMILY_SHARED)
            host = fi.Host
            d.update({'family': fi.Symbol.Family.Name, 'type': fi.Symbol.Name,
                      'shared': sp.AsInteger() if sp else 0,
                      'transform': {'origin': xyz(tr.Origin), 'bx': xyz(tr.BasisX), 'by': xyz(tr.BasisY), 'bz': xyz(tr.BasisZ)},
                      'mirrored': bool(fi.Mirrored), 'host_class': host.GetType().Name if host else None,
                      'host_id': eid(host.Id) if host else None, 'host_face': None, 'host_face_plane': None,
                      'inst_values': {}})
            if host is not None and isinstance(host, CurveElement) and eid(host.Id) in self.ref_line_ids:
                d['host_class'] = 'RefLine'
            try:
                if fi.HostFace is not None:
                    d['host_face'] = fi.HostFace.ConvertToStableRepresentation(doc)
                    if host is not None and isinstance(host, GenericForm):
                        d['host_face_plane'] = self.face_plane(host, fi.HostFace)
            except Exception:
                pass
            for p in fi.Parameters:
                if p.IsReadOnly or not p.HasValue:
                    continue
                if p.StorageType == StorageType.Double:
                    d['inst_values'][p.Definition.Name] = p.AsDouble()
                elif p.StorageType == StorageType.Integer:
                    d['inst_values'][p.Definition.Name] = p.AsInteger()
            nested.append(d)
        data['nested_instances'] = nested

    def connectors(self, data):
        conns = []
        for c in FilteredElementCollector(self.doc).OfClass(ConnectorElement):
            d = self.common(c)
            cs = c.CoordinateSystem
            d.update({'domain': str(c.Domain), 'shape': str(c.Shape), 'system': str(c.SystemClassification),
                      'origin': xyz(c.Origin), 'normal': xyz(cs.BasisZ), 'xdir': xyz(cs.BasisX), 'params': {}})
            for nm in ('Radius', 'Width', 'Height'):
                try:
                    d[nm.lower()] = getattr(c, nm)
                except Exception:
                    d[nm.lower()] = None
            for p in c.Parameters:
                if not p.HasValue:
                    continue
                try:
                    if p.StorageType == StorageType.Double:
                        d['params'][p.Definition.Name] = p.AsDouble()
                    elif p.StorageType == StorageType.Integer:
                        d['params'][p.Definition.Name] = p.AsInteger()
                    elif p.StorageType == StorageType.String:
                        d['params'][p.Definition.Name] = p.AsString()
                except Exception:
                    pass
            conns.append(d)
        data['connectors'] = conns

    def dimensions(self, data):
        doc = self.doc
        dims = []
        for dm in FilteredElementCollector(doc).OfClass(Dimension):
            d = {'id': eid(dm.Id), 'class': dm.GetType().Name, 'view': None, 'label': None, 'locked': None,
                 'segments': dm.NumberOfSegments, 'refs': []}
            if dm.OwnerViewId != ElementId.InvalidElementId:
                ov = doc.GetElement(dm.OwnerViewId)
                d['view'] = ov.Name if ov else None
                d['view_type'] = str(ov.ViewType) if ov else None
            try:
                if dm.FamilyLabel:
                    d['label'] = dm.FamilyLabel.Definition.Name
            except Exception:
                pass
            try:
                d['locked'] = bool(dm.IsLocked)
            except Exception:
                pass
            try:
                d['curve'] = curve_js(dm.Curve)
            except Exception:
                pass
            try:
                d['value'] = dm.Value
            except Exception:
                d['value'] = None
            try:
                d['equal'] = str(dm.AreSegmentsEqual)
            except Exception:
                pass
            for r in dm.References:
                d['refs'].append(self.ref_desc(r))
            dims.append(d)
        data['dimensions'] = dims

    def size_tables(self, data):
        names = []
        try:
            mgr = FamilySizeTableManager.GetFamilySizeTableManager(self.doc, self.doc.OwnerFamily.Id)
            if mgr is not None:
                tdir = os.path.join(self.pkg_dir, 'size_tables')
                if not os.path.isdir(tdir):
                    os.makedirs(tdir)
                for n in mgr.GetAllSizeTableNames():
                    fn = '%s__%s.csv' % (safe_name(self.name), safe_name(n))
                    if mgr.ExportSizeTable(n, os.path.join(tdir, fn)):
                        names.append({'name': n, 'file': fn})
        except Exception as ex:
            self.warn.append('size tables: %s' % ex)
        data['size_tables'] = names

    def run(self):
        data = {'family_name': self.name, 'source_title': self.doc.Title,
                'revit': self.doc.Application.VersionNumber, 'tool_version': VERSION}
        self.family_info(data)
        self.parameters(data)
        self.ref_planes(data)
        self.forms(data)
        self.combinations(data)
        self.curves(data)
        self.nested(data)
        self.connectors(data)
        self.dimensions(data)
        self.size_tables(data)
        data['template_host_forms_skipped'] = self.template_host
        data['template_host_form_ids'] = getattr(self, 'template_host_ids', [])
        bmin = None; bmax = None
        for e in FilteredElementCollector(self.doc).WhereElementIsNotElementType().ToElements():
            if isinstance(e, GenericForm) or isinstance(e, FamilyInstance):
                b = e.get_BoundingBox(None)
                if b:
                    if bmin is None:
                        bmin = xyz(b.Min); bmax = xyz(b.Max)
                    else:
                        bmin = [min(bmin[0], b.Min.X), min(bmin[1], b.Min.Y), min(bmin[2], b.Min.Z)]
                        bmax = [max(bmax[0], b.Max.X), max(bmax[1], b.Max.Y), max(bmax[2], b.Max.Z)]
        data['bbox'] = [bmin, bmax]
        try:
            data['fingerprint'] = verify.fingerprint(self.doc)
        except Exception as ex:
            data['fingerprint'] = None
            self.warn.append('could not measure types for the check: %s' % str(ex).split('\n')[0])
        data['export_warnings'] = self.warn
        return data


def _instance_values_for_child(child_doc, nd):
    """Values of the child's own driving instance parameters as set on this nested instance."""
    out = {}
    fm = child_doc.FamilyManager
    for p in fm.Parameters:
        if not p.IsInstance or p.Formula or p.IsReporting or eid(p.Id) < 0:
            continue
        n = p.Definition.Name
        if n in nd['inst_values'] and p.StorageType in (StorageType.Double, StorageType.Integer):
            out[n] = nd['inst_values'][n]
    return out


def _apply_values(child_doc, vals):
    fm = child_doc.FamilyManager
    t = DB.Transaction(child_doc, 'RFD variant')
    t.Start()
    if fm.CurrentType is None:
        fm.NewType('RFD')
    for n, v in vals.items():
        fp = fm.get_Parameter(n)
        if fp is None:
            continue
        if fp.StorageType == StorageType.Integer:
            fm.Set(fp, int(v))
        else:
            fm.Set(fp, float(v))
    t.Commit()


def _export_tree(doc, pkg_dir, name, manifest, depth, log):
    ex = _Exporter(doc, pkg_dir, name)
    data = ex.run()
    children = []
    groups = {}
    for nd in data['nested_instances']:
        groups.setdefault(nd['family'], []).append(nd)
    fams = {}
    for fi in FilteredElementCollector(doc).OfClass(FamilyInstance):
        fams[fi.Symbol.Family.Name] = fi.Symbol.Family
    for fname in groups:
        insts = groups[fname]
        cdoc = doc.EditFamily(fams[fname])
        try:
            arrays = FilteredElementCollector(cdoc).OfClass(BaseArray).GetElementCount()
            combos = []
            if arrays:
                # arrays are rebuilt as fixed geometry, so export one geometry variant per distinct instance setting
                for nd in insts:
                    vals = _instance_values_for_child(cdoc, nd)
                    key = json.dumps(vals, sort_keys=True)
                    found = None
                    for c in combos:
                        if c[0] == key:
                            found = c
                    if found is None:
                        found = (key, vals, [])
                        combos.append(found)
                    found[2].append(nd)
            else:
                combos.append(('', {}, insts))
            for k in range(len(combos)):
                key, vals, nds = combos[k]
                vname = fname if k == 0 else '%s_RFDv%d' % (fname, k + 1)
                for nd in nds:
                    nd['variant_family'] = vname
                if vname not in children:
                    children.append(vname)
                if vname in manifest['families']:
                    continue
                if vals:
                    _apply_values(cdoc, vals)
                    log.append('%s: arrays frozen at %s' % (vname, vals))
                _export_tree(cdoc, pkg_dir, vname, manifest, depth + 1, log)
        finally:
            cdoc.Close(False)
    fn = safe_name(name) + '.json'
    with open(os.path.join(pkg_dir, fn), 'w', encoding='utf-8') as fh:
        json.dump(data, fh, indent=1, ensure_ascii=False, default=str)
    manifest['families'][name] = {'json': fn, 'depth': depth, 'children': children,
                                  'warnings': data['export_warnings'], 'arrays': data['arrays']}
    return data


def export_package(doc, out_root, log=None):
    """Export the active family and every nested family into <out_root>/<Family>_RFD. Returns the package path."""
    if log is None:
        log = []
    name = doc.Title
    if name.lower().endswith('.rfa'):
        name = name[:-4]
    pkg = os.path.join(out_root, safe_name(name) + '_RFD')
    if not os.path.isdir(pkg):
        os.makedirs(pkg)
    manifest = {'root': name, 'tool': 'RvtFamilyDowngrade', 'tool_version': VERSION,
                'source_revit': doc.Application.VersionNumber, 'source_path': doc.PathName,
                'exported': datetime.datetime.now().isoformat(timespec='seconds'), 'families': {}}
    _export_tree(doc, pkg, name, manifest, 0, log)
    manifest['log'] = log
    with open(os.path.join(pkg, 'manifest.json'), 'w', encoding='utf-8') as fh:
        json.dump(manifest, fh, indent=1, ensure_ascii=False)
    return pkg
