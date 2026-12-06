from helpers import make_plugin

from cytoflowgui.registry import discover


def _plugin(root, pid, name, order=None, category="Test"):
    d = make_plugin(root, pid)
    text = (d / "plugin.toml").read_text(encoding="utf-8").replace('name = "Demo"', f'name = "{name}"')
    text = text.replace('category = "Test"', f'category = "{category}"')
    if order is not None:
        text = f"order = {order}" + chr(10) + text
    (d / "plugin.toml").write_text(text, encoding="utf-8")


def test_order_then_name_then_unnumbered_last(tmp_path):
    _plugin(tmp_path, "a", "Zulu", 2)
    _plugin(tmp_path, "b", "Alpha", 2)
    _plugin(tmp_path, "c", "Mid", 1)
    _plugin(tmp_path, "d", "Beta")
    _plugin(tmp_path, "e", "Aardvark")
    _plugin(tmp_path, "f", "Other", 0, category="Another")
    got = [(m.category, m.name) for m in discover(tmp_path)]
    assert got == [("Another", "Other"), ("Test", "Mid"), ("Test", "Alpha"), ("Test", "Zulu"),
                   ("Test", "Aardvark"), ("Test", "Beta")]


def test_order_must_be_a_whole_number(tmp_path):
    d = make_plugin(tmp_path, "x")
    p = d / "plugin.toml"
    p.write_text('order = "first"' + chr(10) + p.read_text(encoding="utf-8"), encoding="utf-8")
    (m,) = discover(tmp_path)
    assert m.error and "order" in m.error
