"""Collar (RFID tag) pairing tests: real devices/storage/main code, fake MQTT
client whose "feeder" answers like a One RFID (fw 3.0.72) did in the captured
pairing: discovery on service/post once a collar is held to it, the pairing ack
on system/post, both echoing the request's msgId. Each scenario runs in one
event loop. Run: python -m pytest -q addon/tests/test_rfid_pairing.py"""
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import devices
import storage
import pytest

SERIAL = "AF06TEST"
SVC_POST = f"dl/PLAF301/{SERIAL}/device/service/post"
SYS_POST = f"dl/PLAF301/{SERIAL}/device/system/post"
OLD, NEW = "130020856170433", "130058096357903"
LUNA_TAG = "130020856198707"


class Feeder:
    def __init__(self):
        self.sent = []
        self.discovery_rfids: object = None  # "rfids" in the discovery reply; None = no collar held to it
        self.discovery_code = 0
        self.add_code = 0
        self.answer_add = True
        self.fail_next_publish = set()   # cmds whose next publish raises
        self.hang_publish = set()        # cmds whose publish never returns
        self.publish_attempts = []       # every publish, also failed or hanging ones

    async def publish(self, topic, payload, **kw):
        msg = json.loads(payload)
        self.publish_attempts.append(msg)
        if msg["cmd"] in self.hang_publish:
            await asyncio.Event().wait()
        if msg["cmd"] in self.fail_next_publish:
            self.fail_next_publish.discard(msg["cmd"])
            raise OSError("broker gone")
        self.sent.append(msg)
        loop = asyncio.get_running_loop()
        if msg["cmd"] == "DISCOVERY_RFID_SERVICE" and self.discovery_rfids is not None:
            reply = {"cmd": msg["cmd"], "code": self.discovery_code, "rfids": self.discovery_rfids,
                     "msgId": msg["msgId"]}
            loop.call_soon(deliver, SVC_POST, reply)
        if msg["cmd"] == "ADD_OR_UPDATE_RFID_SERVICE" and self.answer_add:
            loop.call_soon(deliver, SYS_POST, {"cmd": msg["cmd"], "code": self.add_code, "msgId": msg["msgId"]})

    def cmds(self):
        return [m["cmd"] for m in self.sent]

    def sent_msg(self, cmd, nth=0):
        return [m for m in self.sent if m["cmd"] == cmd][nth]


def deliver(topic, reply):
    devices._handle_message(SERIAL, topic, json.dumps(reply))


