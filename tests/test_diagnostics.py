"""Daemon and probe responses, without touching the real daemon or network."""

import json
import socket
import unittest
from unittest.mock import Mock, call, patch

from tailtray.core import CommandResult, TailscaleCLI, TailscaleError, parse_status
from tailtray.diagnostics import PeerStats, PingResult, check_tunnel_tls


class PeerStatsTests(unittest.TestCase):
    def test_status_collects_peer_details_from_the_same_response(self):
        peer = {"ID": "p", "HostName": "localhost", "DNSName": "server.example.ts.net.",
                "TailscaleIPs": ["fd7a:115c:a1e0::1"], "Online": True, "Active": True,
                "Protocol": "wg-v1-ts-pqh-v1", "LastProtocol": "wg-v1", "Relay": "fra",
                "LastHandshake": "2026-12-21T14:12:45.123456789Z", "TxBytes": 500, "RxBytes": 2**30}
        status = parse_status({"Peer": [peer], "Self": {"ID": "self", "TailscaleIPs": ["100.64.0.3"]}})
        self.assertIsNone(status.peer("self"))
        self.assertFalse(status.devices[0].ping_ip)
        device = status.peer("p")
        self.assertEqual(device.name, "server")
        self.assertEqual(device.hostname, "localhost")
        self.assertEqual(device.dns_name, "server.example.ts.net")
        self.assertEqual(device.ping_ip, "fd7a:115c:a1e0::1")
        self.assertEqual(device.stats.summary(True), "DERP · Hybrid PQ")
        self.assertEqual(device.stats.summary(False), "Inactive")
        self.assertIn("2026-12", device.stats.handshake)
        self.assertEqual(device.stats.sent, "500 B")
        self.assertEqual(device.stats.received, "1.0 GiB")

    def test_last_protocol_never_implies_current_session_or_route(self):
        peer = {"Relay": "lhr", "Active": False, "LastProtocol": "wg-v1-ts-pqh-v1"}
        self.assertEqual(PeerStats.from_status(peer).summary(True), "Idle · Last session: Hybrid PQ")
        peer.update(Active=True, Protocol="wg-v1", PeerRelay="10.0.0.1:2:3")
        self.assertEqual(PeerStats.from_status(peer).summary(True), "Peer relay · WireGuard")
        peer.update(CurAddr="10.0.0.2:123", Protocol="future")
        self.assertEqual(PeerStats.from_status(peer).summary(True), "Direct · Unknown")

    def test_older_or_malformed_fields_do_not_invent_a_session(self):
        for value in (None, "", "0001-01-01T00:00:00Z", "invalid", "2026-01-02", 12):
            with self.subTest(value=value):
                stats = PeerStats.from_status({"Relay": "lhr", "LastHandshake": value, "TxBytes": -1, "RxBytes": True})
                self.assertEqual(stats, PeerStats())


