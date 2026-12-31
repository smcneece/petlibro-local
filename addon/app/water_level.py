"""How much water a fountain holds, from what its scale reports.

The scale weighs the container along with the water. OBSERVED 2026-12 with the
container off / on but empty: 0 / 620 g on a Dockstream 2 (PLWF106), and 6 / 599 g
on a 2.5 L Dockstream (PLWF105), which then read 1616 g with about 1 L added. An
owner measured 0 / 711 g on a Dockstream RFID (PLWF305, issue #54). Grams of water
are used as ml.

The cordless fountain keeps its reading unchanged: nobody has measured an empty one
yet.
"""

DEFAULT_EMPTY_WEIGHT = {"dockstream": 600, "dockstream2": 600, "dockstream_rfid": 711}
MAX_EMPTY_WEIGHT = 1500


def _number(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def empty_weight(cfg: dict) -> float:
    """Grams of the empty container: the owner's own figure, else the model's default."""
    default = DEFAULT_EMPTY_WEIGHT.get(cfg.get("device_type"), 0)
    if not default:
        return 0
    own = _number(cfg.get("empty_weight_grams"))
    return own if own is not None and 0 <= own <= MAX_EMPTY_WEIGHT else default


def water_ml(state: dict, cfg: dict):
    """ml of water in the container, None without a reading."""
    weight = _number(state.get("currentWeight"))
    return None if weight is None else max(0, weight - empty_weight(cfg))


def low_water_offset(cfg: dict) -> float:
    """What to add to an amount of water to get the fountain's own lowWater figure.

    The Dockstream 2 gets lowWater 1100 from the Petlibro cloud, which fits weight
    including the container. PLWF105 gets 500, less than its empty container weighs,
    so it can only mean water. The RFID fountain has never been seen reporting one."""
    if cfg.get("device_type") == "dockstream" or cfg.get("wire_model") == "PLWF105":
        return 0
    return empty_weight(cfg)


def low_water_ml(state: dict, cfg: dict) -> float:
    """The low-water level as ml of water."""
    level = _number(state.get("lowWater")) or _number(cfg.get("low_water_grams"))
    if level is None:
        level = 500
    offset = low_water_offset(cfg)
    # Below the empty weight it can't include the container (our own default of 500)
    return level - offset if level >= offset else level


def is_low(state: dict, cfg: dict):
    """True below the low-water level, None without a reading."""
    water = water_ml(state, cfg)
    return None if water is None else water < low_water_ml(state, cfg)


def for_ui(state: dict, cfg: dict) -> dict:
    """The figures the web UI shows, so it needs none of the rules above."""
    return {
        "water_ml": water_ml(state, cfg),
        "low_water_ml": low_water_ml(state, cfg),
        "low_water_offset": low_water_offset(cfg),
        "empty_weight": empty_weight(cfg),
    }
