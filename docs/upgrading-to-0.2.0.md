# Upgrading to 0.2.0

This note is for operators who build or deploy the site with the `pages`
commands. 0.2.0 changes what `pages init`, `plan`, and `apply` do before they
touch the state bucket or run OpenTofu, and where `pages generate` publishes
documentation.

## The credential pre-flight runs by default

Each of the three commands now asks the services that issued the deploy's
credentials whether they are still good: Scaleway IAM for the Scaleway keys,
and Cloudflare for the API token. `pages preflight` runs the same check on its
own.

- An expired, disabled, or refused credential now stops the command with exit
  status 1, before the backend is touched. In 0.1.0 the same credential failed
  later, with a bare `403 Forbidden` from the backend bucket check or part-way
  through a plan.
- A rejected credential is no longer saved to `config.toml`. Credentials that
  pass the check are saved as before, and so are all credentials when
  `--no-preflight` skips the check.
- Approaching expiry, an unreadable answer, and an unreachable issuer only
  warn.
- The check needs outbound HTTPS to `api.scaleway.com` and
  `api.cloudflare.com`.

## Keeping the 0.1.0 pre-flight behaviour

Pass `--no-preflight` to `init`, `plan`, or `apply` to skip the check, for
example in a pipeline without a route to those APIs:

```bash
pages apply --no-preflight
```

The Cloudflare token also needs Zone → Zone → Read, which the check uses to
verify an account-owned token. See the deployment guide's
[Cloudflare token scopes](deploy.md#cloudflare-token-scopes).

## Documentation addresses have moved

Documentation is published in a `docs/` directory instead of in files named
with a prefix at the site root.

| Page         | 0.1.0                           | 0.2.0                           |
| ------------ | ------------------------------- | ------------------------------- |
| Docs hub     | `/docs.html`                    | `/docs/`                        |
| Section page | `/docs-<bundle>-<section>.html` | `/docs/<bundle>/<section>.html` |

_Table 1: Documentation addresses before and after the move._

The old addresses do not redirect. The next deployment removes the old files
from the bucket, because it deletes whatever is no longer built. Update links
from other sites before deploying.

In `config/pages.yaml`:

- Replace `filename_prefix` with `output_slug`, the bundle's path beneath the
  output directory. `filename_prefix` is now ignored without a warning. Without
  an `output_slug`, a bundle is published at `docs/<key>`.
- `docs_index_output` defaults to `public/docs/index.html`, not
  `public/docs.html`. An explicit value is still honoured.

`pages generate --output-dir` replaces the output directory only, so sections
are written beneath it at their `output_slug`.

A local `public/` directory keeps the old files, since a build never prunes it.
Remove the directory and rebuild to clear them.
