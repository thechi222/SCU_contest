# CPU JupyterLab Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implement the approved CPU Jupyter runtime without granting Web Docker administration, weakening legacy gates or touching existing data.

**Architecture:** An opt-in notebooks app controls owner access, private upstream routing and independent kernel readiness. Windows Agent owns Docker and encrypted checkpoints; a separate watchdog enforces deadlines. Every runtime is bounded and fails closed on missing deployment evidence.

**Tech Stack:** Django 5.2.18, Docker SDK 7.1.0, aiohttp, Uvicorn ASGI, cryptography AES-GCM; reviewed pinned Linux CPU Jupyter image.

**Spec:** `outputs/JUPYTER_CPU/JUPYTER_CPU_DESIGN.md` in the chat workspace, approved by user 2026-10-23 including 64 MiB tmpfs + periodic/final checkpoints.

## Global Constraints

- GPU_ENABLE_DOCKER_REPORTS=False; legacy Fake/smoke and 76 tests preserved.
- Engine >=28, explicit seccomp and isolated bridge required for deployed Jupyter; no bypass for current Engine27.
- Only Host Agent controls local Docker; Web has neither SDK dependency nor socket/API/mount authority.
- Fixed jupyter-cpu-v1 profile; CPU1, RAM/swap1GiB, PIDs128, UID65532, workspace64MiB/8192inodes, no host Jupyter ports.
- Credentials >=32 random bytes; no plaintext tokens in public pages, URLs, logs or Docker env/args.
- Checkpoints every60s/pre-stop, AEAD, max80MiB each,1GiB/rental and8GiB/store, reserve80MiB final; retain history.
- Only new marked test DBs/namespaces/resources. No deletion of existing containers/images/volumes/data. No daemon upgrade/restart or CA installation.

## Review Focus

- Agent crash between create/provision/report: journal preserves identity, no duplicate, watchdog cannot extend lease.
- Malicious tar metadata/duplicates/links/oversized chunks: reject before restore/export or unbounded storage.
- Runtime HTML tries to affect platform cookie/Origin or forge upstream: unique origin, exact authorizations, no arbitrary proxy targets.
- A successful HTTP200 without kernel execute reply/nonce/idle: never ready; partial probes cleaned up.
- Snapshot failure or network loss during expiry: revoke access, stop-confirm or keep stopping; don't claim saved data or released resource.

## Execution and isolation

The user explicitly approved implementation. Use inline execution and one independent final review; no repeated plan-approval checkpoint. Existing project has no accessible Git repository; implementation is a new isolated source copy at outputs/GPU_RENT_JUPYTER. Preserve a ledger and hashes rather than fabricate Git commits or a managed worktree. Dedicated venv/temp/runs live under work/, outside delivered source.

### Task 1: Isolated configuration, profile and dependency boundary

**Files:** `tools/jupyter_support.py`, `config/jupyter_settings.py`, `config/jupyter_test_settings.py`, `gpu_hosts/jupyter_profile.py`, `notebooks/apps.py`, requirements/locks, tests.
**Interfaces:** `create_jupyter_run(parent)->Path`; `load_jupyter_run(path)->dict`; `validate_engine(info)->None`; `load_profile(path)->dict` enforcing pinned content/image hashes.

- [ ] Write tests refusing missing/tampered marker, original DB, old Engine/unconfined profile, mutable/missing approved image manifest.
- [ ] Run RED, then implement immutable profile/constants and explicit isolated settings. Default settings remain unchanged.
- [ ] Run GREEN plus legacy suite. Install only dedicated venv dependencies; record exact pins/lock hashes.

### Task 2: Bounded authenticated workspace and journal storage

**Files:** `gpu_hosts/workspace_store.py`, `gpu_hosts/jupyter_journal.py`, corresponding stdlib unittest files.
**Interfaces:** `WorkspaceStore(root,key,namespace).checkpoint(runtime_id,chunks,final=False)->Checkpoint`; `.read(runtime_id,sequence)->bytes`; `validated_files(tar_bytes)->list`; `export_zip(tar_bytes)->bytes`; `Journal.lock()/read()/write()`.

- [ ] Write/run RED for AEAD cross-runtime/tamper rejection, malicious tar, chunk bounds, final reserve, history retention, exclusive lock and journal token secrecy.
- [ ] Implement AES-GCM, protected ACL/permissions, exclusive locking, fsync/atomic publish with no historical deletion, safe bounded archive parsing/export.
- [ ] GREEN tests and suite; actual byte budgets include partials and failed writes.

### Task 3: Fixed CPU Jupyter image and Docker executor

**Files:** `gpu_hosts/jupyter_executor.py`, `docker/jupyter-cpu/*`, `docker/security/*`, SDK boundary tests.
**Interfaces:** `JupyterDockerExecutor(...).start_runtime(rental_id,runtime_id,token,hostname,deadline)->RuntimeState`; `security_evidence(rental_id,cid)->dict`; inherits owned lookup/stop contract. Image provision/readiness scripts accept bounded stdin only.

