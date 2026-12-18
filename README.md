# NeuroRegen Tracker — Flask app

Live web dashboard version of the `neuroregen-tracker` notebook, built for deployment on a personal VPS/domain.

## Run locally

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python app.py
```

Visit `http://127.0.0.1:8001`.

## Deploy on a VPS (gunicorn + nginx)

```bash
pip install -r requirements.txt
gunicorn -w 2 -b 127.0.0.1:8001 app:app
```

Served at `tracker.khosrofar.me`, reverse-proxied by nginx from
`127.0.0.1:8001`. Two workers is plenty. This app is I/O-bound, waiting on
the ClinicalTrials.gov API, and results are cached in-process for 6 hours
per (condition, keyword) query, so each gunicorn worker holds its own small
cache.

Managed by the `neuroregen.service` systemd unit.

## Notes

- `app.py` fixes a bug present in the original notebook: ClinicalTrials.gov API v2 nests the trial start date under `statusModule.startDateStruct.date`, not `statusModule.startDate`. The notebook read the wrong key, which silently zeroed out every "Start Year". Verified against a live 84-study pull: 0/84 populated before the fix, 82/84 after.
- If you outgrow the in-memory cache (e.g. multiple gunicorn workers each re-fetching independently), swap `_cache` for Redis or a SQLite table. The `get_trials()` function is the only place that needs to change.
- No API key needed; ClinicalTrials.gov's v2 API is public but rate-limited, hence the caching.
