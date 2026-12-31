"""
Petlibro Wi-Fi Setup - put a device on your Wi-Fi without the Petlibro app.

Gives a new or reset device your Wi-Fi details and the address of your own MQTT
broker, over the Wi-Fi hotspot the device opens in setup mode, or over Bluetooth.
It needs no Petlibro app, account or cloud, and no DNS override.

Tested on one device so far: a Dockstream RFID Smart Fountain (PLWF305, firmware
1.0.21). Other models may work differently or not at all.

Requirements: Python 3.9+, no extra packages needed, and a computer with Wi-Fi.
You join the device's hotspot by hand, so it isn't tied to one operating system.
Only --bluetooth needs more: a computer with Bluetooth, and the bleak package.

SECURITY: the device's hotspot has no password and the setup message is not
encrypted, and neither is Bluetooth here. So someone nearby could read your Wi-Fi
password while it is sent. The Petlibro app has the same weakness. This script asks
for the password, doesn't show it, and never saves it.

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

Over Bluetooth
--------------
With --bluetooth, there is no hotspot to join, so this computer stays on your normal
Wi-Fi the whole time:

    pip install bleak
    python3 wifi_setup.py --broker 192.168.1.10 --bluetooth --learn

The steps are the same. Keep the device within a few meters. On a Mac, let Terminal
use Bluetooth when macOS asks.

PRIVACY: --learn shows the device's serial number, username and password on screen.
Don't post that output publicly.
"""

import argparse
import asyncio
import getpass
import ipaddress
import re
import socket
import struct
import sys
import time

MQTT_PORT = 1883
SETUP_PORT = 17484            # UDP, open on a device in setup mode
SET_WIFI, SET_BROKER, SET_WIFI_AND_BROKER = 1, 2, 3
ACCOUNT = "1"                 # normally the owner's Petlibro account number, but 1 works
LOGIN_WAIT_SECS = 180

# Bluetooth: the setup service, the channel for messages, and the one for answers
BLE_SERVICE, BLE_SEND, BLE_ANSWER = (
    f"0000{short}-0000-1000-8000-00805f9b34fb" for short in ("ffee", "ffe1", "ffe2"))
BLE_ANSWER_SECS = 45


# ── Talking to the device ────────────────────────────────────────────────────

def build_packet(command: int, *texts: str) -> bytes:
    """A setup message, as recorded from the Petlibro app."""
    fields = b""
    for text in texts:
        raw = text.encode("utf-8")
        fields += bytes([len(raw)]) + raw
    return b"DL" + bytes([command, 0, 0, len(fields)]) + fields + b"\xff"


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
        s.sendto(build_packet(SET_WIFI_AND_BROKER, wifi, password, f"{broker}:{MQTT_PORT}", ACCOUNT),
                 (device, SETUP_PORT))
    # It sends no reply. Closing its hotspot is the sign that it took the message.
    missed = 0
    for _ in range(20):
        missed = 0 if in_setup_mode(device) else missed + 1
        if missed == 3:
            print("The device closed its hotspot, so it got the message. Go back to your normal Wi-Fi.")
            return
    sys.exit("The hotspot is still there, so the device didn't act on the message.")


# ── The same over Bluetooth ──────────────────────────────────────────────────

class CannotJoin(Exception):
    """The device says that it couldn't join the Wi-Fi."""


async def nearby_devices() -> list:
    """Address, name and signal of each device in setup mode, nearest first. Looks for
    up to a minute."""
    from bleak import BleakScanner
    for _ in range(12):
        found = []
        for device, advert in (await BleakScanner.discover(timeout=5, return_adv=True)).values():
            name = advert.local_name or device.name or "a device without a name"
            if BLE_SERVICE in [uuid.lower() for uuid in advert.service_uuids] or re.match(r"PL[A-Z]{2}\d", name):
                found.append((device.address, name, advert.rssi))
        if found:
            return sorted(found, key=lambda one: -one[2])
    return []


