# SDD ledger — plan: docs/superpowers/plans/2026-10-23-jupyter-cpu.md

User approved complete design and snapshot policy 2026-10-23. Deployment isolation already approved. Implement all tasks without repeating approval prompts.

Pre-flight interfaces: tasks1/3/4 share fixed profile constants; task2 store used by task6 and central exports; task4 models used by task5; task5 readiness is consumed by task4 outside transactions; task6 APIs are central-host authenticated. Names are fixed in plan; implementation may use explicit adapters documented here.

Ruling: no accessible Git repository; use isolated source copy and persistent ledger/hashes, no managed worktree or fabricated commits — original desktop copy remains unchanged. Cost: review uses source comparison rather than commit ranges.

Ruling: plan execution method is inline with independent final review — user explicitly authorized implementing approved design, so asking another execution-method approval would repeat authorization. Cost: no per-task independent reviewer.

Environment: newly restricted sandbox cannot currently read Desktop project; outputs/GPU_RENT_HTTP is verified previous source delivery and copied excluding validation/caches/DB. Dependency runtime is a dedicated work/jupyter-venv; default Python3.13.3. Initial venv ensurepip failed in sandbox Temp; rerun with workspace TEMP/TMP, no product change.

Task1: partial — profile/marker guards 8 tests RED(8 missing-feature failures)→GREEN8; official pinned Moby v28.5.2 seccomp fetched and SHA256 verified. Fresh isolated copy suite discovered84 = existing76+new8; 81 pass/3 realDocker opt-out (read full log for definitive result). Config/app/dependency lock remains to implement.

Task2: core complete — workspace/journal tests RED9→GREEN9, then three real behavior hardening tests RED3 (empty-dir dedupe/export, implicit inode paths, multi-runtime final budget)→GREEN12. Actual AES-GCM, Windows DACL, filesystem locking exercised. Files `gpu_hosts/workspace_store.py`, `jupyter_journal.py`, `test_workspace_store.py`. Full suite rerun due at next shared settings checkpoint.

Ruling: final reservation covers one bounded final snapshot; publishing it consumes that reserved slot. Subsequent saves after a failed stop are best-effort against remaining budget, while the last saved version is retained and entry stays revoked — finite disk cannot promise unlimited versions during repeated stop failures. Cost: changes made by already-running code after failed stop may be unsaved.

Task3: partial — restricted JupyterDockerExecutor SDK tests RED8→GREEN8. Engine>=28 required, Web full-ID/image/noSocket/noSDK/noIPForward checks, perRental isolated network, fixed CPU/RAM/PID/readonly/seccomp/dns/tmpfs, owner/profile/runtime checks, no duplicate start, security probe, stop_runtime. Actual image/runtime scripts + build/audit not yet implemented. Tests corrected invalid far-future fixture deadline and Mock.name reserved argument to model real SDK API, not relaxed policy.

Ruling: provision a fixed, Agent-built bounded tar into empty /run/jupyter tmpfs via Docker put_archive, with UID/GID65532/mode0600 and final ready marker, instead of implementing custom Docker exec stdin framing — credentials still never appear in env/argv/inspect; no tenant-supplied archive is used and an existing runtime is never reprovisioned. Cost: must test fixed tar metadata/ordering and ensure no reprovision path, not treat tenant archive as provisioning input.

Official Python base manifest resolved read-only: linux/amd64 python:3.13-slim-bookworm digest sha256:4cea12ab7d78a3312c85f8cab19b6971d4fe9704da25443986c0bc20a6678850; raw response work/jupyter-base-manifest.json. No build or actual Jupyter container run yet. Web/Agent pip-tools hash-lock generation running (exec session52255 was install completed; lock session see tools).

Tasks4–8: pending.

## Final implementation snapshot — 2026-10-23

The earlier entries above are chronological history, not the final status. See README_JUPYTER_CPU.md and PHASE5_JUPYTER_CPU_REPORT.md for the current Traditional Chinese delivery.

