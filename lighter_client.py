"""Lighter API 클라이언트 — 읽기(REST) + 쓰기(SDK 서명)"""

import logging
import time

import httpx
import lighter

from config import (
    BASE_URL, API_BASE, HEADERS,
    LIGHTER_WALLET, LIGHTER_ACCOUNT_INDEX,
    LIGHTER_API_KEY_INDEX, LIGHTER_API_PRIVATE_KEY,
)

log = logging.getLogger(__name__)

# ── 마켓 정보 캐시 (symbol → dict) ────────────────────────────
_market_cache: dict[str, dict] = {}


async def fetch_account_index() -> int:
    """지갑 주소로 Lighter account_index 자동 조회."""
    async with httpx.AsyncClient() as client:
        r = await client.get(
            f"{API_BASE}/account",
            params={"by": "l1_address", "value": LIGHTER_WALLET},
            headers=HEADERS,
            timeout=15,
        )
        r.raise_for_status()
        accounts = r.json().get("accounts", [])
        if not accounts:
            raise RuntimeError(f"지갑 {LIGHTER_WALLET}에 Lighter 계정 없음")
        return int(accounts[0]["account_index"])


async def get_account_index() -> int:
    if LIGHTER_ACCOUNT_INDEX is not None:
        return LIGHTER_ACCOUNT_INDEX
    return await fetch_account_index()


def _strip_quote_suffix(symbol: str) -> str:
    s = symbol.strip().upper()
    if s.endswith("USDC"):
        return s[:-4]
    if s.endswith("USD"):
        return s[:-3]
    return s


async def fetch_market_info(symbol: str) -> dict:
    """심볼 → {market_id, price_decimals, size_decimals, min_base_amount} 반환. 캐시됨."""
    if symbol in _market_cache:
        return _market_cache[symbol]

    target = symbol.strip().upper()
    base_symbol = _strip_quote_suffix(target)
    async with httpx.AsyncClient() as client:
        r = await client.get(f"{API_BASE}/orderBooks", headers=HEADERS, timeout=15)
        r.raise_for_status()
        books = r.json().get("order_books", [])

    matched = next(
        (b for b in books if (b.get("symbol") or "").strip().upper() == target),
        None,
    )
    if matched is None and base_symbol:
        matched = next(
            (b for b in books if (b.get("symbol") or "").strip().upper() == base_symbol),
            None,
        )

    if matched is not None:
        info = {
            "market_id": int(matched["market_id"]),
            "price_decimals": int(matched.get("supported_price_decimals", 2)),
            "size_decimals": int(matched.get("supported_size_decimals", 4)),
            "min_base_amount": float(matched.get("min_base_amount", "0.001")),
        }
        _market_cache[symbol] = info
        return info

    raise ValueError(
        f"마켓 '{symbol}' (base: '{base_symbol}') 를 찾을 수 없음. "
        f"사용 가능: {[b.get('symbol') for b in books]}"
    )


async def fetch_mark_price(market_id: int) -> float | None:
    """포지션 유무와 무관하게 현재 마크가 조회 (신규 종목 최초 매수용)."""
    async with httpx.AsyncClient() as client:
        try:
            r = await client.get(
                f"{API_BASE}/orderBookDetails",
                params={"market_id": market_id},
                headers=HEADERS,
                timeout=15,
            )
            r.raise_for_status()
            details = r.json().get("order_book_details", [])
            if details:
                return float(details[0]["mark_price"])
        except Exception as e:
            log.warning("마크가 조회 실패: %s", e)
    return None


