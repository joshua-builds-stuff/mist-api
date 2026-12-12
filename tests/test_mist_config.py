import pytest

from examples.mist_config import MISSING, changed_fields, resolve_field


def test_independent_override_and_disabled_gate():
    layers = [("site", {"on": False}), ("parent", {"n": 42, "on": True})]
    result = resolve_field("n", layers=iter(layers), enabled_by="on")
    assert result.value == 42 and result.source == "parent"
    assert result.enabled is False and result.enabled_source == "site"
    assert result.active_value is MISSING
    assert "42" not in repr(result)


@pytest.mark.parametrize("value", [False, None, 0, "", [], {}])
def test_only_missing_falls_through(value):
    layers = [("a", {"obj": {"key": value}}), ("b", {"obj": {"key": 1}})]
    result = resolve_field(("obj", "key"), layers=layers)
    assert result.active_value is value
    assert result.source == "a" and result.enabled_source is None


@pytest.mark.parametrize("config", [{}, {"on": 1}, {"on": "false"}, {"on": None}])
def test_no_truthiness_or_assumed_defaults(config):
    result = resolve_field("n", layers=[("site", {"n": 5, **config})], enabled_by="on")
    assert result.enabled is None and result.active_value is MISSING
    absent = resolve_field("n", layers=[("site", {"on": True})], enabled_by="on")
    assert absent.active_value is MISSING and absent.source is None


def test_comparison_returns_only_selected_paths_in_input_order():
    assert changed_fields(
        {"a": True, "obj": {"b": [1, 2]}, "unselected": 2, "x": {"a": 1, "b": 2}},
        {"a": 1, "obj": {"b": [2, 1]}, "c": None, "x": {"b": 2, "a": 1}},
        fields=["x", "a", ("obj", "b"), "c"],
    ) == ("a", ("obj", "b"), "c")


def test_reject_ambiguous_parent_or_layers():
    with pytest.raises(ValueError):
        resolve_field(
            ("a", "x"), layers=[("site", {"a": None}), ("org", {"a": {"x": 1}})]
        )
    with pytest.raises(ValueError):
        resolve_field("a", layers=[("same", {}), ("same", {})])
    with pytest.raises(ValueError):
        changed_fields({}, {}, fields="name")
