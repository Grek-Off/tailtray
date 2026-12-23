"""Toolkit-independent tray menu: identity and action are separate from labels."""

from dataclasses import dataclass

from .core import Device, Snapshot, preference_value


@dataclass(frozen=True)
class Entry:
    key: str
    label: str = ""
    command: str = ""
    args: tuple = ()
    enabled: bool = True
    checked: bool | None = None
    children: tuple["Entry", ...] | None = None
    separator: bool = False


def _peer_checks(device: Device, *, connected: bool, ready: bool, probe: str, last_ping: str,
                 prefix: str = "") -> tuple[Entry, ...]:
    ip = device.ping_ip
    ping = "ping:" + device.id
    label = "Ping"
    if probe == ping:
        label = "Pinging…"
    elif last_ping:
        label = f"Ping · Last: {last_ping}"
    return (
        Entry(prefix + "details:" + device.id, f"Details · {device.stats.summary(connected)}…",
              "details", (device.id,), enabled=ready),
        Entry(prefix + ping, label, "ping", (device.id, ip), enabled=connected and bool(ip) and not probe),
    )


def _device_entry(device: Device, *, connected: bool, ready: bool, probe: str, last_ping: str) -> Entry:
    items = [Entry("ip:" + ip, ip, "copy", (ip, device.name)) for ip in device.ips]
    if device.hostname:
        items.append(Entry("hostname:" + device.id, "Copy hostname", "copy", (device.hostname, device.name)))
    if device.dns_name:
        items.append(Entry("dns:" + device.id, "Copy MagicDNS address", "copy", (device.dns_name, device.name)))
    if not device.is_self:
        if items:
            items.append(Entry("sep-checks", separator=True))
        items.extend(_peer_checks(device, connected=connected, ready=ready, probe=probe, last_ping=last_ping))
    return Entry("device:" + device.id, device.label, enabled=bool(items), children=tuple(items))