- Task1: implemented and tested. Web/Agent hash locks generated; isolated settings require a new marked DB and four private keys. Legacy settings and Docker report gate preserved.
- Task2: implemented and tested with real AES-GCM, Windows ACL, OS locks, bounded tar parsing and quota accounting. Cross-rental automatic restore is absent; administrative new-rental restore drill remains unexecuted.
- Task3: implemented; actual private CPU Image qualification passed on Engine27 with network=none. No Rental was enabled. Python audit: no known vulnerabilities. OS audit blocked because installed Docker Scout requires login; no approved-profile.json created.
- Task4: implemented and tested: explicit host policy/watchdog, separate claim/report/stop-request/reserve/checkpoint/lease, independent Python proof, encrypted central secrets, expiry/revocation and resource retention.
- Task5: implemented and tested with actual loopback HTTP/WS upstream sockets and ASGI harness. Real browser/front-TLS/full deployed proxy E2E not executed. The central readiness client directly probes the private runtime with fixed credentials; full owner-gateway path execution is in the not-yet-executed E2E live branch. Do not equate these proofs.
- Task6: implemented and tested: durable pending uploads, stop claims after ambiguous ready, per-runtime operation locks, final local save before confirmed stop, independent watchdog network worker. No Windows service/task was installed.
- Task7: tooling implemented, private preparation and Web candidate build/import isolation qualified. Actual deployment and full E2E blocked by Engine27; E2E live branch has not executed. Final Web source must be prepared/built anew after prerequisites are satisfied.
- Task8: source checks/migration drift pass, independent review performed with material fixes tested, original DB/hash and54 Python files unchanged. Report/source package prepared. Deployment approval remains withheld.

Ruling reversal: actual Docker put_archive into a tmpfs under a read-only rootfs fails with "container rootfs is marked read-only". Preserve the two failed stopped image-test containers and evidence. Replaced that approach with fixed Docker exec STDIN and a bounded framed acknowledgement; no rootfs/privilege relaxation. Imagea3 passed actual provisioning, authenticated HTTP, Python WS, HTML/log secrecy, UID/seccomp and hard quota tests.

Ruling: Server2.21.1 builds template namespace with duplicate-key-intolerant dict kwargs. jinja_template_vars token override caused an actualHTTP500. A pinned in-image post-construction template namespace guard removes only UI token/ws_url; IdentityProvider authentication remains enabled. Actual renderedHTML and kernel test passed after this fix.

Ruling: Notebook bootstrap returns a small loaded runtime-origin page with an explicit /lab link rather than relying on a cross-site303 redirect chain to carry Strict cookies. Cost: one additional click; real Windows browser cookie behavior remains an acceptance requirement.

Ruling: after independent boundaries were specified, dispatching-parallel-agents skill was applied to Agent/watchdog and deployment tasks. Those agents hit an account limit after writing tests; parent completed production implementation inline and separately dispatched read-only security review. No final completion claim relies on unfinished agent output.

Independent review findings addressed: stale host/watchdog access; READY failures needing stop-request; ready/watchdog race; Docker RestartPolicy canonicalization; watchdog final checkpoint; unchanged final reservation leak; HTTP ongoing revocation; lost ready reply recovery; pending upload retry and network-independent local watchdog enforcement. RED/GREEN logs retained under work. A final-slot guarantee remains finite: repeated changes after a failed physical stop can exhaust remaining retained-storage budget; last verified saved bytes are retained.

Final verification: 181 discovered in legacy config with Docker enabled =>152 passed/29 opt-in notebook tests skipped; 105 new tests in notebook config =>105 passed. Existing76 separately passed including3 realDocker integration tests. These runs overlap; do not add them as independent tests. Django check and makemigrations --check --dry-run passed. New Docker test resources are retained and stopped; no remove/prune/volume deletion command was used.

Last regression fix: platform body timeout now ends when the request body is complete; it does not cancel a slower readiness result while merely monitoring client disconnect. A scaled external-timeout test reproduced HTTP499 before the fix and passed after it. Both full final suites were rerun after this source change.

One automatic approval attempt was not executed because account quota prevented review. After user continuation and the usage tool reported ordinaryUsageAllowed=true, the pending native tests/Web image build ran successfully. This is not a security rejection and is not an outstanding permission request.

## Resumed deployment validation — 2026-10-27

User upgraded Desktop: actual Linux Engine29.9.2/Desktop4.97.0. No Engine guard relaxed. Local Trivy0.76.1 scanner and public DB download separated from offline image input; no telemetry/Image upload/ignore list. a3 Critical2/High61 prompted pinned Trixie rebuild, setid removal and omission of infocmp/mount/umount/nsenter in new Notebook/Web images. Preserve all metadata and raw findings, including unpatched source-package matches. Local-scope rationale in docker/jupyter-cpu/OS_REVIEW_2026-10-27.md; independent follow-up review pending, not yet approved.

Actual new OS-surface test RED on a3 (11 setid files/four tools/SQLite3.40.1), GREEN on a4 sha256:60fc7ce0298daf9d9c4e1e5139b3d4c4f23adec9530599c73c3752ad5cb050cf (empty findings/SQLite3.46.1). First two diagnostic RED runs hit output ordering/JSON parsing; fixed test output, reran confirmed RED, not misrepresented as the intended failure. a4 also passed real kernel, secrets, byte/inode ENOSPC and fixed process-security checks. Raw final a4 OS scan remains exit1, Critical0/High44/Medium58/Low61/Unknown1; no stable fixed versions listed. No approval yet.