async def fetch_market_margin(market_id: int) -> dict | None:
    """orderBookDetails 에서 증거금 비율 원본값 조회. 단위는 미확정이라 원본 그대로 돌려준다.

    {"maintenance_margin_fraction": 원본, "min_initial_margin_fraction": 원본} — 읽지 못하면 None.
    """
    async with httpx.AsyncClient() as client:
        try:
            r = await client.get(
                f"{API_BASE}/orderBookDetails",
                params={"market_id": market_id},
                headers=HEADERS,
                timeout=15,
            )
            r.raise_for_status()
            details = r.json().get("order_book_details", [])
            if details:
                d = details[0]
                return {
                    "maintenance_margin_fraction": d.get("maintenance_margin_fraction"),
                    "min_initial_margin_fraction": d.get("min_initial_margin_fraction"),
                    "default_initial_margin_fraction": d.get("default_initial_margin_fraction"),
                }
        except Exception as e:
            log.warning("시장 증거금 비율 조회 실패: %s", e)
    return None


def encode_price(price_float: float, price_decimals: int) -> int:
    return int(round(price_float * (10 ** price_decimals)))


async def set_leverage(market_id: int, leverage: int, account_index: int) -> str | None:
    """마켓 레버리지 설정 (isolated-margin 고정). 성공 시 None, 실패 시 에러 메시지 반환."""
    signer = _make_signer(account_index)
    try:
        _tx_info, _resp, err = await signer.update_leverage(
            market_index=market_id,
            margin_mode=signer.ISOLATED_MARGIN_MODE,
            leverage=leverage,
            api_key_index=LIGHTER_API_KEY_INDEX,
        )
    except Exception as e:
        return f"레버리지 설정 실패: {e}"
    finally:
        await _close_clients(signer)
    if err:
        return f"레버리지 설정 실패: {err}"
    log.info("레버리지 설정 완료: market_id=%d leverage=%dx", market_id, leverage)
    return None


async def add_isolated_margin(market_id: int, usdc: float, account_index: int) -> str | None:
    """isolated 포지션에 담보(USDC)를 추가. 성공 시 None, 실패 시 에러 메시지 반환. 재시도하지 않는다."""
    signer = _make_signer(account_index)
    try:
        _tx_info, _resp, err = await signer.update_margin(
            market_index=market_id,
            usdc_amount=usdc,
            direction=signer.ISOLATED_MARGIN_ADD_COLLATERAL,
            api_key_index=LIGHTER_API_KEY_INDEX,
        )
    except Exception as e:
        return f"담보 추가 실패: {e}"
    finally:
        await _close_clients(signer)
    if err:
        return f"담보 추가 실패: {err}"
    log.info("담보 추가 완료: market_id=%d usdc=%.2f", market_id, usdc)
    return None


def encode_amount(amount_float: float, size_decimals: int) -> int:
    return int(round(amount_float * (10 ** size_decimals)))


def decode_amount(amount_int: int, size_decimals: int) -> float:
    return amount_int / (10 ** size_decimals)


def _make_signer(account_index: int) -> lighter.SignerClient:
    return lighter.SignerClient(
        url=BASE_URL,
        api_private_keys={LIGHTER_API_KEY_INDEX: LIGHTER_API_PRIVATE_KEY},
        account_index=account_index,
    )


def _make_tx_api() -> lighter.TransactionApi:
    config = lighter.Configuration(host=BASE_URL)
    api_client = lighter.ApiClient(configuration=config)
    return lighter.TransactionApi(api_client)


async def _close_clients(signer, tx_api=None) -> None:
    """signer/tx_api 가 각자 만든 ApiClient(aiohttp 세션)를 닫는다. 예외 경로에서도 호출."""
    try:
        await signer.close()
    except Exception as e:
        log.warning("signer 세션 close 실패: %s", e)
    if tx_api is not None:
        try:
            await tx_api.api_client.close()
        except Exception as e:
            log.warning("tx_api 세션 close 실패: %s", e)


async def place_limit_buy(
    market_id: int,
    base_amount_float: float,
    price_float: float,
    price_decimals: int,
    size_decimals: int,
    client_order_index: int,
    account_index: int,
) -> tuple[str | None, str | None]:
    """지정가 매수 주문 전송. (tx_hash, error_msg) 반환."""
    return await _place_limit_order(
        market_id, base_amount_float, price_float,
        price_decimals, size_decimals, client_order_index, account_index,
        is_ask=False,
    )


