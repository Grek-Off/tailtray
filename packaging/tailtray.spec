Name:           tailtray
Version:        0.2.0
Release:        1%{?dist}
Summary:        Native tray controller for the Tailscale daemon
License:        MIT
Source0:        %{name}-%{version}.tar.gz
BuildArch:      noarch

BuildRequires:  python3

Requires:       tailscale >= 1.56
Requires:       python3 >= 3.11
Requires:       python3-gobject
Requires:       gobject-introspection
Requires:       python3-pyside6
Requires:       libayatana-appindicator-gtk3
Requires:       libsecret
Requires:       libnotify
Recommends:     gnome-shell-extension-appindicator

%description
TailTray is an unofficial Qt/GTK tray controller for the official
Tailscale daemon. It manages connection state, profiles, exit nodes, common
preferences, and optional keyring-backed automatic sign-in.

%prep
%autosetup

%build
# Pure Python; no build step required.

%install
install -d %{buildroot}%{_prefix}/lib/tailtray/tailtray
install -m 0644 src/tailtray/*.py %{buildroot}%{_prefix}/lib/tailtray/tailtray/
install -Dm 0755 bin/tailtray %{buildroot}%{_bindir}/tailtray
install -Dm 0644 data/io.github.tailtray.desktop %{buildroot}%{_datadir}/applications/io.github.tailtray.desktop
install -Dm 0644 data/io.github.tailtray.metainfo.xml %{buildroot}%{_metainfodir}/io.github.tailtray.metainfo.xml
for icon in data/icons/hicolor/scalable/status/*.svg; do
  install -Dm 0644 "$icon" "%{buildroot}%{_datadir}/icons/hicolor/scalable/status/$(basename "$icon")"
done
for icon in data/tray-icons/*.png; do
  install -Dm 0644 "$icon" "%{buildroot}%{_datadir}/tailtray/icons/$(basename "$icon")"
done

%check
%{python3} -m unittest tests.test_packaging -v

%files
%license LICENSE
%doc README.md
%{_bindir}/tailtray
%{_prefix}/lib/tailtray/
%{_datadir}/applications/io.github.tailtray.desktop
%{_metainfodir}/io.github.tailtray.metainfo.xml
%{_datadir}/icons/hicolor/scalable/status/tailtray-*.svg
%{_datadir}/tailtray/icons/tailtray-hc-v2-*.png

%changelog
* Wed Dec 23 2026 Vladimir Grekov <grekov.vs@gmail.com> - 0.2.0-1
- Add peer, tunnel and network diagnostics and per-profile exit node shortcuts
- Skip unchanged native menu updates

* Mon Nov 30 2026 Vladimir Grekov <grekov.vs@gmail.com> - 0.1.7-1
- Add native Fedora 45 packages and signed DNF repository

* Sat Oct 10 2026 Vladimir Grekov <grekov.vs@gmail.com> - 0.1.6-1
- Publish source, native packages and signed update repositories on GitHub
- Add protected releases, public contribution and security guidance

* Fri Oct 09 2026 TailTray contributors <codex@local> - 0.1.5-1
- Use immutable release links without invalid DEB download aliases

* Fri Oct 09 2026 TailTray contributors <codex@local> - 0.1.4-1
- Separate signed repository paths from flat immutable Registry storage
- Verify public HTTPS apt and dnf consumers after deployment

* Fri Oct 09 2026 TailTray contributors <codex@local> - 0.1.3-1
- Upload release binaries as files, not URL-encoded forms
- Gate installed-package runtimes and signed repositories on four distributions

* Fri Oct 09 2026 TailTray contributors <codex@local> - 0.1.2-1
- Keep tunnel availability separate from daemon health warnings
- Fix nested immutable artifact paths in release publication

* Fri Oct 09 2026 TailTray contributors <codex@local> - 0.1.1-1
- Signed multi-distribution releases and package repositories
- Require GTK introspection typelibs on clean installations
* Wed Sep 02 2026 TailTray contributors <codex@local> - 0.1.0-1
- Initial Fedora package
