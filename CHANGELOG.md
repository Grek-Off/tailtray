# Changelog

## 0.2.0 — 2026-12-23

- Inspect peer paths, current and last session protocols (including Hybrid PQ),
  traffic counters and handshake times. Copy hostnames and MagicDNS addresses.
- Run Ping, a WireGuard tunnel test and network diagnostics on demand. An
  optional, confirmed TLS check tests IPv4 connectivity through `tailscale0`.
- Resume the previous exit node or automatic mode for the selected profile.
  Refresh preferences when the daemon reports a different exit node.
- Keep connection actions available during diagnostics, discard stale results
  after network changes and skip unchanged Qt and GTK submenu updates.

## 0.1.7 — 2026-11-30

- Add native Fedora 45 RPM/SRPM packages and a signed DNF repository, including
  installation, Qt/GTK runtime and anonymous package-manager checks in CI.
- Accept Fedora 45 in the repository installer and retain Fedora 43/44 support.
- Preserve the original asset matrix for older releases and all signed package
  history when publishing the expanded release matrix.

## 0.1.6 — 2026-10-10

- Public GitHub project with preserved Git history and version tags, MIT license,
  maintainer/AI-tool credits, contribution templates and approved security policy.
- Protected, immutable releases; native Fedora 43/44 RPM/SRPM, Debian 13 and
  Ubuntu 26.04 DEB packages and reproducible source archives.
- Signed APT/DNF repositories published through Pages, gated by strict native
  runtime tests and anonymous package-manager checks on all four distributions.
- Existing signing identity and historical package payloads retained. The old
  GitLab update endpoint remains available; repository changes are opt-in.
- Bounded, resumable publication validates exact assets, source commit, signatures
  and history. It refuses conflicting uploads, unsafe URLs and repeated API pages.

## 0.1.5 — 2026-10-09

- First fully verified public package/update channel on GitLab Pages.
- Fixed immutable release links for DEB filenames containing `+`.
- Verified installed Qt/GTK runtime tests and signed native APT/DNF consumers on
  Fedora 43/44, Debian 13 and Ubuntu 26.04.

Earlier tags remain available in Git history. Not every development tag represents
a successful public package release.