async def place_limit_sell(
    market_id: int,
    base_amount_float: float,
    price_float: float,
    price_decimals: int,
    size_decimals: int,
    client_order_index: int,
    account_index: int,
) -> tuple[str | None, str | None]:
    """지정가 매도 주문 전송. (tx_hash, error_msg) 반환."""
    return await _place_limit_order(
        market_id, base_amount_float, price_float,
        price_decimals, size_decimals, client_order_index, account_index,
        is_ask=True,
    )


async def _place_limit_order(
    market_id: int,
    base_amount_float: float,
    price_float: float,
    price_decimals: int,
    size_decimals: int,
    client_order_index: int,
    account_index: int,
    *,
    is_ask: bool,
) -> tuple[str | None, str | None]:
    signer = _make_signer(account_index)
    tx_api = _make_tx_api()
    try:
        return await _send_limit_order(
            signer, tx_api, market_id, base_amount_float, price_float,
            price_decimals, size_decimals, client_order_index, is_ask=is_ask,
        )
    finally:
        await _close_clients(signer, tx_api)


async def _send_limit_order(
    signer, tx_api, market_id, base_amount_float, price_float,
    price_decimals, size_decimals, client_order_index, *, is_ask: bool,
) -> tuple[str | None, str | None]:
    price_int = encode_price(price_float, price_decimals)
    amount_int = encode_amount(base_amount_float, size_decimals)

    tx_type, tx_info, tx_hash, err = signer.sign_create_order(
        market_index=market_id,
        client_order_index=client_order_index,
        base_amount=amount_int,
        price=price_int,
        is_ask=is_ask,  # False = 매수(bid), True = 매도(ask)
        order_type=signer.ORDER_TYPE_LIMIT,
        time_in_force=signer.ORDER_TIME_IN_FORCE_GOOD_TILL_TIME,
        reduce_only=False,
        trigger_price=0,
        api_key_index=LIGHTER_API_KEY_INDEX,
    )

    if err:
        return None, f"서명 실패: {err}"

    try:
        await tx_api.send_tx(tx_type=tx_type, tx_info=tx_info)
        log.info("주문 전송 완료: is_ask=%s tx_hash=%s", is_ask, tx_hash)
        return tx_hash, None
    except Exception as e:
        return None, f"전송 실패: {e}"


async def place_market_close(
    market_id: int,
    base_amount_float: float,
    is_ask: bool,
    avg_execution_price_float: float,
    price_decimals: int,
    size_decimals: int,
    client_order_index: int,
    account_index: int,
) -> tuple[str | None, str | None]:
    """포지션 종료용 reduce-only 시장가 주문. (tx_hash, error_msg) 반환.

    is_ask: True면 매도(Long 종료), False면 매수(Short 종료).
    avg_execution_price_float: 슬리피지 방지용 최악 허용가 (시장가 주문의 가격 상한/하한).
    """
    signer = _make_signer(account_index)
    try:
        return await _place_market_close(
            signer, market_id, base_amount_float, is_ask,
            avg_execution_price_float, price_decimals, size_decimals,
            client_order_index,
        )
    finally:
        await _close_clients(signer)


async def _place_market_close(
    signer, market_id, base_amount_float, is_ask, avg_execution_price_float,
    price_decimals, size_decimals, client_order_index,
) -> tuple[str | None, str | None]:
    price_int = encode_price(avg_execution_price_float, price_decimals)
    amount_int = encode_amount(base_amount_float, size_decimals)

    try:
        _order, resp, err = await signer.create_market_order(
            market_index=market_id,
            client_order_index=client_order_index,
            base_amount=amount_int,
            avg_execution_price=price_int,
            is_ask=is_ask,
            reduce_only=True,
            api_key_index=LIGHTER_API_KEY_INDEX,
        )
    except Exception as e:
        return None, f"전송 실패: {e}"

    if err:
        return None, f"주문 실패: {err}"

    tx_hash = getattr(resp, "tx_hash", None)
    log.info("종료 주문 전송 완료: tx_hash=%s", tx_hash)
    return tx_hash, None


