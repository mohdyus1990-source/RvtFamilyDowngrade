#! python3
# RvtFamilyDowngrade - Rebuild Family (Revit 2023-2024)
# Rebuilds from a package .zip, a package folder, or every package found in a folder (batch).
import sys
# pyRevit's CPython engine keeps imported modules between clicks: drop cached rfd modules so updates load
for _k in list(sys.modules):
    if _k == 'rfd' or _k.startswith('rfd.'):
        del sys.modules[_k]
import os, traceback
from rfd import package, packs, ui

TITLE = 'RvtFamilyDowngrade - Rebuild'


def main():
    app = __revit__.Application
    mode = ui.choose(TITLE, 'What did you receive?',
                     [('zip', 'Package .zip file(s)\n(the <Family>_RFD.zip made by Export Family)'),
                      ('folder', 'A package folder, or a folder holding several packages (batch)')])
    if mode is None:
        return
    pkgs = []
    if mode == 'zip':
        for z in ui.pick_files('Package zip(s) to rebuild', 'RvtFamilyDowngrade package (*.zip)|*.zip', True, ui.downloads()):
            pkgs.append(packs.unzip_package(z))
    else:
        folder = ui.pick_folder('Pick the "<Family>_RFD" folder or a folder that contains packages', ui.downloads())
        if not folder:
            return
        pkgs = [folder] if packs.is_package(folder) else packs.find_packages(folder)
    if not pkgs:
        ui.alert(TITLE, 'No export package found. Run Export Family in Revit 2025-2027 first.')
        return
    results = []
    failed = []
    hwnd = None
    try:
        hwnd = __revit__.MainWindowHandle
    except Exception:
        pass
    for pkg in pkgs:
        prog = None
        try:
            from rfd import window
            prog = window.Progress(os.path.basename(pkg).replace('_RFD', ''), hwnd)
        except Exception:
            prog = None
        try:
            summary, _ = package.rebuild_package(app, pkg, save=True, progress=(prog.stage if prog else None))
            results.append(summary)
        except Exception as ex:
            failed.append('%s: %s' % (os.path.basename(pkg), str(ex).split('\n')[0]))
        finally:
            if prog:
                prog.close()
    if len(results) == 1 and not failed:
        # The verdict is shown first. The rebuilt family is opened only when the user asks for it, and a
        # failure to open it does not replace the verdict.
        from rfd import verify
        data = verify.summary_data(results[0])
        action = None
        shown = False
        try:
            from rfd import window
            action = window.show_result(data, hwnd)
            shown = True
        except Exception:
            shown = False
        if not shown:
            lines = verify.summary_lines(results[0])
            lines.append('')
            lines.append('Full technical report: RFD_report.txt next to the rebuilt family.')
            ui.alert(TITLE + ' - ' + data['result'], '\n'.join(lines))
            return
        if action == 'open':
            master = results[0].get('master')
            try:
                if master and os.path.exists(master):
                    __revit__.OpenAndActivateDocument(master)
                else:
                    ui.alert(TITLE, 'The rebuilt family was not found:\n%s' % master)
            except Exception as ex:
                ui.alert(TITLE, 'The rebuilt family could not be opened (%s).\nIt is saved here:\n%s'
                         % (str(ex).split('\n')[0], master))
        return
    lines = ['Rebuilt %d famil%s:' % (len(results), 'y' if len(results) == 1 else 'ies')]
    for s in results:
        lines.append('- [%s] %s' % (s.get('result', 'NOT CHECKED'), s['master']))
    if failed:
        lines.append('')
        lines.append('Failed:')
        for f in failed:
            lines.append('- %s' % f)
    lines.append('')
    lines.append('Each master has an RFD_report.txt next to it.')
    ui.alert(TITLE + ' done', '\n'.join(lines))


try:
    main()
except Exception:
    ui.alert(TITLE + ' failed', traceback.format_exc())
