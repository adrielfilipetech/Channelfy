# Channelfy

A local YouTube dashboard built with Flask, PostgreSQL and AiraKit. Track channels and new uploads, compare public videos across channels, review comment threads and export PDF, Excel or PNG reports.

![Channelfy dashboard showing average likes and comments per video and seven channels ranked by view growth](docs/dashboard.png)

*All channels and metrics shown are fictional.*

## Run locally

Install Docker Compose. For a fresh installation, copy `.env.example` to `.env` and set a unique `POSTGRES_PASSWORD` before creating the database. Keep the existing file when upgrading.

```sh
docker compose up -d --build
```

Open [the dashboard](http://127.0.0.1:8740). Explore the demo or enable [YouTube Data API v3](https://console.cloud.google.com/apis/library/youtube.googleapis.com) and enter a restricted API key in Settings. Add a channel handle or video URL. Choose Portuguese, English, Spanish or French in Settings.

Add more keys in Settings with an optional note to identify each source. The dashboard and worker take turns using the active keys. Click the 24-hour request count to view attempts per key, including validation and failures. This counts requests, not Google quota units. Requests made before per-key logging and those for removed keys are grouped separately. An environment key is managed through `.env`.

The dashboard refreshes when PostgreSQL commits new snapshots. This does not change the YouTube polling interval. UI translations live in [interface.json](app/static/interface.json).

## Compare videos

Open **Videos → Compare** and select at least two videos. Choose from saved snapshots or paste public YouTube links one at a time. You can compare videos from the same channel or different creators without adding their channels.

Compare views, likes and comments side by side and export the results as PDF, Excel or PNG. Check each video's snapshot time. Linked videos use the YouTube API when added and again at export, so their counts may change.

## Data and backups

For manual upgrades, run `workdir=$(sh ops/maintenance-dir.sh update)` on the server. Save patches, logs and rollback files in `"$workdir"`. Each run creates a private directory under `~/channelfy-maintenance/`. Daily backup rotation leaves these files untouched.

- Keep Docker running for scheduled checks. History is kept indefinitely unless you remove the channel. The dashboard defaults to 28 days. Use a custom range for older data. Thumbnail frequency measures local observations, not viewer impressions.
- Download a PostgreSQL dump from Settings or use the daily 03:00 backup in `backups/` (default time zone `America/Sao_Paulo`). API keys and their optional notes are stored separately in the config volume.
- Settings lists automatic backups and their sizes in MB. Set `BACKUP_LIMIT` in `.env` to a positive integer (default 2), then run `docker compose up -d`. After each validated daily backup, only the newest configured number of daily files are kept. Manual downloads are separate.
- Intended for private localhost use. Never commit secrets, backups or exports.

Run tests with `docker compose exec -T web python -m unittest discover -s tests -v`. See [third-party notices](THIRD_PARTY.md).
