# Validation, Deterministic Build, Publishing & Rollback

## 1. Validate

```bash
npm run lecture:validate -- --id cn-t5-l06
```

Checks `lecture.json`, single `data-sst-lecture-root`, unique section/block IDs, local asset resolution, `@sst/lecture-bridge` import, and zero external CDN URLs.

## 2. Build Deterministically

```bash
npm run lecture:build -- --id cn-t5-l06
```

Outputs `content/lectures/<id>/dist/` with `base: './'`, content-hashed assets, and `dist/manifest.json` containing sorted file SHA-256 hashes and a deterministic `bundle_checksum` (no current timestamps or random IDs).

## 3. Release & Publish an Explicit Version

```bash
npm run lecture:release -- --id cn-t5-l06
npm run worker:deploy
npm run lecture:publish -- --id cn-t5-l06
```

`lecture:release` freezes an immutable version (`content/published/<id>/v<N>/`) with `source_sha256` and `bundle_checksum`. `worker:deploy` verifies all published bundles and deploys `infra/cloudflare-worker/public/` to Cloudflare Workers Static Assets. `lecture:publish` verifies the live Worker manifest checksum (when `CONTENT_ORIGIN` is configured) and atomically updates `html_package.current_version` in MongoDB.

## 4. Versioning & Rollback

Published versions (`versions/1/`, `versions/2/`, ...) are immutable. Rolling back updates `html_package.current_version` in MongoDB (or via Note Studio) to a prior version number without overwriting or deleting existing artifacts.