AUTH_TTL_SEC: int = 10 * 60
_auth_cache: dict[int, tuple[str, float]] = {}


async def get_auth_token(account_index: int) -> str:
    """계정 조회 엔드포인트용 인증 토큰. 만료 전까지 캐시 재사용."""
    now = time.time()
    cached = _auth_cache.get(account_index)
    if cached and cached[1] > now + 60:
        return cached[0]

    signer = _make_signer(account_index)
    try:
        auth, err = signer.create_auth_token_with_expiry(
            AUTH_TTL_SEC, api_key_index=LIGHTER_API_KEY_INDEX
        )
    finally:
        await signer.close()
    if err:
        raise RuntimeError(f"인증 토큰 생성 실패: {err}")
    _auth_cache[account_index] = (auth, now + AUTH_TTL_SEC)
    return auth


async def _authed_get(path: str, params: dict, account_index: int) -> dict:
    """인증이 필요한 조회 엔드포인트 호출. 실패 시 예외를 올린다.

    조회 실패를 "주문 없음"으로 오인하면 중복 주문으로 이어지므로 절대 삼키지 않는다.
    """
    auth = await get_auth_token(account_index)
    headers = {**HEADERS, "Authorization": auth}
    async with httpx.AsyncClient() as client:
        r = await client.get(
            f"{API_BASE}{path}",
            params={**params, "auth": auth},
            headers=headers,
            timeout=15,
        )
        r.raise_for_status()
        return r.json()


def _pick_by_client_index(orders: list[dict], client_order_index: int) -> dict | None:
    for o in orders:
        try:
            if int(o.get("client_order_index")) == client_order_index:
                return o
        except (TypeError, ValueError):
            continue
    return None


async def fetch_active_order(
    market_id: int, account_index: int, client_order_index: int
) -> dict | None:
    """호가창에 아직 살아있는 주문 조회. 없으면 None."""
    data = await _authed_get(
        "/accountActiveOrders",
        {"account_index": account_index, "market_id": market_id},
        account_index,
    )
    return _pick_by_client_index(data.get("orders", []), client_order_index)


async def fetch_order_record(
    market_id: int, account_index: int, client_order_index: int
) -> dict | None:
    """주문 최종 기록 조회 (활성 → 비활성 순). 체결량 확정에 사용."""
    order = await fetch_active_order(market_id, account_index, client_order_index)
    if order is not None:
        return order
    data = await _authed_get(
        "/accountInactiveOrders",
        {"account_index": account_index, "market_id": market_id, "limit": 50},
        account_index,
    )
    return _pick_by_client_index(data.get("orders", []), client_order_index)


async def cancel_order(
    market_id: int,
    order_index: int,
    account_index: int,
) -> bool:
    """지정 order_index 취소. 성공 여부 반환."""
    signer = _make_signer(account_index)
    tx_api = _make_tx_api()
    try:
        return await _cancel_order(signer, tx_api, market_id, order_index)
    finally:
        await _close_clients(signer, tx_api)


async def _cancel_order(signer, tx_api, market_id, order_index) -> bool:
    tx_type, tx_info, tx_hash, err = signer.sign_cancel_order(
        market_index=market_id,
        order_index=order_index,
        api_key_index=LIGHTER_API_KEY_INDEX,
    )
    if err:
        log.error("취소 서명 실패: %s", err)
        return False

    try:
        await tx_api.send_tx(tx_type=tx_type, tx_info=tx_info)
        log.info("주문 취소 완료: order_index=%d", order_index)
        return True
    except Exception as e:
        log.error("취소 전송 실패: %s", e)
        return False
