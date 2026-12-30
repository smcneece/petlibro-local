# Home Assistant entities

Back to the [README](../README.md).

Petlibro Local automatically publishes MQTT discovery messages so Home Assistant creates entities for every device. No configuration is required; entities appear as soon as the app connects to Mosquitto and HA's MQTT integration is enabled.

## Requirements

- The **MQTT integration** must be enabled in Home Assistant (*Settings → Devices & Services → + Add integration → MQTT*). If you already have Mosquitto set up, you likely have this.
- Both the app and HA's MQTT integration must point to the same Mosquitto broker.

## Every device

| Entity | Type | Description |
|--------|------|-------------|
| Signal Strength | Sensor (diagnostic) | WiFi RSSI in dBm |
| Firmware Version | Sensor (diagnostic) | Current firmware version string |
| Hardware Version | Sensor (diagnostic) | Hardware revision string |
| Clock Offset | Sensor (diagnostic) | Seconds the device's own clock is behind real time (negative if ahead). Petlibro Local sends a time correction on its own if this passes 30 seconds, so it normally sits near zero |

**Firmware Version and Hardware Version** only populate after a device sends its boot event, the only time it reports these, so a device that hasn't rebooted since you added it may show blank until its next power cycle or reconnect.

## One RFID Smart Feeder

| Entity | Type | Description |
|--------|------|-------------|
| Feed Now | Button | Dispenses the number of portions set in Feed Now Portions (1 unless changed) |
| Feed Now Portions | Number | How many portions Feed Now dispenses: 1 to 12 on the Granary and the One RFID. Set it from a dashboard or an automation (`number.set_value`) before pressing Feed Now |
| Open Door | Button | Opens the feeder lid on demand |
| Volume | Number (slider) | Speaker volume 0-100 |
| LED Display | Switch | Turns the feeder's LED screen on or off, like the Show display switch in the app. It is the setting; with a custom LED Display hours window the screen can still be dark outside that window while this is on |
| Display Text | Text | Scrolling text shown on the feeder's LED screen (up to 20 characters) |
| Display Icon | Select | Built-in icons (Heart, Dog, Cat, Elk, Petlibro Salute) plus any icons you saved in the Icon Editor. Choosing No icon goes back to your saved text |
| Display Animation | Select | No animation, the built-in animations, and the animations you saved in the animation editor. Choosing one plays it on the LED screen; No animation stops it and shows your saved text again |
| Food Door | Binary Sensor | Open/closed state of the feeder lid |
| Battery | Sensor | Backup battery charge in percent |
| On AC Power | Binary Sensor | Whether the feeder is on mains power |
| Last Fed | Sensor | Timestamp of the last dispense or detected eating session |
| Last Eating Duration | Sensor | Duration in seconds of the last qualifying feeder door session, RFID or manual |
| Next Meal | Sensor (diagnostic) | Timestamp of the next enabled scheduled feeding. Goes to unknown when there is none (schedules paused, or every plan disabled or deleted) |
| Schedule *time* Enabled | Switch | One per feeding plan, named after its time (and days, unless it runs daily), e.g. Schedule 7:30 AM Enabled. Turns that plan on or off, like the toggle in the Schedule tab. Attributes: local time, days, portions, whether it's skipped and until when, and its next feeding |
| Schedule *time* Skip Next | Switch | One per feeding plan. On skips that plan's next feeding and Off undoes the skip, like its Skip and Undo buttons in the Schedule tab. It turns itself off once the skipped feeding's day has passed. Turning it on again while it's already on changes nothing, so it can't skip two meals |
| Food Refill / Desiccant / Bowl Cleaning / Housing Cleaning Days Remaining | Sensor (diagnostic) | Days until each job is due, 0 once it is due. Empty until the job has been recorded once |
| Food Refilled / Desiccant Replaced / Bowl Cleaned / Housing Cleaned | Button | Records the job as done now, like its button on the Maintenance tab |
| Low Food | Binary Sensor | On when the hopper sensor reports low or empty. That sensor isn't always reliable, so Food Refill Due is a calendar-based backup |
| Food Refill Due | Binary Sensor | On when the food tank hasn't been marked refilled within the refill interval |
| Desiccant Due | Binary Sensor | On when desiccant replacement is due, the same moment the app's reminder starts |
| Bowl Cleaning Due | Binary Sensor | On when bowl cleaning is due |
| Housing Cleaning Due | Binary Sensor | On when housing cleaning is due |
| Backup Battery Low | Binary Sensor | On when the backup battery is at or below the low-battery level set in Edit Device |
| On Battery Power | Binary Sensor | On while the feeder runs on its backup batteries |
| Food Door Jammed | Binary Sensor | On when the feeder reports its food door jammed, usually something stopping it from closing |

