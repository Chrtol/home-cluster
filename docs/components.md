# Reusable Components

Kustomize `Component`s under `kubernetes/components/` that apps pull in via their
Flux Kustomization (`ks.yaml`). They are driven by Flux post-build variable
substitution:

```yaml
# kubernetes/apps/<ns>/<app>/ks.yaml
spec:
  components:
    - ../../../../components/<name>
  postBuild:
    substitute:
      APP: *app
      # component-specific variables, see each section
```

Conventions that apply to every component:

- `APP` is always required; most other variables default to `${APP}` via nested
  defaults (`${VAR:=${APP}}`), so the common case needs no extra variables.
- Components render into the app's namespace (`targetNamespace` on the ks). A
  component can never create cross-namespace resources.
- Components cannot patch paths containing `${APP}` (kustomize patches run before
  substitution). Components that need to change HelmRelease values therefore ship
  a values-fragment ConfigMap the app references via `spec.valuesFrom`.
- Never use an empty string as a variable default (`${VAR:=}`): kustomize strips
  quotes at build time and the empty substitution renders as YAML `null`.

| Component | Purpose | Extra wiring in the app |
|---|---|---|
| `cnpg` | Postgres init + client label | `valuesFrom` in HelmRelease |
| `cnpg-async-commit` | Turn off `synchronous_commit` for apps with re-derivable data | second `valuesFrom` after the `cnpg` one |
| `dragonfly` | Dragonfly client label | `valuesFrom` in HelmRelease |
| `cnpg-tls` | Mirror CNPG CA for TLS verification (dormant) | mount `cnpg-ca` secret |
| `kopiur` | Kopia backup of the app PVC to the `nas` ClusterRepository | namespace needs a `nas-kopia` PVC and must be in the repository's `allowedNamespaces` |
| `kubevirt-root` | Seed a VM root disk on the app's `ceph-rbd` PVC from an OCI image | set `VM_ROOT_IMAGE`; use with `ceph-rbd` |
| `ceph-rbd` | RWO PVC on Ceph RBD | reference the PVC |
| `cephfs` | PVC on CephFS | reference the PVC |
| `oidc-application` | Authentik OIDC provider + groups | consume generated secret |
| `proxy-application` | Authentik proxy provider | none |
| `ext-auth` | HTTPRoute + Envoy ext-auth via Authentik | none (replaces app route) |
| `route-timeout` | Raise (or disable) Envoy's 15s route response timeout | none |
| `s3-bucket` | Garage bucket + key (operator CRs) on garage-operated | consume `${APP}-s3-credentials` |
| `s3-bucket/cors` | PutBucketCors Job (browser-upload apps) | opt-in add-on; set `CORS_SUBDOMAIN` |
| `repos/app-template` | app-template OCIRepository | `chartRef` |
| `common` | namespace + cluster secrets | used by namespace kustomizations |
| `ghcr-pull` | GHCR pull secret, one per namespace | used by namespace kustomizations; reference `ghcr-pull` |
| `nas-scaler` | KEDA stops the app's Deployment when the NAS NFS port has been unreachable for `NAS_SCALER_WINDOW` (default `5m`) and starts it on the first successful probe | ks `dependsOn` `keda` in `observability`; set `NAS_SCALER_TARGET` if the Deployment isn't named `${APP}` |
| `vpn-egress` | Cilium egress kill switch for gluetun-sidecar pods: cluster + WireGuard UDP 51820 only | none; set `VPN_CONTROLLER` if the app-template controller key isn't `${APP}` |

---

## Database: `cnpg`

Replaces the hand-rolled `postgres-init` initContainer and `INIT_POSTGRES_*`
ExternalSecret block. Creates:

1. **ExternalSecret** `${APP}-initdb` → secret `${APP}-initdb-secret` with
   `INIT_POSTGRES_{DBNAME,HOST,PORT,USER,PASS,SUPER_PASS}`.
