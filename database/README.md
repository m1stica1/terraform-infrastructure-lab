# Restore a missing order

Run this **only on the disposable lab**. The drill commits a deletion and a new order. Any replica can observe the intermediate totals. Let the drill finish before changing the infrastructure or running another writer.

```sh
docker exec til-dev-db sh /opt/til/drill.sh
```

Use the database container for your environment if it differs from `dev`. A successful run exits zero and prints one JSON record. Compare the measured `merged_total_cents` and `final_total_cents` with the expected values below. The archive size can change across builds.

| Phase | IDs in the live table | Total in cents |
| --- | --- | ---: |
| Take a custom-format `pg_dump` | 1, 2, 3 | 12,500 |
| Delete order 2 and insert order 9001 after the snapshot | 1, 3, 9001 | 8,200 |
| Recover order 2 from the archive | 1, 2, 3, 9001 | 14,000 |
| Remove only the test order 9001 | 1, 2, 3 | 12,500 |

Checking the row count alone misses the loss. [drill.sh](drill.sh) compares all IDs and amounts, restores the archive with `pg_restore` into a temporary database and copies back only the missing 5,800-cent order. It verifies the newer order survived before cleanup. It refuses to start with unexpected data and uses a file lock to serialize drills.

## If interrupted

Keep the data, reader credential and backup volumes together. Rerun the same command. A pending marker tells the script to reuse `/backups/orders.dump`. It can resume from either intermediate state above. If the table is already back at baseline it repeats the exercise using that archive. If a check fails, inspect the fixture and the backup before taking further action. A forced kill can leave a `til_restore_*` scratch database. Ordinary exits drop the one created by that run.

The next fresh drill replaces the previous archive. A separate local Docker volume protects this exercise from table deletion only. The archive assumes roles still exist on the original cluster. Recovery from host loss, role loss and point-in-time recovery need additional backups and testing.

## Credentials and service checks

[start.sh](start.sh) generates two independent passwords inside PostgreSQL's container at first boot. The admin file stays on the data volume. Only the reader file is shared with the applications, through a read-only mount for GID 10001. [init.sh](init.sh) runs once on an empty cluster. The reader has schema usage and table SELECT rights. An existing cluster with a missing password file fails startup to avoid generating a mismatched credential.

Every `GET /` and `GET /healthz` executes the aggregate query. A failed query returns HTTP 503 with null amounts. During the drill HTTP 200 means the database responded, even if an order is missing. Compare both the count and total to verify data integrity. Prometheus can still scrape `/metrics` on a database outage. The app sets `til_db_up` to zero and omits the order gauges until the query succeeds.
