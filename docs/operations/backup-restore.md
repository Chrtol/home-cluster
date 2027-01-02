# Backup and Restore

## What is backed up

| Data | Tool | Schedule | Kept | Where |
|---|---|---|---|---|
| App volumes | Kopiur (Kopia) | Daily, during the 06:00 UTC hour | 7 daily, 4 weekly, 3 monthly | TrueNAS, `backup/kopia` |
| PostgreSQL (`postgres17`) | CloudNativePG with the Barman Cloud plugin | Daily base backup plus continuous WAL | 7 days | Garage, on TrueNAS |
| MariaDB (`mariadb-operator`) | mariadb-operator, SQL dump | Daily | 30 days | Garage, on TrueNAS |

**Off-site:** three TrueNAS rsync tasks copy everything to a Hetzner Storage Box each morning. Keep them
later than the app backups, which finish at 09:00 local time in summer. Otherwise the copy is a day behind.

**Not backed up on purpose:**
- etcd. Git and 1Password recreate the cluster's objects, and the backups above hold the data.
- Volumes that an app can rebuild, such as caches. An app is backed up only if its `ks.yaml` uses the `kopiur` component.

## Check the backups

```bash
kubectl get snapshots.kopiur.home-operations.com -A
kubectl get snapshotpolicies.kopiur.home-operations.com -A
kubectl get backups.postgresql.cnpg.io -n database
```

## Test a restore

This restores into a new volume and leaves the app alone. The example uses `actual` in `default`.

```yaml
apiVersion: kopiur.home-operations.com/v1alpha1
kind: Restore
metadata:
  name: actual-restore-test
  namespace: default
spec:
  credentialProjection:
    enabled: true
  source:
    fromPolicy:
      name: actual
  target:
    pvc:
      name: actual-restore-test
      storageClassName: csi-rbd-sc
      accessModes: ["ReadWriteOnce"]
      # At least the size of the original volume
      capacity: 5Gi
```

Save it as `restore-test.yaml`, then:

```bash
kubectl create -f restore-test.yaml
kubectl get restores.kopiur.home-operations.com -n default -w
```

Mount the new volume in a temporary pod and check the files. Then delete the `Restore` and the
`actual-restore-test` volume.

## Restore an app

**This overwrites the app's current data.** If any of it might still be useful, run the test
restore above first and compare.

1. Stop Flux from starting the app again, then stop the app:

   ```bash
   flux suspend kustomization actual -n default
   flux suspend helmrelease actual -n default
   kubectl scale deployment actual -n default --replicas=0
   ```

2. Choose a snapshot. Leave out `offset` and `asOf` for the newest one. `offset: 1` is the one
   before it, and `asOf` takes a timestamp.

   ```bash
   kubectl get snapshots.kopiur.home-operations.com -n default
   ```

3. Create the restore with `kubectl create -f`:

   ```yaml
   apiVersion: kopiur.home-operations.com/v1alpha1
   kind: Restore
   metadata:
     name: actual-restore
     namespace: default
   spec:
     credentialProjection:
       enabled: true
     source:
       fromPolicy:
         name: actual
         # offset: 1
     target:
       pvcRef:
         name: actual
     options:
       # Also removes files that are not in the snapshot
       enableFileDeletion: true
   ```

4. When the `Restore` shows `Completed`, start the app and hand it back to Flux:

   ```bash
   kubectl scale deployment actual -n default --replicas=1
   flux resume helmrelease actual -n default
   flux resume kustomization actual -n default
   ```

5. Check the app, then delete the `Restore`.

The policy has the app's name. The volume usually does too; if not, `KOPIUR_PVC` in the app's
`ks.yaml` names it.

### Mydia's first start after the Rust rewrite (untested)

Keep Mydia scaled to zero in Git until you have a fresh Kopiur snapshot of `/config` and a
separate `pg_dump` of the Mydia database. The server migrates PostgreSQL on startup and
only takes automatic backups for SQLite. Check `/config/config.yml` on a restored copy
before starting. The new server reads this file even in Docker.

Keep the existing signing keys. Schedule the first start for a quiet period and monitor
NAS traffic while Mydia analyses the library. If you need to roll back after the new
server writes to PostgreSQL, stop Mydia in Git and restore both backups before starting
the Elixir release with its original startup command.

## Restore PostgreSQL

This creates a second cluster next to the live one, so you can check the data or copy one database
back.

