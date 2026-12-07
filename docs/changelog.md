# Changelog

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

- Call your workspace’s own models, such as one you taught, from your code with the official OpenAI or Anthropic SDK. New `models:infer` credential scope, `client.list_models()`, `openai_base_url()` / `anthropic_base_url()` helpers, `geyser models list`, OpenAPI routes under `/api/v1/openai` and `/api/v1/anthropic`, and a [Use your own models](models.md) guide. Requires the matching Cell release.

## 0.2.0

- Current membership, Agent assignment, session audience, project and Cell generation are rechecked for developer access.
- CLI profiles bind credentials to the issued API URL. Exact loopback checks reject deceptive HTTP hosts.
- Publisher trust is administrator-owned; Cell and Agent verify exact Sigstore archive bytes and identity. Installation becomes active only after real sandboxed tests and a current acknowledgement.
- Owned JSON inputs, typed results and an Agent task consumer replace metadata-only task acceptance. Admission preserves capabilities, budgets and outcome contracts; expiring claims fence stale workers.
- Sync/async evaluation, cancellation and fork contracts match the server. Event watching streams immediately and drains terminal events; retry delays honor server rate limits.
- Unknown emulator effects require reconciliation. Scaffolds execute real JSON handlers. New issue-normalization, source-review and Agent-review applications show useful workflows.
- Console project/credential/publisher setup and explicit revocation are available with the matching server rollout. OpenAPI is exported from actual server routes.
- Signed skills, model-selection assertions and Agent Bundles apply to individual qualified Open tasks, with explicit reference omissions and no shared-settings changes.
- Remote replay creates an atomic project-owned task with model-only, exact-stub, workspace-read-only or fresh-authority full execution.
- Approval-required tasks pause before actual writes; rejection resumes without execution. Approval responses expose action digests and the SDK distinguishes run and approval versions.
- Agent HTTP runtime dependencies move to corrected httpx2/httpcore2 releases. Undispatched inspection forks and unavailable native import formats are labeled explicitly.

Read [migration details](compatibility.md). Publishing SDK artifacts and rolling out Cell/Agent software are separate release actions; source availability does not assert either has occurred.

## 0.1.0 — published

Initial public Python SDK/CLI, standalone CLI, Homebrew distribution, emulator, schema and documentation release. It does not include the 0.2.0 corrections above. Existing release bytes remain immutable.
