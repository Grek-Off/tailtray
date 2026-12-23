import json
import unittest
from unittest.mock import patch

from tailtray.core import (
    CommandResult,
    ReconnectPolicy,
    Snapshot,
    TailscaleCLI,
    TailscaleError,
    parse_profiles,
    parse_status,
    preference_value,
    privileged_operator_command,
    privileged_restart_service_command,
)


STATUS = {
    "Version": "1.90.6",
    "BackendState": "Running",
    "TailscaleIPs": ["100.64.0.10", "fd7a:115c:a1e0::10"],
    "Self": {"HostName": "fedora", "Online": True},
    "CurrentTailnet": {"Name": "example.com"},
    "ExitNodeStatus": {"ID": "node-1", "Online": True},
    "Health": [],
    "Peer": {
        "nodekey:abc": {
            "ID": "node-1",
            "HostName": "amsterdam",
            "DNSName": "amsterdam.example.ts.net.",
            "TailscaleIPs": ["100.100.1.1"],
            "Online": True,
            "ExitNode": True,
            "ExitNodeOption": True,
            "Location": {"Country": "Netherlands", "City": "Amsterdam"},
        },
        "nodekey:def": {
            "ID": "node-2",
            "HostName": "offline-router",
            "TailscaleIPs": ["100.100.1.2"],
            "Online": False,
            "ExitNodeOption": True,
        },
    },
}