2. **ConfigMap** `${APP}-cnpg-values` — an app-template values fragment that adds
   the `init-db` initContainer (image pinned once, Renovate-annotated) and stamps
   the `db.home.arpa/postgres: "true"` pod label via `defaultPodOptions.labels`.

The pod label is the access mechanism: the CNPG NetworkPolicy admits port 5432
only from pods carrying it, so pulling in this component grants database access
by construction — no policy edits per app.

### Variables

| Variable | Default | When to override |
|---|---|---|
| `APP` | — | always required |
| `DB_NAME` | `${APP}` | multi-DB apps (space-separated: `radarr_main radarr_log`) or non-app-named DBs (`paperless-main`) |
| `DB_USER` | `${APP}` | role name differs from app (`reptiletracker`) |
| `DB_OP_ITEM` | `cloudnative-pg` | app has its own 1Password item holding its DB password |
| `DB_PASS_FIELD` | `POSTGRES_PASS` | field name inside `DB_OP_ITEM`, e.g. `KAN_POSTGRES_PASS` |
| `DB_CONTROLLER` | `${APP}` | app-template controller key differs (immich's is `server`) |

### How to use

`ks.yaml`:

```yaml
spec:
  components:
    - ../../../../components/cnpg
  postBuild:
    substitute:
      APP: *app
      DB_OP_ITEM: *app                  # app's own 1Password item
      DB_PASS_FIELD: MYAPP_POSTGRES_PASS
```

`helmrelease.yaml` — reference the values fragment and remove the local
initContainer + `INIT_POSTGRES_*` keys:

```yaml
spec:
  valuesFrom:
    - kind: ConfigMap
      name: ${APP}-cnpg-values
```

The app's own `values:` merge over the fragment, so anything it defines
(including a replacement `initContainers.init-db`) wins.

### Edge cases

- **`INIT_POSTGRES_USER_FLAGS` / `INIT_POSTGRES_EXTENSIONS`** are deliberately
  not parameterised (empty defaults render as YAML null). immich keeps them in
  its own secret and overrides the initContainer `envFrom` list in its values.
  Note: the current postgres-init image ignores `INIT_POSTGRES_EXTENSIONS`
  entirely — immich's extensions exist from an older image; a from-scratch
  restore must create them manually.
- **Apps not on app-template** (grafana) can use the ExternalSecret but
  must wire the initContainer and pod label through their own chart values.
- **Always set `DB_OP_ITEM` and `DB_PASS_FIELD`**: the defaults point at the
  password of the shared `app` role, not one that belongs to the app.

### Verification after migrating an app

A rendered manifest is not proof and pod status is not proof. Confirm on the wire:

```bash
kubectl exec -n database <postgres17-primary> -c postgres -- \
  psql -U postgres -tAc "SELECT DISTINCT datname, usename, client_addr FROM pg_stat_activity WHERE datname = '<db>'"
```

## Database: `cnpg-async-commit`

Adds an initContainer that sets `synchronous_commit = off` on every database in
`DB_NAME`. Commits stop waiting for the WAL flush, so a crash can lose the last few
hundred milliseconds of writes but never corrupts. Only for apps whose data can be
rebuilt, such as the *arrs.

Needs the `cnpg` component, and its fragment must come after the `cnpg` one:

```yaml
spec:
  valuesFrom:
    - kind: ConfigMap
      name: ${APP}-cnpg-values
    - kind: ConfigMap
      name: ${APP}-cnpg-async-commit-values
```

Removing the component does not turn the setting back on; that takes
`ALTER DATABASE <db> RESET synchronous_commit`.

## Database: `dragonfly`

Declares "this app is a Dragonfly client". Creates **ConfigMap**
`${APP}-dragonfly-values` stamping the `db.home.arpa/dragonfly: "true"` pod
label; the `dragonfly-allow-clients` NetworkPolicy admits port 6379 from pods
carrying it. Same `valuesFrom` wiring as `cnpg`:

```yaml
spec:
  components:
    - ../../../../components/dragonfly
  # helmrelease.yaml:
  valuesFrom:
    - kind: ConfigMap
      name: ${APP}-dragonfly-values
```

`REDIS_URL`s stay hand-written in each app's ExternalSecret (apps consume redis
config in incompatible shapes). Logical DB indexes are manually assigned — check
`redis-cli info keyspace` on `dragonfly-0` for collisions before picking one.
The dragonfly-operator regenerates its own same-namespace-only policy on 6379;
the repo-managed policy is additive alongside it — never replace the
operator-managed one.

