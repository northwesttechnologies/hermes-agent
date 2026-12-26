# Fortinet / Synology integration — current state

Recon date: 2026-12-25, from hermes1 (10.0.70.5, bridged onto 10.0.70.x).
All findings verified live; nothing here is from memory.

## Verdict

Both devices are reachable and fully accessible with existing credentials
(`~/.hermes/infrastructure.yaml`). No new creds needed. The integration is
**not blocked** — SSH CLI automation works today on both; the FortiGate REST
API is up but needs an API token (see below).

## FortiGate (PV-HOME-FW1, 10.0.70.1)

- FortiGate-60E, FortiOS v7.4.2 build2571 (GA.F, Dec 2023 build).
- **SSH: works.** plink, user `Wren`, hostkey pinned in infrastructure.yaml.
  CLI pager disabled (`config system console` → `set output standard`) so
  scripted `show`/`diagnose` output comes back complete.
- **HTTPS admin: works on port 10443** (returns 200). Port 443 is closed —
  the old infrastructure.yaml note "port 443 not reachable" was right but
  incomplete: the admin UI/API lives on 10443.
- **REST API: up, auth-gated.** `/api/v2/...` returns 401 without a token;
  Basic auth with the SSH password is rejected (API users are separate).
  An API user `wren` exists but its token was never captured (tokens show
  once at creation). Two options: recreate the token via GUI/CLI, or skip
  REST entirely — SSH CLI covers everything we need.
- **Network layout (from `show system interface`):**
  - `internal` = 10.0.70.1/24, hard-switch, allowaccess ping/https/ssh — the main LAN.
  - `Wireless` = 10.0.77.1/24 (FortiGate Wi-Fi, device-identification on).
  - `dmz` = 10.10.10.1/24.
  - WAN-201 = PPPoE VLAN 201 over wan1 (CenturyLink, `demontmorencyaar@centurylink.net`);
    this is the egress path. wan1 itself carries no IP.
  - VLANs Data (10.0.75.x, id 5), Server (10.0.76.x, id 6), Voice (10.0.78.x, id 8)
    all defined but **status down**.
  - SSL VPN tunnel interface present (ssl.root, 169.254.1.1); no IPsec tunnels active.
- **Firewall policies:** 6 active, all accept-all: Wireless↔Internal,
  Internal/Wireless→WAN-201 (NAT). The old "Internal to Wan" (wan1) policy is
  disabled. Nothing port-forwarded at the FW level yet.
- **ARP inventory (authoritative, `diagnose ip arp list`):** 10.0.70.2 (ESXi,
  ec:50:aa), .3 (8c:85:80 — camera/hub), .4 (Hue, 00:17:88), .5 (hermes1),
  .6 (HP printer, e0:70:ea), .7 (GPU box, d4:5d:64), .8 (NAS, 00:11:32),
  .9 (hermes2), plus 10.0.77.2 (wireless client). Matches the skill's device list.

## Synology (PV-HOME-NAS01, 10.0.70.8)

- DS418play, DSM 7.0-42218. Up 92 days, load ~0.
- **SSH: works.** plink, user `Wren` (admin, no passwordless sudo — `smartctl`
  needs root; disk health via Web API or GUI instead).
- **Web API: works on :5001.** `SYNO.API.Auth` v6 login returns sid+synotoken
  for `Wren`. Shares API verified: Bradley, chat, Dropbox, Game Installers,
  homes, Movies, music (+ more). Volume/Disk API calls need the right
  api/version combo on DSM 7.0 (v1 `SYNO.Core.Storage.Volume` returned 101 —
  use `SYNO.Core.Storage` v1 `method=get` or SSH `df`/`mdstat` instead).
- **Storage:** volume1 = 2.7T, 1.8T used, **918G free (67%)**. RAID1 (md2/md3,
  2-disk mirrors) both `[UU]` healthy.
- **Packages (27):** DNSServer, DhcpServer (installed — NAS may be handing out
  leases; no dhcpd process visible under Wren, check as root), SynologyPhotos,
  VideoStation, AudioStation-adjacent (NoteStation), WebStation+Apache2.4,
  FileStation, SMBService, ActiveInsight, AntiVirus, LogCenter, SecureSignIn,
  OAuthService, Git, Node.js v12/v18, PHP7.0, Python2, ScsiTarget, HybridShare,
  SynoFinder, CodecPack, PDFViewer, SynologyApplicationService, dsm6-ui-compatible.
  Docker/Container Manager: NOT installed.
- **What it could watch/report:** volume headroom (918G free — fine now, worth
  a threshold alert), RAID/disk health (needs root or API), package updates,
  LogCenter tail via API, DNSServer/DhcpServer config state.

## What the integration could watch (proposals)

1. **NAS volume headroom** — daily `df` via SSH or Web API; alert < 15% free.
2. **RAID/disk health** — DSM 7 API (`SYNO.Core.Storage.Disk` with correct
   version) or GUI-exported SMART; alert on degraded/failed.
3. **FW ARP delta** — `diagnose ip arp list` diff vs saved snapshot; new/changed
   MACs on the LAN = new device or spoof. Cheap, high signal.
4. **FW policy drift** — `show firewall policy` hash; alert on change.
5. **Uptime/reboot detection** — NAS `uptime` + FW `get system status` uptime;
   unexpected reboot = alert.

## Ready-to-run

- `infra/check_infra.py` — one-shot health check of both devices (ping, SSH CLI
  smoke test, NAS volume %, FW ARP count). `--json` for cron consumption.
  Verified 2026-12-25: exits 0, both devices green.
- Existing: `~/.hermes/skills/infrastructure-management/scripts/forti_cli.py`
  (FW CLI runner, creds from infrastructure.yaml).

## Open items for Aaron (non-blocking)

- FortiGate REST API token: recreate api-user `wren` token (GUI: System → API
  users) if we want REST instead of SSH CLI. SSH CLI is sufficient for now.
- Whether to actually stand up watchers 1–5 as crons (per the queue's
  "fill the day with crons" idea) — check script is ready to wire in.
