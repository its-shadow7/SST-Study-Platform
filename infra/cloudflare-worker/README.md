# SST Lecture Content Gateway (Cloudflare Workers Static Assets)

This Cloudflare Worker serves immutable HTML lecture bundles using **Workers Static Assets** (`env.ASSETS`) with `run_worker_first = true` — **no Cloudflare R2 bucket or credit card required**.

See [`docs/lectures/DEPLOYMENT.md`](../../docs/lectures/DEPLOYMENT.md) for setup, free-plan limits, publishing, rollback, and security verification details.