### 1. Identify Database Backup
```bash
# List available backups, and the window you can restore to
kubectl get backups.postgresql.cnpg.io -n database
kubectl get objectstores.barmancloud.cnpg.io postgres17 -n database -o jsonpath='{.status.serverRecoveryWindow}'
```

### 2. Create Recovery Cluster

Save this as `recovery.yaml` and run `kubectl create -f recovery.yaml`.

```yaml
# Recovery cluster configuration
apiVersion: postgresql.cnpg.io/v1
kind: Cluster
metadata:
  name: postgres17-recovery
  namespace: database
spec:
  instances: 1
  # Same major version as the cluster the backup was taken from
  imageName: <imageName from cluster-v17/cluster.yaml>
  storage:
    size: 80Gi
    storageClass: csi-rbd-sc
  postgresql:
    parameters:
      # Recovery refuses to start with a lower value than the source cluster had
      max_connections: "600"

  bootstrap:
    recovery:
      source: postgres17-backup
      # Optional: stop at a point in time instead of the end of the archived WAL
      # recoveryTarget:
      #   targetTime: "2026-12-13T12:00:00+01:00"

  externalClusters:
    - name: postgres17-backup
      plugin:
        name: barman-cloud.cloudnative-pg.io
        parameters:
          barmanObjectName: postgres17
          serverName: postgres19-v1
```

The cluster name `postgres17` stays the same across upgrades. Match the recovery image to the
major version of the chosen backup. Use `postgres19-v1` for PostgreSQL 19 or `postgres18-v1`
with a PostgreSQL 18 image for a recovery point before the upgrade. The older `postgres17-v2`
set ends on 2026-10-19. WAL replay cannot cross a major upgrade.

For an in-place major upgrade, move the old major to the target Debian release first. After
all instances are healthy, change the major version and the plugin's archive name together.
Review the upgrade log and any SQL scripts generated on the new primary. Check extension
versions in each database and handle any requested index rebuilds before relying on those
indexes. Refresh planner statistics with `vacuumdb --all --analyze-in-stages --missing-stats-only`
followed by `vacuumdb --all --analyze-only` using the new major's client.
Check that a new base backup completes before relying on the new recovery window.
The extension updates and both statistics passes were tested on 2027-01-02. Recovery from
the PostgreSQL 19 archive remains untested.

### 3. Verify Recovery
```bash
# Check cluster status
kubectl get cluster postgres17-recovery -n database

# Verify database connectivity
kubectl exec -it postgres17-recovery-1 -n database -- psql -U postgres -c "\l"
```

The network policy covers only `postgres17`, so apps can reach the recovery cluster without changes.

## Restore MariaDB

This creates a second server next to the live one and fills it from the newest dump, so you can check
the data or copy a database back. Save it as `mariadb-recovery.yaml` and run
`kubectl create -n database -f mariadb-recovery.yaml`.

```yaml
apiVersion: k8s.mariadb.com/v1alpha1
kind: MariaDB
metadata:
  name: mariadb-recovery
spec:
  # Same version as the live server
  image: <image from mariadb-operator/instance/mariadb.yaml>
  rootPasswordSecretKeyRef:
    name: mariadb-recovery-root
    key: password
    generate: true
  storage:
    size: 8Gi
    storageClassName: csi-rbd-sc
  bootstrapFrom:
    backupContentType: Logical
    # Optional: use the dump closest to this time instead of the newest
    # targetRecoveryTime: 2026-12-13T12:00:00Z
    s3:
      bucket: mariadb-backup
      prefix: mariadb-operator
      endpoint: garage-operated.database.svc.cluster.local:3900
      region: homelab
      tls:
        enabled: false
      accessKeyIdSecretKeyRef:
        name: mariadb-backup-s3-credentials
        key: ACCESS_KEY
      secretAccessKeySecretKeyRef:
        name: mariadb-backup-s3-credentials
        key: SECRET_KEY
```

It is done when the `MariaDB` shows `Ready` and its `BackupRestored` condition is `True`. Delete the
`MariaDB` afterwards, then check for a leftover `storage-mariadb-recovery-0` volume and
`mariadb-recovery-root` secret.

**Logins are not in the dump.** The `User` and `Grant` resources in Git recreate them on the live server.
A login that isn't in Git, such as the old `booklore` one, is lost.

