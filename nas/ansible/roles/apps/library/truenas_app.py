#!/usr/bin/python
"""Manage a TrueNAS custom app through the middleware. Needs root.

It uses the Python client, not `midclt`: TrueNAS's sudo logs subcommands and kills any that gets an
argument over 4 KB, such as a compose file.

CI logs are public, so results name the changed fields and never their live values.
"""
import json

import yaml
from ansible.module_utils.basic import AnsibleModule
from truenas_api_client import Client


def changed_fields(live, wanted, path=""):
    if isinstance(live, dict) and isinstance(wanted, dict):
        fields = []
        for key in sorted(set(live) | set(wanted), key=str):
            field = f"{path}.{key}" if path else str(key)
            if key in live and key in wanted:
                fields += changed_fields(live[key], wanted[key], field)
            else:
                fields.append(field)
        return fields
    return [] if live == wanted else [path]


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

    def run(what, cmd):
        rc, out, _ = module.run_command(cmd)
        if rc != 0:
            module.fail_json(msg=f"{what} failed for app {name} with exit code {rc}")
        return out

    def call(method, *args, job=False):
        try:
            with Client() as client:
                return client.call(method, *args, job=job)
        except Exception as e:
            # The error text can quote live settings, so only its type is shown.
            module.fail_json(
                msg=f"{method} failed for app {name} ({type(e).__name__}). "
                "Look in the TrueNAS web page under Apps and Jobs."
            )

    def finish(actions, fields=()):
        summary = f"{name}: {' + '.join(actions) or 'no change'}"
        if fields:
            summary += f" ({', '.join(fields)})"
        module.exit_json(
            changed=bool(actions),
            actions=actions,
            fields=list(fields),
            diff={"prepared": summary + "\n"} if actions else {},
        )

    def refuse_if_volumes():
        """TrueNAS deletes an app with `docker compose down -v`, which deletes its Docker volumes."""
        label = f"label=com.docker.compose.project=ix-{name}"
        volumes = run("docker volume ls", ["docker", "volume", "ls", "-q", "--filter", label]).split()
        containers = run("docker ps", ["docker", "ps", "-aq", "--filter", label]).split()
        if not containers:
            # A stopped app has none. Its volumes can lack the label, so an empty volume list proves nothing.
            module.fail_json(msg=f"Not removing {name}: it has no containers, so its storage can't be checked")
        out = run("docker inspect", ["docker", "inspect", "--format", "{{json .Mounts}}"] + containers)
        mounts = [m for line in out.splitlines() if line.strip() for m in json.loads(line) or []]
        declared = app["custom_app"] and call("app.config", name).get("volumes")
        if declared or volumes or any(m.get("Type") == "volume" for m in mounts):
            module.fail_json(msg=f"Not removing {name}: it has Docker volumes, and removing it would delete them")

    found = call("app.query", [["name", "=", name]])
    app = found[0] if found else None

    if module.params["state"] == "absent":
        if not app:
            finish([])
        refuse_if_volumes()
        if not module.check_mode:
            call("app.delete", name, {"remove_images": True, "remove_ix_volumes": False}, job=True)
        finish(["delete"])

    if app and not app["custom_app"]:
        module.fail_json(msg=f"{name} is a catalog app, not a custom app")

    compose = module.params["compose"]
    wanted = yaml.safe_load(compose)
    # TrueNAS stores the parsed YAML, so comments and formatting don't count as changes.
    fields = changed_fields(call("app.config", name), wanted) if app else []

    if not app:
        actions = ["create"]
    elif fields:
        # TrueNAS doesn't start a stopped app when it updates it.
        actions = ["update"] + (["start"] if app["state"] == "STOPPED" else [])
    elif app["state"] == "STOPPED":
        actions = ["start"]
    elif module.params["redeploy"] or app["state"] == "CRASHED":
        actions = ["redeploy"]
    else:
        actions = []

    if not module.check_mode:
        for action in actions:
            if action == "create":
                config = {"app_name": name, "custom_app": True, "custom_compose_config_string": compose}
                call("app.create", config, job=True)
            elif action == "update":
                call("app.update", name, {"custom_compose_config_string": compose}, job=True)
            else:
                call(f"app.{action}", name, job=True)

    finish(actions, fields)


if __name__ == "__main__":
    main()
