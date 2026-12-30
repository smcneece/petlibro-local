# Luma Smart Litter Box (PLLB001): early beta

Back to the [README](../README.md).

> ⚠️ **Early beta, status only.** I don't own a Luma. It's built from [mkshb](https://github.com/mkshb)'s protocol notes and captures, and mkshb tested it on one (firmware 1.0.21) without the cloud: status, a visit with a test cat and a cleaning all showed up. Real cats, a full waste bin and faults haven't been tested yet. If you try it, please tell me in [issue #20](https://github.com/smcneece/petlibro-local/issues/20) what works and what doesn't.

**You may want mkshb's integration instead.** [petlibro-mqtt](https://github.com/mkshb/petlibro-mqtt) is a Home Assistant integration made for the Luma by someone who owns one. It also has controls, the camera, recordings of visits, and a relay that keeps the Petlibro app working. The Luma support here is for people who want a basic view of it next to their feeders and fountains.

## What it shows

- What it's doing: idle, cleaning, leveling, emptying, paused
- Whether a cat is inside or nearby
- Litter low, waste bin full or missing, faults, and filter days remaining
- Visits, with the duration, the cat's weight, and what the Luma's camera detected (such as urine)
- The last finished cleaning

You can get alerts for low litter, a full or missing waste bin, a fault, the filter, and the Luma going offline. Everything is in Home Assistant too, see [Home Assistant entities](entities.md#luma-smart-litter-box-early-beta).

**Cat Nearby** flickers several times a second while something is in front of the Luma, so in Home Assistant it waits 5 seconds before switching off. **Cat Inside** can also come on for a moment when the waste bin is pulled out or put back; that isn't counted as a visit, but an automation would see it.

A visit shows up about half a minute after the cat leaves, because the last readings arrive late. If you link exactly one pet to the Luma, visits carry its name. With more than one they say "A cat": the Luma only sends a number for the cat it recognized, and I can't tell yet which of your pets that is.

## What it doesn't do

**It never starts, stops or changes anything on the litter box.** There are no buttons for cleaning or emptying, and the app refuses to send the Luma anything except a request for its state, the answer when it asks for the time, and a confirmation that it has started up. That's on purpose: a cat can be inside, and one owner told me about a cleaning cycle that didn't stop when it was obstructed. Its own automatic cleaning is up to the Luma and its settings, the same as before.

There's no camera either.

## Setting it up

This needs a router that can block one port and redirect another for a single device. The usual DNS override isn't enough, because the Luma asks public DNS servers directly.

1. Set up the Luma with the Petlibro app and give it a fixed IP address in your router.
2. In the router, for the Luma only:
   - **Redirect** TCP port **1883** to your Home Assistant IP (destination NAT).
   - **Reject** TCP port **8883**. The Luma then switches to port 1883 by itself.
   - If the Luma and Home Assistant are on the same network, the redirect also needs a masquerade (source NAT) rule.

   mkshb's [network guide](https://github.com/mkshb/petlibro-mqtt/blob/main/docs/network-setup.md) has the steps for UniFi, OpenWrt, OPNsense, pfSense and MikroTik. They are the same for Petlibro Local.
3. Make the router change first: Auto Setup only waits about a minute for the Luma. Then, in Petlibro Local, go to **Add Device** and run **Auto Setup**. It stops Mosquitto for up to a minute, which reboots your other Petlibro devices, so avoid feeding times.

   Running Petlibro Local in Docker with the broker on another machine? Point the 1883 redirect at the machine running Petlibro Local for Auto Setup, then back at your broker, and add the login Auto Setup shows to your broker yourself (tip from mkshb).

> ⚠️ **Don't block port 8883 without the redirect.** The Luma would then send its login, and temporary keys for its cloud storage, over the internet unencrypted.

The Petlibro app will show the Luma as offline, since it no longer talks to the cloud. In mkshb's 30-minute test without the cloud, the litter box itself kept working. How it behaves over a longer time isn't known yet.

To go back, remove the two router rules and restart the Luma.
