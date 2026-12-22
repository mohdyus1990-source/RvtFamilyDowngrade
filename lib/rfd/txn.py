# RvtFamilyDowngrade - transaction helpers with failure handling.
import uuid as _uuid
import Autodesk.Revit.DB as DB
from Autodesk.Revit.DB import IFailuresPreprocessor, FailureSeverity, FailureProcessingResult, TransactionStatus
from .common import eid

_NS = 'rfd_txn_' + _uuid.uuid4().hex


class DeleteOnError(IFailuresPreprocessor):
    """Main build: drop warnings, delete elements that fail to regenerate, keep going."""
    __namespace__ = _NS

    def __init__(self):
        self.log = []

    def PreprocessFailures(self, fa):
        for f in fa.GetFailureMessages():
            if f.GetSeverity() == FailureSeverity.Warning:
                fa.DeleteWarning(f)
            else:
                lst = []
                for i in f.GetFailingElementIds():
                    lst.append(eid(i))
                self.log.append('%s %s' % (f.GetDescriptionText(), lst))
                try:
                    fa.DeleteElements(f.GetFailingElementIds())
                except Exception:
                    pass
        return FailureProcessingResult.Continue


class RollbackOnError(IFailuresPreprocessor):
    """Single constraint / formula: any error rolls the whole small transaction back."""
    __namespace__ = _NS

    def __init__(self):
        self.errors = []
        self.failing = set()

    def PreprocessFailures(self, fa):
        bad = False
        for f in fa.GetFailureMessages():
            if f.GetSeverity() == FailureSeverity.Warning:
                fa.DeleteWarning(f)
            else:
                bad = True
                self.errors.append(f.GetDescriptionText())
                try:
                    for i in f.GetFailingElementIds():
                        self.failing.add(eid(i))
                except Exception:
                    pass
        if bad:
            return FailureProcessingResult.ProceedWithRollBack
        return FailureProcessingResult.Continue


def run(doc, name, fn, handler=None):
    """Run fn() in its own transaction. Returns (result, error_text)."""
    h = handler or RollbackOnError()
    t = DB.Transaction(doc, name)
    o = t.GetFailureHandlingOptions()
    o.SetFailuresPreprocessor(h)
    o.SetClearAfterRollback(True)
    t.SetFailureHandlingOptions(o)
    t.Start()
    try:
        res = fn()
    except Exception as ex:
        t.RollBack()
        return None, str(ex).split('\n')[0]
    st = t.Commit()
    if st != TransactionStatus.Committed:
        errs = getattr(h, 'errors', None) or getattr(h, 'log', None) or []
        return None, 'rolled back: %s' % ('; '.join(errs) or st)
    return res, None
