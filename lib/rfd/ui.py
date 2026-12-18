# RvtFamilyDowngrade - small WinForms / TaskDialog helpers (work under pyRevit CPython, where pyrevit.forms is limited).
import os
import clr
clr.AddReference('System.Windows.Forms')
from System.Windows.Forms import FolderBrowserDialog, OpenFileDialog, DialogResult
from Autodesk.Revit.UI import TaskDialog, TaskDialogCommandLinkId, TaskDialogResult, TaskDialogCommonButtons

_LINKS = [(TaskDialogCommandLinkId.CommandLink1, TaskDialogResult.CommandLink1),
          (TaskDialogCommandLinkId.CommandLink2, TaskDialogResult.CommandLink2),
          (TaskDialogCommandLinkId.CommandLink3, TaskDialogResult.CommandLink3),
          (TaskDialogCommandLinkId.CommandLink4, TaskDialogResult.CommandLink4)]


def pick_folder(title, start=None):
    dlg = FolderBrowserDialog()
    dlg.Description = title
    dlg.ShowNewFolderButton = True
    if start and os.path.isdir(start):
        dlg.SelectedPath = start
    if dlg.ShowDialog() == DialogResult.OK:
        return dlg.SelectedPath
    return None


def pick_files(title, filt, multi=True, start=None):
    dlg = OpenFileDialog()
    dlg.Title = title
    dlg.Filter = filt
    dlg.Multiselect = multi
    if start and os.path.isdir(start):
        dlg.InitialDirectory = start
    if dlg.ShowDialog() == DialogResult.OK:
        out = []
        for f in dlg.FileNames:
            out.append(str(f))
        return out
    return []


def choose(title, instruction, options):
    """options: list of (key, text). Returns the chosen key or None."""
    td = TaskDialog(title)
    td.MainInstruction = instruction
    for i in range(min(len(options), 4)):
        # command link text may not contain newlines: first line = title, rest = smaller description
        parts = options[i][1].split('\n', 1)
        main = parts[0].strip()
        if len(parts) > 1 and parts[1].strip():
            td.AddCommandLink(_LINKS[i][0], main, parts[1].replace('\n', ' ').strip())
        else:
            td.AddCommandLink(_LINKS[i][0], main)
    td.CommonButtons = TaskDialogCommonButtons.Cancel
    r = td.Show()
    for i in range(min(len(options), 4)):
        if r == _LINKS[i][1]:
            return options[i][0]
    return None


def alert(title, text):
    TaskDialog.Show(title, text)


def downloads():
    return os.path.join(os.path.expanduser('~'), 'Downloads')
