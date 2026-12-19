import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from telegram import InlineKeyboardMarkup
from lighter_bot import (
    cmd_dca,
    cb_dca_confirm,
    cb_dca_cancel,
    cb_close_yes,
    _execute_manual_dca,
)


@pytest.fixture
def mock_update():
    update = MagicMock()
    update.effective_chat.id = 123456789
    update.message = MagicMock()
    update.message.reply_text = AsyncMock()
    return update


@pytest.fixture
def mock_context():
    context = MagicMock()
    context.args = []
    context.bot = MagicMock()
    context.bot.send_message = AsyncMock()
    return context


@pytest.fixture
def mock_callback_update():
    update = MagicMock()
    update.effective_chat.id = 123456789
    query = MagicMock()
    query.answer = AsyncMock()
    query.edit_message_text = AsyncMock()
    query.data = "dca_confirm"
    query.message.message_id = 999
    update.callback_query = query
    return update


@pytest.mark.asyncio
async def test_cmd_dca_no_markets(mock_update, mock_context):
    with patch("lighter_bot.DCA_MARKETS", {}):
        await cmd_dca(mock_update, mock_context)
        mock_update.message.reply_text.assert_called_once()
        assert "⚠️ DCA 종목이 설정되지 않았어요" in mock_update.message.reply_text.call_args[0][0]


@pytest.mark.asyncio
async def test_cmd_dca_shows_confirmation_keyboard(mock_update, mock_context):
    with patch("lighter_bot.DCA_MARKETS", {"NVDAUSD": 20.0, "TSLAUSD": 30.0}):
        await cmd_dca(mock_update, mock_context)
        mock_update.message.reply_text.assert_called_once()
        args, kwargs = mock_update.message.reply_text.call_args
        msg = args[0]
        assert "DCA 수동 실행 확인" in msg
        assert "NVIDIA" in msg
        assert "Tesla" in msg
        assert "$50" in msg
        
        reply_markup = kwargs.get("reply_markup")
        assert isinstance(reply_markup, InlineKeyboardMarkup)
        buttons = [btn.callback_data for row in reply_markup.inline_keyboard for btn in row]
        assert "dca_confirm" in buttons
        assert "dca_cancel" in buttons


@pytest.mark.asyncio
async def test_cmd_dca_direct_confirm_arg(mock_update, mock_context):
    mock_context.args = ["confirm"]
    with patch("lighter_bot.DCA_MARKETS", {"NVDAUSD": 20.0}), \
         patch("lighter_bot._execute_manual_dca", new_callable=AsyncMock) as mock_exec:
        await cmd_dca(mock_update, mock_context)
        mock_exec.assert_called_once_with(
            123456789,
            mock_context.bot,
            start_msg="🚀 DCA 수동 즉시 실행 시작 (1종목)...",
        )


@pytest.mark.asyncio
async def test_cb_dca_confirm_owner(mock_callback_update, mock_context):
    with patch("lighter_bot._is_owner", return_value=True), \
         patch("lighter_bot.DCA_MARKETS", {"NVDAUSD": 20.0}), \
         patch("lighter_bot._execute_manual_dca", new_callable=AsyncMock) as mock_exec:
        await cb_dca_confirm(mock_callback_update, mock_context)
        mock_callback_update.callback_query.answer.assert_called_once()
        mock_callback_update.callback_query.edit_message_text.assert_called_once_with(
            "⏳ DCA 수동 실행 중 (1종목)..."
        )
        mock_exec.assert_called_once_with(123456789, mock_context.bot)


@pytest.mark.asyncio
async def test_cb_dca_confirm_non_owner(mock_callback_update, mock_context):
    with patch("lighter_bot._is_owner", return_value=False), \
         patch("lighter_bot._execute_manual_dca", new_callable=AsyncMock) as mock_exec:
        await cb_dca_confirm(mock_callback_update, mock_context)
        mock_callback_update.callback_query.answer.assert_called_once_with("권한 없음", show_alert=True)
        mock_exec.assert_not_called()


@pytest.mark.asyncio
async def test_cb_dca_cancel_owner(mock_callback_update, mock_context):
    with patch("lighter_bot._is_owner", return_value=True):
        await cb_dca_cancel(mock_callback_update, mock_context)
        mock_callback_update.callback_query.answer.assert_called_once()
        mock_callback_update.callback_query.edit_message_text.assert_called_once_with(
            "❌ <b>DCA 실행이 취소되었어요.</b>", parse_mode="HTML"
        )


