# Compare selected fields and trace where values came from

Copy [mist_config.py](../examples/mist_config.py) beside your Python tool. It uses the standard library and takes already fetched objects. No request is sent.

Start with the server's derived view where available. For a WLAN, inspect a limit together with the switch that enables it. These inputs are synthetic.

```python
from mist_config import MISSING, changed_fields, resolve_field

derived = {"wlan_limit_down": 5000, "wlan_limit_down_enabled": False}
limit = resolve_field(
    "wlan_limit_down",
    layers=[("derived", derived)],
    enabled_by="wlan_limit_down_enabled",
)
assert limit.value == 5000
assert limit.enabled is False
assert limit.active_value is MISSING
assert changed_fields(
    derived,
    {**derived, "wlan_limit_down_enabled": True},
    fields=["wlan_limit_down", "wlan_limit_down_enabled"],
) == ("wlan_limit_down_enabled",)
```

A derived value alone cannot establish who configured it. Compare explicit views separately. Only for fields documented to inherit independently, supply named applicable layers in verified priority order, highest first. For example, with synthetic layers:

```python
result = resolve_field(
    "limit",
    enabled_by="on",
    layers=[("override", {"on": True}), ("baseline", {"limit": 50, "on": False})],
)
assert (result.active_value, result.source, result.enabled_source) == (
    50,
    "baseline",
    "override",
)
```

An absent key falls through. A present null or zero wins. An absent or non-boolean gate yields `enabled is None` and no active value. Without a gate the field is unconditional. Check `is MISSING` before serializing. Pass nested fields as tuples such as `("radio", "band")`. A non-object parent stops lookup with an error. List order matters, dictionary order does not. Comparisons distinguish JSON boolean, integer and float encodings.

Do not use this model for replacement objects, partial arrays or unknown precedence. Keep the original views separate when the [cookbook](cookbook.md) calls for more evidence. Compare only relevant fields and build any write from a separate allowlist of verified writable properties.
