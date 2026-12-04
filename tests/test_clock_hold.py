"""Tests for the feeder clock-correction hold (addon/app/devices.py).

Run from the repo root (no extra packages needed, aiomqtt is stubbed if missing):

    python3 -m unittest discover -s tests

A feeder that loses the broker reboots and restores an older saved clock, so a
meal it already fed can be ahead of its clock again. These tests check that the
correction is held only for meals the feeder has not served yet.
"""

import asyncio
import datetime
import json
import logging
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "addon", "app"))

logging.disable(logging.CRITICAL)  # importing devices logs that /data is missing
try:
    import aiomqtt  # noqa: F401
except ImportError:
    sys.modules["aiomqtt"] = types.ModuleType("aiomqtt")
import devices  # noqa: E402
import storage  # noqa: E402

SERIAL = "AF0300000000TEST"
EVERY_DAY = [1, 2, 3, 4, 5, 6, 7]


def tearDownModule():
    logging.disable(logging.NOTSET)


def utc(hh, mm, ss=0):
    """Epoch seconds on 2026-12-04 (a Friday), UTC."""
    return datetime.datetime(2026, 12, 4, hh, mm, ss, tzinfo=datetime.timezone.utc).timestamp()


def plan(plan_id, hhmm):
    return {"planId": plan_id, "executionTime": hhmm, "repeatDay": EVERY_DAY, "grainNum": 1}


def dispense(at, plan_id=None, source="scheduled"):
    entry = {"ts": int(at * 1000), "type": "food_dispensed", "portions": 1, "source": source}
    if plan_id is not None:
        entry["plan_id"] = plan_id
    return entry


class ClockHoldTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data_file = os.path.join(self.tmp.name, "petlibro_local.json")
        patcher = mock.patch.object(storage, "DATA_FILE", self.data_file)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.tmp.cleanup)
        # The same schedule as the report: 01:00, 08:00, 14:00, 20:00 US Eastern.
        self.plans = [plan(101, "13:00"), plan(102, "19:00"), plan(103, "01:00"), plan(104, "06:00")]

    def write(self, plans=None, log=()):
        data = {"devices": {SERIAL: {"name": "Feeder 1"}}, "pets": {}, "settings": {}, "intake": {},
                "_feeding_plans": {SERIAL: self.plans if plans is None else plans},
                "_feeder_log": {SERIAL: list(log)}}
        with open(self.data_file, "w") as f:
            json.dump(data, f)

    # The 2026-12-04 case: the 08:00 (13:00 UTC) meal dispensed at 13:00:14, the
    # feeder rebooted at 13:09 and came back with its clock at 12:30:09.
    def test_served_meal_is_not_held(self):
        self.write(log=[dispense(utc(13, 0, 14), plan_id=101)])
        now = utc(13, 12)
        offset = round(now - utc(12, 33, 9))  # clock 39 minutes slow
        reason, meals = devices._clock_hold_reason(SERIAL, offset, now)
        self.assertIsNone(reason)
        self.assertEqual(meals, [])

    def test_unserved_meal_is_still_held(self):
        # Rebooted at 12:55 (before the meal) with its clock at 12:30: the 13:00
        # meal has not been fed, so jumping would skip it.
        self.write(log=[dispense(utc(6, 0, 14), plan_id=104)])
        now = utc(13, 2)
        offset = round(now - utc(12, 37))
        reason, meals = devices._clock_hold_reason(SERIAL, offset, now)
        self.assertIsNotNone(reason)
        self.assertEqual(meals, [utc(13, 0)])

    def test_served_meal_without_plan_id_matches_by_time(self):
        # Log entries written before planId was recorded, or a feeder that does not report one.
        self.write(log=[dispense(utc(13, 0, 14))])
        now = utc(13, 12)
        reason, _ = devices._clock_hold_reason(SERIAL, round(now - utc(12, 33)), now)
        self.assertIsNone(reason)

    def test_manual_feed_does_not_count_as_served(self):
        self.write(log=[dispense(utc(13, 0, 30), source="manual")])
        now = utc(13, 12)
        reason, meals = devices._clock_hold_reason(SERIAL, round(now - utc(12, 33)), now)
        self.assertIsNotNone(reason)
        self.assertEqual(meals, [utc(13, 0)])

    def test_dispense_for_another_plan_does_not_count(self):
        # Two meals 30 minutes apart, only the first one fed.
        plans = [plan(201, "12:30"), plan(202, "13:00")]
        for log in ([dispense(utc(12, 30, 14), plan_id=201)],   # with planId
                    [dispense(utc(12, 30, 14))]):                # by time
            with self.subTest(plan_id_logged=bool(log[0].get("plan_id"))):
                self.write(plans=plans, log=log)
                now = utc(13, 5)
                reason, meals = devices._clock_hold_reason(SERIAL, round(now - utc(12, 20)), now)
                self.assertIsNotNone(reason)
                self.assertEqual(meals, [utc(13, 0)])

    def test_yesterdays_dispense_does_not_count(self):
        self.write(log=[dispense(utc(13, 0, 14) - 86400, plan_id=101)])
        now = utc(13, 12)
        reason, _ = devices._clock_hold_reason(SERIAL, round(now - utc(12, 33)), now)
        self.assertIsNotNone(reason)

    def test_meal_served_late_by_a_held_clock_counts(self):
        # A slow clock held for 40 minutes fed the 13:00 meal at 13:40:14.
        self.write(log=[dispense(utc(13, 40, 14), plan_id=101)])
        now = utc(13, 50)
        reason, _ = devices._clock_hold_reason(SERIAL, round(now - utc(12, 45)), now)
        self.assertIsNone(reason)

    def test_fast_clock_still_held_after_a_meal(self):
        # Unchanged: a fast clock jumping back over a meal it fed would feed it again.
        self.write(log=[dispense(utc(12, 50, 14), plan_id=101)])
        now = utc(12, 55)
        reason, _ = devices._clock_hold_reason(SERIAL, round(now - utc(13, 5)), now)
        self.assertIsNotNone(reason)

    def test_heartbeat_corrects_right_away_and_reports_no_skip(self):
        self.write(log=[dispense(utc(13, 0, 14), plan_id=101)])
        now = utc(13, 12)
        correct = mock.AsyncMock()
        notify = mock.AsyncMock()
        with mock.patch.dict(devices._devices, {SERIAL: ("PLAF103", "granary")}), \
                mock.patch.dict(devices._clock_fix_state, clear=True), \
                mock.patch.object(devices, "_correct_clock", correct), \
                mock.patch.object(devices, "_notify_skipped_feeds", notify), \
                mock.patch("time.time", return_value=now):
            asyncio.run(devices._check_device_clock(SERIAL, int(utc(12, 33, 9) * 1000)))
        correct.assert_awaited_once_with(SERIAL, "granary")
        notify.assert_not_awaited()

    def test_dispense_records_plan_id(self):
        self.write(log=[])
        client = types.SimpleNamespace(publish=mock.AsyncMock())
        event = {"cmd": "GRAIN_OUTPUT_EVENT", "msgId": "m1", "execStep": "GRAIN_END", "finished": True,
                 "type": 1, "planId": 101, "actualGrainNum": 1, "expectGrainNum": 1}

        async def run():
            await devices._ack_grain_output(SERIAL, f"dl/PLAF103/{SERIAL}/event/post", event)
            await asyncio.sleep(0)

        with mock.patch.dict(devices._devices, {SERIAL: ("PLAF103", "granary")}), \
                mock.patch.object(devices, "_client_ref", client), \
                mock.patch.object(devices, "_publish_ha_state", mock.AsyncMock()), \
                mock.patch.object(devices, "_persist_state_cache", mock.AsyncMock()):
            asyncio.run(run())
        entry = storage.get_feeder_log(SERIAL, 1)[0]
        self.assertEqual((entry["type"], entry["source"], entry["plan_id"]), ("food_dispensed", "scheduled", 101))


if __name__ == "__main__":
    unittest.main()