## Database: `cnpg-tls` (dormant)

Mirrors the CNPG CA (`postgres17-ca`) into the app's namespace as secret
`cnpg-ca`, via the `cnpg-ca` ClusterSecretStore
(`kubernetes/apps/external-secrets/cnpg-ca/`). This is the opt-in path to
`sslmode=verify-full` — actual MITM protection, where `require` /
`rejectUnauthorized:false` only stop passive sniffing.

Proven working (VERIFY-FULL-OK, TLSv1.3; CA re-syncs ~8s after change, Reloader
restarts the app) but **currently unused**: every TLS-capable app ended up on a
non-verifying mechanism, and each app needs a *different* TLS knob — do not try
to generalise one (that caused the outline/postiz crashloop). Candidates for
adoption are the libpq-family apps (grafana, authentik, mealie, *arrs). CNPG's
CA renews in place; confirm the mirror +
Reloader survive that rotation before promoting this component.

## `kopiur`

Kopia backup of the app's PVC into the shared `nas` ClusterRepository
(`kopiur-system`, filesystem repository on the NAS at `backup/kopia`). Creates a
SnapshotPolicy (7d/4w/3m retention, zstd) and a SnapshotSchedule (`H 6 * * *`: a
stable per-app minute in the 06:00Z hour, first snapshot immediately on creation).
No per-app Secret — the repository password is projected in for each run. The
repository caps concurrent movers at 2, so schedules never need hand-staggering.

Prerequisites per namespace: a `nas-kopia` PVC (in `apps/<ns>/nas/app/nas.yaml`)
and the namespace listed in the ClusterRepository's `allowedNamespaces`.

| Variable | Default |
|---|---|
| `KOPIUR_PVC` | `${APP}` |
| `KOPIUR_SNAPSHOTCLASS` | `csi-rbd-sc` |
| `KOPIUR_CACHE_CAPACITY` | `1Gi` |

To exclude paths, patch `spec.files.ignoreRules` on the SnapshotPolicy from the
app's ks. An explicit list replaces kopiur's five default OS-artifact excludes, so
restate them.

## `ceph-rbd` / `cephfs`

Standalone PVC on Ceph. Variables (`CEPH_RBD_*` / `CEPHFS_*`):
`*_CLAIM_NAME` (default `${APP}`), `*_CAPACITY` (default `1Gi`),
`*_ACCESSMODES` (default `ReadWriteOnce`), `*_STORAGECLASS`
(defaults `csi-rbd-sc` / `csi-cephfs-sc`).

## `kubevirt-root`

Creates a HelmRelease named `${APP}` with a Job that converts the qcow2 image in
`VM_ROOT_IMAGE` (an OCI image holding `/disk/disk.img`) to a raw `disk.img` on the PVC
named `${APP}`. An existing `disk.img` is never replaced, so a new image does not change
a running VM. The component also turns off Flux pruning for that PVC, because deleting the
claim deletes the disk. Give it its own `ks.yaml`, as in `kubernetes/apps/ai/t3-code/vm/disk`.

## `oidc-application`

Creates an Authentik OIDC provider + application via blueprint, a
`bp-${APP}-users` group, and stores client credentials in
`${APP}-oidc-authentik-application`.