@pytest.mark.asyncio
async def test_execute_manual_dca():
    bot = MagicMock()
    bot.send_message = AsyncMock()
    with patch("lighter_bot.DCA_MARKETS", {"NVDAUSD": 20.0}), \
         patch("lighter_bot.execute_dca", new_callable=AsyncMock, return_value={"mock": True}) as mock_dca, \
         patch("lighter_bot.format_dca_notification", return_value="✅ DCA 완료: NVDA"):
        await _execute_manual_dca(12345, bot, start_msg="시작")
        assert bot.send_message.call_count == 2
        mock_dca.assert_called_once_with("NVDAUSD", 20.0)


@pytest.mark.asyncio
async def test_execute_manual_dca_continues_on_timeout():
    from telegram.error import TimedOut
    bot = MagicMock()
    bot.send_message = AsyncMock(side_effect=TimedOut("Timed out"))
    with patch("lighter_bot.DCA_MARKETS", {"NVDAUSD": 20.0, "TSLAUSD": 30.0}), \
         patch("lighter_bot.execute_dca", new_callable=AsyncMock, return_value={"mock": True}) as mock_dca, \
         patch("lighter_bot.format_dca_notification", return_value="✅ DCA 완료"), \
         patch("asyncio.sleep", new_callable=AsyncMock):
        await _execute_manual_dca(12345, bot, start_msg="시작")
        assert mock_dca.call_count == 2


@pytest.mark.asyncio
async def test_send_safe_message_retry_success():
    from telegram.error import TimedOut
    from lighter_bot import _send_safe_message
    bot = MagicMock()
    bot.send_message = AsyncMock(side_effect=[TimedOut("Timed out"), None])
    with patch("asyncio.sleep", new_callable=AsyncMock):
        res = await _send_safe_message(bot, 12345, "테스트 메시지", retries=1, parse_mode="HTML")
    assert res is True
    assert bot.send_message.call_count == 2
    assert bot.send_message.call_args[1].get("parse_mode") == "HTML"


@pytest.mark.asyncio
async def test_send_safe_message_all_attempts_fail():
    from telegram.error import TimedOut
    from lighter_bot import _send_safe_message
    bot = MagicMock()
    bot.send_message = AsyncMock(side_effect=TimedOut("Timed out"))
    with patch("asyncio.sleep", new_callable=AsyncMock):
        res = await _send_safe_message(bot, 12345, "테스트 메시지", retries=1)
    assert res is False
    assert bot.send_message.call_count == 2


@pytest.mark.asyncio
async def test_on_error_handles_timeout_cleanly(caplog):
    import logging
    from telegram.error import TimedOut
    from lighter_bot import on_error
    context = MagicMock()
    context.error = TimedOut("Timed out")
    with caplog.at_level(logging.WARNING):
        await on_error(MagicMock(), context)
    assert "Telegram 통신 일시 지연/타임아웃" in caplog.text


@pytest.mark.asyncio
async def test_cb_dca_confirm_continues_when_edit_message_fails(mock_callback_update, mock_context):
    from telegram.error import TimedOut
    mock_callback_update.callback_query.edit_message_text.side_effect = TimedOut("Timed out")
    with patch("lighter_bot._is_owner", return_value=True), \
         patch("lighter_bot.DCA_MARKETS", {"NVDAUSD": 20.0}), \
         patch("lighter_bot._execute_manual_dca", new_callable=AsyncMock) as mock_exec:
        await cb_dca_confirm(mock_callback_update, mock_context)
        mock_exec.assert_called_once_with(123456789, mock_context.bot)


@pytest.mark.asyncio
async def test_cb_close_yes_happy_path(mock_callback_update, mock_context):
    mock_callback_update.callback_query.data = "close_yes:NVDAUSD"
    with patch("lighter_bot._is_owner", return_value=True), \
         patch("lighter_bot.close_position", new_callable=AsyncMock, return_value={"mock": True}) as mock_close, \
         patch("lighter_bot.format_close_notification", return_value="✅ NVDA 종료 완료"), \
         patch("lighter_bot._send_safe_message", new_callable=AsyncMock) as mock_safe_send:
        await cb_close_yes(mock_callback_update, mock_context)
        mock_close.assert_called_once_with("NVDAUSD")
        assert mock_callback_update.callback_query.edit_message_text.call_count == 2
        mock_safe_send.assert_not_called()


