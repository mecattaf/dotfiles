"""dsh's own `standard` toolset for `dsh hy`, within the fleet policy.

Usage: hy-preset.py <standard.patch.yml> <skills directory>

The policy turns dsh's plugin installer and web search off, and the chat
cannot start a session whose toolset still waits for the installer.
"""

import re
import sys

import yaml


class Js(str):
    """A `!!js` expression, kept as text."""


yaml.SafeLoader.add_constructor("tag:yaml.org,2002:js", lambda loader, node: Js(loader.construct_scalar(node)))
yaml.SafeDumper.add_representer(Js, lambda dumper, js: dumper.represent_scalar("tag:yaml.org,2002:js", str(js)))

# dsh writes YAML 1.2, where only true and false are booleans; PyYAML would read
# a bare `off` as False.
yaml.SafeLoader.yaml_implicit_resolvers = {
    key: [(tag, regexp) for tag, regexp in found if tag != "tag:yaml.org,2002:bool"]
    for key, found in yaml.SafeLoader.yaml_implicit_resolvers.items()
}
yaml.SafeLoader.add_implicit_resolver("tag:yaml.org,2002:bool", re.compile("^(true|false)$"), list("tf"))

with open(sys.argv[1], encoding="utf-8") as stream:
    patch = yaml.safe_load(stream)
config = patch[0]["insert"][0]["config"]
rows = {row["id"]: row for row in config["plugins"]}
rows["tool-web"]["config"]["search"] = False
rows["skill-filesystem"]["config"]["customSkillDirs"] = [sys.argv[2]]
off = ("tool-plugin-manager", "tool-plugin-market")
config["plugins"] = [row for row in config["plugins"] if row["id"] not in off]
yaml.safe_dump(patch, sys.stdout, sort_keys=False, allow_unicode=True)
