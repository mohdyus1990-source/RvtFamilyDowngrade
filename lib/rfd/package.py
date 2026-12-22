# RvtFamilyDowngrade - rebuild a whole exported package (master + every nested family) in the older Revit.
import os, json, datetime
import Autodesk.Revit.DB as DB
from Autodesk.Revit.DB import *
from .common import VERSION, eid, safe_name
from .builder import Builder
from . import constraints, templates, txn, verify
from .common import ensure_db_names as _edn
_edn(globals(), __file__)

def _stem(title):
    return title[:-4] if title.lower().endswith('.rfa') else title


def _load_children(doc, D, docs, report):
    need = []
    for nd in D['nested_instances']:
        n = nd.get('variant_family') or nd['family']
        if n not in need:
            need.append(n)
    for n in need:
        child = docs.get(n)
        if child is None:
            report['warnings'].append('nested family %s was not rebuilt' % n)
            continue
        stem = _stem(child.Title)
        before = set()
        for f in FilteredElementCollector(doc).OfClass(Family):
            before.add(eid(f.Id))
        child.LoadFamily(doc)
        for f in FilteredElementCollector(doc).OfClass(Family):
            if eid(f.Id) not in before and f.Name == stem and stem != n:
                t = DB.Transaction(doc, 'RFD rename nested')
                t.Start()
                f.Name = n
                t.Commit()


def build_family(app, D, pkg_dir, docs, target_doc=None, tweaks=None):
    tpl, generic = templates.pick(app, D)
    b = Builder(app, D, tpl, doc=target_doc, generic_template=generic)
    try:
        _load_children(b.doc, D, docs, b.report)
        h = txn.DeleteOnError()

        def main():
            b.setup_family()
            if tweaks:
                tweaks(b)
            b.build_params()
            b.build_ref_planes(create=False)
            b.build_forms()
            b.build_ref_planes(create=True)
            b.build_ref_lines()
            b.build_free_curves()
            b.build_nested()
            b.build_connectors()
            b.import_size_tables(pkg_dir)
            return True
        ok, err = txn.run(b.doc, 'RFD rebuild', main, h)
        b.report['deleted_on_commit'] = h.log
        if err:
            raise Exception('%s: main build failed - %s' % (D.get('family_name'), err))
        b.report['constraints'] = constraints.rebuild(b)
        b.set_formulas()
        for m in constraints.flex_repair(b):
            b.report['limits' if m.startswith('removed') else 'warnings'].append(m)
    except Exception:
        if target_doc is None:
            try:
                b.doc.Close(False)
            except Exception:
                pass
        raise
    return b


def _check(report, ref, doc, rename=None):
    try:
        verify.verdict(report, ref, verify.fingerprint(doc, strict=True), rename)
    except Exception as ex:
        report['verify'] = {'result': 'NOT CHECKED', 'checked': 0, 'fails': [],
                            'warns': ['check failed: %s' % str(ex).split('\n')[0]]}


def _needs_work_plane(manifest, pkg_dir):
    """Families placed tilted inside a parent must be work-plane based to be placed that way."""
    out = set()
    for name, info in manifest['families'].items():
        with open(os.path.join(pkg_dir, info['json']), encoding='utf-8') as fh:
            D = json.load(fh)
        for nd in D['nested_instances']:
            bz = nd['transform']['bz']
            if abs(bz[2] - 1) > 1e-6 and nd.get('host_class') in (None, 'Level'):
                out.add(nd.get('variant_family') or nd['family'])
    return out