@pytest.fixture
def feeder(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DATA_FILE", str(tmp_path / "data.json"))
    monkeypatch.setattr(devices, "_devices", {SERIAL: ("PLAF301", "one_rfid")})
    monkeypatch.setattr(devices, "_online", {SERIAL: True})
    monkeypatch.setattr(devices, "_state", {})
    monkeypatch.setattr(devices, "_rfid_pending", {})
    monkeypatch.setattr(devices, "_rfid_attempts", {})
    monkeypatch.setattr(devices, "RFID_DISCOVER_TIMEOUT_SECS", 0.3)
    monkeypatch.setattr(devices, "RFID_ACK_TIMEOUT_SECS", 0.2)
    monkeypatch.setattr(devices, "RFID_STOP_SEND_TIMEOUT_SECS", 0.1)
    monkeypatch.setattr(devices, "schedule_ha_pets_publish", lambda: None)
    f = Feeder()
    monkeypatch.setattr(devices, "_client_ref", f)
    storage.save_device(SERIAL, {"name": "Bella foder", "device_type": "one_rfid"})
    storage.save_pet("bella", {"name": "Bella", "rfid_tag": OLD})
    storage.save_pet("luna", {"name": "Luna", "rfid_tag": LUNA_TAG})
    return f


def attempt():
    return devices._rfid_attempts[SERIAL]


async def until(condition, timeout=1.0):
    """Wait for a condition instead of sleeping a guessed time."""
    async with asyncio.timeout(timeout):
        while not condition():
            await asyncio.sleep(0)


async def pair(pet_id: str | None = "bella"):
    """Start a pairing and wait for it to finish; return its final status."""
    start = devices.rfid_pair_start(SERIAL, pet_id)
    await attempt().task
    status = devices.rfid_pair_status(SERIAL)
    assert status["attempt"] == start["attempt"]
    return status


def run(coro):
    return asyncio.run(coro)


def last_tag():
    return storage.get_devices()[SERIAL].get("last_paired_rfid_tag")


def pet_tag(pid):
    return storage.get_pets()[pid]["rfid_tag"]


# ── the normal path ────────────────────────────────────────────────────────

def test_pairs_the_collar_held_to_the_feeder(feeder):
    feeder.discovery_rfids = [NEW]
    s = run(pair())
    assert (s["state"], s["tag"], s["pet_linked"], s["pet_id"]) == ("done", NEW, True, "bella")
    assert feeder.cmds() == ["DISCOVERY_RFID_SERVICE", "ADD_OR_UPDATE_RFID_SERVICE", "DISCOVERY_STOP_SERVICE"]
    disc, add, stop = feeder.sent
    assert add["rfids"] == [NEW]                       # exactly one tag
    assert add["msgId"] == stop["msgId"] != disc["msgId"]
    assert last_tag() == NEW and pet_tag("bella") == NEW
    assert devices._rfid_pending == {}


def test_without_a_pet_only_the_feeder_side_is_recorded(feeder):
    feeder.discovery_rfids = [LUNA_TAG]                         # allowed: nothing is relinked
    s = run(pair(None))
    assert (s["state"], s["pet_linked"]) == ("done", False)
    assert last_tag() == LUNA_TAG and pet_tag("bella") == OLD and pet_tag("luna") == LUNA_TAG


def test_repairing_the_collar_the_pet_already_has_is_fine(feeder):
    feeder.discovery_rfids = [OLD]
    assert run(pair())["state"] == "done"


def test_rfid_replies_are_not_stored_as_device_state(feeder):
    feeder.discovery_rfids = [NEW]
    run(pair())
    assert "rfids" not in devices._state.get(SERIAL, {})


# ── nothing paired, STOP always sent ───────────────────────────────────────

def test_no_collar_times_out_sends_stop_and_can_be_retried(feeder):
    s = run(pair())
    assert s["state"] == "failed" and "No collar was read" in s["message"]
    assert feeder.cmds() == ["DISCOVERY_RFID_SERVICE", "DISCOVERY_STOP_SERVICE"]
    assert last_tag() is None
    feeder.discovery_rfids = [NEW]
    assert run(pair())["state"] == "done"


def assert_nothing_paired(feeder, s, text):
    assert s["state"] == "failed" and text in s["message"]
    assert feeder.cmds() == ["DISCOVERY_RFID_SERVICE", "DISCOVERY_STOP_SERVICE"]
    assert pet_tag("bella") == OLD


@pytest.mark.parametrize("code,rfids", [
    (1, [NEW]), (None, [NEW]), (False, [NEW]), ("0", [NEW]),        # not a real code 0
    (0, []), (0, ["junk"]), (0, [int(NEW)]), (0, NEW),              # no valid tag list
    (0, [NEW, int(OLD)]), (0, [NEW, "junk"]),                       # one bad entry spoils the read
])
def test_an_unreadable_discovery_reply_pairs_nothing(feeder, code, rfids):
    feeder.discovery_rfids, feeder.discovery_code = rfids, code
    assert_nothing_paired(feeder, run(pair()), "could not read")


def test_two_collars_in_one_read_pair_nothing(feeder):
    feeder.discovery_rfids = [NEW, OLD]
    assert_nothing_paired(feeder, run(pair()), "More than one collar")


def test_the_same_tag_twice_in_one_read_is_not_ambiguous(feeder):
    feeder.discovery_rfids = [NEW, NEW]
    assert run(pair())["state"] == "done"


def test_a_collar_belonging_to_another_pet_is_refused_before_pairing(feeder):
    feeder.discovery_rfids = [LUNA_TAG]
    assert_nothing_paired(feeder, run(pair("bella")), "belongs to Luna")
    assert pet_tag("luna") == LUNA_TAG


def test_a_collar_on_two_profiles_is_refused_whichever_pet_is_picked(feeder):
    storage.save_pet("luna", {"rfid_tag": OLD})        # Bella and Luna both list OLD
    feeder.discovery_rfids = [OLD]
    assert_nothing_paired(feeder, run(pair("bella")), "belongs to Luna")


@pytest.mark.parametrize("code,text", [(3, "refused"), (True, "not known whether"), ("0", "not known whether"),
                                       (None, "not known whether")])
def test_refused_or_malformed_ack_changes_nothing(feeder, code, text):
    feeder.discovery_rfids, feeder.add_code = [NEW], code
    s = run(pair())
    assert s["state"] == "failed" and text in s["message"]
    assert last_tag() is None and pet_tag("bella") == OLD
    assert feeder.cmds().count("DISCOVERY_STOP_SERVICE") == 1


def test_a_missing_ack_records_nothing_and_says_the_outcome_is_unknown(feeder):
    feeder.discovery_rfids, feeder.answer_add = [NEW], False
    s = run(pair())
    assert s["state"] == "failed" and "not known whether" in s["message"]
    assert last_tag() is None and pet_tag("bella") == OLD


# ── replies matched to their own request ───────────────────────────────────

def test_a_late_ack_for_an_earlier_pairing_does_not_confirm_a_new_one(feeder):
    feeder.discovery_rfids, feeder.answer_add = [NEW], False
    async def scenario():
        assert (await pair())["state"] == "failed"
        old_add = feeder.sent_msg("ADD_OR_UPDATE_RFID_SERVICE")
        devices.rfid_pair_start(SERIAL, "bella")
        await until(lambda: feeder.cmds().count("DISCOVERY_STOP_SERVICE") == 2)   # waiting for its ack
        deliver(SYS_POST, {"cmd": "ADD_OR_UPDATE_RFID_SERVICE", "code": 0, "msgId": old_add["msgId"]})
        await attempt().task
        return devices.rfid_pair_status(SERIAL)
    s = run(scenario())
    assert s["state"] == "failed" and "not known whether" in s["message"]
    assert last_tag() is None and pet_tag("bella") == OLD


def test_a_reply_with_the_right_msgid_but_another_cmd_is_ignored(feeder):
    feeder.discovery_rfids, feeder.answer_add = [NEW], False
    async def scenario():
        devices.rfid_pair_start(SERIAL, "bella")
        await until(lambda: "DISCOVERY_STOP_SERVICE" in feeder.cmds())
        add_id = feeder.sent_msg("ADD_OR_UPDATE_RFID_SERVICE")["msgId"]
        deliver(SYS_POST, {"cmd": "DEL_RFID_SERVICE", "code": 0, "msgId": add_id})
        await attempt().task
        return devices.rfid_pair_status(SERIAL)
    assert run(scenario())["state"] == "failed"
    assert last_tag() is None


# ── one pairing per feeder, cancel ─────────────────────────────────────────

def test_a_second_pairing_while_one_runs_is_refused_without_disturbing_it(feeder):
    async def scenario():
        first = devices.rfid_pair_start(SERIAL, "bella")
        await until(lambda: feeder.sent)
        with pytest.raises(devices.RfidBusy):
            devices.rfid_pair_start(SERIAL, "luna")
        deliver(SVC_POST, {"cmd": "DISCOVERY_RFID_SERVICE", "code": 0, "rfids": [NEW],
                           "msgId": feeder.sent[0]["msgId"]})
        await attempt().task
        s = devices.rfid_pair_status(SERIAL)
        assert s["attempt"] == first["attempt"] and s["state"] == "done"
    run(scenario())
    assert pet_tag("bella") == NEW and pet_tag("luna") == LUNA_TAG


def test_cancel_ends_a_waiting_pairing_at_once(feeder, monkeypatch):
    monkeypatch.setattr(devices, "RFID_DISCOVER_TIMEOUT_SECS", 5)
    async def scenario():
        a = devices.rfid_pair_start(SERIAL, "bella")["attempt"]
        await until(lambda: feeder.sent)
        devices.rfid_pair_cancel(SERIAL, a)
        await asyncio.wait_for(attempt().task, 1)   # does not wait out the 5 s
        with pytest.raises(devices.RfidNotFound):
            devices.rfid_pair_cancel(SERIAL, a)
        return devices.rfid_pair_status(SERIAL)
    assert run(scenario())["state"] == "cancelled"
    assert feeder.cmds() == ["DISCOVERY_RFID_SERVICE", "DISCOVERY_STOP_SERVICE"]


def test_a_stale_cancel_from_an_earlier_attempt_leaves_the_new_one_alone(feeder, monkeypatch):
    monkeypatch.setattr(devices, "RFID_DISCOVER_TIMEOUT_SECS", 5)
    async def scenario():
        old = devices.rfid_pair_start(SERIAL, "bella")["attempt"]
        await until(lambda: feeder.sent)
        devices.rfid_pair_cancel(SERIAL, old)
        await attempt().task
        new = devices.rfid_pair_start(SERIAL, "bella")["attempt"]
        await until(lambda: len(feeder.sent) == 3)
        for stale in (old, None):                                     # e.g. A's delayed cancel
            with pytest.raises(devices.RfidNotFound):
                devices.rfid_pair_cancel(SERIAL, stale)
        deliver(SVC_POST, {"cmd": "DISCOVERY_RFID_SERVICE", "code": 0, "rfids": [NEW],
                           "msgId": feeder.sent[-1]["msgId"]})
        await attempt().task
        s = devices.rfid_pair_status(SERIAL)
        assert s["attempt"] == new
        return s
    assert run(scenario())["state"] == "done"
    assert pet_tag("bella") == NEW


def test_a_cancel_that_arrives_together_with_the_read_still_cancels(feeder, monkeypatch):
    feeder.discovery_rfids = [NEW]
    real = devices._handle_rfid_reply
    def reply_then_cancel(serial, data):
        real(serial, data)
        if data["cmd"] == "DISCOVERY_RFID_SERVICE":
            devices.rfid_pair_cancel(SERIAL, attempt().id)
    monkeypatch.setattr(devices, "_handle_rfid_reply", reply_then_cancel)
    assert run(pair())["state"] == "cancelled"
    assert feeder.cmds() == ["DISCOVERY_RFID_SERVICE", "DISCOVERY_STOP_SERVICE"]


def before_sending(monkeypatch, cmd, action):
    """Run action() just before cmd is handed to send_command."""
    real = devices.send_command
    async def spy(serial, payload):
        if payload["cmd"] == cmd:
            action()
        return await real(serial, payload)
    monkeypatch.setattr(devices, "send_command", spy)


def test_cancel_after_the_collar_was_read_is_too_late_and_pairing_completes(feeder, monkeypatch):
    feeder.discovery_rfids = [NEW]
    refused = []
    def cancel():
        with pytest.raises(devices.RfidTooLate):
            devices.rfid_pair_cancel(SERIAL, attempt().id)
        refused.append(True)
    before_sending(monkeypatch, "ADD_OR_UPDATE_RFID_SERVICE", cancel)
    assert run(pair())["state"] == "done"
    assert refused


def test_an_interrupted_pairing_sends_stop_and_frees_the_feeder(feeder, monkeypatch):
    monkeypatch.setattr(devices, "RFID_DISCOVER_TIMEOUT_SECS", 5)
    async def scenario():
        devices.rfid_pair_start(SERIAL, "bella")
        await until(lambda: feeder.sent)
        task = attempt().task
        task.cancel()                              # e.g. the app shuts down
        with pytest.raises(asyncio.CancelledError):
            await task
        assert devices.rfid_pair_status(SERIAL)["state"] == "failed"
        feeder.discovery_rfids = [NEW]
        return await pair()
    assert run(scenario())["state"] == "done"
    assert feeder.cmds()[:2] == ["DISCOVERY_RFID_SERVICE", "DISCOVERY_STOP_SERVICE"]


def test_a_hanging_stop_publish_is_bounded_and_frees_the_feeder(feeder):
    feeder.hang_publish = {"DISCOVERY_STOP_SERVICE"}
    async def scenario():
        s = await asyncio.wait_for(pair(), 2)       # no collar: STOP hangs, is given up on
        assert s["state"] == "failed"
        feeder.hang_publish = set()
        feeder.discovery_rfids = [NEW]
        return await pair()
    assert run(scenario())["state"] == "done"


def test_the_feeder_stays_owned_until_the_last_stop_was_tried(feeder, monkeypatch):
    release, stop_entered = asyncio.Event(), asyncio.Event()
    class Slow(Feeder):
        async def publish(self, topic, payload, **kw):
            if json.loads(payload)["cmd"] == "DISCOVERY_STOP_SERVICE" and not release.is_set():
                stop_entered.set()
                await release.wait()
            await super().publish(topic, payload, **kw)
    slow = Slow()
    monkeypatch.setattr(devices, "_client_ref", slow)
    monkeypatch.setattr(devices, "RFID_STOP_SEND_TIMEOUT_SECS", 5)
    monkeypatch.setattr(devices, "RFID_DISCOVER_TIMEOUT_SECS", 5)
    async def scenario():
        a = devices.rfid_pair_start(SERIAL, "bella")["attempt"]   # no collar: A waits
        await until(lambda: slow.sent)
        devices.rfid_pair_cancel(SERIAL, a)          # A ends; its STOP publish hangs
        await asyncio.wait_for(stop_entered.wait(), 1)
        assert devices.rfid_pair_status(SERIAL)["state"] == "waiting"   # not final yet
        with pytest.raises(devices.RfidBusy):
            devices.rfid_pair_start(SERIAL, "bella")  # B must not start before A's STOP
        with pytest.raises(devices.RfidNotFound):
            devices.rfid_pair_cancel(SERIAL, a)      # outcome already decided
        release.set()
        await attempt().task
        assert devices.rfid_pair_status(SERIAL)["state"] == "cancelled"
        slow.discovery_rfids = [NEW]
        return await pair()
    assert run(scenario())["state"] == "done"
    assert slow.cmds() == ["DISCOVERY_RFID_SERVICE", "DISCOVERY_STOP_SERVICE",
                           "DISCOVERY_RFID_SERVICE", "ADD_OR_UPDATE_RFID_SERVICE", "DISCOVERY_STOP_SERVICE"]


def stop_tries(feeder):
    return [m["msgId"] for m in feeder.publish_attempts if m["cmd"] == "DISCOVERY_STOP_SERVICE"]


def test_a_cleanup_stop_that_fails_is_tried_again(feeder):
    feeder.fail_next_publish = {"DISCOVERY_STOP_SERVICE"}
    assert run(pair())["state"] == "failed"          # no collar
    assert stop_tries(feeder) == [feeder.sent[0]["msgId"]] * 2


def test_a_failed_stop_publish_does_not_hide_a_confirmed_pairing_and_is_retried(feeder):
    feeder.discovery_rfids = [NEW]
    feeder.fail_next_publish = {"DISCOVERY_STOP_SERVICE"}
    assert run(pair())["state"] == "done"
    add_id = feeder.sent_msg("ADD_OR_UPDATE_RFID_SERVICE")["msgId"]
    assert stop_tries(feeder) == [add_id, add_id]   # retried with the ADD's msgId
    assert last_tag() == NEW


def test_a_failed_add_publish_still_sends_stop(feeder):
    feeder.discovery_rfids = [NEW]
    feeder.fail_next_publish = {"ADD_OR_UPDATE_RFID_SERVICE"}
    s = run(pair())
    assert s["state"] == "failed" and "Could not send" in s["message"]
    assert feeder.cmds() == ["DISCOVERY_RFID_SERVICE", "DISCOVERY_STOP_SERVICE"]
    assert last_tag() is None


# ── pets and input ─────────────────────────────────────────────────────────


def test_a_pet_deleted_while_pairing_is_not_recreated(feeder, monkeypatch):
    feeder.discovery_rfids = [NEW]
    before_sending(monkeypatch, "ADD_OR_UPDATE_RFID_SERVICE", lambda: storage.delete_pet("bella"))
    s = run(pair())
    assert (s["state"], s["pet_linked"], s["pet_note"]) == ("done", False, "pet_removed")
    assert "bella" not in storage.get_pets() and last_tag() == NEW


def test_a_tag_given_to_another_pet_while_pairing_is_not_duplicated(feeder, monkeypatch):
    feeder.discovery_rfids = [NEW]
    before_sending(monkeypatch, "ADD_OR_UPDATE_RFID_SERVICE", lambda: storage.save_pet("luna", {"rfid_tag": NEW}))
    s = run(pair())
    assert (s["state"], s["pet_linked"], s["pet_note"]) == ("done", False, "tag_taken")
    assert pet_tag("bella") == OLD and pet_tag("luna") == NEW


def test_a_failed_pet_save_is_reported_not_claimed(feeder, monkeypatch):
    feeder.discovery_rfids = [NEW]
    monkeypatch.setattr(storage, "save_pet", lambda pid, fields: None)   # write lost
    s = run(pair())
    assert (s["state"], s["pet_linked"], s["pet_note"]) == ("done", False, "save_failed")
    assert last_tag() == NEW


def test_an_unknown_pet_is_refused_before_anything_is_sent(feeder):
    with pytest.raises(devices.RfidError, match="Unknown pet"):
        devices.rfid_pair_start(SERIAL, "ghost")
    assert feeder.sent == [] and "ghost" not in storage.get_pets()


def test_only_one_rfid_feeders_and_only_when_online(feeder, monkeypatch):
    monkeypatch.setattr(devices, "_online", {SERIAL: False})
    with pytest.raises(devices.RfidError, match="offline"):
        devices.rfid_pair_start(SERIAL, "bella")
    monkeypatch.setattr(devices, "_online", {SERIAL: True})
    monkeypatch.setattr(devices, "_devices", {SERIAL: ("PLAF103", "granary")})
    with pytest.raises(devices.RfidError, match="One RFID"):
        devices.rfid_pair_start(SERIAL, "bella")
    assert feeder.sent == []


def test_a_collar_stored_as_a_number_on_another_pet_is_still_refused(feeder):
    data = storage._load()
    data["pets"]["luna"]["rfid_tag"] = int(LUNA_TAG)      # e.g. set through the pets API as a number
    storage._save(data)
    feeder.discovery_rfids = [LUNA_TAG]
    assert_nothing_paired(feeder, run(pair("bella")), "belongs to Luna")


def test_repairing_a_collar_stored_as_a_number_links_it(feeder):
    data = storage._load()
    data["pets"]["bella"]["rfid_tag"] = int(OLD)
    storage._save(data)
    feeder.discovery_rfids = [OLD]
    s = run(pair())
    assert (s["state"], s["pet_linked"]) == ("done", True)


EAT_POST = f"dl/PLAF301/{SERIAL}/device/event/post"


def eat(tag):
    """A cat with this collar eats long enough to count as a visit."""
    async def scenario():
        for action in ("NEAR", "LEAVE"):
            devices._handle_message(SERIAL, EAT_POST, json.dumps(
                {"cmd": "PET_IDENTIFY_EVENT", "rfid": tag, "type": action}))
    run(scenario())


@pytest.fixture
def feeder_linked_to_bella(feeder):
    storage.save_device(SERIAL, {"pet_ids": ["bella"], "min_eating_secs": 0})
    return feeder


def test_a_collar_paired_without_a_pet_is_not_given_to_the_feeders_pet(feeder_linked_to_bella):
    feeder_linked_to_bella.discovery_rfids = [NEW]
    assert run(pair(None))["pet_linked"] is False
    eat(NEW)
    assert pet_tag("bella") == OLD                          # not overwritten by the first linked pet
    visit = [e for e in storage.get_feeder_log(SERIAL) if e.get("type") == "pet_eating"][0]   # newest first
    assert (visit.get("rfid_tag"), visit.get("pet_id")) == (NEW, None)


def test_an_unknown_collar_that_was_not_paired_here_is_still_learned(feeder_linked_to_bella):
    eat(NEW)                                                 # existing behaviour: first linked pet
    assert pet_tag("bella") == NEW


def test_pairing_the_collar_to_a_pet_later_ends_the_unlinked_state(feeder_linked_to_bella):
    feeder_linked_to_bella.discovery_rfids = [NEW]
    run(pair(None))
    assert run(pair("bella"))["pet_linked"] is True
    assert not storage.get_devices()[SERIAL].get("last_paired_rfid_unlinked")


def test_save_device_ignores_last_paired_rfid_tag(feeder):
    storage.save_device(SERIAL, {"last_paired_rfid_tag": NEW})
    assert last_tag() is None


# ── API ────────────────────────────────────────────────────────────────────

class Request:
    match_info = {"serial": SERIAL}
    def __init__(self, body=None):
        self.body = body
    async def json(self):
        if isinstance(self.body, Exception):
            raise self.body
        return self.body


def test_api_start_poll_busy_cancel(feeder, monkeypatch):
    import main
    monkeypatch.setattr(devices, "RFID_DISCOVER_TIMEOUT_SECS", 5)
    async def scenario():
        assert json.loads((await main.handle_api_rfid_pair_status(Request())).body) == {"state": "none"}
        r = await main.handle_api_rfid_pair_start(Request({"pet_id": "bella"}))
        assert r.status == 202
        a = json.loads(r.body)["attempt"]
        busy = await main.handle_api_rfid_pair_start(Request({"pet_id": "luna"}))
        assert busy.status == 409
        s = json.loads((await main.handle_api_rfid_pair_status(Request())).body)
        assert (s["attempt"], s["state"], s["pet_id"]) == (a, "waiting", "bella")
        assert (await main.handle_api_rfid_pair_cancel(Request({"attempt": "other"}))).status == 404
        c = await main.handle_api_rfid_pair_cancel(Request({"attempt": a}))
        assert c.status == 200 and json.loads(c.body) == {"result": "cancelled"}
        await attempt().task
        s = json.loads((await main.handle_api_rfid_pair_status(Request())).body)
        assert s["state"] == "cancelled"
        feeder.discovery_rfids = [NEW]
        r = await main.handle_api_rfid_pair_start(Request({"pet_id": "bella"}))
        await attempt().task
        s = json.loads((await main.handle_api_rfid_pair_status(Request())).body)
        assert (s["state"], s["tag"], s["pet_linked"]) == ("done", NEW, True)
    run(scenario())


def test_api_rejects_bad_bodies(feeder):
    import main
    async def scenario():
        for body in (ValueError("bad json"), ["x"], None, {"pet_id": ["x"]}, {"pet_id": {"id": "bella"}},
                     {"pet_id": 5}):
            assert (await main.handle_api_rfid_pair_start(Request(body))).status == 400
        assert (await main.handle_api_rfid_pair_cancel(Request(["x"]))).status == 400
    run(scenario())
    assert feeder.sent == []