**Tested on 2026-12-29:** every table came back with the same number of rows as the live server. Decimal
numbers can differ in the sixth or seventh digit, because the dump rounds them. `targetRecoveryTime` is
untested.

## Rebuild the whole cluster

You need the SOPS age key and access to 1Password. Neither is in Git, and without them the
secrets and the backup passwords can't be read.

1. Generate the Talos configuration with `talos/genconfig.sh`, apply it to the nodes and bootstrap
   etcd.
2. Run `scripts/bootstrap-apps.sh`. Flux then deploys everything else from Git.
3. If TrueNAS was lost too, copy the backups back from Hetzner before Flux deploys the apps. See
   "Restore from Hetzner" below.
4. Restore Garage, because the PostgreSQL and MariaDB backups are stored in it. See below.
5. Restore PostgreSQL before the apps that use it. In `cluster-v17/cluster.yaml`, replace
   `bootstrap.initdb` with the `bootstrap.recovery` and `externalClusters` blocks above, and give
   the `serverName` under `plugins` a new value. Barman refuses to archive into a folder that
   already holds another cluster's backups.
6. Restore MariaDB: add the `bootstrapFrom` block above to `mariadb-operator/instance/mariadb.yaml`
   before Flux creates the server. This is untested on the live server's own manifest.
7. Restore each app volume as described above.

**Watch out:** each app takes a snapshot as soon as its schedule is created. On a rebuilt cluster
that snapshot is of an empty volume, and it becomes the newest one. Use `asOf` with a time from
before the rebuild.

### Restore Garage

Garage keeps its data in two places, and needs both:

- The index is on Ceph, in the volume `metadata-garage-operated-storage-0-0`. Kopiur backs it up
  with the policy `garage-operated`.
- The objects are on the NAS, in a `pvc-...` folder under `cf-nas/s3/operated`. A rebuilt cluster
  creates a new, empty folder next to the old one. **Don't delete the old folder.**

**You lose everything written after the last index backup, up to a day.** Newer objects are still on
the NAS, but the restored index doesn't know them. That includes the PostgreSQL WAL, so PostgreSQL
also ends at that time. If only PostgreSQL is lost, the live Garage still has the newest WAL.

1. Suspend the Kustomizations `garage-operator` and `garage-operated-cluster` and the HelmRelease
   `garage-operator`, all in `database`. Scale the deployment `garage-operator` to 0, then the
   StatefulSet `garage-operated-storage-0`.
2. Restore the index as in "Restore an app", step 3, in the namespace `database`. The policy is
   `garage-operated` and the volume is `metadata-garage-operated-storage-0-0`. Use `asOf` with a
   time from before the rebuild.
3. On the NAS, copy the contents of the old `pvc-...` folder into the new one, and keep the owner
   (1000:1000). This can take hours.
4. Scale both back to 1 and resume all three. Check that the bucket `postgres-wal` has objects
   before you restore PostgreSQL.

If Garage can't open the index, restore an older snapshot. Garage also keeps its own copies in the
`snapshots` folder of that volume, but starting from one of those is untested.

**Tested on 2026-12-27** with a separate Garage on a restored index and a copy of the objects:
Garage started without repair, and PostgreSQL restored from it in about 8 minutes. Steps 1 and 4 are
untested, because they would have stopped the live Garage.

Step 3 may not be needed. The test Garage opened its objects through a `PersistentVolume` that named
an existing folder (`share` plus `subDir`). Giving garage-operator a volume like that is untested.

### Restore from Hetzner

You need the Storage Box login and the Kopia password. Keep both somewhere that works without the
cluster and the NAS.

The order is fixed: Kopia holds the Garage index, and Garage holds the PostgreSQL backups. The Garage
objects are useless without that index.

**Tested on 2026-12-28** without the cluster: app volumes, the Garage index, Garage, then every
PostgreSQL database. PostgreSQL took about 6 minutes once Garage was running. The download takes most of
the time: 72 GB took 55 minutes, and a full recovery needs all of the Garage objects.

**Watch out:** the restored index contains the live Garage's node key. Never start a test copy on a network
that can reach the live one.

## Alerts

- PostgreSQL: `PostgresBackupFailed`, `PostgresBackupStale`, `PostgresBackupMetricsAbsent` and
  `PostgresWALArchivingFailing`
- App volumes: the rules that ship with the Kopiur chart
- Off-site: the `HetznerStorageBox*` alerts
