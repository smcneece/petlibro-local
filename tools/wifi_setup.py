"""
Petlibro Wi-Fi Setup - put a device on your Wi-Fi without the Petlibro app.

Gives a new or reset device your Wi-Fi details and the address of your own MQTT
broker, over the Wi-Fi hotspot the device opens in setup mode. It needs no
Petlibro app, account or cloud, and no DNS override.

Tested on one device so far: a Dockstream RFID Smart Fountain (PLWF305, firmware
1.0.21). Other models may work differently or not at all.

Requirements: Python 3.9+, no extra packages needed, and a computer with Wi-Fi.
You join the device's hotspot by hand, so it isn't tied to one operating system.

SECURITY: the device's hotspot has no password and the setup message is not
encrypted, so someone nearby could read your Wi-Fi password while it is sent. The
Petlibro app has the same weakness. This script asks for the password, doesn't
show it, and never saves it.

FEEDERS: write down the feeding plans before you reset one, in case the reset
clears them, and have another way to feed your pet ready.

How to use it
-------------
Start on your normal Wi-Fi, and use the address of the computer your broker runs
on (your Home Assistant):

    python3 wifi_setup.py --broker 192.168.1.10 --learn

1. Type your Wi-Fi name and password. The device needs a 2.4 GHz network.

2. Put the device in setup mode. On the RFID fountain, hold Reset for 6 seconds,
   until the light blinks white. Then join this computer to the device's hotspot,
   whose name starts with "PL-", and press Enter.

3. Go back to your normal Wi-Fi. The device now connects to this computer, which
   shows you its MQTT login. In Petlibro Local, choose Add Device > Manual Setup
   and enter it.

4. Put the device in setup mode and join its hotspot once more. This time the
   script points it at your broker.

Add the device before step 4. Petlibro Local only answers devices that have been
added to it, and a new device gives up after about 20 seconds without an answer.

If the device is already in Petlibro Local, leave out --learn. The script then only
does steps 1, 2 and 4. That also works for a second device of the same model, since
they share one login: copy it from the first device's Edit form.

If a firewall protects your broker, let the new device through on port 1883 first.

PRIVACY: --learn shows the device's serial number, username and password on screen.
Don't post that output publicly.
"""

import argparse
import getpass
import ipaddress
import socket
import struct
import sys
import time

MQTT_PORT = 1883
SETUP_PORT = 17484            # UDP, open on a device in setup mode
SET_WIFI_AND_BROKER = 3
ACCOUNT = "1"                 # normally the owner's Petlibro account number, but 1 works
LOGIN_WAIT_SECS = 180


# ── Talking to the device ────────────────────────────────────────────────────

def build_packet(wifi: str, password: str, broker: str) -> bytes:
    """The setup message, as recorded from the Petlibro app."""
    fields = b""
    for text in (wifi, password, f"{broker}:{MQTT_PORT}", ACCOUNT):
        raw = text.encode("utf-8")
        fields += bytes([len(raw)]) + raw
    return b"DL" + bytes([SET_WIFI_AND_BROKER, 0, 0, len(fields)]) + fields + b"\xff"


def refuses(host: str, port: int) -> bool:
    """True if something at host answers that this UDP port is closed. An open port
    stays silent, and so does an address with nothing behind it."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(0.7)
        try:
            s.connect((host, port))
            s.send(b"\0")
            s.recv(64)
        except ConnectionError:
            return True
        except OSError:
            pass
    return False


def in_setup_mode(host: str) -> bool:
    """The setup port is open and the one next to it is closed. This keeps the Wi-Fi
    password from going to a home router that happens to have the same address."""
    return not refuses(host, SETUP_PORT) and refuses(host, SETUP_PORT - 1)


def found_device(host: str) -> bool:
    """Checked three times in a row, since one lost packet could mislead it. Keeps
    trying for a few seconds: a hotspot that was just joined isn't ready at once."""
    for _ in range(6):
        if all(in_setup_mode(host) for _ in range(3)):
            return True
        time.sleep(1)
    return False


def set_up(device: str, wifi: str, password: str, broker: str) -> None:
    """Send the setup message, once this computer is on the device's hotspot."""
    print("\nPut the device in setup mode, then join this computer to the device's Wi-Fi")
    print('hotspot. Its name starts with "PL-".')
    input(f'Then press Enter to tell it to join "{wifi}" and use the broker at {broker}. ')
    while not found_device(device):
        print(f"\nNothing was sent, because no device in setup mode answers at {device}.")
        input("Check that this computer is on the hotspot, then press Enter to try again. ")

    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.sendto(build_packet(wifi, password, broker), (device, SETUP_PORT))
    # It sends no reply. Closing its hotspot is the sign that it took the message.
    missed = 0
    for _ in range(20):
        missed = 0 if in_setup_mode(device) else missed + 1
        if missed == 3:
            print("The device closed its hotspot, so it got the message.")
            return
    sys.exit("The hotspot is still there, so the device didn't act on the message.")