async def send(client, command: int, *texts: str) -> None:
    try:
        await client.write_gatt_char(BLE_SEND, build_packet(command, *texts))
    except Exception:
        # The PLAF203 is reported to take the message and still return an error.
        if not client.is_connected or client.services.get_characteristic(BLE_SEND) is None:
            raise


async def answer_to(command: int, client, answers, listening: bool):
    """The code in the device's answer to a message, or None if it doesn't answer."""
    for second in range(BLE_ANSWER_SECS):
        try:
            answer = await asyncio.wait_for(answers.get(), 1)
        except asyncio.TimeoutError:
            if listening and second < 10:
                continue
            # The PLAF203 is also reported to answer only when it's asked.
            try:
                answer = bytes(await client.read_gatt_char(BLE_ANSWER))
            except Exception:
                continue
        if answer is None:
            raise ConnectionError("the device hung up")
        if len(answer) > 6 and answer[:3] == b"DL" + bytes([command]):
            return answer[6]
    return None


async def talk(client, answers, name: str, wifi: str, password: str, broker: str, server):
    """Give the device the Wi-Fi details, then the broker. If this computer stands in for
    the broker, this also waits for the device's login and returns it."""
    unclear = [None, 255] if name.startswith("PLAF203") else [None]   # it's reported to say 255 even when it worked
    try:
        await client.start_notify(BLE_ANSWER, lambda _, data: answers.put_nowait(bytes(data)))
        listening = True
    except Exception:
        listening = False

    await send(client, SET_WIFI, wifi, password)
    code = await answer_to(SET_WIFI, client, answers, listening)
    if code == 0:
        print("The device joined the Wi-Fi.")
    elif code in unclear:
        print("The device didn't say whether it could join the Wi-Fi. Going on anyway.")
    else:
        raise CannotJoin(code)

    await send(client, SET_BROKER, f"{broker}:{MQTT_PORT}", ACCOUNT)
    if server:
        return await wait_for_login(server, broker)
    try:
        code = await answer_to(SET_BROKER, client, answers, listening)
    except ConnectionError:
        code = None                       # it may hang up as soon as it's done
    if code == 1:
        print("It connected to the broker.")
    elif code in unclear:
        print("It didn't say whether it could use the broker.")
    else:
        print(f"It couldn't use the broker (it answered {code}).")


async def connect_and_talk(address: str, *details):
    from bleak import BleakClient, BleakScanner
    device = await BleakScanner.find_device_by_address(address, timeout=20)
    if device is None:
        raise ConnectionError("the device is gone")
    answers = asyncio.Queue()
    client = BleakClient(device, timeout=20, disconnected_callback=lambda _: answers.put_nowait(None))
    await client.connect()
    try:
        return await talk(client, answers, device.name or "", *details)
    finally:
        try:
            await client.disconnect()
        except Exception:
            pass                          # the fountain hangs up by itself once it's done


def pick_device(known: str) -> str:
    """The address of the device to set up: the one from before, or the one you choose."""
    while True:
        print("Looking for it over Bluetooth, for up to a minute...", flush=True)
        try:
            found = asyncio.run(nearby_devices())
        except Exception as error:
            found = []
            print(f"Bluetooth isn't available: {error}")
            print("Check that it's on. On a Mac, also check System Settings > Privacy & Security > Bluetooth.")
        else:
            if not found:
                print("Found no device in setup mode.")
        if known in [address for address, _, _ in found]:
            return known
        for number, (_, name, signal) in enumerate(found, 1):
            print(f"  {number}. {name} (signal {signal} dBm)")
        if len(found) == 1:
            input("Press Enter to set it up, or Control-C to stop. ")
            return found[0][0]
        answer = input("Type its number, or press Enter to look again. " if found else "Press Enter to look again. ")
        if answer.strip() in [str(number) for number in range(1, len(found) + 1)]:
            return found[int(answer) - 1][0]


