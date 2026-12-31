# Database setup, upgrades and backups

## Engines
- **Local:** SQLite file `instance/vision360.db`, created on first start.
- **Production:** PostgreSQL (Neon, Supabase or any server). Set `DATABASE_URL`. The main flows were tested here on PostgreSQL 16 with long names, evidence images, incidents, zones, cameras and reports.

## How tables are created (important)
There is **no Alembic migration system**. At startup the app runs `db.create_all()`, which **creates missing tables** and never changes existing ones. Every phase of this project added only new tables, so an existing database upgrades automatically and keeps its data.

If a future version changes an existing table (for example a new column), that needs a manual `ALTER TABLE` or a proper migration tool. **Always back up first.**

## Tables
Core: `user`, `site`, `analysis`, `incident`, `notification`. Worker records: `person_result`, `frame_result`. Incident tracking: `incident_info`, `incident_event`, `corrective_action`, `notification_meta`, `notification_read`, `site_staff`. Cameras: `camera`, `camera_secret` (encrypted), `camera_health`, `camera_event`, `analysis_camera`, `live_capture`. Zones: `zone`.

## Evidence storage
Annotated images and worker crops are stored **in the database** (private, behind login), not in object storage such as Supabase Storage. Free database tiers are small (Neon about 0.5 GB, Supabase about 500 MB) and each analysis adds roughly 100 to 500 KB. There is no automatic clean-up in this version: delete old analyses from the database or move to a larger plan when needed.

## Backups
```bash
# PostgreSQL
pg_dump "$DATABASE_URL" -Fc -f vision360-$(date +%F).dump
pg_restore --clean --no-owner -d "$DATABASE_URL" vision360-2026-01-01.dump
# SQLite (stop the app first)
cp instance/vision360.db backups/vision360-$(date +%F).db
```
Neon and Supabase also offer their own backups or point-in-time restore on some plans.

## Moving from SQLite to PostgreSQL
There is no automatic converter. Start fresh on PostgreSQL, or use a tool such as `pgloader`, then test the result.

## Useful checks
```bash
psql "$DATABASE_URL" -c '\dt'                                   # list tables
psql "$DATABASE_URL" -c 'select count(*) from analysis;'
```
