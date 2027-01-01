"""The temporary New Year snow: on until Settings turns it off."""
from utils import config
from utils.static_assets import make_templates


def test_snow_is_on_until_turned_off(monkeypatch):
    def page():
        return make_templates().env.get_template("snow.html").render()

    monkeypatch.setattr(config, "get_setting", lambda key, default=None: default)
    assert 'class="snow"' in page()
    monkeypatch.setattr(config, "get_setting", lambda key, default=None: "false")
    assert 'class="snow"' not in page()