Required: `APP`, `SUBDOMAIN`, `GROUP` (Authentik UI category), `DESCRIPTION`,
`REDIRECT_PATH`. Optional: `DISPLAY_NAME` (defaults `${APP}`), `ICON_URL`,
`OIDC_SECRET_NAMESPACE` (defaults `security`; set to the app namespace for
direct secret access), `OIDC_CLIENT_ID` (a fixed client ID for apps that need it
as a literal, such as Silo; set it before the first deploy). Callback settings:

| Variable | Purpose and default |
| --- | --- |
| `OIDC_REDIRECT_URI` | Full primary callback URI, including scheme and any port. When unset or empty, assemble the HTTPS URI from the three client settings below. |
| `OIDC_CLIENT_SUBDOMAIN` / `OIDC_CLIENT_DOMAIN` / `OIDC_CLIENT_PATH` | Primary callback parts; default to `SUBDOMAIN` / `SECRET_DOMAIN` / `REDIRECT_PATH`. A full `OIDC_REDIRECT_URI` takes precedence. |
| `OIDC_INTERNAL_SUBDOMAIN` | Application-host callback at `https://${OIDC_INTERNAL_SUBDOMAIN}.${SECRET_DOMAIN}${REDIRECT_PATH}`; defaults to `SUBDOMAIN`. |
| `OIDC_EXTRA_REDIRECT_URI` | Another full callback URI, independent of the primary host, scheme and port. When unset or empty, repeat the resolved primary URI. |

`SUBDOMAIN` controls the application launch URL. It does not need to match the
OAuth client's callback hostname.

Set `OIDC_INTERNAL_SUBDOMAIN` when the app is reachable on a host that differs
from `SUBDOMAIN` — e.g. exposed on both gateways where the internal route uses a
different hostname (`files.*` external vs `filebrowser.*` internal) and the app
derives its OIDC callback from the request origin (Filebrowser Quantum does), so
the internal host must be a registered redirect URI or login fails with
`redirect_uri` mismatch. Left at its default it duplicates the primary URI,
adding no new allowed callback destination.

Set callback variables in the consuming Flux Kustomization's
`spec.postBuild.substitute` map. The existing component handles this directly;
no additional component or Authentik UI edit is needed. This Mealie MCP example
sets the primary callback to Claude's hosted connector and the extra callback
to native Codex with a fixed local port:

```yaml
spec:
  postBuild:
    substitute:
      SUBDOMAIN: mealie-mcp
      REDIRECT_PATH: /auth/callback
      OIDC_CLIENT_SUBDOMAIN: claude
      OIDC_CLIENT_DOMAIN: ai
      OIDC_CLIENT_PATH: /api/mcp/auth_callback
      OIDC_EXTRA_REDIRECT_URI: http://127.0.0.1:3334/callback/GM9JxlC1cKVy
```

Keep the app's existing component reference and other required substitutions.
The split client settings avoid a literal domain in Git and now populate the
**first** redirect URI. They can instead be overridden with a fully resolved
`OIDC_REDIRECT_URI`, supplied directly or through `substituteFrom`. The primary
and extra URI variables are independent; neither rewrites the other callback.
The existing application-host callback is also retained.

Flux supports nested defaults in component templates, but does not recursively
expand placeholders inside the value supplied for a substitution variable.
Supply resolved values for `OIDC_REDIRECT_URI` and `OIDC_EXTRA_REDIRECT_URI`;
do not put `${SECRET_DOMAIN}` or other unresolved placeholders inside those
values. Use the split host variables when the component should assemble a URI
from domain variables. URI values are exact callbacks, not regexes. When neither
full URI nor client host overrides are set, the primary and extra callbacks
both default to `https://${SUBDOMAIN}.${SECRET_DOMAIN}${REDIRECT_PATH}`.

Authentik matches these URIs strictly, including the port. Codex prints a
portless loopback registration URL but inserts a listener port into the actual
authorization request. To use the exact URI above, merge these settings into
the existing OAuth table in the client host's Codex configuration, preserving
its `client_id`:

