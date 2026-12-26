"""pytest kurulu degilse: python testler/calistir.py test_guvenlik test_saglik ... (fixture kullanmayan testler)"""
import importlib, os, sys, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    import pytest  # noqa: F401
except ImportError:                      # yalnizca raises kullanan testler icin en kucuk yedek
    import contextlib, types
    @contextlib.contextmanager
    def raises(exc, match=None):
        try:
            yield
        except exc:
            return
        raise AssertionError("istisna bekleniyordu")
    sys.modules["pytest"] = types.SimpleNamespace(raises=raises)
hata = 0
for mod in sys.argv[1:]:
    m = importlib.import_module(mod)
    for ad in sorted(n for n in dir(m) if n.startswith("test_")):
        try:
            getattr(m, ad)(); print("OK    ", mod, ad)
        except BaseException as h:
            hata += 1; print("HATA  ", mod, ad, repr(h)[:200]); traceback.print_exc(limit=3)
print("basarisiz:", hata); sys.exit(1 if hata else 0)
