# Putting the Daftar demo online (free)

Nothing in this repo deploys itself or holds a key. These are the steps for when you choose a host.

## What gets deployed

One Docker image (`Dockerfile`) runs both parts on one port:

- the API (FastAPI) on the container's own loopback, port 8000, never exposed;
- the web app (Next.js, self-contained server) on `$PORT` (3000), which forwards `/api/*` to the API.

Demo mode is on in the image (`DAFTAR_DEMO_MODE=1`):

- every workspace is deleted, with all its rows, an hour after it was made ("Start over" makes a fresh one);
- at most 100 workspaces and 120 documents per workspace;
- per visitor, per five minutes: 600 requests, 150 writes, 15 heavy calls (rule search, pack drafts, processing);
- saving a drafted pack is off; the pack file can still be downloaded;
- the model is the free rule-based stand-in, so no API key is needed and nothing leaves the server.

The database is SQLite inside the container. Free hosts wipe the disk on restart, which suits a demo that resets anyway.

Try it locally first: `docker compose up --build`, then open http://localhost:3000.

## Free hosts that fit (checked Dec 26, 2026)

| Host | Free allowance | Catch |
| --- | --- | --- |
| Render, free web service | 750 instance hours a month, Docker supported, `render.yaml` here | Sleeps after 15 minutes with no visitors; the next visit waits while it wakes. Disk wiped on restart. |
| Koyeb, free instance | One instance: 512 MB RAM, 0.1 vCPU, 2 GB disk, Frankfurt or Washington | Sleeps after an hour with no traffic. Slow CPU makes pack drafting and rule search slower. |
| Google Cloud Run | 180,000 vCPU-seconds, 360,000 GiB-seconds and 2 million requests a month (request-based billing) | Needs a Google Cloud billing account with a card, even inside the free allowance. |
| Vercel Hobby (web part only) | Free; good for the Next.js app | The Python API would need a second host, so the one-image setup above doesn't apply. |
| Hugging Face Spaces | Free CPU hardware exists | New Docker Spaces need a paid plan now, so not a free option for this image. |

Sources: render.com/docs/free, koyeb.com/docs/reference/instances, cloud.google.com/run/pricing,
vercel.com/docs/plans/hobby, huggingface.co/docs/hub/en/spaces-overview.

## Render (one way, when you decide)

1. In Render, New > Blueprint, pick this GitHub repository; Render reads `render.yaml`.
2. Wait for the build (about 10 minutes: it installs, builds the web app and makes the synthetic data).
3. Open the address Render gives. `/scores` shows the scorecards and attack results.

## Koyeb (another way)

1. Create a Web Service from this GitHub repository with the Dockerfile builder, instance type Free, port 3000.
2. Add `DAFTAR_TRUST_PROXY_HOPS=2`. Demo mode is already on in the image.

## Before it goes public

- Run `python -m daftar.evals.attacks` (all must hold) and the test suite; CI does both on every push.
- Keep the repo free of keys and personal data; the image copies no `.env` file (`.dockerignore`).
