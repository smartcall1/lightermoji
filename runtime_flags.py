"""재시작 없이 바꾸는 런타임 스위치 (data/runtime_flags.json).

파일이 없거나 깨졌거나 값이 이상하면 .env 기본값(config)을 쓴다.
정기 DCA 는 기본 켜짐, guard 는 기본 off — 파일이 없으면 기존 동작 그대로.
"""

import json
import logging
import math
import os

import config

log = logging.getLogger(__name__)

FLAGS_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "runtime_flags.json")
GUARD_MODES = ("off", "shadow", "live")


def _load() -> dict:
    try:
        with open(FLAGS_PATH, encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        log.warning("runtime_flags.json 읽기 실패 — 기본값 사용: %r", e)
        return {}
    if not isinstance(data, dict):
        log.warning("runtime_flags.json 형식 오류 — 기본값 사용")
        return {}
    return data


def regular_dca_enabled() -> bool:
    val = _load().get("regular_dca_enabled")
    if isinstance(val, bool):
        return val
    return bool(config.REGULAR_DCA_ENABLED)


def guard_mode() -> str:
    """off|shadow|live. 알 수 없는 값은 안전하게 off (돈이 나가는 쪽으로 열리지 않게)."""
    val = _load().get("guard_mode")
    if isinstance(val, str) and val.strip().lower() in GUARD_MODES:
        return val.strip().lower()
    default = str(config.LIQ_GUARD_MODE).strip().lower()
    return default if default in GUARD_MODES else "off"


def _save(updates: dict) -> None:
    data = _load()
    data.update(updates)
    os.makedirs(os.path.dirname(FLAGS_PATH), exist_ok=True)
    tmp = FLAGS_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, FLAGS_PATH)


def set_regular_dca(enabled: bool) -> None:
    _save({"regular_dca_enabled": bool(enabled)})


def set_guard_mode(mode: str) -> None:
    mode = mode.strip().lower()
    if mode not in GUARD_MODES:
        raise ValueError(f"guard_mode 는 {'|'.join(GUARD_MODES)} 중 하나여야 합니다")
    _save({"guard_mode": mode})


def collateral_min_share() -> float:
    """담보 최소 비중(0~1). 파일 값이 있고 범위 안이면 .env 기본값을 덮어쓴다."""
    val = _load().get("collateral_min_share")
    if isinstance(val, (int, float)) and not isinstance(val, bool) and 0 <= val <= 1:
        return float(val)
    default = config.LIQ_GUARD_COLLATERAL_MIN_SHARE
    return float(default) if 0 <= default <= 1 else 0.5


def set_collateral_min_share(share: float) -> None:
    if isinstance(share, bool) or not (0 <= share <= 1):  # NaN 도 여기서 거부됨
        raise ValueError("share 는 0~1 사이여야 합니다")
    _save({"collateral_min_share": float(share)})


INTERVAL_MIN, INTERVAL_MAX = 5, 300


def guard_interval_sec() -> int:
    """감시 간격(초). 파일 값이 5~300 이면 .env 기본값을 덮어쓴다."""
    val = _load().get("guard_interval_sec")
    if isinstance(val, (int, float)) and not isinstance(val, bool) and INTERVAL_MIN <= val <= INTERVAL_MAX:
        return int(val)
    d = int(config.LIQ_GUARD_INTERVAL_SEC)
    return d if INTERVAL_MIN <= d <= INTERVAL_MAX else 15


def set_guard_interval_sec(sec) -> None:
    if isinstance(sec, bool) or not (INTERVAL_MIN <= sec <= INTERVAL_MAX):
        raise ValueError(f"간격은 {INTERVAL_MIN}~{INTERVAL_MAX}초여야 합니다")
    _save({"guard_interval_sec": int(sec)})


def allow_short() -> bool:
    """숏 포지션 청산 방어 허용 여부. 파일 값이 bool 이면 .env 기본값을 덮어쓴다."""
    val = _load().get("allow_short")
    if isinstance(val, bool):
        return val
    return bool(config.LIQ_GUARD_ALLOW_SHORT)


def set_allow_short(enabled: bool) -> None:
    _save({"allow_short": bool(enabled)})


def guard_budget_usd() -> float:
    """1회 방어 투입 예산(USD). 파일 값이 0보다 큰 유한수이면 .env 기본값을 덮어쓴다."""
    val = _load().get("guard_budget_usd")
    if isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val) and val > 0:
        return float(val)
    default = float(config.LIQ_GUARD_BUDGET_USD)
    return default if math.isfinite(default) and default > 0 else 100.0


def set_guard_budget_usd(usd: float) -> None:
    if isinstance(usd, bool) or not isinstance(usd, (int, float)) or not math.isfinite(usd) or usd <= 0:
        raise ValueError("budget 은 0보다 큰 숫자여야 합니다")
    _save({"guard_budget_usd": float(usd)})


def guard_max_splits() -> int:
    """종목당 최대 분할 투입 횟수(0=무제한). 파일 값이 0 이상 정수이면 .env 기본값을 덮어쓴다."""
    val = _load().get("guard_max_splits")
    if isinstance(val, int) and not isinstance(val, bool) and val >= 0:
        return val
    default = int(config.LIQ_GUARD_MAX_SPLITS)
    return default if default >= 0 else 0


def set_guard_max_splits(n: int) -> None:
    if isinstance(n, bool) or not isinstance(n, int) or n < 0:
        raise ValueError("분할 상한은 0 이상의 정수여야 합니다 (0=무제한)")
    _save({"guard_max_splits": int(n)})


def guard_max_margin_usd() -> float:
    """종목당 최대 마진 상한(USD, 0=무제한). 파일 값이 0 이상 유한수이면 .env 기본값을 덮어쓴다."""
    val = _load().get("guard_max_margin_usd")
    if isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val) and val >= 0:
        return float(val)
    default = float(config.LIQ_GUARD_MAX_MARGIN_USD)
    return default if math.isfinite(default) and default >= 0 else 0.0


def set_guard_max_margin_usd(usd: float) -> None:
    if isinstance(usd, bool) or not isinstance(usd, (int, float)) or not math.isfinite(usd) or usd < 0:
        raise ValueError("maxmargin 은 0 이상의 숫자여야 합니다 (0=무제한)")
    _save({"guard_max_margin_usd": float(usd)})


BLOCK_IMF_SOURCES = ("conservative", "min")


def block_imf_source() -> str:
    """차단선 IMF 출처(conservative|min). 알 수 없는 값은 안전하게 conservative."""
    val = _load().get("block_imf_source")
    if isinstance(val, str) and val.strip().lower() in BLOCK_IMF_SOURCES:
        return val.strip().lower()
    default = str(config.LIQ_GUARD_BLOCK_IMF_SOURCE).strip().lower()
    return default if default in BLOCK_IMF_SOURCES else "conservative"


def set_block_imf_source(src: str) -> None:
    if not isinstance(src, str):
        raise ValueError(f"block_imf_source 는 {'|'.join(BLOCK_IMF_SOURCES)} 중 하나여야 합니다")
    src = src.strip().lower()
    if src not in BLOCK_IMF_SOURCES:
        raise ValueError(f"block_imf_source 는 {'|'.join(BLOCK_IMF_SOURCES)} 중 하나여야 합니다")
    _save({"block_imf_source": src})
