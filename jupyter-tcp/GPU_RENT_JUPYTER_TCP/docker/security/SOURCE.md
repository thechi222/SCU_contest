# Pinned seccomp policy

Unmodified Moby v28.5.2 `vendor/github.com/moby/profiles/seccomp/default.json`.

- Commit: `89c5e8fd66634b6128fc4c0e6f1236e2540e46e0`
- Source: https://raw.githubusercontent.com/moby/moby/89c5e8fd66634b6128fc4c0e6f1236e2540e46e0/vendor/github.com/moby/profiles/seccomp/default.json
- SHA256: `01536f1d1df938ae611eba20d6349e0de7a99b6ecdee1549427a0b01b8301e28`
- 13063 bytes; defaultAction SCMP_ACT_ERRNO.
- Upstream licensing: Moby / moby-profiles, Apache License 2.0; https://github.com/moby/profiles/blob/main/LICENSE

Docker SDK receives `seccomp=` plus the verified JSON **contents**, not a Windows path. Explicit policy and in-container Seccomp=2/NoNewPrivs=1/zero capability masks are required. This is a pinned upstream baseline, not a claim of runtime validation or a malicious-public-multitenant sandbox.