@pytest.mark.asyncio
async def test_cb_close_yes_continues_when_edit_message_fails(mock_callback_update, mock_context):
    from telegram.error import TimedOut
    mock_callback_update.callback_query.data = "close_yes:NVDAUSD"
    mock_callback_update.callback_query.edit_message_text.side_effect = TimedOut("Timed out")
    with patch("lighter_bot._is_owner", return_value=True), \
         patch("lighter_bot.close_position", new_callable=AsyncMock, return_value={"mock": True}) as mock_close, \
         patch("lighter_bot.format_close_notification", return_value="✅ NVDA 종료 완료"), \
         patch("lighter_bot._send_safe_message", new_callable=AsyncMock) as mock_safe_send:
        await cb_close_yes(mock_callback_update, mock_context)
        mock_close.assert_called_once_with("NVDAUSD")
        mock_safe_send.assert_called_once_with(
            mock_context.bot, chat_id=123456789, text="✅ NVDA 종료 완료"
        )


@pytest.mark.asyncio
async def test_cb_close_no_owner(mock_callback_update, mock_context):
    from lighter_bot import cb_close_no
    with patch("lighter_bot._is_owner", return_value=True):
        await cb_close_no(mock_callback_update, mock_context)
        mock_callback_update.callback_query.answer.assert_called_once()
        mock_callback_update.callback_query.edit_message_text.assert_called_once_with("취소됨")


@pytest.mark.asyncio
async def test_cb_close_no_non_owner(mock_callback_update, mock_context):
    from lighter_bot import cb_close_no
    with patch("lighter_bot._is_owner", return_value=False):
        await cb_close_no(mock_callback_update, mock_context)
        mock_callback_update.callback_query.answer.assert_called_once_with("권한 없음", show_alert=True)
        mock_callback_update.callback_query.edit_message_text.assert_not_called()





def test_owner_filter_and_is_owner_only_pass_configured_chat():
    import lighter_bot
    from telegram import Chat, Message, Update
    from telegram.ext import filters

    assert isinstance(lighter_bot.OWNER_FILTER, filters.Chat)
    with patch("lighter_bot.TELEGRAM_CHAT_ID", "123456"):
        for cid, expected in [(123456, True), (999, False)]:
            upd = MagicMock()
            upd.effective_chat.id = cid
            assert lighter_bot._is_owner(upd) is expected
        upd = MagicMock()
        upd.effective_chat = None
        assert lighter_bot._is_owner(upd) is False
    msg = lambda cid: Message(1, None, Chat(cid, "private"))
    assert lighter_bot.OWNER_FILTER.check_update(Update(1, message=msg(123456)))
    assert not lighter_bot.OWNER_FILTER.check_update(Update(2, message=msg(999)))


def test_register_jobs_allows_late_runs_instead_of_skipping():
    """11-05: 스케줄러가 늦게 깨도 DCA·모니터 잡을 건너뛰지 않도록 misfire_grace_time 을 넉넉히 준다."""
    from lighter_bot import register_jobs, JOB_MISFIRE_GRACE_SEC
    from lighter_bot import MONITOR_HOURS_AEST  # lighter_bot 이 실제로 쓰는 값(다른 시험이 config 를 다시 읽을 수 있음)
    jq = MagicMock()
    register_jobs(jq)
    calls = jq.run_daily.call_args_list
    assert len(calls) == 1 + len(MONITOR_HOURS_AEST)
    assert JOB_MISFIRE_GRACE_SEC >= 600
    for c in calls:
        assert c.kwargs["job_kwargs"] == {"misfire_grace_time": JOB_MISFIRE_GRACE_SEC, "coalesce": True}
    assert calls[0].kwargs["name"] == "dca_daily"


def test_register_jobs_real_scheduler_keeps_grace():
    """실제 PTB JobQueue 에 등록했을 때 APScheduler 잡에 grace 가 들어가는지(라이브러리 동작 확인)."""
    from telegram.ext import Application
    from lighter_bot import register_jobs, JOB_MISFIRE_GRACE_SEC
    app = Application.builder().token("123:abc").build()
    register_jobs(app.job_queue)
    jobs = [j for j in app.job_queue.scheduler.get_jobs() if j.name != "liq_guard"]  # guard 는 60초 주기라 grace 120초 별도
    assert jobs and all(j.misfire_grace_time == JOB_MISFIRE_GRACE_SEC and j.coalesce for j in jobs)