# ── Standing in for the broker, to get the login ─────────────────────────────

def read_login(link: socket.socket) -> tuple[str, str, str]:
    """Serial number, username and password from the first message a device sends."""
    stream = link.makefile("rb")
    if stream.read(1) != b"\x10":
        raise ValueError("not an MQTT login")
    size = shift = 0
    while shift < 28:
        digit = stream.read(1)[0]
        size |= (digit & 0x7F) << shift
        shift += 7
        if digit < 0x80:
            break
    body = stream.read(size)

    def text(at: int) -> tuple[str, int]:
        end = at + 2 + struct.unpack_from(">H", body, at)[0]
        if end > len(body):
            raise ValueError("the login was cut short")
        return body[at + 2:end].decode("utf-8", errors="replace"), end

    _, at = text(0)                       # protocol name, then version, flags and keepalive
    flags = body[at + 1]
    serial, at = text(at + 4)
    if flags & 0x04:                      # a last will: skip its topic and message
        _, at = text(at)
        _, at = text(at)
    username, at = text(at) if flags & 0x80 else ("", at)
    password, at = text(at) if flags & 0x40 else ("", at)
    return serial, username, password


def wait_for_login(server: socket.socket, address: str) -> tuple[str, str, str]:
    print(f"\nGo back to your normal Wi-Fi. Waiting for the device to connect to this computer ({address})...", flush=True)
    server.settimeout(1)
    deadline = time.time() + LOGIN_WAIT_SECS
    while time.time() < deadline:
        try:
            link, _ = server.accept()
        except OSError:                   # nobody yet, or this computer is between networks
            continue
        with link:
            link.settimeout(10)
            try:
                login = read_login(link)
                link.sendall(b"\x20\x02\x00\x00")      # accepted, as Auto Setup answers too
                return login
            except (OSError, ValueError, IndexError, struct.error):
                pass
    sys.exit(
        "The device didn't connect. If its light blinks white again, it couldn't join the\n"
        "Wi-Fi, so check the name and password. Otherwise check that this computer still\n"
        f"has the address {address}, that it's on the same network as the device, and that\n"
        f"its firewall lets Python accept connections on port {MQTT_PORT}."
    )


# ── Questions and checks ─────────────────────────────────────────────────────

def my_address(broker: str) -> str:
    """The address this computer has on the network the broker is on."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect((broker, MQTT_PORT))    # sends nothing, only picks the route
        return s.getsockname()[0]


def ask_wifi() -> tuple[str, str]:
    wifi = input("Name of the Wi-Fi the device should join (2.4 GHz): ").strip()
    if not 1 <= len(wifi.encode("utf-8")) <= 32:
        sys.exit("A Wi-Fi name has 1 to 32 characters.")
    password = getpass.getpass("Its password (not shown): ")
    if password and not 8 <= len(password.encode("utf-8")) <= 63:
        sys.exit("A Wi-Fi password has 8 to 63 characters. Leave it empty only for an open network.")
    if getpass.getpass("The password again: ") != password:
        sys.exit("The two passwords are different. Nothing was sent.")
    return wifi, password


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Put a Petlibro device on your Wi-Fi without the Petlibro app. "
                    "The instructions are at the top of this file.")
    parser.add_argument("--broker", required=True, metavar="ADDRESS",
                        help="IP address of your MQTT broker, usually your Home Assistant")
    parser.add_argument("--learn", action="store_true",
                        help="first let the device connect to this computer, to get its MQTT login")
    parser.add_argument("--device", default="192.168.1.1", metavar="ADDRESS",
                        help="the device's address on its own hotspot (default: %(default)s)")
    args = parser.parse_args()
    for address in (args.broker, args.device):
        try:
            ipaddress.IPv4Address(address)
        except ValueError:
            parser.error(f"{address} is not an IP address like 192.168.1.10")

    server = address = None
    if args.learn:
        try:
            address = my_address(args.broker)
            server = socket.create_server(("", MQTT_PORT))
        except OSError as error:
            sys.exit(f"This computer can't stand in for the broker on port {MQTT_PORT}: {error}")

    wifi, password = ask_wifi()

    if server:
        set_up(args.device, wifi, password, address)
        with server:
            serial, username, mqtt_password = wait_for_login(server, address)
        print("\nThe device connected. In Petlibro Local, choose Add Device > Manual Setup and enter:")
        print(f"    Serial number: {serial}\n    MQTT username: {username}\n    MQTT password: {mqtt_password}")
        input("Press Enter once the device has been added. ")

    set_up(args.device, wifi, password, args.broker)
    print(f"""
Go back to your normal Wi-Fi and watch the device. On the RFID fountain, a solid white
light means it worked, and it should show as online in Petlibro Local.

If it goes back to blinking white, it gave up. Check that:
  - the Wi-Fi name and password are right
  - the device was added in Petlibro Local first
  - nothing blocks the device from reaching {args.broker} on port {MQTT_PORT}, such as a firewall""")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit("\nStopped.")
