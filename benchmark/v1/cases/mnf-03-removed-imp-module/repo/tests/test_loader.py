from plugins.loader import load_value


def test_load_value(tmp_path):
    plugin = tmp_path / "plugin.py"
    plugin.write_text("ANSWER = 42\n")
    assert load_value(plugin, "ANSWER") == 42