def set_up_over_bluetooth(wifi: str, password: str, broker: str, known: str = "", server=None) -> tuple:
    """Send the device its details. Returns its address, to find it again later, and its
    login if this computer stands in for the broker."""
    if known:
        print("\nThe device has to be in setup mode again. It should go back there by itself. If it")
        print("doesn't, put it in setup mode once more.")
    else:
        print("\nPut the device in setup mode, close to this computer.")
        input(f'Then press Enter to tell it to join "{wifi}" and use the broker at {broker}. ')
    address = pick_device(known)
    for _ in range(3):
        try:
            return address, asyncio.run(connect_and_talk(address, wifi, password, broker, server))
        except CannotJoin as error:
            sys.exit(f'The device couldn\'t join "{wifi}" (it answered {error}). Check the name and password,\n'
                     "and that it's a 2.4 GHz network. Then start again.")
        except Exception as error:
            # Only the kind of error: on Windows, the text can include the message, password and all.
            print(f"The connection didn't work ({type(error).__name__}). Trying again...", flush=True)
    sys.exit("It didn't work over Bluetooth. Put the device in setup mode again and hold it closer, or\n"
             "leave out --bluetooth to use its hotspot instead.")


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


def next_login(server: socket.socket):
    """The login of a device that connects within a second, or None."""
    try:
        link, _ = server.accept()
    except OSError:                       # nobody yet, or this computer is between networks
        return None
    with link:
        link.settimeout(10)
        try:
            login = read_login(link)
            link.sendall(b"\x20\x02\x00\x00")      # accepted, as Auto Setup answers too
            return login
        except (OSError, ValueError, IndexError, struct.error):
            return None


async def wait_for_login(server: socket.socket, address: str) -> tuple[str, str, str]:
    print(f"\nWaiting for the device to connect to this computer ({address})...", flush=True)
    server.settimeout(1)
    deadline = time.time() + LOGIN_WAIT_SECS
    while time.time() < deadline:
        login = await asyncio.to_thread(next_login, server)
        if login:
            return login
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
    parser.add_argument("--bluetooth", action="store_true",
                        help="use Bluetooth instead of the device's hotspot (needs the bleak package)")
    parser.add_argument("--device", default="192.168.1.1", metavar="ADDRESS",
                        help="the device's address on its own hotspot (default: %(default)s)")
    args = parser.parse_args()
    for address in (args.broker, args.device):
        try:
            ipaddress.IPv4Address(address)
        except ValueError:
            parser.error(f"{address} is not an IP address like 192.168.1.10")

    if args.bluetooth:
        try:
            import bleak  # noqa: F401
        except ImportError:
            sys.exit("--bluetooth needs the bleak package. Install it with: pip install bleak")

    server = address = None
    if args.learn:
        try:
            address = my_address(args.broker)
            server = socket.create_server(("", MQTT_PORT))
        except OSError as error:
            sys.exit(f"This computer can't stand in for the broker on port {MQTT_PORT}: {error}")

    wifi, password = ask_wifi()

    found = ""
    if server:
        with server:
            if args.bluetooth:
                found, login = set_up_over_bluetooth(wifi, password, address, server=server)
            else:
                set_up(args.device, wifi, password, address)
                login = asyncio.run(wait_for_login(server, address))
        serial, username, mqtt_password = login
        print("\nThe device connected. In Petlibro Local, choose Add Device > Manual Setup and enter:")
        print(f"    Serial number: {serial}\n    MQTT username: {username}\n    MQTT password: {mqtt_password}")
        input("Press Enter once the device has been added. ")

    if args.bluetooth:
        set_up_over_bluetooth(wifi, password, args.broker, found)
    else:
        set_up(args.device, wifi, password, args.broker)
    print(f"""
Now watch the device. On the RFID fountain, a solid white light means it worked, and it
should show as online in Petlibro Local.

If it goes back to blinking white, it gave up. Check that:
  - the Wi-Fi name and password are right
  - the device was added in Petlibro Local first
  - nothing blocks the device from reaching {args.broker} on port {MQTT_PORT}, such as a firewall""")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit("\nStopped.")
