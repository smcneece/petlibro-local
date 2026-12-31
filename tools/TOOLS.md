# Tools

Developer and diagnostic scripts. Not required for normal use of Petlibro Local.

Open each script in a text editor — full setup instructions are at the top of the file.

---

## mqtt_proxy.py — Credential and packet capture

Transparent MQTT proxy. Captures your device's MQTT username and password and logs
all traffic between the device and the PetLibro cloud. Used for adding a device
manually and for reverse-engineering new device types.

Requires Python 3.9+, no extra packages.

> **Privacy:** the `mqtt_proxy_<date>_<time>.log` files contain credentials and device data in plain text.
> Do not post it publicly or attach it to GitHub issues.

---

## wifi_setup.py — Set up a device without the Petlibro app

Puts a new or reset device on your Wi-Fi and points it at your own broker, with no Petlibro app,
account or cloud, and no DNS override. You join the hotspot the device opens in setup mode by hand,
and the script does the rest. With `--learn` it also gets the device's MQTT login, so you can add it
with Manual Setup.

    python3 wifi_setup.py --broker <your Home Assistant's IP address> --learn

With `--bluetooth` there is no hotspot to join, so your computer stays on its normal Wi-Fi. The script
finds the device in setup mode and sends it the same details over Bluetooth:

    pip install bleak
    python3 wifi_setup.py --broker <your Home Assistant's IP address> --bluetooth --learn

Tested both ways on a Dockstream RFID Smart Fountain (PLWF305, firmware 1.0.21). Other models may work
differently or not at all. If you try one, please say in
[issue #52](https://github.com/smcneece/petlibro-local/issues/52) which model it is and how it went. If
you reset a feeder, write down its feeding plans first, in case the reset clears them, and have another
way to feed your pet ready.

Requires Python 3.9+, no extra packages, and a computer with Wi-Fi. Only `--bluetooth` needs more: a
computer with Bluetooth, and the bleak package.

> **Security:** the device's hotspot has no password and the setup message is not encrypted, and neither
> is Bluetooth here. So someone nearby could read your Wi-Fi password while it is sent. The Petlibro app
> has the same weakness. The script asks for the password, doesn't show it and never saves it. `--learn`
> shows the device's MQTT login on screen, so do not post that output publicly.

---

## replay_capture.py — Play a device against your own broker

Plays the device side of a session (a made-up Granary-style one, or the messages from a `mqtt_proxy.py`
log, with a fake serial) against your own broker, prints everything Petlibro Local
sends back and can simulate a finished feed (acknowledgement, then `GRAIN_START` and `GRAIN_END`). Add the fake
serial as a device in the app first, using a login the broker already knows. Use it to test support for a model without the real feeder. It never talks to the
PetLibro cloud.

Requires Python 3.9+ and aiomqtt (`pip install aiomqtt`).

---

## feeder_probe.py — Interactive feeder command tool

Connects to your local Mosquitto broker and lets you send MQTT commands to a feeder
interactively. Useful for testing commands on a new device model.

Requires Python 3.9+ and paho-mqtt (`pip install paho-mqtt`).

---

If you capture useful packet logs for a device that is not yet supported,
please open an issue or pull request on the
[Petlibro Local GitHub repository](https://github.com/smcneece/petlibro-local).