```toml
[mcp_servers.mealie.oauth]
callback_url = "http://127.0.0.1:3334/callback/GM9JxlC1cKVy"
callback_port = 3334
```

Set both values: a port inside `callback_url` does not select the listener port.
The callback suffix shown is specific to the Mealie MCP endpoint; use the suffix
Codex generates for another endpoint. A changed server URL can change it.

This fixes redirect matching only. Adding a callback does not change the
provider's `confidential` client type: it still requires a client secret at the
token endpoint. Native Codex has no documented pre-registered client-secret
setting, so its authentication remains blocked until client compatibility is
resolved. Do not treat this callback example as a complete working native
OAuth setup. Clients that need refresh tokens should also set
`OIDC_EXTRA_SCOPE: offline_access` and request that scope during login; Mealie
MCP already does so.

The stock `profile` scope already sends a `groups` claim with the user's
authentik group names, so apps can gate access or admin on group names as-is.

Do NOT try to add another claim or an inherited admin group via component
variables: the wrenix chart's static `scopes`/`groups` lists can't take
colon/apostrophe-laden envsubst defaults (it breaks the Flux postBuild render with
`YAMLToJSON: did not find expected key`). Add those through a per-app blueprint
patch instead — see the `blueprint-patch.yaml` grant_types pattern.

Consume in the app:

```yaml
env:
  OIDC_CLIENT_ID:
    secretKeyRef:
      name: ${APP}-oidc-authentik-application
      key: clientID
  OIDC_CLIENT_SECRET:
    secretKeyRef:
      name: ${APP}-oidc-authentik-application
      key: clientSecret
  OIDC_ISSUER: "https://sso.${SECRET_DOMAIN}/application/o/${APP}/"
```

Authentik's stock `email` mapping always sends `email_verified: false`, and some apps
refuse such logins. For those, set `OIDC_EXTRA_SCOPE: email_verified` and request that
scope too. The mapping lives with Pingvin Share, in
`kubernetes/apps/default/pingvin-share/app/blueprint-verified-email.yaml`; move it
somewhere shared when a second app needs it. Don't use it for an app that links accounts
by email address, because Authentik hasn't verified the address.

Access control: users must be in a bound group (`bp-${APP}-users`; `authentik
Admins` is always bound). Group bindings control both authentication and
dashboard visibility. Common callback paths: Outline `/auth/oidc.callback`,
KAN `/api/auth/callback/oidc` (`/api/auth/oauth2/callback/oidc` before 0.9.0), Paperless
`/accounts/oidc/authentik/login/callback/`, Grafana `/login/generic_oauth`.

## `proxy-application`

Same blueprint chart as `oidc-application`, but a `forward_single` proxy
provider — for apps with no native OIDC that sit behind Authentik forward auth.
Required: `APP`, `SUBDOMAIN`, `GROUP`, `DESCRIPTION`. Optional: `DISPLAY_NAME`,
`PROXY_ADMIN_GROUP`, `ICON_URL`. Pairs with `ext-auth` below.

## `ext-auth`

Envoy Gateway forward-auth wiring: an HTTPRoute (with the
`/outpost.goauthentik.io` callback routed to the embedded outpost) plus a
SecurityPolicy pointing ext-auth at Authentik.