def rebuild_package(app, pkg_dir, out_dir=None, save=True, progress=None):
    """Rebuild every family bottom-up. Children are saved to <out>/Nested, the master to <out>.
    With save=False the documents are left open (returned) for checking."""
    with open(os.path.join(pkg_dir, 'manifest.json'), encoding='utf-8') as fh:
        manifest = json.load(fh)
    if out_dir is None:
        # <folder holding the package or zip>\<Family>_R2024
        parent = os.path.dirname(os.path.abspath(pkg_dir).rstrip('\\/'))
        if parent.endswith('_unzipped'):
            parent = os.path.dirname(parent)
        out_dir = os.path.join(parent, '%s_R%s' % (safe_name(manifest['root']), app.VersionNumber))
    nested_dir = os.path.join(out_dir, 'Nested')
    if save:
        for d in (out_dir, nested_dir):
            if not os.path.isdir(d):
                os.makedirs(d)
    fams = manifest['families']
    order = sorted(fams.keys(), key=lambda n: -fams[n]['depth'])
    wp = _needs_work_plane(manifest, pkg_dir)
    docs = {}
    reports = {}
    refs = {}
    renames = {}
    paths = {}
    root = manifest['root']
    master_path = None
    try:
        for name in order:
            if progress:
                progress('Rebuilding %s' % name)
            with open(os.path.join(pkg_dir, fams[name]['json']), encoding='utf-8') as fh:
                D = json.load(fh)
            tweaks = None
            if name in wp:
                D['family_flags']['FAMILY_WORK_PLANE_BASED'] = 1
                D['family_flags']['FAMILY_ALWAYS_VERTICAL'] = 0
            b = build_family(app, D, pkg_dir, docs, tweaks=tweaks)
            if name in wp:
                b.report['limits'].append('made work-plane based so it can sit tilted in its parent')
            if fams[name].get('arrays'):
                b.report['limits'].append('%d array(s) rebuilt as fixed geometry' % fams[name]['arrays'])
            b.report['export_warnings'] = fams[name].get('warnings', [])
            refs[name] = D.get('fingerprint')
            renames[name] = getattr(b, 'type_rename', {})
            if not save:
                _check(b.report, refs[name], b.doc, renames[name])
            reports[name] = b.report
            if save:
                path = os.path.join(out_dir if name == root else nested_dir, safe_name(name) + '.rfa')
                paths[name] = path
                opt = SaveAsOptions()
                opt.OverwriteExistingFile = True
                b.doc.SaveAs(path, opt)
                if name == root:
                    master_path = path
            docs[name] = b.doc
    finally:
        if save:
            for n in list(docs.keys()):
                try:
                    docs[n].Close(False)
                except Exception:
                    pass
    if save:
        # check the saved files as the user will open them (formulas and lookups are evaluated on open)
        for name in order:
            if name not in paths:
                continue
            if progress:
                progress('Checking %s' % name)
            d = None
            try:
                d = app.OpenDocumentFile(paths[name])
                _check(reports[name], refs.get(name), d, renames.get(name))
            except Exception as ex:
                reports[name]['verify'] = {'result': 'NOT CHECKED', 'checked': 0, 'fails': [],
                                           'warns': ['check failed: %s' % str(ex).split('\n')[0]]}
            finally:
                if d is not None:
                    try:
                        d.Close(False)
                    except Exception:
                        pass
    rank = {'PASS': 0, 'NOT CHECKED': 1, 'WARN': 2, 'FAIL': 3}
    overall = 'PASS'
    for r in reports.values():
        v = r.get('verify', {}).get('result', 'NOT CHECKED')
        if rank[v] > rank[overall]:
            overall = v
    summary = {'tool': 'RvtFamilyDowngrade', 'result': overall, 'tool_version': VERSION, 'target_revit': app.VersionNumber,
               'source_revit': manifest.get('source_revit'), 'root': root, 'master': master_path,
               'built': datetime.datetime.now().isoformat(timespec='seconds'), 'families': reports}
    if save:
        with open(os.path.join(out_dir, 'RFD_report.json'), 'w', encoding='utf-8') as fh:
            json.dump(summary, fh, indent=1, ensure_ascii=False, default=str)
        with open(os.path.join(out_dir, 'RFD_report.txt'), 'w', encoding='utf-8') as fh:
            fh.write(text_report(summary))
    return summary, (None if save else docs)


def text_report(summary):
    L = []
    L.append('RvtFamilyDowngrade %s  -  %s  (Revit %s -> %s)' % (summary['tool_version'], summary['root'],
                                                                summary['source_revit'], summary['target_revit']))
    L.append('Master: %s' % summary.get('master'))
    L.append('')
    L.append('RESULT: %s' % summary.get('result', 'NOT CHECKED'))
    for name, r in summary['families'].items():
        v = r.get('verify', {})
        L.append('  [%s] %s  (%d type(s) compared with the original)' % (v.get('result', 'NOT CHECKED'), name, v.get('checked', 0)))
    L.append('  PASS = same size, volume and connectors in every type checked. WARN = matches, but read the notes.')
    L.append('  FAIL = geometry or connectors differ: do not use this family until you have fixed it.')
    L.append('')
    for name, r in summary['families'].items():
        c = r.get('constraints', {})
        L.append('== %s' % name)
        L.append('  forms %d/%d   nested %d/%d   connectors %d/%d   params added %d' % (
            r['forms_ok'], r['forms_total'], r['nested_ok'], r['nested_total'], r['connectors_ok'],
            r['connectors_total'], r['params_added']))
        L.append('  locks %d   dims %d   labels %d   angles %d   sketch locks %d   sketch dims skipped %d' % (
            c.get('locks_ok', 0), c.get('dims_ok', 0), c.get('labels_ok', 0), c.get('angles_ok', 0),
            c.get('sketch_ok', 0), c.get('sketch_skipped', 0)))
        v = r.get('verify', {})
        for m in v.get('fails', []):
            L.append('  [FAIL] %s' % m)
        for m in v.get('warns', []):
            L.append('  [WARN] %s' % m)
        for k in ('forms_fail', 'formulas_fail', 'limits', 'export_warnings', 'warnings', 'deleted_on_commit'):
            for m in r.get(k, []):
                L.append('  [%s] %s' % (k, m))
        for m in c.get('failed', []):
            L.append('  [constraint] %s' % m)
        L.append('')
    return '\n'.join(L)
