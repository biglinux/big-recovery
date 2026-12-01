"""A NetworkManager secret agent for the recovery session.

The session runs no desktop shell, and the shell is what answers
NetworkManager when a network needs a password: without an agent, joining a
Wi-Fi network from GNOME's settings fails with no question asked. This one
asks for Wi-Fi passwords only, keeps nothing, and answers NetworkManager alone.
"""

from __future__ import annotations

import gettext
import string
import sys

from gi.repository import Adw, Gio, GLib, Gtk

_ = gettext.gettext

NM = "org.freedesktop.NetworkManager"
INTERFACE = "org.freedesktop.NetworkManager.SecretAgent"
WIRELESS = "802-11-wireless"
WIRELESS_SECURITY = "802-11-wireless-security"
ALLOW_INTERACTION = 0x1
# The key managements whose secret is one password; WEP, LEAP and 802.1X ask more.
PASSWORD_KEY_MGMT = frozenset({"wpa-psk", "sae"})
NODE = Gio.DBusNodeInfo.new_for_xml(f"""
<node>
  <interface name="{INTERFACE}">
    <method name="GetSecrets">
      <arg type="a{{sa{{sv}}}}" direction="in"/>
      <arg type="o" direction="in"/>
      <arg type="s" direction="in"/>
      <arg type="as" direction="in"/>
      <arg type="u" direction="in"/>
      <arg type="a{{sa{{sv}}}}" direction="out"/>
    </method>
    <method name="CancelGetSecrets">
      <arg type="o" direction="in"/>
      <arg type="s" direction="in"/>
    </method>
    <method name="SaveSecrets">
      <arg type="a{{sa{{sv}}}}" direction="in"/>
      <arg type="o" direction="in"/>
    </method>
    <method name="DeleteSecrets">
      <arg type="a{{sa{{sv}}}}" direction="in"/>
      <arg type="o" direction="in"/>
    </method>
  </interface>
</node>
""")


def password_accepted(key_mgmt: str, text: str) -> bool:
    """NetworkManager's rule: WPA takes 8 to 63 bytes or 64 hex digits; SAE
    (WPA3) takes any password."""
    if key_mgmt == "sae":
        return bool(text)
    size = len(text.encode())
    return 8 <= size <= 63 or (size == 64 and all(c in string.hexdigits for c in text))


def register(bus: Gio.DBusConnection, parent: Gtk.Window) -> int:
    """Answer NetworkManager's password requests on `bus` with dialogs over
    `parent`, registering again each time NetworkManager starts. Returns the
    name watch id."""
    dialogs: dict[str, Adw.AlertDialog] = {}  # open ones, by connection path
    owner = ""  # NetworkManager's unique name, the only caller answered

    def ask(
        invocation: Gio.DBusMethodInvocation, ssid: str, key_mgmt: str, path: str
    ) -> None:
        entry = Adw.PasswordEntryRow(title=_("Password"), activates_default=True)
        rows = Gtk.ListBox(
            css_classes=["boxed-list"], selection_mode=Gtk.SelectionMode.NONE
        )
        rows.append(entry)
        dialog = Adw.AlertDialog(
            heading=_("Wi-Fi password"),
            body=_("Type the password of the network “%s”.") % ssid,
            extra_child=rows,
        )
        dialog.add_response("cancel", _("Cancel"))
        dialog.add_response("connect", _("Connect"))
        dialog.set_response_appearance("connect", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("connect")
        dialog.set_close_response("cancel")
        dialog.set_response_enabled("connect", False)
        changed = entry.connect(
            "changed",
            lambda row: dialog.set_response_enabled(
                "connect", password_accepted(key_mgmt, row.get_text())
            ),
        )

        def answered(_dialog: Adw.AlertDialog, response: str) -> None:
            # The handler holds the dialog, which holds the entry: a cycle
            # that would keep the password in memory.
            entry.disconnect(changed)
            if dialogs.get(path) is dialog:
                del dialogs[path]
            if response != "connect":
                invocation.return_dbus_error(f"{INTERFACE}.UserCanceled", "Cancelled")
                return
            secrets = {WIRELESS_SECURITY: {"psk": GLib.Variant("s", entry.get_text())}}
            invocation.return_value(GLib.Variant("(a{sa{sv}})", (secrets,)))

        dialog.connect("response", answered)
        dialogs[path] = dialog
        # The request comes while the network window has the focus; inside the
        # recovery window, the dialog would open behind it.
        dialog.present(parent if parent.is_active() else None)

    def method_call(
        _connection: Gio.DBusConnection,
        sender: str,
        _object_path: str,
        _interface: str,
        method: str,
        parameters: GLib.Variant,
        invocation: Gio.DBusMethodInvocation,
    ) -> None:
        if not owner or sender != owner:
            invocation.return_dbus_error(
                "org.freedesktop.DBus.Error.AccessDenied", "Only NetworkManager may ask"
            )
            return
        if method == "GetSecrets":
            settings, path, setting_name, _hints, flags = parameters.unpack()
            key_mgmt = settings.get(WIRELESS_SECURITY, {}).get("key-mgmt", "")
            if (
                setting_name == WIRELESS_SECURITY
                and key_mgmt in PASSWORD_KEY_MGMT
                and flags & ALLOW_INTERACTION
                and WIRELESS in settings
            ):
                ssid = bytes(settings[WIRELESS]["ssid"]).decode(
                    "utf-8", errors="replace"
                )
                ask(invocation, ssid, key_mgmt, path)
            else:
                invocation.return_dbus_error(f"{INTERFACE}.NoSecrets", "Not asked here")
            return
        if method == "CancelGetSecrets":
            dialog = dialogs.get(parameters.unpack()[0])
            if dialog is not None:
                dialog.close()
        # SaveSecrets and DeleteSecrets: the agent keeps nothing.
        invocation.return_value(None)

    def registered(connection: Gio.DBusConnection, result: Gio.AsyncResult) -> None:
        try:
            connection.call_finish(result)
        except GLib.Error as error:
            # The network windows still open; only Wi-Fi passwords go unasked.
            print(
                f"big-recovery: no Wi-Fi password agent: {error.message}",
                file=sys.stderr,
            )

    def appeared(connection: Gio.DBusConnection, _name: str, name_owner: str) -> None:
        nonlocal owner
        owner = name_owner
        connection.call(
            NM,
            "/org/freedesktop/NetworkManager/AgentManager",
            "org.freedesktop.NetworkManager.AgentManager",
            "Register",
            GLib.Variant("(s)", ("br.com.biglinux.recovery",)),
            None,
            Gio.DBusCallFlags.NONE,
            -1,
            None,
            registered,
        )

    def vanished(_connection: Gio.DBusConnection, _name: str) -> None:
        nonlocal owner
        owner = ""

    bus.register_object(
        "/org/freedesktop/NetworkManager/SecretAgent", NODE.interfaces[0], method_call
    )
    return Gio.bus_watch_name_on_connection(
        bus, NM, Gio.BusNameWatcherFlags.NONE, appeared, vanished
    )