class DiagnosticCommandsTests(unittest.TestCase):
    def test_tunnel_probe_uses_tsmp(self):
        runner = Mock(return_value=CommandResult("pong from router (100.64.0.1, 12345) via TSMP in 9ms"))
        self.assertEqual(TailscaleCLI(runner=runner).ping("100.64.0.1", tunnel=True), PingResult("9 ms", "TSMP"))
        runner.assert_called_once_with(["tailscale", "ping", "--tsmp", "--c=2", "--timeout=3s", "100.64.0.1"], 12)

    def test_ping_uses_last_reply_without_demanding_a_direct_route(self):
        first = "pong from peer (100.64.0.1) via DERP(fra) in 120ms\n"
        for via, expected in (("DERP(fra)", "DERP"), ("peer-relay(100.64.0.4:33:1)", "Peer relay"),
                              ("[2001:db8::1]:34", "Direct"), ("192.0.2.1:34", "Direct"), ("disco", "Unknown route")):
            with self.subTest(via=via):
                runner = Mock(return_value=CommandResult(first + f"pong from peer (100.64.0.1) via {via} in 12ms\n"))
                result = TailscaleCLI(runner=runner).ping("100.64.0.1")
                self.assertEqual(result, PingResult("12 ms", expected))
                runner.assert_called_once_with(["tailscale", "ping", "--c=3", "--timeout=2s", "--until-direct=false",
                                                "100.64.0.1"], 12)

    def test_ping_rejects_flags_errors_and_unrecognized_replies(self):
        runner = Mock(side_effect=[CommandResult(stderr="no reply", returncode=1), CommandResult("weird")])
        cli = TailscaleCLI(runner=runner)
        for invalid in ("--c=0", "peer.example", "", "100.64.0.1;cmd"):
            with self.assertRaises(ValueError):
                cli.ping(invalid)
        runner.assert_not_called()
        with self.assertRaisesRegex(TailscaleError, "no reply"):
            cli.ping("100.64.0.1")
        with self.assertRaisesRegex(TailscaleError, "recognizable"):
            cli.ping("100.64.0.1")

    def test_netcheck_displays_only_known_fields_with_correct_units(self):
        payload = {"UDP": True, "IPv4": True, "IPv6": False, "MappingVariesByDestIP": None,
                   "PreferredDERP": 7, "RegionLatency": {"7": 15300000}, "GlobalV4": "192.0.2.1:987"}
        runner = Mock(return_value=CommandResult(json.dumps(payload)))
        report = TailscaleCLI(runner=runner).netcheck()
        runner.assert_called_once_with(["tailscale", "netcheck", "--format=json"], 20)
        self.assertIn("UDP reachable: Yes", report)
        self.assertIn("IPv6 STUN reply: No", report)
        self.assertIn("destination: Unknown", report)
        self.assertIn("Region 7 (15.3 ms)", report)
        self.assertNotIn("192.0.2.1", report)
        for bad in ("[]", "{}", "not JSON"):
            runner.return_value = CommandResult(bad)
            with self.assertRaises(TailscaleError):
                TailscaleCLI(runner=runner).netcheck()

    @patch("tailtray.core.check_tunnel_tls")
    def test_external_probe_requires_the_same_active_exit_before_and_after(self, probe):
        active = {"TUN": True, "BackendState": "Running", "Self": {"ID": "me"},
                  "ExitNodeStatus": {"ID": "exit", "Online": True}}
        expected = parse_status(active)
        good = CommandResult(json.dumps(active))
        runner = Mock(return_value=good)
        cli = TailscaleCLI(runner=runner)
        cli.check_exit_internet(expected)
        self.assertEqual(runner.call_args_list, [call(["tailscale", "status", "--json"], 8)] * 2)
        probe.assert_called_once_with()
        for changes in ({"BackendState": "Stopped"}, {"TUN": False}, {"Self": {"ID": "other"}},
                        {"ExitNodeStatus": {"ID": "other", "Online": True}}, {"ExitNodeStatus": {}}):
            with self.subTest(changes=changes):
                bad = CommandResult(json.dumps(active | changes))
                probe.reset_mock()
                runner.side_effect = [bad, good, bad]
                with self.assertRaises(TailscaleError):
                    cli.check_exit_internet(expected)
                probe.assert_not_called()
                with self.assertRaises(TailscaleError):
                    cli.check_exit_internet(expected)
                probe.assert_called_once_with()

    @patch("tailtray.diagnostics.ssl.create_default_context")
    @patch("tailtray.diagnostics.socket.socket")
    def test_external_probe_is_bound_before_connect_and_fails_closed(self, create_socket, context):
        sock = create_socket.return_value.__enter__.return_value
        sock.setsockopt.side_effect = PermissionError()
        with self.assertRaises(PermissionError):
            check_tunnel_tls()
        sock.connect.assert_not_called()
        self.assertEqual(create_socket.call_count, 1)
        sock.setsockopt.side_effect = None
        check_tunnel_tls()
        self.assertEqual(sock.method_calls[-2:], [call.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE,
                                                                  b"tailscale0\0"), call.connect(("1.1.1.1", 443))])
        context.return_value.wrap_socket.assert_called_once_with(sock, server_hostname="1.1.1.1")
