#!/usr/bin/python
"""Manage a TrueNAS custom app through the middleware (midclt). Needs root."""
import json

import yaml
from ansible.module_utils.basic import AnsibleModule


def main():
    module = AnsibleModule(
        argument_spec={
            "name": {"type": "str", "required": True},
            "state": {"type": "str", "default": "present", "choices": ["present", "absent"]},
            "compose": {"type": "str"},
            "redeploy": {"type": "bool", "default": False},
        },
        required_if=[("state", "present", ["compose"])],
        supports_check_mode=True,
    )
    name = module.params["name"]

    def call(method, *args, job=False):
        cmd = ["midclt", "call"] + (["--job"] if job else []) + [method]
        cmd += [a if isinstance(a, str) else json.dumps(a) for a in args]
        rc, out, err = module.run_command(cmd)
        if rc != 0:
            module.fail_json(msg=f"{method} failed for app {name}", stderr=err[-2000:])
        return None if job else json.loads(out)

    found = call("app.query", [["name", "=", name]])
    app = found[0] if found else None

    if module.params["state"] == "absent":
        if app and not module.check_mode:
            call("app.delete", name, {"remove_images": True, "remove_ix_volumes": False}, job=True)
        module.exit_json(changed=bool(app), action="delete" if app else "none")

    if app and not app["custom_app"]:
        module.fail_json(msg=f"{name} is a catalog app, not a custom app")

    compose = module.params["compose"]
    wanted = yaml.safe_load(compose)
    live = call("app.config", name) if app else {}

    # TrueNAS stores the parsed YAML, so comments and formatting don't count as changes.
    if not app:
        action = "create"
    elif live != wanted:
        action = "update"
    elif module.params["redeploy"] or app["state"] == "CRASHED":
        action = "redeploy"
    elif app["state"] == "STOPPED":
        action = "start"
    else:
        action = "none"

    if not module.check_mode:
        if action == "create":
            call(
                "app.create",
                {"app_name": name, "custom_app": True, "custom_compose_config_string": compose},
                job=True,
            )
        elif action == "update":
            call("app.update", name, {"custom_compose_config_string": compose}, job=True)
        elif action in ("redeploy", "start"):
            call(f"app.{action}", name, job=True)

    def text(config):
        return yaml.safe_dump(config, width=1000) if config else ""

    module.exit_json(
        changed=action != "none",
        action=action,
        diff={"before": text(live), "after": text(wanted)},
    )


if __name__ == "__main__":
    main()
