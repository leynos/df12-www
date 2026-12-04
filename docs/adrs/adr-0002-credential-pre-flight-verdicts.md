# Architectural decision record (ADR) 0002: Stop a deploy only on a credential its issuer rejects

## Status

Accepted on 2026-12-03. `pages init`, `plan`, and `apply` check their
credentials with the issuing services before touching the state backend, and
`pages preflight` runs the same check on its own.

## Date

2026-12-03.

## Context and problem statement

The deploy wrappers hand a Scaleway API key and a Cloudflare API token to the
`aws` CLI and to OpenTofu. Neither tool says which credential failed, or why.
An expired Scaleway key makes the backend `head-bucket` check fail with a bare
`403 Forbidden` from `aws`, and a revoked Cloudflare token fails part-way
through a plan, after the backend has been initialized. Both keys expire, so
these failures are routine rather than exceptional.

Both issuers will describe a credential to its holder. Scaleway IAM returns an
API key's metadata, including its expiry, to a request authenticated by that
key, and refuses an expired key with `401` and the reason `expired`.
Cloudflare's token-verify endpoints return a token's status and expiry to a
request that bears it. The question is which of the possible answers should
stop a deploy, and which should only be reported.

## Decision drivers

- A credential the issuer has positively rejected will fail the deploy, so
  stopping early with its name is strictly better than failing late without it.
- A check that could not be completed proves nothing about the credential. If
  it stopped the deploy, an issuer's outage or rate limit would block every
  deploy, including those that would have succeeded.
- The check must not need more privilege than the deploy itself needs. A key
  scoped only to object storage cannot read its own IAM record.
- The operator must be able to skip the check, for example offline.

## Options considered

1. **No pre-flight.** Leave the failure to `aws` and OpenTofu. This keeps the
   late, anonymous `403` that motivated the change.
2. **Stop on any answer other than a healthy credential.** Simple, but it turns
   every issuer outage, rate limit, and under-privileged key into a blocked
   deploy.
3. **Stop only on a rejection; report everything else.** Each answer is
   classified by what it establishes about the credential, and only an answer
   that establishes the credential is unusable stops the command.

## Decision outcome

Option 3. Each check returns one of four verdicts, and only the last is fatal:

| Verdict      | When                                                                                         | Effect                    |
| ------------ | -------------------------------------------------------------------------------------------- | ------------------------- |
| `VALID`      | The issuer accepts the credential, and it does not expire within 30 days.                    | Logged at `INFO`.         |
| `EXPIRING`   | The issuer accepts the credential, and it expires within 30 days.                            | Logged at `WARNING`.      |
| `UNVERIFIED` | The check could not establish the credential's state.                                        | Logged at `WARNING`.      |
| `REJECTED`   | The issuer refuses the credential, or reports it expired, disabled, or past its expiry date. | Logged at `ERROR`; stops. |

A rejection stops the command with one `error:` line naming every rejected
credential, and exit status 1, before the backend bucket or OpenTofu is
touched. The message names `--no-preflight` as the way past the check.

The answers are classified as follows:

- **Unreachable or malformed.** A connection failure, a timeout, or a reply
  that is not well-formed HTTP is `UNVERIFIED`.
- **Scaleway.** `401` is `REJECTED`, quoting the reason Scaleway gives. `403`
  means the key authenticated but may not read IAM, so it is `UNVERIFIED`, with
  a hint to grant `IAMReadOnly`. Any other unsuccessful status, including `429`
  and `5xx`, is `UNVERIFIED`. A `200` is judged by its expiry only when its
  body is the key's own API-key record; anything else, such as a proxy's HTML
  page, is `UNVERIFIED`.
- **Cloudflare.** `400`, `401`, and `403` are Cloudflare refusing the token, so
  they are `REJECTED`, except that a user-endpoint refusal is first retried
  under the account that owns the deploy's zone, because Cloudflare's user
  endpoint refuses every account-owned token. A token that can read the zone
  but that Cloudflare will not verify under the account is `UNVERIFIED`, since
  it works for the zone it manages. `429` and `5xx` are Cloudflare failing to
  answer, which establishes nothing about the token, so they are `UNVERIFIED`.
  A successful reply that states a status other than `active`, such as
  `disabled`, is `REJECTED`; one that states no status is `UNVERIFIED`.
- **Expiry.** An expiry date in the past is `REJECTED`. One that cannot be
  parsed, including an empty string, is `UNVERIFIED`; only an absent or `null`
  expiry means the credential never expires.
- **Unsendable.** A credential holding a line break, or any character other
  than printable ASCII, cannot travel in a request header, and `http.client`
  would quote it whole in its error. It is `REJECTED` without a request, and
  the report never quotes it.

The credentials checked are the ones the deploy will use: the provider's
Scaleway key, taking `[site]`'s `scaleway_access_key` and `scaleway_secret_key`
over the resolved pair as the tfvars do; the state backend's AWS-style pair,
when the state lives in Scaleway Object Storage and the pair differs from the
provider's key; and the Cloudflare token: `[site]`'s `cloudflare_api_token`
whenever the table has the key, so an explicitly empty one is reported as not
configured rather than falling back, and otherwise the resolved token,
including CLI and environment overrides. A Scaleway pair missing either half,
including one whose `[site]` value is empty, is reported as `NOT_CONFIGURED`
without a request, so a key the deploy would send incomplete is never silently
skipped.

## Known risks and limitations

- An `UNVERIFIED` credential may still be bad. The command then fails as it did
  before the pre-flight, with the same late error, after a warning that names
  the credential.
- The 30-day warning window is fixed. It suits keys created with a long
  validity, and is noise for keys rotated more often than monthly.
- The checks call the issuers' public APIs, so the pre-flight needs outbound
  HTTPS to `api.scaleway.com` and `api.cloudflare.com`. `--no-preflight` is the
  escape hatch where that is unavailable.
- An issuer that changes its status codes could move an answer between
  `UNVERIFIED` and `REJECTED`. The classification lives in
  `df12_pages/deploy/_issuers.py`, and its tests pin each status.

## Architectural rationale

The pre-flight is advisory everywhere except where the issuer has already
decided. That keeps the check's failure modes from becoming the deploy's
failure modes: the worst an `UNVERIFIED` verdict can do is leave the operator
where they were before the check existed, with a warning in hand.

## References

- [Deployment guide: credential pre-flight](../deploy.md#credential-pre-flight)
- [Developer's guide: deploy commands and the credential pre-flight](../developers-guide.md#deploy-commands-and-the-credential-pre-flight)
- `df12_pages/deploy/_verdicts.py`, `df12_pages/deploy/_issuers.py`,
  `tests/test_deploy_verdicts.py`, and `tests/test_deploy_issuers.py`