The binary sensors above are the feeder's alert conditions (`device_class: problem`), so automations can use them directly. They show the real condition even if you turned that alert's notification off in the app. They aren't published while the feeder is offline; all of its entities go unavailable then, which is how offline shows. Contributed by [@MikeFez](https://github.com/MikeFez) (PR #21).

**Last Fed** updates automatically when food is dispensed, and also when the feeder door closes after being open for at least the minimum eating duration. That threshold defaults to 30 seconds and is adjustable per device in Edit Device → Minimum Eating Duration.

**Next Meal** reflects the next enabled plan from the feeding schedule, skipping a plan that is skipped, and is recalculated on every device heartbeat. It counts only plans that are running, so pausing all schedules clears it.

**Display Icon and Display Animation** show the last thing sent from this app. If you also change the display in the Petlibro app, these entities cannot know, since the feeder does not report which icon or animation is on screen. An unsaved drawing sent from the Icon Editor shows as No icon, because it is not one of the select's options. Save it as an icon to make it selectable.

**Schedule entities** appear and disappear as you add and delete plans in the Schedule tab, and keep their entity IDs when you edit a plan's time, since they follow the plan's id. A new or renamed plan's entity name uses the 12 or 24-hour clock chosen under Settings > Units. Pausing all schedules leaves each plan's switch showing its own setting; the plans just don't run until you resume.

Display hours, sound hours and pausing all schedules are in the app's web UI only; they are not Home Assistant entities yet.

## Luma Smart Litter Box (early beta)

Status only, there is nothing to control. See [Luma](luma.md).

| Entity | Type | Description |
|--------|------|-------------|
| Activity | Sensor | idle, cleaning, leveling, emptying, paused, stopping, or working for anything else |
| Cat Inside | Binary Sensor | On while the Luma's scale reports a cat |
| Cat Nearby | Binary Sensor | On while something is close to the Luma |
| Last Visit | Sensor | When the last visit started, with what the camera detected as an attribute |
| Last Visit Duration | Sensor | Seconds |
| Last Visit Weight | Sensor | The cat's weight in kg. Unknown if the scale gave none for that visit |
| Visits Today | Sensor | Visits since midnight |
| Last Cleaning | Sensor | When the last cleaning finished. One that was stopped doesn't count |
| Door | Binary Sensor | Open or closed |
| Auto Clean Waiting | Binary Sensor | On while automatic cleaning waits, for example because a cat is near |
| Low Litter, Waste Bin Full, Waste Bin Missing, Fault, Filter Due | Binary Sensors | The same conditions as the alerts |
| Cleaning Interrupted | Binary Sensor | On when the Luma reports an interrupted cleaning |
| Filter Days Remaining | Sensor (diagnostic) | Days until the filter is due |

## Granary Smart Feeder

