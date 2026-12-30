# NAS

TrueNAS settings are managed by Ansible in `nas/ansible/`. So far that covers the apps. The rest (shares,
cron jobs, rsync tasks, alerts, certificates) is still set by hand.

The Deploy NAS Configuration workflow runs when `nas/ansible/` changes, and once a day to undo changes made
by hand. Run by hand, it only shows the differences unless you untick `dry_run`.

**An app that isn't in Git is removed**, including one installed in the web UI, but only after every app in
Git is healthy. Folders on the pool are kept. TrueNAS deletes an app's Docker volumes along with it, so if an
app has any, or is stopped and can't be checked, the workflow stops before changing anything. Add that app to
Git, or back up its data and delete it by hand.

## Adding an app

1. Add `roles/apps/files/<name>/docker-compose.yml` and `roles/apps/tasks/<name>.yml`.
2. Add the name to `nas_apps` in `roles/apps/defaults/main.yml`.

To remove an app, take its name out of `nas_apps`. If a new app needs the port or address of an old one,
remove the old one first, in its own push.

## First setup

Untested. The workflow logs in with its own user, so that its key can be revoked separately.

1. Create an SSH key pair. Put the private key in 1Password, vault `Lab`, item `truenas`, field
   `NAS_ANSIBLE_SSH_PRIVATE_KEY`, in OpenSSH format.
2. In TrueNAS, create the user `ansible` with a home directory on the pool, the public key, a shell, password
   login disabled and "Allow all sudo commands with no password". Without a home directory on the pool,
   TrueNAS has nowhere to keep the key.

After a TrueNAS reinstall the host key changes. Update `nas/ansible/known_hosts`, or the login is refused.