class CoreTests(unittest.TestCase):
    def test_exit_node_discovery_is_not_cached_with_preferences(self):
        payload = json.loads(json.dumps(STATUS))
        peer = {"ID": "new-node", "HostName": "new-exit", "TailscaleIPs": ["100.64.0.99"],
                "Online": True, "ExitNodeOption": False}
        payload["Peer"]["nodekey:new"] = peer
        calls = []

        def runner(args, timeout):
            calls.append(args[1:])
            return CommandResult(returncode=0, stdout=json.dumps(payload) if args[1] == "status" else "{}")

        cli = TailscaleCLI(runner=runner)
        with patch("tailtray.core.time.monotonic", return_value=10):
            self.assertNotIn("new-node", [n.id for n in cli.snapshot().exit_nodes])
            peer["ExitNodeOption"] = True
            self.assertIn("new-node", [n.id for n in cli.snapshot().exit_nodes])
            peer["ExitNodeOption"] = False
            self.assertNotIn("new-node", [n.id for n in cli.snapshot().exit_nodes])
        self.assertEqual(calls.count(["status", "--json"]), 3)
        self.assertEqual(calls.count(["get", "--json", "all"]), 1)

    def test_parse_status_and_exit_nodes(self):
        snapshot = parse_status(STATUS)
        self.assertTrue(snapshot.connected)
        self.assertEqual(snapshot.tailnet, "example.com")
        self.assertEqual(snapshot.hostname, "fedora")
        self.assertEqual(snapshot.ips[0], "100.64.0.10")
        self.assertEqual([device.name for device in snapshot.devices], ["fedora", "amsterdam", "offline-router"])
        self.assertTrue(snapshot.devices[0].is_self)
        self.assertTrue(snapshot.devices[1].online)
        self.assertEqual(snapshot.devices[2].ips, ("100.100.1.2",))
        self.assertEqual([node.name for node in snapshot.exit_nodes], ["amsterdam", "offline-router"])
        self.assertTrue(snapshot.exit_nodes[0].selected)
        self.assertEqual(snapshot.exit_nodes[0].target, "100.100.1.1")
        self.assertTrue(snapshot.exit_node_active)
        self.assertFalse(snapshot.has_health_warnings)
        self.assertEqual(snapshot.exit_node_state, "active")

    def test_exit_node_is_not_active_when_tailnet_or_exit_node_is_offline(self):
        stopped_payload = json.loads(json.dumps(STATUS))
        stopped_payload["BackendState"] = "Stopped"
        stopped = parse_status(stopped_payload)
        self.assertFalse(stopped.exit_node_active)
        self.assertEqual(stopped.display_status, "Disconnected")

        exit_node_offline_payload = json.loads(json.dumps(STATUS))
        exit_node_offline_payload["ExitNodeStatus"]["Online"] = False
        exit_node_offline = parse_status(exit_node_offline_payload)
        self.assertFalse(exit_node_offline.exit_node_active)
        self.assertIn("exit node unavailable", exit_node_offline.display_status)
        self.assertEqual(exit_node_offline.exit_node_state, "unavailable")

    def test_running_status_does_not_infer_transport_failure_from_health(self):
        unhealthy_payload = json.loads(json.dumps(STATUS))
        unhealthy_payload["Health"] = ["derp connection unavailable"]
        unhealthy = parse_status(unhealthy_payload)
        self.assertTrue(unhealthy.connected)
        self.assertTrue(unhealthy.has_health_warnings)
        self.assertTrue(unhealthy.exit_node_active)
        self.assertEqual(unhealthy.display_status, "Connected to example.com · warnings")

        offline_payload = json.loads(json.dumps(STATUS))
        offline_payload["Self"]["Online"] = False
        offline = parse_status(offline_payload)
        self.assertTrue(offline.connected)
        self.assertFalse(offline.self_online)
        self.assertTrue(offline.devices[0].online)
        self.assertTrue(offline.exit_node_active)
        self.assertTrue(offline.display_status.startswith("Connected"))
        self.assertFalse(offline.has_health_warnings)
        self.assertEqual(offline.exit_node_state, "active")

        missing_online = json.loads(json.dumps(STATUS))
        del missing_online["Self"]["Online"]
        unknown = parse_status(missing_online)
        self.assertIsNone(unknown.self_online)
        self.assertEqual(unknown.exit_node_state, "active")

        self.assertEqual(Snapshot(backend_state="Running").exit_node_state, "unknown")
        self.assertEqual(Snapshot(backend_state="Running", preferences={"exit-node": ""}).exit_node_state, "none")
        errored = Snapshot(backend_state="Running", exit_node_id="node-1", error_kind="daemon")
        self.assertFalse(errored.connected)
        self.assertEqual(errored.exit_node_state, "inactive")
        self.assertFalse(errored.exit_node_active)

        errored_running = Snapshot(backend_state="Running", error_kind="timeout", error="status timed out")
        self.assertEqual(errored_running.display_status, "status timed out")

        missing_exit_online = json.loads(json.dumps(STATUS))
        del missing_exit_online["ExitNodeStatus"]["Online"]
        self.assertEqual(parse_status(missing_exit_online).exit_node_state, "unknown")

    def test_health_does_not_override_explicit_exit_node_availability(self):
        warning = ("Unable to connect to the Tailscale coordination server to synchronize "
                   "the state of your tailnet. Peer reachability might degrade over time.")
        for online, expected in ((True, "active"), (False, "unavailable"), (None, "unknown")):
            with self.subTest(online=online):
                payload = json.loads(json.dumps(STATUS))
                payload["Health"] = [warning]
                if online is None:
                    del payload["ExitNodeStatus"]["Online"]
                else:
                    payload["ExitNodeStatus"]["Online"] = online
                snapshot = parse_status(payload)
                self.assertTrue(snapshot.connected)
                self.assertEqual(snapshot.exit_node_state, expected)
                self.assertEqual(snapshot.health, (warning,))
                self.assertTrue(snapshot.display_status.startswith("Connected to example.com"))
                self.assertIn("warnings", snapshot.display_status)

    def test_health_is_fresh_even_when_preference_metadata_is_cached(self):
        payload = json.loads(json.dumps(STATUS))
        payload["Health"] = ["coordination server unavailable"]
        cli = TailscaleCLI(runner=lambda args, timeout: CommandResult(
            stdout=json.dumps(payload) if args[1] == "status" else "{}"))
        with patch("tailtray.core.time.monotonic", return_value=10):
            first = cli.snapshot()
            payload["Health"] = []
            second = cli.snapshot()
        self.assertTrue(first.has_health_warnings)
        self.assertFalse(second.has_health_warnings)
        self.assertEqual(second.display_status, "Connected to example.com")
        self.assertTrue(second.exit_node_active)

    def test_generic_hostname_uses_magicdns_device_name(self):
        payload = json.loads(json.dumps(STATUS))
        payload["Peer"]["nodekey:ipad"] = {
            "ID": "node-ipad",
            "HostName": "localhost",
            "DNSName": "ipad-air-gen-4.example.ts.net.",
            "TailscaleIPs": ["100.68.249.3"],
            "OS": "iOS",
            "Online": False,
        }

        snapshot = parse_status(payload)
        ipad = next(device for device in snapshot.devices if device.id == "node-ipad")

        self.assertEqual(ipad.name, "ipad-air-gen-4")

    def test_reconnect_policy_respects_manual_disconnect_and_uses_backoff(self):
        policy = ReconnectPolicy(base_delay=5, maximum_delay=20)
        stopped = Snapshot(backend_state="Stopped")

        self.assertFalse(policy.should_attempt(stopped, enabled=False, want_connected=True, now=0))
        self.assertFalse(policy.should_attempt(stopped, enabled=True, want_connected=False, now=0))
        self.assertFalse(
            policy.should_attempt(Snapshot(backend_state="NeedsLogin"), enabled=True, want_connected=True, now=0)
        )
        self.assertFalse(
            policy.should_attempt(Snapshot(backend_state="Starting"), enabled=True, want_connected=True, now=0)
        )
        self.assertTrue(policy.should_attempt(stopped, enabled=True, want_connected=True, now=0))
        self.assertFalse(policy.should_attempt(stopped, enabled=True, want_connected=True, now=0))
        self.assertEqual(policy.finish(succeeded=False, now=0), 5)
        self.assertFalse(policy.should_attempt(stopped, enabled=True, want_connected=True, now=4.9))
        self.assertTrue(policy.should_attempt(stopped, enabled=True, want_connected=True, now=5))
        self.assertEqual(policy.finish(succeeded=False, now=5), 10)
        policy.failures = 100
        self.assertEqual(policy.finish(succeeded=False, now=15), 20)
        self.assertFalse(policy.should_attempt(Snapshot(backend_state="Running"), enabled=True, want_connected=True, now=6))
        self.assertEqual(policy.failures, 0)

    def test_reconnect_policy_keeps_in_flight_and_cools_down_after_success(self):
        policy = ReconnectPolicy(base_delay=5)
        self.assertTrue(policy.should_attempt(Snapshot(backend_state="Stopped"), enabled=True, want_connected=True, now=0))
        self.assertFalse(policy.should_attempt(Snapshot(backend_state="Running"), enabled=True, want_connected=True, now=1))
        self.assertTrue(policy.in_flight is True)
        self.assertEqual(policy.failures, 0)
        self.assertEqual(policy.finish(succeeded=True, now=2), 5)
        stopped = Snapshot(backend_state="Stopped")
        self.assertFalse(policy.should_attempt(stopped, enabled=True, want_connected=True, now=6.9))
        self.assertTrue(policy.should_attempt(stopped, enabled=True, want_connected=True, now=7))

        failed_status = Snapshot(backend_state="Stopped", error="network unavailable", error_kind="command")
        self.assertFalse(
            ReconnectPolicy().should_attempt(failed_status, enabled=True, want_connected=True, now=0)
        )

    def test_parse_profiles_current_cli_shape(self):
        profiles = parse_profiles(
            [
                {"id": "p1", "nickname": "Work", "tailnet": "corp.example", "account": "me@example.com", "selected": True},
                {"id": "p2", "nickname": "", "tailnet": "Personal", "account": "me@gmail.com", "selected": False},
            ]
        )
        self.assertEqual(len(profiles), 2)
        self.assertEqual(profiles[0].label, "Work (corp.example)")
        self.assertEqual(profiles[1].label, "me@gmail.com (Personal)")
        self.assertTrue(profiles[0].selected)

    def test_snapshot_uses_argument_arrays_and_combines_payloads(self):
        calls = []

        def runner(argv, timeout):
            calls.append(tuple(argv))
            if argv[1:3] == ["status", "--json"]:
                return CommandResult(json.dumps(STATUS), "", 0)
            if argv[1:4] == ["switch", "--list", "--json"]:
                return CommandResult('[{"id":"p1","account":"me","selected":true}]', "", 0)
            if argv[1:4] == ["get", "--json", "all"]:
                return CommandResult('{"accept-dns":true}', "", 0)
            self.fail(str(argv))

        snapshot = TailscaleCLI(runner=runner).snapshot()
        self.assertEqual(snapshot.profiles[0].id, "p1")
        self.assertTrue(preference_value(snapshot.preferences, "accept-dns"))
        self.assertEqual(calls[0], ("tailscale", "status", "--json"))

    def test_external_exit_change_refreshes_preferences_without_refetching_profiles(self):
        calls = []
        status = dict(STATUS)

        def runner(argv, timeout):
            calls.append(argv[1])
            if argv[1] == "status":
                return CommandResult(json.dumps(status))
            if argv[1] == "switch":
                return CommandResult('[{"id":"p1","selected":true}]')
            if argv[1] == "get":
                value = "auto:any" if status.get("ExitNodeStatus") else ""
                return CommandResult(json.dumps({"exit-node": value}))
            self.fail(str(argv))

        cli = TailscaleCLI(runner=runner)
        with patch("tailtray.core.time.monotonic", return_value=10):
            self.assertEqual(cli.snapshot().configured_exit_node, "auto:any")
            self.assertTrue(cli.snapshot().exit_node_active)
            status.pop("ExitNodeStatus")
            disabled = cli.snapshot()
            self.assertEqual(disabled.exit_node_state, "none")
            self.assertEqual(disabled.profile_id, "p1")
        self.assertEqual(calls, ["status", "switch", "get", "status", "status", "get"])

    def test_resume_revalidates_profile_preference_and_stable_node_immediately_before_write(self):
        for change in ("profile", "selection", "removed", "reassigned", "permission", "unchanged"):
            with self.subTest(change=change):
                calls = []
                status = json.loads(json.dumps(STATUS))
                status["BackendState"] = "Stopped"
                status.pop("ExitNodeStatus")
                peer = status["Peer"]["nodekey:abc"]
                peer["ExitNode"] = False
                profile, preference = "one", ""
                def runner(argv, timeout):
                    calls.append(argv[1:])
                    if argv[1] == "status":
                        return CommandResult(json.dumps(status))
                    if argv[1] == "switch":
                        return CommandResult(json.dumps([{"id": profile, "selected": True}]))
                    if argv[1] == "get":
                        if preference is None:
                            return CommandResult("", "permission denied", 1)
                        return CommandResult(json.dumps({"exit-node": preference}))
                    self.assertEqual(argv[1], "set")
                    return CommandResult()

                cli = TailscaleCLI(runner=runner)
                before = cli.snapshot()
                self.assertEqual(before.resume_exit("node-1"), ("amsterdam", "100.100.1.1"))
                calls.clear()
                if change == "profile":
                    profile = "two"
                elif change == "selection":
                    preference = "auto:any"
                elif change == "permission":
                    preference = None
                elif change == "removed":
                    peer["ExitNodeOption"] = False
                elif change == "reassigned":
                    peer["ID"] = "new"
                if change == "unchanged":
                    cli.resume_exit_node("one", "node-1", "100.100.1.1")
                    self.assertEqual(calls[-1], ["set", "--exit-node=100.100.1.1"])
                else:
                    with self.assertRaises(TailscaleError):
                        cli.resume_exit_node("one", "node-1", "100.100.1.1")
                    self.assertNotIn("set", [args[0] for args in calls])
                self.assertEqual([args[0] for args in calls[:3]], ["status", "switch", "get"])

    def test_optional_metadata_cache_is_not_reused_for_another_profile(self):
        payload = json.loads(json.dumps(STATUS))
        payload["CurrentTailnet"]["Name"] = "other.example"
        calls = []

        def runner(argv, timeout):
            calls.append(tuple(argv))
            if argv[1:3] == ["status", "--json"]:
                return CommandResult(json.dumps(payload), "", 0)
            return CommandResult("", "unavailable", 1)

        cli = TailscaleCLI(runner=runner)
        cli._profiles_cache = (0, parse_profiles([{"id": "old"}]), ("", "example.com"))
        with patch("tailtray.core.time.monotonic", return_value=10):
            snapshot = cli.snapshot()
        self.assertEqual(snapshot.profiles, ())

    def test_optional_metadata_exceptions_do_not_discard_status_and_fresh_cache_skips_reads(self):
        calls = []
        metadata_enabled = True

        def runner(argv, timeout):
            calls.append(tuple(argv))
            if argv[1:3] == ["status", "--json"]:
                return CommandResult(json.dumps(STATUS), "", 0)
            if metadata_enabled:
                if argv[1:4] == ["switch", "--list", "--json"]:
                    return CommandResult('[{"id":"p1"}]', "", 0)
                return CommandResult('{"accept-dns":true}', "", 0)
            raise TailscaleError("metadata timed out", kind="timeout")

        cli = TailscaleCLI(runner=runner)
        with patch("tailtray.core.time.monotonic", return_value=10):
            first = cli.snapshot()
        self.assertEqual(first.profiles[0].id, "p1")
        calls.clear()
        metadata_enabled = False
        with patch("tailtray.core.time.monotonic", return_value=20):
            second = cli.snapshot()
        self.assertTrue(second.connected)
        self.assertEqual([call[1:3] for call in calls], [("status", "--json")])

    def test_command_failures_are_classified_without_throwing_from_snapshot(self):
        def runner(argv, timeout):
            return CommandResult("", "failed to connect to local tailscaled; it doesn't appear to be running", 1)

        snapshot = TailscaleCLI(runner=runner).snapshot()
        self.assertEqual(snapshot.error_kind, "daemon")
        self.assertIn("not running", snapshot.display_status)

    def test_uncached_metadata_timeout_preserves_primary_status(self):
        def runner(argv, timeout):
            if argv[1:3] == ["status", "--json"]:
                return CommandResult(json.dumps(STATUS))
            raise TailscaleError("metadata timeout", kind="timeout")

        snapshot = TailscaleCLI(runner=runner).snapshot()
        self.assertTrue(snapshot.connected)
        self.assertEqual(snapshot.error, "")
        self.assertEqual(snapshot.preferences, {})

    def test_generic_network_connect_failure_is_not_daemon_classified(self):
        def runner(argv, timeout):
            return CommandResult("", "failed to connect to network", 1)

        snapshot = TailscaleCLI(runner=runner).snapshot()
        self.assertEqual(snapshot.error_kind, "command")

    def test_boolean_preference_is_allowlisted(self):
        cli = TailscaleCLI(runner=lambda argv, timeout: CommandResult())
        with self.assertRaises(ValueError):
            cli.set_preference("hostname", True)

    def test_mutations_invalidate_optional_metadata_cache(self):
        cli = TailscaleCLI(runner=lambda argv, timeout: CommandResult())
        cli._profiles_cache = (0, (), ())
        cli._preferences_cache = (0, {}, ())
        cli.set_preference("accept-dns", True)
        self.assertIsNone(cli._profiles_cache)
        self.assertIsNone(cli._preferences_cache)

    def test_tailnet_switch_invalidates_metadata_even_on_error(self):
        for result in (CommandResult(), CommandResult(stderr="switch failed", returncode=1)):
            calls = []

            def runner(argv, timeout):
                calls.append(argv)
                return result

            cli = TailscaleCLI(runner=runner)
            cli._profiles_cache = (0, (), ())
            cli._preferences_cache = (0, {"exit-node": "old-node"}, ())
            if result.returncode:
                with self.assertRaises(TailscaleError):
                    cli.switch_profile("p2")
            else:
                cli.switch_profile("p2")
            self.assertEqual(calls, [["tailscale", "switch", "p2"]])
            self.assertIsNone(cli._profiles_cache)
            self.assertIsNone(cli._preferences_cache)

    def test_operator_command_rejects_option_injection(self):
        self.assertEqual(privileged_operator_command("vladimir")[-1], "--operator=vladimir")
        with self.assertRaises(ValueError):
            privileged_operator_command("--help")

    def test_login_url_is_extracted_from_timed_login_output(self):
        def runner(argv, timeout):
            return CommandResult("", "To authenticate, visit:\nhttps://login.tailscale.com/a/abc123\n", 1)

        self.assertEqual(
            TailscaleCLI(runner=runner).begin_interactive_login(),
            "https://login.tailscale.com/a/abc123",
        )

    def test_sign_in_error_links_and_stale_urls_are_not_success(self):
        for text in (
            "login access denied; see https://tailscale.com/docs/operator",
            "To authenticate, visit:\nhttps://login.tailscale.com/a/stale\nlogin access denied",
        ):
            with self.subTest(text=text):
                cli = TailscaleCLI(runner=lambda _argv, _timeout: CommandResult(stderr=text, returncode=1))
                with self.assertRaises(TailscaleError) as raised:
                    cli.begin_sign_in()
                self.assertEqual(raised.exception.kind, "permission")

    def test_settings_error_mentioning_operator_is_not_permission_denied(self):
        text = "changing settings via 'tailscale up' requires mentioning all non-default flags: tailscale up --operator=alice"
        cli = TailscaleCLI(runner=lambda _argv, _timeout: CommandResult(stderr=text, returncode=1))
        with self.assertRaises(TailscaleError) as raised:
            cli.begin_sign_in()
        self.assertEqual(raised.exception.kind, "command")

    def test_timeout_with_only_a_documentation_link_is_not_sign_in(self):
        cli = TailscaleCLI(runner=lambda _argv, _timeout: CommandResult(
            stderr="Request failed; see https://tailscale.com/docs/network", returncode=1))
        with self.assertRaises(TailscaleError):
            cli.begin_sign_in()

    def test_connect_preserves_nondefault_preferences_by_passing_no_flags(self):
        calls = []

        def runner(argv, timeout):
            calls.append((tuple(argv), timeout))
            if len(argv) > 2:
                return CommandResult(
                    "",
                    "changing settings via 'tailscale up' requires mentioning all non-default flags: "
                    "tailscale up --exit-node=100.90.32.25",
                    1,
                )
            return CommandResult()

        TailscaleCLI(runner=runner).connect()

        self.assertEqual(calls, [(("tailscale", "up"), 25)])

    def test_full_restart_runs_down_service_restart_status_and_up(self):
        calls = []

        def runner(argv, timeout):
            calls.append(tuple(argv))
            return CommandResult("{}" if argv[1:3] == ["status", "--json"] else "", "", 0)

        cli = TailscaleCLI(runner=runner)
        cli.full_restart(lambda: calls.append(("systemctl", "restart", "tailscaled.service")))
        self.assertEqual(
            calls,
            [
                ("tailscale", "down"),
                ("systemctl", "restart", "tailscaled.service"),
                ("tailscale", "status", "--json"),
                ("tailscale", "up"),
            ],
        )

    def test_full_restart_continues_when_down_reports_daemon_stopped(self):
        calls = []

        def runner(argv, timeout):
            calls.append(tuple(argv))
            if argv[1:3] == ["down"]:
                raise TailscaleError("tailscaled is not running", kind="daemon")
            return CommandResult("{}" if argv[1:3] == ["status", "--json"] else "", "", 0)

        TailscaleCLI(runner=runner).full_restart(lambda: calls.append(("systemctl", "restart")))
        self.assertEqual(
            calls,
            [
                ("tailscale", "down"),
                ("systemctl", "restart"),
                ("tailscale", "status", "--json"),
                ("tailscale", "up"),
            ],
        )

    def test_full_restart_preserves_non_daemon_down_errors(self):
        def runner(argv, timeout):
            raise TailscaleError("permission denied", kind="permission")

        with self.assertRaisesRegex(TailscaleError, "permission denied"):
            TailscaleCLI(runner=runner).full_restart(lambda: self.fail("restart must not run"))

    def test_privileged_restart_command_is_fixed(self):
        self.assertEqual(
            privileged_restart_service_command(),
            ["pkexec", "systemctl", "restart", "tailscaled.service"],
        )


if __name__ == "__main__":
    unittest.main()