@pytest.mark.asyncio
async def test_cmd_guard_short_budget_splits(tmp_path, monkeypatch, mock_update, mock_context):
    import runtime_flags
    import config
    from lighter_bot import cmd_guard

    monkeypatch.setattr(runtime_flags, "FLAGS_PATH", str(tmp_path / "data" / "runtime_flags.json"))
    monkeypatch.setattr(config, "LIQ_GUARD_ALLOW_SHORT", False)
    monkeypatch.setattr(config, "LIQ_GUARD_BUDGET_USD", 100.0)
    monkeypatch.setattr(config, "LIQ_GUARD_MAX_SPLITS", 0)

    mock_context.args = ["short", "on"]
    await cmd_guard(mock_update, mock_context)
    assert runtime_flags.allow_short() is True
    assert "켜짐" in mock_update.message.reply_text.call_args[0][0]

    mock_context.args = ["short", "off"]
    await cmd_guard(mock_update, mock_context)
    assert runtime_flags.allow_short() is False
    assert "꺼짐" in mock_update.message.reply_text.call_args[0][0]

    mock_context.args = ["budget", "1000"]
    await cmd_guard(mock_update, mock_context)
    assert runtime_flags.guard_budget_usd() == pytest.approx(1000.0)
    assert "$1,000.00" in mock_update.message.reply_text.call_args[0][0]

    mock_context.args = ["budget", "-10"]
    await cmd_guard(mock_update, mock_context)
    assert runtime_flags.guard_budget_usd() == pytest.approx(1000.0)

    mock_context.args = ["splits", "5"]
    await cmd_guard(mock_update, mock_context)
    assert runtime_flags.guard_max_splits() == 5
    assert "5회" in mock_update.message.reply_text.call_args[0][0]

    mock_context.args = ["splits", "1.5"]
    await cmd_guard(mock_update, mock_context)
    assert runtime_flags.guard_max_splits() == 5

    mock_context.args = ["splits", "0"]
    await cmd_guard(mock_update, mock_context)
    assert runtime_flags.guard_max_splits() == 0
    assert "무제한" in mock_update.message.reply_text.call_args[0][0]


@pytest.mark.asyncio
async def test_cmd_guard_maxmargin_and_imf(tmp_path, monkeypatch, mock_update, mock_context):
    import runtime_flags
    import config
    from lighter_bot import cmd_guard, cmd_start

    monkeypatch.setattr(runtime_flags, "FLAGS_PATH", str(tmp_path / "data" / "runtime_flags.json"))
    monkeypatch.setattr(config, "LIQ_GUARD_MAX_MARGIN_USD", 0.0)
    monkeypatch.setattr(config, "LIQ_GUARD_BLOCK_IMF_SOURCE", "conservative")

    mock_context.args = ["maxmargin", "3000"]
    await cmd_guard(mock_update, mock_context)
    assert runtime_flags.guard_max_margin_usd() == pytest.approx(3000.0)
    assert "$3,000" in mock_update.message.reply_text.call_args[0][0]

    for bad in ("-10", "nan", "inf", "abc"):
        mock_context.args = ["maxmargin", bad]
        await cmd_guard(mock_update, mock_context)
        assert runtime_flags.guard_max_margin_usd() == pytest.approx(3000.0)

    mock_context.args = ["maxmargin", "0"]
    await cmd_guard(mock_update, mock_context)
    assert runtime_flags.guard_max_margin_usd() == 0.0
    assert "무제한" in mock_update.message.reply_text.call_args[0][0]

    mock_context.args = ["imf", "min"]
    await cmd_guard(mock_update, mock_context)
    assert runtime_flags.block_imf_source() == "min"
    assert "min" in mock_update.message.reply_text.call_args[0][0]

    mock_context.args = ["imf", "invalid"]
    await cmd_guard(mock_update, mock_context)
    assert runtime_flags.block_imf_source() == "min"
    assert "사용법:" in mock_update.message.reply_text.call_args[0][0]

    mock_context.args = ["imf", "conservative"]
    await cmd_guard(mock_update, mock_context)
    assert runtime_flags.block_imf_source() == "conservative"

    await cmd_start(mock_update, mock_context)
    help_text = mock_update.message.reply_text.call_args[0][0]
    assert "/guard maxmargin" in help_text
    assert "/guard imf" in help_text