Ruling: move Dockerfile runtime stage before optional lock generation stages — SDK legacy builder otherwise recalculates unused dependency locks despite --target runtime. Stopped only this invocation's verified build container e09f94858e524a82e5b72dad798979066e3151c6962d0098a2ac396dcae7ef55 and retained it; next build used existing hashed lock. Cost: callers must continue specifying --target runtime; documented commands already do.

Readiness hardening: real-loopback compressed201 response regression RED (ValueError not raised); disable automatic decompression and require identity encoding before reading bounded JSON. Proxy already had this protection. Full GREEN run pending below.

### Latest resumed snapshot (supersedes pending review/test entries above)

Independent focused review conditionally accepted a4 for LOCAL loopback CPU scope, no remaining Critical/Important in that reviewed diff. Full raw OS findings remain. Approved manifest records immutable a4/source/seccomp hashes and scope; never changed GPU_ENABLE_DOCKER_REPORTS. Web image50994685320c226b107d913780f300bf2cb5816963f307c2322a394dacaa4485 separately scanned and actually qualified, including source hashes, nonroot/noSDK/socket/noForwarding/caps/seccomp and private-directory0700.

Additional real-deployment fixes: /state and /secrets0755 caused private-dir rejection (image RED→chmod0700→GREEN). Fixed namespace false positive for /app/docker assets only (bootstrap RED→GREEN3, realSDK/unexpectednamespace still blocked). Fixed watchdog_fresh creating inherited-ACL intermediate dirs before worker bootstrap (RED→GREEN); renamed only the checked empty failed own initialization directory, no data removed. Added actual NetworkSettings.Ports validation (RED→GREEN) and strict MemoryBIO TLS handshake (RED MissingAKI→correct SKI/AKI/KeyUsage→GREEN).

Final new suite112/112 passed8.613s; original76/76 passed27.461s including3 realDocker tests onEngine29.9.2. Django check and migration-drift pass. Originaldb hash unchanged; all54 originalPython sources unchanged. See evidence2026-10-27-* and latest Chinese report.

Real deployed E2E attempts did NOT complete: initial Web namespace rejection; watchdog startup race; HTTPS connection refused; final actual-publication preflight BLOCKED. No real-deployment Rental created (states[]/rental_readyFalse). Docker29 discards publication on tested internal isolated AND internal NAT networks. Internal Web tests still retained, now stopped; never delete volumes/images/data.

Automatic review rejected proposed internal=False Web-front mutation as broader Web egress outside approved boundary. That patch was NOT applied. Current front remainsinternal=True/NAT (not working ingress), tenant networks remaininternal+isolated. User-facing review question pending for a separate TCP TLS-passthrough ingress with no secrets/DB/Docker permissions; design at docs/HTTP_INGRESS_REVISION.md, not implemented or deployed. Do not execute dependent network changes until response. This is an approval boundary, not task completion.

Ruling: preserve strict checks and report BLOCKED, rather than treating declarative port configuration as actual publication — prevents enabling an inaccessible or inaccurately attested environment. Cost: need revised ingress architecture and another independent fresh namespace deployment.

Ruling: exact /app/docker namespace assets are distinguished from an installed package with module origin; any actual package or unexpected namespace remains denied — fixes source asset naming without granting Docker authority. Cost: Web assets must stay at that fixed readonly path.

## User-approved TCP ingress implementation

Human reply: "核准獨立 TCP 入口方案（建議）" explicitly authorizes outputs/JUPYTER_CPU/HTTP_INGRESS_REVISION.md. Prior rejection of noninternal Django Web remains respected. Only the new keyless/mountless TCP ingress uses frontNAT; DjangoWeb moves to internal+isolated backend with no publication, and Rental networks remain unchanged.

Relay/config tests RED6 (missing feature), then GREEN14 including real binaryTCP, strict end-to-end TLS, active connection cap, idle release and exact private target. Boundary tests RED4 (missing registered ingress interface), then GREEN22 incl prior executor/deploy guards: full immutable Web/ingress IDs, separate roles/mounts, actual loopback publication, fixed upstream, peer membership. Intermediate missed old Web-port reference/indentation was corrected before GREEN; no deployment attempted with failing source.

Deployment manifest v2 adds a fixed backend name; old attempted v1 runs intentionally are not migrated or reused. Registered ingress uses the SAME immutable Web image with fixed TCP-only entrypoint; no additional public image or secret mounts. Full integration/image scan still pending.
