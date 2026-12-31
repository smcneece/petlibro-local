# MQTT protocol notes

Back to the [README](../README.md). This page lists the MQTT topics and messages Petlibro devices use, for anyone who wants to talk to a device without Home Assistant (for example from openHAB or Node-RED). It is built from what Petlibro Local itself sends and receives, from captures of the real Petlibro cloud, and from other people's published work. It is not official documentation.

How to read it: **observed** means I saw it in a capture of the real cloud or on a real device. **Inferred** means I read it from the data and have not proven it. **Reported** means another project says so and I have not seen it myself. Where a section is thin, the source file named at the end of it has the exact details.

## Connection

- Plain MQTT on port 1883, MQTT 3.1.1, with a username and password. The client id is the device's serial number, which is how the device is identified.
- Two fountains of the same model use the same username and password (observed). I have not shown whether that holds across owners or other models. Treat the login as weak and keep devices on a trusted network. The [open setup port](#the-setup-port-stays-open) is another reason to.
- The device connects to `mqtt.us.petlibro.com`. Petlibro Local points that name at your own broker with a DNS override; see [Networking](networking.md). A device set up [without the Petlibro app](#setting-up-a-device-without-the-petlibro-app) uses the broker it was given there.

## Topics

Everything is under `dl/<model>/<serial>/device/`, where `<model>` is the MQTT model, not the model printed on the box:

| Device | Serial prefix | MQTT model |
|--------|--------------|------------|
| Dockstream 2 fountain | WF03 | PLWF106 |
| Dockstream fountain, 2.5 L | WF01 | PLWF105 |
| Dockstream 2 Cordless | WF04 | PLWF116 |
| Dockstream RFID fountain | WF02 | PLWF305 |
| One RFID feeder | AF06 | PLAF301 |
| Granary Smart Feeder | AF01 | PLAF103 |
| Polar Wet Food Feeder | AF05 | PLAF109 |
| Luma Smart Litter Box | LB | PLLB001 (see [mkshb's protocol notes](https://github.com/mkshb/petlibro-mqtt/blob/main/docs/protocol.md)) |
| Granary Smart Camera Feeder (basic support, no video) | AF03 | PLAF203 |
| Air Smart Feeder (beta) | AF04 | PLAF108 |

Each channel has two directions, `post` (the device sends) and `sub` (the cloud, or you, send to the device):

| Channel | Device sends on `.../post` | You send on `.../sub` |
|---------|----------------------------|-----------------------|
| `heart` | `HEARTBEAT` | nothing |
| `event` | events and state pushes | the reply to an event |
| `service` | the reply to a command | commands |
| `ntp` | `NTP` time request | the time answer, `NTP_SYNC` |
| `system` | `BINDING`, and the replies to the collar commands | the reply to `BINDING` |
| `config`, `ota` | seen from some models | not used here |

A message is a JSON object. The usual fields are `cmd` (the message type), `ts` (sender's time in milliseconds), `msgId` (a request and its reply carry the same one) and `code` (`0` means accepted). The cloud also adds a `linkId` to what it sends.

## What the server side has to do

A device expects the cloud's part to be played. The minimum, per what Petlibro Local does:

1. **Answer `NTP`.** The device asks for the time on `ntp/post`; answer on `ntp/sub`. See below.
2. **Acknowledge event posts that expect it.** For `DEVICE_START_EVENT` reply on `event/sub` with `{"cmd":"DEVICE_START_EVENT","ts":..,"msgId":"<same>","code":0}`. For `GRAIN_OUTPUT_EVENT` and `WET_GRAIN_OUTPUT_EVENT` do the same and include the `execStep` you received.
3. **Answer `BINDING`.** A device sends it on `system/post` after it has been set up, and may give up without an answer. See below.
4. **Never echo a `service/post` reply.** On the Polar, echoing a command reply made the device run the command again in an endless loop (observed). A good rule is to ignore any message that carries a `linkId`.
5. **Ask for state.** Send `ATTR_GET_SERVICE` on `service/sub` after a device connects and every few minutes; the device answers with its attributes.

The real cloud also echoes `ATTR_PUSH_EVENT` and `GET_FEEDING_PLAN_EVENT` (observed on a Polar). Petlibro Local does not echo `ATTR_PUSH_EVENT` for the feeders and fountains, and they work, so it may not be required there.

## Messages every device uses

**`HEARTBEAT`** (observed): about every 90 to 100 seconds on `heart/post`: `{"cmd":"HEARTBEAT","count":N,"rssi":-48,"wifiType":1,"ts":...}`. The Polar adds `temperature`. `count` restarts after a reboot. The `ts` is the device's own clock, so comparing it with real time shows how far the clock is off.

**`DEVICE_START_EVENT`** (observed): sent on every connect or boot, on `event/post`: `success`, `pid` (the model), `hardwareVersion`, `softwareVersion`, and on some models `restartReason`, `mac` and `uuid`. Acknowledge it as above.

**`BINDING`** (observed, RFID fountain firmware 1.0.21): the device registers itself on `system/post` the first time it connects after its Wi-Fi was set up:

```json
{"cmd":"BINDING","msgId":"..","memberId":1,"type":2,"pid":"PLWF305","mac":"..",
 "hardwareVersion":"1.0.0","softwareVersion":"1.0.21","ts":..}
```

`memberId` is the owner's Petlibro account number, or whatever number the device was set up with. `type` was 2 after a setup over the hotspot and 1 after one over Bluetooth. Answer on `system/sub` with `{"cmd":"BINDING","msgId":"<same>","code":0}`. The fountain then asked for the time and carried on. Without an answer it disconnected after 20 seconds and went back to setup mode. It did not send `BINDING` again after a restart or a dropped connection. Petlibro Local answers it for devices that have been added to the app, except the Luma, which is status only.

**`NTP`** (observed): the device sends `{"cmd":"NTP","ts":<its clock>}` and the answer on `ntp/sub` is

```json
{"cmd":"NTP","ts":1790000000000,"code":0,"calibrationTag":false,
 "timezone":-6,"timezoneOffsetSeconds":-21600,
 "nextDSTOffsetSeconds":-25200,"nextDSTTransitionTs":1793000000000,
 "secondNextDSTOffsetSeconds":-21600,"secondNextDSTTransitionTs":1805000000000}
```

`timezone` is whole hours, the offsets are seconds, and the two transition fields are the next two daylight saving changes in milliseconds (the real cloud sends the full set). What `calibrationTag` does is not clear to me: the real cloud sends `false` to the Polar, and some One RFID firmware is reported to use it to decide whether to apply the time. A One RFID asks about once a day. A Polar asked twice, 30 minutes apart, in the one capture I have, and stayed within a second of real time while it was answered (inferred).

**`NTP_SYNC`** (observed, One RFID): the cloud can push the same fields without `code` and `calibrationTag`, plus `msgId` and `linkId`, on `ntp/sub`. The device answers on `ntp/post` with `{"cmd":"NTP_SYNC","msgId":"<same>","code":0,"ts":<its new clock>}`.

**`ATTR_GET_SERVICE`** (observed): send `{"cmd":"ATTR_GET_SERVICE","ts":..,"msgId":".."}`. The device answers with its attributes.

**`ATTR_SET_SERVICE`** (observed): send the attributes to change as extra keys, for example `{"cmd":"ATTR_SET_SERVICE","ts":..,"msgId":"..","volume":40}`. The device acks on `service/post` with `code` 0 and reports the new values as `ATTR_PUSH_EVENT` on `event/post`. Some devices only accept a whole group of settings together (the Granary always gets volume, audioUrl, enableAudio, lightSwitch, lightAgingType and disableHardwareButton in one message).

**Times in plans and windows** (observed): plan times are UTC. Sound and light windows carry both the local time and a `...Utc` twin, for example `soundStartTime` and `soundStartTimeUtc`.

## One RFID feeder (PLAF301) and Granary (PLAF103)

Commands, all sent on `service/sub`:

| `cmd` | Fields | Notes |
|-------|--------|-------|
| `MANUAL_FEEDING_SERVICE` | `grainNum` (portions) | Feed now. The device answers on `service/post`, then reports `GRAIN_OUTPUT_EVENT`. |
| `FEEDING_PLAN_SERVICE` | `plans`: list of `{planId, executionTime "HH:MM" UTC, repeatDay [1..7, Monday 1, UTC weekdays], enableAudio, audioTimes, grainNum, syncTime, skipEndTime?}` | Replaces the whole list. An empty list removes all plans. `skipEndTime` (epoch ms) skips that plan until then. The device acks with each `planId` and `syncTime`. `repeatDay` holds the weekdays of `executionTime` in UTC, not local weekdays: a Monday 03:48 UTC plan fed at 8:48 PM Sunday in US Mountain time, and a Sunday 03:45 UTC plan did not feed that evening (One RFID, 2026-11-22). So when a local time and its UTC time fall on different dates, the days move by one (issue #28). |
| `SWITCH_DOOR_SERVICE` | `barnDoorState` true/false | Open or close the lid (One RFID only). |
| `ATTR_SET_SERVICE` | `volume`, `soundSwitch`, `childLockSwitch`, `coverOpenMode`, `coverCloseSpeed`, `closeDoorTimeSec`, `audioUrl`, `enableAudio` | One RFID settings. `audioUrl` is a plain HTTP address the feeder downloads a custom sound from. |
| `ATTR_SET_SERVICE` | `soundSwitch`, `soundAgingType` (1 all day, 2 custom), `soundStartTime`, `soundEndTime` and the `Utc` twins, `soundTimes` | Sound hours. `soundTimes` is end minus start in minutes and goes negative when the window crosses midnight. |
| `ATTR_SET_SERVICE` | `screenDisplaySwitch`, `screenDisplayAgingType`, `screenDisplayStart/EndTime` and `Utc` twins, `screenDisplayInterval` | LED display on/off and hours (One RFID). A change is sent as the switch off then on. |
| `DISPLAY_MATRIX_SERVICE` | `screenDisplayMatrix` (frames), `screenDisplayNumber`, `screenDisplayId`, `screenDisplayInterval`, `displayScene` (`USER_CUSTOM` or `PET_NAME`), `subNum`, `subIndex`, `loopDisplay` | Scrolling text or animation on the LED matrix. Frames go in chunks of 20, up to 140 in total. |

**Collar (RFID tag) pairing** (observed, One RFID fw 3.0.72): captured from the vendor app's pairing through a logging relay, then replayed from this app with no cloud. All sent on `service/sub`; the device answers with the same `cmd` and `msgId`.

| `cmd` | Fields | Answer |
|-------|--------|--------|
| `DISCOVERY_RFID_SERVICE` | | On `service/post`: `code` 0 and `rfids`, the tag held to the reader. The answer only comes once a collar is there (4 s after the request in the capture), so wait for it. |
| `ADD_OR_UPDATE_RFID_SERVICE` | `rfids`: list of tags | On `system/post`: `code` 0. A collar paired with the vendor app stopped opening the lid after one command with `[that tag, another tag]`; only the last tag opened it afterwards (fw 3.0.72). So send one tag. |
| `DISCOVERY_STOP_SERVICE` | | Ends pairing mode. The vendor app sends it straight after `ADD_OR_UPDATE_RFID_SERVICE` with the same `msgId`. No answer to it was observed. |
| `DEL_RFID_SERVICE` | `rfid`: one tag | On `system/post`: `code` 0. The vendor app sent it for the old tag before pairing a new one. Seen in the capture only, not replayed: pairing a new tag already stopped the old one working. |

No readback of the stored tag was observed, so the app remembers the last tag it paired itself (`last_paired_rfid_tag` on the device). Discovery and pairing each get a new `msgId`; STOP reuses the latest one. A reply is only accepted when its `cmd` and `msgId` match the request.

Events the device sends on `event/post`:

| `cmd` | Fields | Meaning |
|-------|--------|---------|
| `GET_FEEDING_PLAN_EVENT` | | The device asks for its plans. Answer with `GET_FEEDING_PLAN_EVENT`, `code` 0 and `plans`. |
| `GRAIN_OUTPUT_EVENT` | `finished`, `actualGrainNum`, `execStep`, `type`, `planId` | Feeding progress. `finished` with a positive `actualGrainNum` is a completed dispense. `type` is 1 for a scheduled feed, 2 for Feed Now and 3 for the button on the feeder (3 seen on a camera Granary). A scheduled feed carries the `planId` of the plan that fired it (One RFID and Granary). |
| `WAREHOUSE_DOOR_EVENT` | `barnDoorState`, `triggerType` | Lid opened or closed. `PET_IDENTIFY` means a pet's tag opened it. |
| `PET_IDENTIFY_EVENT` | `rfid`, `type` NEAR or LEAVE | A pet's tag came into range or left (One RFID). |
| `ERROR_EVENT` | `errorCode` | 2032 is the door being blocked from closing (observed once). Other codes unknown. |
| `ATTR_PUSH_EVENT` | changed attributes | Includes `surplusGrain` (food present), `barnDoorState`, `electricQuantity`, `powerType`, `volume` and the settings above. |

`powerType` is 2 on battery and 3 on AC on the One RFID (confirmed by cutting power). The Granary and Polar only ever showed 1, so do not read it the same way there.

Source: `addon/app/devices.py` (search `send_feeding_plans`, `send_display`, `rfid_pair`, `_handle_message`) and `addon/app/display_matrix.py`.

## Fountains (PLWF105, PLWF106, PLWF116, PLWF305)

Commands on `service/sub`, all `ATTR_SET_SERVICE` unless noted:

| Fields | Meaning |
|--------|---------|
| `waterStopSwitch` | Pump. 0 is on and 1 is off (inverted). The PLWF105 (firmware 1.1.11) never reports it and an owner found that sending it does nothing (issue #50). |
| `lightSwitch` | Ring light, 1 or 0. |
| `lightAgingType` (1 static, 2 scheduled), `lightingStartTime`, `lightingEndTime`, `lightingStartTimeUtc`, `lightingEndTimeUtc`, `lightingTimes` | Light schedule. To switch it off you must resend the times with `lightAgingType` 1; the flag alone does nothing (observed). |
| `useWaterType`, `useWaterDuration`, `useWaterInterval` | A type of 1 uses the intermittent settings, in minutes. A type of 2 (Smart in the app) is the Cordless model's sensor mode; what the other fountains do with it is untested, and the PLWF105's official app doesn't offer it (issue #50). Send all three together: a Dockstream 2 (PLWF106, firmware 0.0.17) acks `useWaterType` on its own with `code` 0 but keeps its old mode, and keeps its old times while the type in the same message is 0 (observed). `send_command` fills in the missing fields from the last reported state. |
| `filterLedSwitch`, `filterNextReplacementTimestamp` (ms) | Filter reminder light and due date. |
| `{"cmd":"WEIGHT_CLR_SERVICE","threshold":550}` | Zero the scale. Replies use `code` values such as 3001, 3003 and 3007; I only have one example of each. |

State the device reports: `currentWeight` (grams on the scale, **including the container**: an empty one read 620 on a PLWF106, 599 on a PLWF105 and 711 on a PLWF305), `lowWater` (1100 from the cloud on a PLWF106, which appears to include the container; 500 on a PLWF105, which can only be water), `waterStopSwitch`, `lightSwitch`, `filterNextReplacementTimestamp`, `electricQuantity` (cordless only). The RFID fountain also sends `WEIGHT_CHANGE_EVENT` with the pet tags present and the amount of the drop.

**RFID fountain, newer firmware** (observed once, firmware 1.0.16): it never answers `ATTR_GET_SERVICE` and sends no `WEIGHT_CHANGE_EVENT`. Instead it sends `{"cmd":"WATER_CAP_EVENT","msgId":"..","content":[{"weightPercent":100,"weight":2384,"ts":...,"rfid":""}, ...]}` on `event/post` about every 15 seconds, with around 15 samples one second apart. `weight` is grams on the scale and `rfid` is empty unless a pet's tag is near the bowl. With the reservoir lifted off the weight reads 0 and `weightPercent` 10. A drink shows as samples carrying a tag, then a lower steady weight. It still accepts `ATTR_SET_SERVICE` (light on and off worked, with `code` 0 and an `ATTR_PUSH_EVENT`).

**Dockstream 2 Cordless** (observed once, firmware 0.3.61, issue #16): it answers `ATTR_GET_SERVICE` without a weight, and sends `WATER_CAP_EVENT` about every 45 seconds with 45 samples like `{"weightPercent":70,"weight":2285,"radarDetected":false,"ts":...}`. There is no `rfid`; `radarDetected` is true while something is in front of the fountain. The radar flickers during a drink, and the weight keeps falling for 20 to 60 seconds after it goes quiet, so the app counts a drink once the radar has been quiet for 45 seconds and the weight has held still for 10. Short radar blips with no weight change happen all day. `weightPercent` stayed at 70 all day. The state message also carries `batteryState` (`CHARGED`/`CHARGING`), `lowWater`, `radarGain`, `radarSensingThreshold` and `sensingWaterDuration`.

**Dockstream 2** (PLWF106, firmware 0.0.17): sends `WATER_CAP_EVENT` about every 15 seconds with 15 samples like `{"weightPercent":100,"weight":3694,"ts":...}`, with no `rfid` and no `radarDetected`. At rest the weight flickers by a gram. With nothing to mark a pet at the bowl, a drink is counted from the weight alone: a move of 3 g or more off the settled weight starts it, and the next 30 s within a gram ends it (`water_cap.py`).

Source: `addon/app/devices.py`, search `_handle_fountain_drink` and `waterStopSwitch`.

## Polar Wet Food Feeder (PLAF109), early beta

Details and what is unconfirmed are in the [device notes](devices.md#polar-wet-food-feeder-early-beta). The messages, on `service/sub` unless noted:

- **Feed now:** `WET_GRAIN_FEEDING_PLAN_SERVICE` with one plan `{"planId":666666666,"executionTime":"HH:MM","executionDay":"YYYY-MM-DD","plate":1,"feedingDuration":N,"feedNowState":true}`, times in local time (observed). One owner reports that without `feedNowState` nothing opens.
- **Progress, on `event/post`:** `WET_GRAIN_OUTPUT_EVENT` with `execStep` of `GRAIN_THAW`, `GRAIN_START`, `OPEN_DOOR`, then `CLOSE_DOOR` and `GRAIN_END` with `finished` true (observed). Echo each one.
- **Stop:** `WET_FOOD_FEED_STOP_SERVICE` with `planId` 666666666 (observed).
- **Move the plate:** `SET_PLATE_POS_SERVICE` with `platePosition` 1, 2 or 3 (observed). A plate outside 1 to 3, including 0, makes the motor run on and on, so never send one.
- **Schedules:** a list of dated plans (`planId`, `executionTime`, `executionDay`, `plate`, `feedingDuration`, no `feedNowState`), at most three. To change anything the app sends an empty list first and then the new one (observed).
- **Pet sensor, on `event/post`:** `PET_DETECT_EVENT` with `type` NEAR or LEAVE, and `MACHINE_INFRARED_EVENT` with `irState` true or false (observed).
- **Open question:** whether `feedingDuration` is in seconds or minutes.

## Air Smart Feeder (PLAF108), beta

Observed once, from a capture of the real cloud talking to one feeder (firmware 2.0.14, hardware 1.0.0), then run against Petlibro Local. Plain MQTT on 1883; the device subscribes to `dl/PLAF108/<serial>/device/+/sub` and the client id is the serial. Most of it is the Granary protocol above (same `MANUAL_FEEDING_SERVICE`, `FEEDING_PLAN_SERVICE`, `GET_FEEDING_PLAN_EVENT`, `GRAIN_OUTPUT_EVENT`). What is specific:

- **Boot:** `NTP`, then `HEARTBEAT` (about every 60 seconds), then `ATTR_PUSH_EVENT`, `GET_FEEDING_PLAN_EVENT` and `DEVICE_START_EVENT` (`success`, `pid` PLAF108, `mac`, `hardwareVersion`, `softwareVersion`). The cloud then sends `DEVICE_CONFIG_SYNC` (the list of servers it uses) and `FEEDING_PLAN_SERVICE`, and the device acknowledges both.
- **State**, `ATTR_PUSH_EVENT`: `powerMode`, `powerType`, `electricQuantity`, `batteryState`, `surplusGrain` (true when there is food), `motorState`, `wifiSsid`, `enableLight`, `lightSwitch`, `lightAgingType`, `powerDownStartTimeUtc` and `powerDownEndTimeUtc`. `powerType` was 2 with `batteryState` `USING` and 100 % at boot; whether that means battery or mains is not known.
- **Feed Now:** `MANUAL_FEEDING_SERVICE` with `grainNum`. The device acks on `service/post`, then sends `GRAIN_OUTPUT_EVENT` on `event/post` with the command's `msgId`: `execStep` `GRAIN_START` with `finished` false, then `GRAIN_END` with `finished` true and `actualGrainNum`. The cloud acknowledges each one with `code` 0 and the same `execStep`.
- **Plans:** the same shape as the Granary (`planId`, `executionTime` UTC, `repeatDay`, `enableAudio`, `audioTimes`, `grainNum`, `syncTime`). A disabled plan is left out of the list. The device acks with `[{planId, syncTime}]` only.
- **Light:** `ATTR_SET_SERVICE` with the fountain's fields, not the Granary's group: `lightSwitch`, `lightAgingType` (1 always, 2 scheduled), `lightingStartTime`, `lightingEndTime` and the `Utc` twins, `lightingTimes` (the window in minutes, only with aging type 2), and `filterLedSwitch` true. The device acks with `code` 0 and reports the new values (and `enableLight`) in `ATTR_PUSH_EVENT`.
- **Not seen:** `volume`, `audioUrl` and `disableHardwareButton` were never sent by the PetLibro app, so this model probably has no volume or button lock.
- **Log reports:** `DEVICE_LOG_REPORT_EVENT` can carry `NET_CONNECT_ERR` entries for connection attempts that failed while the broker was unreachable.

Source: `addon/app/devices.py`, search `_granary_settings_bundle` and `_PREFIX_WIRE_MODELS`.

## Camera feeders (PLAF203)

Petlibro Local has basic support (one owner's capture, nothing else tested), so I can't vouch for most of this. The model is also documented by [rgnv/haos-petlibro-local](https://github.com/rgnv/haos-petlibro-local) and [tannerln7/Petlibro-Home-Assistant](https://github.com/tannerln7/Petlibro-Home-Assistant). One detail from rgnv matters if you build your own server: newer firmware (3.1.49 and later) is reported to wait for a reply to its `BINDING` message, sent on `system/post`, before it sends `DEVICE_START_EVENT`. The reply is `{"cmd":"BINDING","msgId":"<same>","code":0}` on `system/sub`, which Petlibro Local sends. The video is not carried over MQTT; it uses a separate peer-to-peer connection.

## Setting up a device without the Petlibro app

Observed on one Dockstream RFID fountain (PLWF305, firmware 1.0.21): recorded from the Petlibro app, then repeated without the app, an account or the cloud (issue #52). Other models are untested.

1. Holding Reset for 6 seconds puts the fountain in setup mode. If it's connected to a broker, it first sends `{"cmd":"RESET","msgId":"..","ts":..}` on `system/post`. It opens a Wi-Fi hotspot named `PL-WF305-` plus four characters, with no password. Its own address there is `192.168.1.1`.
2. Send it one UDP packet on port 17484:

   | Bytes | Meaning |
   |-------|---------|
   | `44 4c` | "DL" |
   | `03` | Set Wi-Fi and broker |
   | `00 00` | Always zero in the recordings |
   | 1 byte | Length of the next part, in bytes |
   | four text fields, each with its length (1 byte) in front | Wi-Fi name, Wi-Fi password, broker as `host:port`, account number |
   | `ff` | End |

3. The fountain sends no reply. It closes the hotspot at once, joins the Wi-Fi, connects to that broker and registers with [`BINDING`](#messages-every-device-uses).

- The broker can be an IP address, so this needs no DNS override. An account number of `1` works.
- The MQTT login is not in the packet, and it stayed the same when the fountain was reset, so it appears to be set at the factory (inferred).
- **Neither the hotspot nor the packet is encrypted**, so someone nearby could read the Wi-Fi password while it is sent. The Petlibro app has the same weakness.

### Over Bluetooth

Observed on the same fountain. In setup mode it also advertises over Bluetooth Low Energy as `PLWF305`, with service `ffee` and its MAC address in the manufacturer data. In normal use it wasn't visible. The packets are the ones above, but the Wi-Fi and the broker go separately:

1. Connect and subscribe to `ffe2`, where the answers come. It needs no pairing.
2. Write a packet with command `01` to `ffe1`, with two text fields: Wi-Fi name and Wi-Fi password. The answer had code `0` and came after 2 seconds. With a wrong password, the fountain tried for about 20 seconds and then answered `255` (inferred from the times in its log). It stayed in setup mode, so the packet could be sent again.
3. Write one with command `02`, also with two text fields: broker as `host:port` and account number. The fountain connects to that broker and registers with `BINDING`, as above. The answer had code `1` and came after 3 seconds, just after it had registered.

An answer is a packet too: `44 4c`, the command, `00 00 01`, the code (1 byte), `ff`. `ffe1` is short for `0000ffe1-0000-1000-8000-00805f9b34fb`, and so on. **This connection isn't encrypted either.**

Once it's online, the fountain reports what went wrong before that in a `DEVICE_LOG_REPORT_EVENT` (observed). Every try with the wrong password was in there as `{"type":"WIFI_CONNECT_ERR","reason":202}` or `205`, and every try to reach a broker without Wi-Fi as `{"type":"MQTT_TLS_ERR","reason":32774}`. These match error codes of ESP-IDF, the software of the chip maker (inferred).

[threethan's fork](https://github.com/threethan/petlibro-local-camera) sets up a PLAF203 the same way (reported). That model answers only when `ffe2` is read, can drop the connection while it joins the Wi-Fi, and may answer `255` even when it worked.

### The setup port stays open

UDP port 17484 stays open in normal use too (observed on the same fountain). The packet with command `03`, sent there without a reset, moved the fountain to another broker in 13 seconds. **So anyone on the same network can do that, without a password.** Keep these devices on a network you trust.

Don't use it to switch a device over. The fountain connected to the new broker but didn't register there, and three more packets didn't bring it back. It took a reset and a new setup, and it isn't known why. A packet with command `02`, which carries only the broker and the account number, did nothing. On a PLAF203, [tannerln7/Petlibro-Home-Assistant](https://github.com/tannerln7/Petlibro-Home-Assistant) uses that one to change the broker (reported).

Source: `addon/app/devices.py`, search `_answer_binding`.

## Contributing

If you see a message that is wrong or missing here, please [open an issue](https://github.com/smcneece/petlibro-local/issues) or email github@mega-city.com. Captures are the most useful thing: `tools/mqtt_proxy.py` records everything between a device and the cloud. Delete the username and password lines from a log before sharing it.

Thanks to rgnv, to gianlucariccobono (whose Polar fork reported the stop, lid and plate commands), and to the Polar owners whose captures confirmed them.
