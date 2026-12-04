# Upgrading to 0.2.0

This note is for operators who deploy the site with the `pages` commands. 0.2.0
changes what `pages init`, `plan`, and `apply` do before they touch the state
bucket or run OpenTofu.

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

## Keeping the 0.1.0 behaviour

Pass `--no-preflight` to `init`, `plan`, or `apply` to skip the check, for
example in a pipeline without a route to those APIs:

```bash
pages apply --no-preflight
```

The Cloudflare token also needs Zone → Zone → Read, which the check uses to
verify an account-owned token. See the deployment guide's
[Cloudflare token scopes](deploy.md#cloudflare-token-scopes).