| Entity | Type | Description |
|--------|------|-------------|
| Feed Now | Button | Dispenses the number of portions set in Feed Now Portions (1 unless changed) |
| Feed Now Portions | Number | How many portions Feed Now dispenses: 1 to 12 on the Granary and the One RFID. Set it from a dashboard or an automation (`number.set_value`) before pressing Feed Now |
| Volume | Number (slider) | Speaker volume 0-100 |
| Light | Switch | The feeder's indicator light |
| Buttons Lock | Switch (config) | Locks the feeder's physical buttons |
| Battery | Sensor | Battery charge in percent |
| On AC Power | Binary Sensor | Off while the feeder runs on its backup batteries (Granary Smart Feeder only, not yet the camera Granary) |
| Last Fed | Sensor | Timestamp of the last dispense |
| Last Feed Result | Sensor | How the last feed went: OK, Short (less came out than asked), Failed (nothing came out) or Busy (refused because the feeder was already dispensing). Attributes: portions dispensed and requested, error code, scheduled or manual, and the plan. Also on the One RFID |
| Next Meal | Sensor (diagnostic) | Timestamp of the next enabled scheduled feeding |
| Schedule *time* Enabled | Switch | One per feeding plan, named after its time (and days, unless it runs daily), e.g. Schedule 7:30 AM Enabled. Turns that plan on or off, like the toggle in the Schedule tab. Attributes: local time, days, portions, whether it's skipped and until when, and its next feeding |
| Schedule *time* Skip Next | Switch | One per feeding plan. On skips that plan's next feeding and Off undoes the skip, like its Skip and Undo buttons in the Schedule tab. It turns itself off once the skipped feeding's day has passed. Turning it on again while it's already on changes nothing, so it can't skip two meals |
| Food Refill / Desiccant / Bowl Cleaning / Housing Cleaning Days Remaining | Sensor (diagnostic) | Days until each job is due, 0 once it is due. Empty until the job has been recorded once |
| Food Refilled / Desiccant Replaced / Bowl Cleaned / Housing Cleaned | Button | Records the job as done now, like its button on the Maintenance tab |
| Low Food | Binary Sensor | On when the hopper sensor reports low or empty. That sensor isn't always reliable, so Food Refill Due is a calendar-based backup |
| Food Refill Due | Binary Sensor | On when the food tank hasn't been marked refilled within the refill interval |
| Desiccant Due | Binary Sensor | On when desiccant replacement is due, the same moment the app's reminder starts |
| Bowl Cleaning Due | Binary Sensor | On when bowl cleaning is due |
| Housing Cleaning Due | Binary Sensor | On when housing cleaning is due |
| Backup Battery Low | Binary Sensor | On when the backup battery is at or below the low-battery level set in Edit Device |
| On Battery Power | Binary Sensor | On while the feeder runs on its backup batteries. Not on the camera Granary yet, the same as On AC Power |

The binary sensors above are the feeder's alert conditions (`device_class: problem`), so automations can use them directly. They show the real condition even if you turned that alert's notification off in the app. The Granary has no food door, so it has no Food Door Jammed. They aren't published while the feeder is offline; all of its entities go unavailable then, which is how offline shows. Contributed by [@MikeFez](https://github.com/MikeFez) (PR #21).

## Polar Wet Food Feeder (early beta)

| Entity | Type | Description |
|--------|------|-------------|
| Serve Plate 1, 2, 3 | Button | Serves that plate, using the Serve Duration below |
| Stop Feed | Button | Stops the feed in progress |
| Open Lid, Close Lid | Button | Opens or closes the lid |
| Plate Position | Select | Moves the plate to 1, 2 or 3 |
| Serve Duration | Number (config) | How long the door stays open. Its unit (seconds or minutes) is set in the app, see the [device notes](devices.md#polar-wet-food-feeder-early-beta). Until a unit is set, Serve sends a test value of 1 whatever this says |
| Feed Status | Sensor | Idle, or Feeding with the current step |
| Last Fed | Sensor | When the door last opened for a feed |
| Last Door Open Time | Sensor (diagnostic) | How long the door stayed open on the last feed, as measured by this app |
| Temperature | Sensor (diagnostic) | The feeder's inside temperature |
| Signal Strength, Firmware Version, Hardware Version, Clock Offset | Sensors (diagnostic) | As for the other devices. The clock is only reported, never corrected |

## Fountains (Dockstream 2 and the other fountain models)

| Entity | Type | Description |
|--------|------|-------------|
| Pump | Switch | Pump on/off (waterStopSwitch, inverted). Not on the 2.5 L Dockstream (WF01), which has no pump control |
| Light | Switch | LED ring light on/off |
| Water Level | Sensor | Current water level in mL. On the Dockstream 2 and the 2.5 L Dockstream the empty container's weight is taken off, see [the device notes](devices.md) |
| Last Drink | Sensor (diagnostic) | Timestamp of the last detected drink |
| Filter Days Remaining | Sensor (diagnostic) | Days until filter replacement is due |
| Battery | Sensor | Battery percentage (Cordless model only) |
| Charging | Binary Sensor | On while the battery is charging (Cordless model only) |
| On AC Power | Binary Sensor | Whether the fountain is on mains power (Cordless model only) |
| Pet Detected | Binary Sensor | On when the fountain's radar saw something in its latest report, which comes about every 45 seconds, so it lags a little (Cordless model only) |
| Low Water | Binary Sensor | On when the water is below the fountain's low-water level, the same check as the Low water alert |
| Today's Water Consumption | Sensor | Water drunk today in mL, as recorded by the app |
| Yesterday's Water Consumption | Sensor | Water drunk yesterday in mL |
| Cleaning Days Remaining | Sensor (diagnostic) | Days until cleaning is due, 0 once it is due. Empty until a cleaning is recorded |
| Cleaning Overdue | Binary Sensor | On once cleaning is due |
| Mark Cleaned | Button | Records a cleaning now, like Record Cleaning on the Maintenance tab |
| Reset Filter | Button | Sets the next filter change to now plus Filter Life, like Reset Filter on the Maintenance tab |
| Filter Life | Number (config) | How many days a filter lasts, 1 to 365 |
| Light Schedule | Switch | Turns the light schedule on or off, like the Light Schedule toggle on the Overview tab |
| Light On Time / Light Off Time | Text (config) | The light schedule's times, as HH:MM in 24-hour local time (Home Assistant's MQTT integration has no time entity). A change is sent once both times are set |
| Flow Mode | Select (config) | Continuous or Intermittent, like Flow Mode on the Overview tab. The Cordless model also has Smart, its sensor mode |
| Intermittent On Duration / Off Interval | Number (config) | Minutes the pump runs and pauses in Intermittent mode (1 to 60 and 1 to 120) |
| Last Drink By | Sensor | The pet whose tag was read during the last drink (Dockstream RFID Smart Fountain only) |