Required: `APP`, `EXT_AUTH_PORT`. Optional: `EXT_AUTH_HOST` (default `${APP}`),
`EXT_AUTH_SERVICE` (default `${APP}`), `EXT_AUTH_GATEWAY` (default `internal`),
`EXT_AUTH_DNS_TARGET` (set `external.${SECRET_DOMAIN}` for external apps),
`EXT_AUTH_HTTPROUTE_NAME`. `EXT_AUTH_GATUS_GROUP` and `EXT_AUTH_GATUS_PROBE` set the
uptime check; the default alerts if the hostname resolves in public DNS, so external apps
need an HTTP check instead (example in the component's `httproute.yaml`). The app must NOT define its own route for the same
hostname.

### ESPHome Device Builder behind forward auth

First setup and recovery are **untested**. Grant access only to trusted firmware administrators.
Anyone with dashboard access can build firmware containing Wi-Fi credentials and device keys.
Keep downloaded binaries private.

Before deploying, reserve a DHCP address for the ATOM Lite's Wi-Fi interface. The owner must
populate the `esphome` item in 1Password with the fields declared in the
[ExternalSecret](../kubernetes/apps/default/esphome/app/externalsecret.yaml). Use the reserved
IP for the address and a unique Base64-encoded 32-byte key for both the native API and encrypted
updates. The builder needs the reservation to reach the device across VLANs without multicast
discovery. Allow the builder to reach TCP 3232 for uploads and TCP 6053 for logs. Allow Home
Assistant to reach TCP 6053 from every node where it can run.

Edit the managed device YAML in Git. The dashboard can build it but cannot save changes to the
mounted file. Use a trusted workstation and a USB data cable for the first install, after checking
that the board's current firmware can be replaced. Add the device to Home Assistant by IP and
verify new Bluetooth advertisements. The builder can be offline during normal sensor operation.

Changing the key in 1Password alone leaves the board on its old key and blocks encrypted
uploads. Keep the old key available for a planned rotation or recover over USB. Restoring the
builder's volume cannot restore keys or change firmware already running on a board.

## `s3-bucket`

A bucket and access key on the Garage cluster `garage-operated` in `database`, created
through [garage-operator](https://github.com/rajsinghtech/garage-operator) resources in the
app's own namespace:

- `GarageBucket` with `globalAlias: ${S3_BUCKET}`.
- `GarageKey` with read, write and owner rights on the bucket. It writes the secret
  `${APP}-s3-credentials` (`ACCESS_KEY`, `SECRET_KEY`, `BUCKET`, `ENDPOINT`, `REGION`).

```yaml
spec:
  components:
    - ../../../../components/s3-bucket
  dependsOn:
    - name: garage-operated-cluster
      namespace: database
  postBuild:
    substitute:
      APP: myapp
      NAMESPACE: default
      S3_BUCKET: myapp-data
```

The first app in a namespace also needs that namespace in the `GarageReferenceGrant`, in
`kubernetes/apps/database/garage/operator/cluster/referencegrant.yaml`.

The key is newly created, so this is for apps with no existing key. `ENDPOINT` is the
internal service (`garage-operated.database.svc:3900`), for S3 access from the app's
backend. For several buckets, use the component once per bucket with a different `APP`.

### `s3-bucket/cors` (optional add-on)

Apps whose **browser** uploads directly to S3 (presigned PUT, e.g. Outline) trigger a
CORS preflight the bucket must allow. The `GarageBucket` CRD has no CORS field, so
import `../../../../components/s3-bucket/cors` too: it runs a `PutBucketCors` Job
(stock `aws-cli`, the app's own `owner`-scoped key — no admin token needed) that
self-heals on reconcile.

Extra required: `CORS_SUBDOMAIN` (origin is built as `https://${CORS_SUBDOMAIN}.${SECRET_DOMAIN}`
— pass the SUBDOMAIN, not the full origin, because Flux `postBuild` does NOT expand a
`${SECRET_DOMAIN}` nested inside a `substitute:` value).
Optional overrides for non-component apps that keep creds in their own secret
(e.g. Outline's `outline-secret` with `AWS_*` keys): `CORS_SECRET_NAME`,
`CORS_ACCESS_KEY_KEY`, `CORS_SECRET_KEY_KEY`, `CORS_ENDPOINT`.
Server-side-upload apps (tempo, zipline) and browser-GET-only apps (Kan — presigned
GET is a CORS "simple request", no preflight) do NOT need this.

## `repos/app-template`

OCIRepository for the bjw-s `app-template` chart (single pinned version for the
whole cluster). Included by namespace-level kustomizations; app HelmReleases use
it via `chartRef: {kind: OCIRepository, name: app-template, namespace: flux-system}`.

## `common`

Namespace scaffolding: the namespace object plus SOPS-encrypted
`cluster-secrets` and age key. Used by namespace kustomizations, not by
individual apps.

## `route-timeout`

Envoy's default route response timeout is 15s and is NOT set anywhere in this
repo — a route with no `BackendTrafficPolicy` silently inherits it. Anything
slower gets a 504 with `response_flags=UT`, `response_code_details=response_timeout`,
which apps surface as a generic "try again later". Retrying never helps when the
work is reliably slower than the deadline.

```yaml
components:
  - ../../../../components/route-timeout
postBuild:
  substitute:
    APP: *app
```

| Variable | Default | When to override |
|---|---|---|
| `ROUTE_TIMEOUT_TARGET` | `${APP}` | HTTPRoute is not named after the app |
| `ROUTE_TIMEOUT_REQUEST` | `180s` | `0s` for long-lived streams (SSE, Socket.IO, MCP) |
| `ROUTE_TIMEOUT_CONNECT` | `10s` | rarely |

Two distinct cases, with opposite fixes:

- **Slow finite request** (indexer search fan-out: sonarr, radarr, bazarr,
  prowlarr) — raise the ceiling. The default 180s is right.
- **Long-lived stream** (`/api/stream`, `/socket.io/`, MCP `POST /mcp`) — set
  `ROUTE_TIMEOUT_REQUEST: 0s` to disable the cap. A large finite value only
  makes the disconnect less frequent, it does not fix it.

To find affected routes, grep the Envoy access logs for `response_timeout` and
group by `route_name`.

## `ghcr-pull`

Read-only GHCR pull secret `ghcr-pull` (`kubernetes.io/dockerconfigjson`) from
1Password item `ghcr`, field `GHCR_PULL_TOKEN` (a classic PAT, `read:packages`).
Like `common`, it is included by **namespace** kustomizations, never by an app's
`ks.yaml`: one secret per namespace with one owner, however many apps use it.

```yaml
# kubernetes/apps/<ns>/kustomization.yaml
components:
  - ../../components/common
  - ../../components/ghcr-pull
```

It renders a child Flux Kustomization `ghcr-pull` (dependsOn `onepassword-store`)
that creates the ExternalSecret, rather than the ExternalSecret itself, so
`cluster-apps` never applies a CRD kind that a cold cluster does not have yet. Its
`kustomizeconfig.yaml` makes the namespace transformer also set
`spec.targetNamespace` on every Flux Kustomization in the including namespace; that is
inert while each already targets its own namespace. Check with a `kustomize build`
of the namespace before and after.

Consumers reference the fixed name: `defaultPodOptions.imagePullSecrets: [{name:
ghcr-pull}]` in app-template, `spec.secretRef.name: ghcr-pull` on an
`ImageRepository` (which must live in `flux-system`).

## Troubleshooting

- **Variable didn't substitute**: `flux get ks <app> -n <ns>` then check
  `postBuild.substitute`. `${SECRET_DOMAIN}`-style variables come from
  `cluster-secrets`, which every app gets by
  [default](architecture.md#retry-and-timeout-defaults).
- **Component resource landed in the wrong namespace**: the ks
  `targetNamespace` overrides everything; components cannot place resources in
  another namespace.
- **HelmRelease ignores component values**: check `spec.valuesFrom` references
  `${APP}-cnpg-values` / `${APP}-dragonfly-values` and that the controller key
  (`DB_CONTROLLER`) matches the app's actual controller name.
- **OIDC secret missing**: `kubectl get hr -n <ns> <app>-oidc` and check the
  Authentik blueprint applied; verify user is in `bp-<app>-users` or `authentik
  Admins`.