- [ ] RED for allowlist/drift/ownership/reuse/partial-create; no arbitrary kwargs, no host ports, exact limits and isolated-network membership; reject old Engine.
- [ ] Implement restricted profile, stdin provisioning, explicit seccomp, private network setup, inspect + in-container evidence. Retain all created resources.
- [ ] Build fixed hashed image where possible. Test Python kernel only in a private network=none image-validation container; this is not Rental ready and cannot bypass deployment gate.

### Task 4: Central runtime models, claims, ready and leases

**Files:** `notebooks/models.py`, migrations, `notebooks/services.py`, agent views/urls, minimal scheduler/form/claim/report branches.
**Interfaces:** `HostRuntimePolicy`, `NotebookRuntime`, `LaunchGrant`, `GatewaySession`, `CheckpointRecord`; `prepare_ready(host,data)` validates evidence and calls async readiness outside DB transaction; `commit_ready(...)`; `agent_lease(host)`.

- [ ] RED tests for host/profile/claim/nonce mismatch, duplicate agents, stop failure retention, stale evidence, route injection and legacy dockergate still400.
- [ ] Implement opt-in workflow, capability-specific claim and authoritative lease, runtime revocation without direct release, short transaction recheck.
- [ ] GREEN central integration tests, old suite, migrations generated only with isolated settings.

### Task 5: Owner entry, proxy and real kernel readiness

**Files:** `notebooks/access.py`, `views.py`, `proxy.py`, `readiness.py`, URLs/templates, `config/jupyter_asgi.py`.
**Interfaces:** `issue_launch_grant(request,runtime)`; `redeem_grant(...)`; `authorize_runtime(cookie,hostname,now)` returns server-only `RuntimeAccess`; `proxy_application(scope,receive,send)`; `verify_python_kernel(upstream,token,origin)->proof`.

- [ ] RED for owner/session/expiry/grant replay, cross-Origin/Host, path encoding/query/header SSRF, HTTP and binary WS limits, active socket revocation, wrong nonce/execute error/missing idle.
- [ ] Implement host-separated secure cookies, one-use POST bootstrap, exact path/query allowlist, stripped credentials, bounded streaming and per-second session/expiry recheck; server-side Jupyter token only.
- [ ] GREEN real loopback HTTP+WebSocket upstream tests, no Django test-client substitution for protocol tests.

### Task 6: Host Agent, checkpoints and independent watchdog

**Files:** `gpu_hosts/jupyter_agent.py`, `jupyter_watchdog.py`, CLI tools; `notebooks/workspaces.py` and upload/download endpoints.
**Interfaces:** `JupyterAgent.poll()/reconcile()/checkpoint()/stop()`; `Watchdog.enforce_deadlines()`; authenticated `lease`, `checkpoint` endpoints and owner-only latest download.

- [ ] RED for reply loss, journal recovery, watchdog freshness, agent crash, failed checkpoint and failed stop, retained device, cross-host uploads and ended-owner downloads.
- [ ] Implement bounded HTTPS transport with custom CA, independent exclusive journals/locks, periodic checkpoint and final save, monotonic deadlines, retries/stop confirmation. Watchdog never creates/restarts/extends/removes.
- [ ] GREEN stateful tests plus full suite. No automatic OS task installation.

### Task 7: Isolated Web deployment and reproducible validation tools

**Files:** `docker/web/*`, `tools/prepare_jupyter.py`, `run_jupyter_e2e.py`, `verify_jupyter_image.py`, seed command, PowerShell scripts, deployment manifest.

- [ ] RED for non-loopback publication, Docker mounts/API in Web, existing run/namespace reuse, original DB bind, old Engine and missing watchdog/evidence.
- [ ] Implement explicit prepare/build/verify/start commands with new named DB volume, private TLS keys/CA, source-only Web image without Docker packages, owner/policy/placeholder fixtures, journalled full-ID manifests.
- [ ] Run preflight on actual Engine; blocked prerequisites are hard errors, not skips/pass. E2E must be runnable without weakening guards; no existing-resource deletion.

### Task 8: Verify, independent review and Traditional Chinese delivery

- [ ] Run old76 tests including3 actualDocker if accessible, new unit/protocol tests, checks/migration drift; record failures/skips separately.
- [ ] Run image-only kernel test if possible; run deployed true HTTPS/Rental/browser E2E only when Engine/security prerequisites pass, otherwise report exact blocked condition.
- [ ] Independent whole-source security review, fix material findings with RED→GREEN and full regression.
- [ ] Audit original DB/source/resource preservation where read permissions allow; never imply unavailable evidence exists.
- [ ] Write README_JUPYTER_CPU, report, core function explanations, exact PowerShell steps, test matrix, NVIDIA limitations. Package source without DB/keys/journals/caches/venv; retain evidence.