The Dockstream RFID Smart Fountain additionally reports which pet's RFID tag was present during a drink, logged and attributed to that pet in its Recent Activity the same way the One RFID Smart Feeder attributes eating sessions.

### Pets

Each pet gets its own device in Home Assistant, named after the pet. The figures are the same ones the pet's Recent Activity shows: only drinks and meal visits matched to that pet count. A drink the fountain couldn't tie to a tag is never given to a pet. Which sensors a pet gets depends on the devices linked to it in the app.

| Entity | Type | When | Description |
|--------|------|------|-------------|
| Water Today | Sensor | Linked to a Dockstream RFID Smart Fountain | mL drunk today |
| Drinks Today | Sensor | Same | Number of drinks today |
| Drinking Time Today | Sensor | Same | Total drinking time today, where the fountain reported it |
| Last Drink / Last Drink Amount | Sensor | Same | When the pet last drank, and how much (mL) |
| Feeder Visits Today | Sensor | Linked to a One RFID Smart Feeder or Polar | Meal visits today |
| Eating Time Today | Sensor | Same | Total time at the feeder today |
| Last Meal Visit / Last Meal Visit Duration | Sensor | Same | When the pet last ate, and for how long |
| Weight | Sensor | A weight is set in the pet's profile | In kg |

Daily figures start again at local midnight. They are kept as Home Assistant statistics, so history graphs over weeks or months work. A visit is time at the feeder, not how much food was eaten. Pet entity IDs use the pet's name when first created, for example `sensor.petlibro_jasper_water_today`; renaming the pet later keeps the same device and IDs.

## Automations and voice assistants

Because the entities appear in HA like any other integration, they work everywhere HA does:

- **Alexa / Google Home**: expose the Feed Now button or Pump switch via your preferred voice assistant integration
- **Automations**: trigger a feeding when motion is detected near the feeder, alert when water level drops below a threshold, or turn the pump off overnight
- **Dashboards**: add any entity to a Lovelace card
- **History**: all sensor values are tracked in HA's history and statistics

Entity IDs are `petlibro_`, the device's serial in lower case and the entity, for example `sensor.petlibro_<serial>_water_level`, so they survive device renames and room reassignments. Home Assistant only uses that for entities added from 2026.11 on; entities created earlier are named after the device (for example `sensor.dining_room_fountain_water_level`) and keep that ID, so existing automations keep working. The exact IDs are on each device's page in Home Assistant.

**Example: play an animation from an automation.** Use the standard `select.select_option` action on the Display Animation entity (its entity ID starts with your device's name), with the animation's name as the option:

```yaml
action: select.select_option
target:
  entity_id: select.your_feeder_display_animation
data:
  option: "Kitten chases a ball"
```

To go back to the saved text afterward, send the option `No animation`.