def build_menu(snapshot: Snapshot, *, status: str, busy: bool, operation: str | None,
               settings: dict, secrets_available: bool, has_key: bool, autostart: bool,
               current: bool = True, control_required: bool = False,
               action_error: str = "", probe: str = "", pings: dict[str, str] | None = None) -> tuple[Entry, ...]:
    s = snapshot
    control_required = control_required or s.error_kind == "permission" or s.control_error_kind == "permission"
    editable = current and not busy and not s.error_kind and not s.error and not control_required
    primary = Entry("connection", "Refresh status", "refresh")
    if busy:
        stopping = operation == "Disconnecting"
        primary = Entry("connection", "Disconnecting…" if stopping else "Disconnect after current operation",
                        "disconnect", enabled=not stopping)
    elif not current:
        pass  # A completed mutation needs a new observation, even after daemon errors.
    elif s.error_kind == "missing":
        primary = Entry("connection", "Open installation guide…", "installation")
    elif s.error_kind == "daemon":
        primary = Entry("connection", "Start Tailscale service…", "start-service")
    elif control_required:
        primary = Entry("connection", "Grant this user control…", "grant-operator")
    elif editable:
        if s.backend_state == "NeedsLogin":
            primary = Entry("connection", "Sign in…", "login")
        elif s.backend_state == "NeedsMachineAuth":
            primary = Entry("connection", "Approve this device…", "admin")
        elif s.backend_state == "Stopped":
            primary = Entry("connection", "Connect", "connect")
        elif s.connected or s.backend_state == "Starting":
            primary = Entry("connection", "Disconnect", "disconnect")

    ready = current and not busy and not s.error and not s.error_kind
    connected = ready and s.connected
    pings = pings or {}
    devices = tuple(_device_entry(d, connected=connected, ready=ready, probe=probe, last_ping=pings.get(d.id, ""))
                    for d in s.devices)
    # Only a stale/failed local observation makes this menu's data stale. A
    # daemon Health warning does not invalidate freshly read peer/exit status.
    suffix = " · last reported" if not current or s.error or s.error_kind else ""

    selected_profile = next((p for p in s.profiles if p.selected), None)
    profiles = tuple(Entry("profile:" + p.id, p.tailnet_label, "profile", (p.id,),
                           enabled=editable, checked=p.selected) for p in s.profiles)
    tailnets = profiles + (
        Entry("sep-tailnets", separator=True),
        Entry("add-tailnet", "Add tailnet…", "add-tailnet", enabled=editable),
    )
    options = (
        ("accept-dns", "Use Tailscale DNS", True),
        ("accept-routes", "Accept subnet routes", False),
        ("exit-node-allow-lan-access", "Allow LAN with exit node", False),
        ("shields-up", "Block incoming connections", False),
        ("update-check", "Check for Tailscale updates", True),
    )
    prefs = tuple(Entry("pref:" + name, label, "preference", (name,),
                        enabled=editable and name in s.preferences,
                        checked=preference_value(s.preferences, name, default))
                  for name, label, default in options)
    auth = [Entry("admin", "Tailscale admin console…", "admin")]
    auth.extend((
        Entry("sign-in", "Sign in…", "login", enabled=editable and s.backend_state != "NeedsMachineAuth"),
        Entry("grant-control", "Grant this user control…", "grant-operator",
              enabled=current and not busy and s.error_kind not in {"missing", "daemon"}),
    ))
    if secrets_available:
        auth.append(Entry("key", "Replace automatic sign-in key…" if has_key else "Set up automatic sign-in…",
                          "auth-key", enabled=editable and selected_profile is not None))
        if has_key:
            auth.append(Entry("forget-key", "Forget automatic sign-in key", "forget-key", enabled=not busy))
    auth.append(Entry("automatic-login", "Sign in automatically when required", "auto-login",
                      checked=bool(settings.get("automatic_login", True))))
    maintenance = (
        Entry("restart", "Full restart…", "full-restart", enabled=current and not busy and s.error_kind != "missing"),
        Entry("refresh", "Refresh status", "refresh", enabled=not busy),
        Entry("version", f"Tailscale {s.version or 'unknown'}", enabled=False),
    )
    more = (
        Entry("netcheck", "Checking network…" if probe == "netcheck" else "Network diagnostics…",
              "netcheck", enabled=current and not busy and not probe and s.error_kind != "missing"),
        Entry("preferences", "Preferences", enabled=editable and bool(s.preferences), children=prefs),
        Entry("authentication", "Authentication", children=tuple(auth)),
        Entry("maintenance", "Maintenance", children=maintenance),
        Entry("application", "Application", children=(
            Entry("reconnect", "Reconnect after unexpected disconnects", "auto-reconnect",
                  checked=bool(settings.get("automatic_reconnect", True))),
            Entry("autostart", "Start TailTray on login", "autostart", checked=autostart),
        )),
    )
    # `set` changes saved preferences even while Stopped; enable exit-node
    # selection independently of the network being up.
    exit_setting = s.configured_exit_node
    exit_choice = s.exit_choice_id(exit_setting)
    automatic_exit = exit_setting == "auto:any"
    exit_checks = []
    if s.exit_node_id:
        peer = s.peer(s.exit_node_id)
        if peer:
            exit_checks.extend(_peer_checks(peer, connected=connected, ready=ready, probe=probe,
                                            last_ping=pings.get(peer.id, ""), prefix="exit-"))
            exit_checks.append(Entry("tunnel", "Testing tunnel…" if probe.startswith("tunnel:") else "Test tunnel",
                                     "tunnel", (peer.id, peer.ping_ip),
                                     enabled=connected and bool(peer.ping_ip) and not probe))
        exit_checks.extend((
            Entry("internet", "Testing internet…" if probe == "internet" else "Test internet on tailscale0…",
                  "internet", (s.exit_node_id,), enabled=ready and s.exit_node_active and not probe),
            Entry("sep-exit-checks", separator=True),
        ))
    history = settings.get("last_exit_nodes", {})
    choice = history.get(s.profile_id, "")
    resume = s.resume_exit(choice)
    if resume:
        exit_checks.append(Entry("resume-exit", f"Resume {resume[0]}", "resume-exit",
                                 (s.profile_id, choice, resume[1]), enabled=editable))
    exit_nodes = (
        *exit_checks,
        Entry("none", "None", "exit-node", ("",), enabled=editable,
              checked=exit_setting == ""),
        Entry("auto", "Automatic (best available)", "exit-node", ("auto:any",), enabled=editable,
              checked=automatic_exit),
        *(Entry("exit:" + n.id, n.label, "exit-node", (n.target,),
                enabled=editable and (n.online or n.selected),
                checked=(n.selected if exit_setting is None else bool(exit_choice) and n.id == exit_choice)
                and not automatic_exit) for n in s.exit_nodes),
    )
    detail = "  ·  ".join(part for part in (s.hostname, s.ips[0] if s.ips else "") if part)
    return (
        Entry("status", status, enabled=False),
        Entry("self", detail or "This device", "copy", (s.ips[0], s.hostname) if s.ips else (), enabled=bool(s.ips)),
        Entry("health", f"⚠ {action_error}" if action_error else
              "⚠ Grant this user control to manage Tailscale" if control_required else
              f"⚠ {s.health[0]}" if s.health else "", enabled=False),
        Entry("sep-main", separator=True),
        primary,
        Entry("profiles", f"Tailnet: {s.tailnet or (selected_profile.tailnet if selected_profile else '') or 'select'}",
              enabled=editable, children=tailnets),
        Entry("devices", f"Devices ({len(devices)}){suffix}", enabled=bool(devices), children=devices),
        Entry("exit-nodes", s.exit_node_label, enabled=editable or (ready and bool(s.exit_node_id)), children=exit_nodes),
        Entry("sep-more", separator=True),
        Entry("more", "More", children=more),
        Entry("quit", "Quit TailTray", "quit"),
    )
