#! python3
# RvtFamilyDowngrade - Export Family (Revit 2025-2027)
# Exports the open family, picked .rfa files, or every .rfa in a folder. Source files are never saved or changed.
import sys
# pyRevit's CPython engine keeps imported modules between clicks: drop cached rfd modules so updates load
for _k in list(sys.modules):
    if _k == 'rfd' or _k.startswith('rfd.'):
        del sys.modules[_k]
import os, json, traceback
from rfd import exporter, packs, ui

TITLE = 'RvtFamilyDowngrade - Export'


def open_family(app, path):
    """Return (doc, opened_here). Reuses the document if it is already open."""
    for d in app.Documents:
        if d.PathName and os.path.normcase(d.PathName) == os.path.normcase(path):
            return d, False
    return app.OpenDocumentFile(path), True


def export_one(doc, out_root):
    log = []
    pkg = exporter.export_package(doc, out_root, log)
    z = packs.zip_package(pkg)
    with open(os.path.join(pkg, 'manifest.json'), encoding='utf-8') as fh:
        m = json.load(fh)
    warns = []
    for n, info in m['families'].items():
        for w in info.get('warnings', []):
            warns.append('%s: %s' % (n, w))
    return {'name': m['root'], 'families': len(m['families']), 'zip': z, 'notes': log + warns}


def main():
    uiapp = __revit__
    app = uiapp.Application
    active = uiapp.ActiveUIDocument.Document if uiapp.ActiveUIDocument else None
    opts = []
    if active is not None and active.IsFamilyDocument:
        opts.append(('active', 'Export the open family\n%s' % active.Title))
    opts.append(('files', 'Pick .rfa file(s) to export'))
    opts.append(('folder', 'Export every .rfa in a folder (batch)'))
    mode = ui.choose(TITLE, 'What do you want to downgrade?', opts)
    if mode is None:
        return
    targets = []
    if mode == 'files':
        targets = ui.pick_files('Families to export', 'Revit families (*.rfa)|*.rfa', True, ui.downloads())
    elif mode == 'folder':
        src = ui.pick_folder('Folder with the .rfa files to export', ui.downloads())
        if not src:
            return
        for fn in sorted(os.listdir(src)):
            if fn.lower().endswith('.rfa') and not fn.lower().endswith('.0001.rfa'):
                targets.append(os.path.join(src, fn))
    if mode != 'active' and not targets:
        ui.alert(TITLE, 'No .rfa files selected.')
        return
    start = os.path.dirname(targets[0]) if targets else (os.path.dirname(active.PathName) if active.PathName else ui.downloads())
    out = ui.pick_folder('Folder to save the export package(s) in', start)
    if not out:
        return
    done = []
    failed = []
    if mode == 'active':
        done.append(export_one(active, out))
    else:
        for path in targets:
            doc = None; opened = False
            try:
                doc, opened = open_family(app, path)
                if not doc.IsFamilyDocument:
                    raise Exception('not a family file')
                done.append(export_one(doc, out))
            except Exception as ex:
                failed.append('%s: %s' % (os.path.basename(path), str(ex).split('\n')[0]))
            finally:
                if doc is not None and opened:
                    try:
                        doc.Close(False)
                    except Exception:
                        pass
    lines = ['Exported %d famil%s to:' % (len(done), 'y' if len(done) == 1 else 'ies'), out, '']
    for d in done:
        lines.append('- %s  (%d families)  -> %s' % (d['name'], d['families'], os.path.basename(d['zip'])))
        for n in d['notes'][:5]:
            lines.append('     note: %s' % n)
    if failed:
        lines.append('')
        lines.append('Failed:')
        for f in failed:
            lines.append('- %s' % f)
    lines.append('')
    lines.append('Send the .zip file(s). In Revit 2023/2024 run Rebuild Family and pick the .zip.')
    ui.alert(TITLE + ' done', '\n'.join(lines))


try:
    main()
except Exception:
    ui.alert(TITLE + ' failed', traceback.format_exc())
