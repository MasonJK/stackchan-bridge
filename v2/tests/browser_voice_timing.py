"""Stage timings in mock mode. The fixture never opens a microphone or stores audio."""

from playwright.sync_api import expect

from v2.tests.browser_character import open_simulator, page, v2_server
from v2.tests.browser_turn import open_mock

_ = v2_server, page


def test_typed_text_does_not_create_a_timing_row(page):
    open_simulator(page)
    page.locator("#input").fill("타이핑만 했어요")
    page.locator("#input").press("Enter")
    page.wait_for_function("() => voiceFixture.utterances.length === 1")
    page.evaluate("() => voiceFixture.utterances[0].onstart()")
    expect(page.locator("#voice-timing-list")).to_contain_text("아직 말한 차례가 없어요")
    expect(page.locator("#voice-timing-list")).not_to_contain_text("타이핑만")


def test_mock_utterance_shows_stt_reply_speech_and_total(page):
    open_mock(page)
    page.locator("#voice-timing").evaluate("element => { element.open = true; }")
    page.locator("#stt-settings").evaluate("element => { element.open = true; }")
    expect(page.locator("#stt-model")).to_have_value("base")
    expect(page.locator("#stt-device")).to_have_value("cpu")
    expect(page.locator("#stt-compute")).to_have_value("int8")
    expect(page.locator("#stt-host")).to_have_value("127.0.0.1")
    expect(page.locator("#stt-language-fixed")).to_be_checked()
    expect(page.locator("#stt-vad")).to_be_checked()
    expect(page.locator("#stt-settings")).to_contain_text("3.4%")
    expect(page.locator("#stt-settings")).to_contain_text("재지 않았어요")

    storage = page.evaluate("() => ({local: Object.keys(localStorage), session: Object.keys(sessionStorage)})")
    page.locator("#voice-mock-start").click()
    page.locator("#voice-mock-final").click()
    page.wait_for_function("() => voiceFixture.utterances.length === 1")
    page.evaluate("() => voiceFixture.utterances[0].onstart()")
    row = page.locator("#voice-timing-list .timing-row")
    expect(row).to_have_count(1)
    expect(row).to_contain_text("말 끝 → 받아쓰기")
    expect(row).to_contain_text("/api/reply")
    expect(row).to_contain_text("답 수신 → 음성 시작")
    expect(row).to_contain_text("합계")
    expect(row).to_contain_text("0ms")
    numbers = page.evaluate(
        """() => {
          const item = document.querySelector('#voice-timing-list .timing-row');
          return {stt: Number(item.dataset.stt), reply: Number(item.dataset.reply),
                  output: Number(item.dataset.output), total: Number(item.dataset.total)};
        }"""
    )
    assert numbers["stt"] == 0
    assert numbers["reply"] >= 200
    assert numbers["output"] >= 0
    assert numbers["total"] >= numbers["reply"]

    page.locator("#voice-mock-start").click()
    page.locator("#voice-mock-final").click()
    page.wait_for_function("() => voiceFixture.utterances.length === 2")
    page.evaluate("() => voiceFixture.utterances[1].onstart()")
    expect(page.locator("#voice-timing-list .timing-row")).to_have_count(2)
    after = page.evaluate("() => ({local: Object.keys(localStorage), session: Object.keys(sessionStorage)})")
    assert after == storage


def test_timing_reducer_keeps_five_turns_without_audio(page):
    open_simulator(page)
    result = page.evaluate(
        """async () => {
          const {emptyTiming, reduceTiming, TIMING_KEEP} = await import('/assets/voice-timing.js?v=2.7-stt');
          let state = emptyTiming();
          for (let i = 0; i < 6; i += 1) {
            const base = i * 1000;
            state = reduceTiming(state, {type: 'listen', at: base});
            state = reduceTiming(state, {type: 'speech_end', at: base + 10});
            state = reduceTiming(state, {type: 'transcript', at: base + 40, text: '문장 ' + i});
            state = reduceTiming(state, {type: 'reply_start', at: base + 50});
            state = reduceTiming(state, {type: 'reply_end', at: base + 80});
            state = reduceTiming(state, {type: 'speech_start', at: base + 100});
          }
          const serialized = JSON.stringify(state);
          let failed = emptyTiming();
          failed = reduceTiming(failed, {type: 'listen', at: 0});
          failed = reduceTiming(failed, {type: 'transcript', at: 5, text: '실패'});
          failed = reduceTiming(failed, {type: 'reply_start', at: 6});
          failed = reduceTiming(failed, {type: 'reply_end', at: 20});
          failed = reduceTiming(failed, {type: 'fail', at: 21});
          return {
            keep: TIMING_KEEP, count: state.done.length, newest: state.done[0].preview,
            oldest: state.done.at(-1).preview, stt: state.done[0].sttMs, reply: state.done[0].replyMs,
            output: state.done[0].outputMs, total: state.done[0].totalMs,
            audio: serialized.includes('webm') || serialized.includes('audio'),
            failedReply: failed.done[0].replyMs,
            failedNote: failed.done[0].outputNote,
            failedTotal: failed.done[0].totalMs ?? null,
          };
        }"""
    )
    assert result["keep"] == 5
    assert result["count"] == 5
    assert result["stt"] == 30
    assert result["reply"] == 30
    assert result["output"] == 20
    assert result["total"] == 90
    assert result["newest"] == "문장 5"
    assert result["oldest"] == "문장 1"
    assert result["audio"] is False
    assert result["failedReply"] == 14
    assert result["failedNote"] == "음성 재생이 시작되지 않았어요"
    assert result["failedTotal"] is None
