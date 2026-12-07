# Changelog

This project follows Semantic Versioning. Developer API compatibility is tracked separately by
the date-versioned schema/API contract.

## 0.3.5

- `geyser login` opens the approval page only when it is on your sign-in server's own address (https, or http on this computer). Otherwise it prints the address for you to check and open yourself.
- The SDK refuses an id that would change a request's path, such as one containing `/` or `..`, so an id from somewhere you don't control can't send your key to a different route.
- Extension handlers get a tighter sandbox. On Linux they can no longer use io_uring, bpf, perf_event_open, the kernel keyring or userfaultfd. On macOS they can no longer read other processes' environments.
- Approval decisions accept the voicemail and phone-menu attestations in the OpenAPI contract.
- Current dependencies: httpx 0.29.0, pydantic 2.14.4, platformdirs 4.14.9.

## 0.3.4

- The macOS standalone CLI is built on macOS 15 (GitHub retired the macOS 14 runners, which stopped the 0.3.3 release before it published anything; 0.3.3 was never released).
- Current dependencies. The standalone CLI bundles pydantic 2.14.3, platformdirs 4.14.5 and current certifi and idna; the Python packages are built with hatchling 1.33. No API or behaviour changes.

## 0.3.2

- Approve an Agent’s phone call from the SDK or CLI. `ApprovalDecision` has an optional `attestation`, and `geyser approvals decide` takes `--attestation callee_consent_v1`: your confirmation that the person being called agreed to the call and that it isn’t marketing. The server requires it to approve `mcp__fleet__place_call`.

## 0.3.1

- `geyser login` works again with browser sign-in. The server no longer sends a pre-filled approval link (so a device code can't be used to trick someone into approving it), and the CLI crashed without one. It now opens the approval page, where you type the code it shows.

## 0.3.0

- Call your workspace’s own models (for example, one taught with Teach a new model) from your code with the
  official OpenAI or Anthropic SDK: `models:infer` scope, `list_models()`, `openai_base_url()` and
  `anthropic_base_url()`, `geyser models list`, and OpenAPI routes under `/api/v1/openai` and
  `/api/v1/anthropic`. Requires the matching Cell release. See `docs/models.md`.

## 0.1.0 — Production

`v0.1.0` promotes the qualified public SDK, CLI, signed standalone assets, Homebrew distribution,
versioned documentation, and date-versioned Developer API to production availability. The release
keeps the same fail-closed authority, effect, approval, custody, and capability boundaries proven
during the beta series. The product owner explicitly waived the independent non-implementer path
as a mandatory release gate on 2026-08-25; the path remains public as optional post-release
validation, and no independent receipt is claimed.

The protected tag resolves to source `e567d9d6051b73d0fd4531a75245b65730c0790a`; signed
publication receipt [32866021028](https://github.com/geyserlabs/geyser-open/actions/runs/32866021028)
published both PyPI projects and the immutable GitHub Release.

- Stable `geyser-sdk` and `geyser-open` Python distributions for Python 3.11–3.13.
- Signed, attested, reproducible Apple-Silicon macOS and Ubuntu AMD64 standalone CLI assets.
- Stable Homebrew, docs, OpenAPI, schemas, emulator, conformance, security, and rollback surfaces.
- Production Developer API and durable runtime control plane with evidence-derived constraints.

## 0.1.0b4 — Developer Preview

`v0.1.0b4` was published from protected `main` commit
`b105031a2de27633a183d82729b375168b138fcf` to both PyPI projects and GitHub Releases. Its
platform-independent distributions, macOS ARM64 and Linux AMD64 standalone archives, checksums,
SBOMs, provenance, PyPI attestations, and keyless Sigstore bundles passed the release workflow and
clean consumer qualification. Homebrew publication and production enablement are tracked
separately.

The `v0.1.0b1` release attempt stopped before publication when its hidden
standalone-artifact directory was excluded from upload. No PyPI project or
GitHub Release was created from that tag. The `v0.1.0b2` attempt reached the
keyless-signing stage but stopped before publication when the job's configured
Python selector overrode the Sigstore action's isolated environment. No PyPI
project or GitHub Release was created from that tag either.

The `v0.1.0b3` attempt completed signing and attestations but stopped before
publication because an orphaned PyPA action revision referenced a container
image that no longer existed. No PyPI project or GitHub Release was created
from that tag.

- Independent typed sync/async `geyser-sdk` with problem-details errors, bounded safe retries,
  pagination, cancellation, reconnecting event watch, and exact capability evidence.
- Credential-free deterministic emulator with durable crash injection, checkpoints,
  deterministic models/tools, exact approval binding, and structured outcomes.
- `geyser` CLI with scaffold, validate, test, dev, package, sign, lifecycle, run, approval,
  capability, OAuth, and diagnostic commands.
- Versioned JSON Schemas, OpenAPI, examples, conformance fixtures, and release controls.
