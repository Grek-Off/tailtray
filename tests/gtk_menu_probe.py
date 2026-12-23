"""Runtime GTK renderer assertions, without a window or daemon."""

from unittest.mock import Mock

from tailtray.app import TailTrayApp
from tailtray.core import Device, Snapshot
from tailtray.gtk_menu import Gtk, GtkMenu
from tailtray.menu import Entry, build_menu


def main():
    assert Gtk.init_check()[0], "GTK display is unavailable"
    activate = Mock()
    renderer = GtkMenu(activate)
    renderer.update((Entry("connection", "Disconnect", "disconnect"),
                     Entry("more", "More", children=(Entry("dns", "DNS", "preference", checked=False),))))
    connection, more = renderer.menu.get_children()
    submenu = more.get_submenu()
    dns = submenu.get_children()[0]
    renderer.update((Entry("connection", "Connect", "connect"),
                     Entry("more", "More", children=(Entry("dns", "DNS", "preference", checked=True),))))
    assert renderer.menu.get_children()[0] is connection
    assert more.get_submenu() is submenu
    assert submenu.get_children()[0] is dns
    assert connection.get_label() == "Connect"
    assert dns.get_active()
    activate.assert_not_called()
    connection.activate()
    assert activate.call_args.args[0].command == "connect"
    dns.activate()
    assert activate.call_args.args[1] is False
    renderer.update((Entry("connection", "Connect", "connect"),
                     Entry("more", "More", children=(Entry("dns", "DNS", "preference", checked=True),))))
    assert dns.get_active() and activate.call_count == 2
    for order in ("abcd", "edfac", "fedca", "aefdg", "gdefa"):
        renderer.update(tuple(Entry(key, key) for key in order))
        assert [item._key for item in renderer.menu.get_children()] == list(order)
    snapshot = Snapshot(backend_state="Running", devices=(Device("pc", "PC", ("100.64.0.1",)),))
    options = dict(status="Connected", busy=False, operation=None, settings={}, secrets_available=False,
                   has_key=False, autostart=False)
    renderer.update(build_menu(snapshot, **options))
    devices = next(item for item in renderer.menu.get_children() if item._key == "devices")
    menu = devices.get_submenu().get_children()[0].get_submenu()
    ping = next(item for item in menu.get_children() if item._key == "ping:pc")
    ping.activate()
    assert activate.call_args.args[0].args == ("pc", "100.64.0.1")
    renderer.update(build_menu(snapshot, **options, pings={"pc": "22 ms · DERP"}))
    assert ping in menu.get_children() and "22 ms" in ping.get_label()
    controller = TailTrayApp.__new__(TailTrayApp)
    controller._report = None
    controller.show_report("Diagnostics", "Example <plain text>")
    assert controller._report.get_visible()
    controller._report.response(Gtk.ResponseType.CLOSE)
    assert controller._report is None
    renderer.update(())
    renderer.menu.destroy()
    print("PASS: GTK stable items, new callbacks, no programmatic checkbox activation")


if __name__ == "__main__":
    main()
