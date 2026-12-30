const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { openPage, settle } = require('./panel_harness.cjs');

let chromium;
try { ({ chromium } = require('playwright')); } catch (_) { chromium = null; }

test('Mind speed shows observed dispatches, coverage and input text without pretending to measure billing',
  { skip: !chromium && !process.env.CI && 'playwright is not installed' }, async () => {
  const fixture = JSON.parse(fs.readFileSync(path.join(__dirname, '../build/panel/all_on.json'), 'utf8'));
  const mind = Object.values(fixture.states).find((state) => state.attributes?.conversation_quality?.turns);
  assert.ok(mind, 'real HA fixture includes conversation quality');
  const q = mind.attributes.conversation_quality;
  q.turns = 45;
  q.speed = { instant_answers: 33, instant_ms: 50, ai_ms: 500, prompt_chars: 1111, tool_chars: 2222,
    dispatch: { turns: 40, total_turns: 45, without_ai_dispatch: 21, without_agent: 25,
      main_attempts: 20, backup_attempts: 4, native_attempts: 3, ai_task_attempts: 5,
      without_ms: 56, with_ms: 1400, input_samples: 18, input_possible: 21, complete_input_turns: 12,
      system_chars: 6000, chat_chars: 1200, schema_chars: 16000 } };
  const browser = await chromium.launch(process.env.SENTIENT_CHROMIUM_PATH ? { executablePath: process.env.SENTIENT_CHROMIUM_PATH,
    args: ['--no-sandbox'] } : {});
  try {
    const english = await openPage(browser, fixture, true);
    await english.page.evaluate(() => window.__panel._show('mind', true));
    await english.page.waitForFunction(() => {
      const text = window.__panel.shadowRoot.textContent;
      return text.includes('Observed dispatches: 40/45 turns measured · 21 without a non-native agent or AI task')
        && text.includes('Agent attempts: 20 main · 4 backup · 3 native Home Assistant included · 5 AI-task attempts (not API requests)')
        && text.includes('Typical completed turn: 56 ms without these AI dispatches · 1400 ms with them')
        && text.includes('HA input: 18/21 non-native attempts measured · 12 complete turns')
        && text.includes('6000 system text characters · 1200 chat text characters · about 16000 tool schema characters')
        && text.includes('not tokens or billing; excludes tool results and media') && !text.includes('33 answered instantly');
    });
    await english.page.close();
    assert.deepEqual(english.errors.filter(e => !e.includes('Failed to load resource')), []);

    const polish = await openPage(browser, fixture, true, 'pl');
    await polish.page.evaluate(() => window.__panel._show('mind', true));
    await polish.page.waitForFunction(() => {
      const text = window.__panel.shadowRoot.textContent;
      return text.includes('Zaobserwowane wywołania: zmierzono 40/45 tur · 21 bez agenta')
        && text.includes('Próby agentów: 20 główny · 4 zapasowy')
        && text.includes('Typowa pełna tura: 6000 znaków tekstu systemowego');
    });
    await polish.page.close();

    delete q.speed.dispatch;
    const legacy = await openPage(browser, fixture, true);
    await legacy.page.evaluate(() => window.__panel._show('mind', true));
    await legacy.page.waitForFunction(() => {
      const text = window.__panel.shadowRoot.textContent;
      return text.includes('Observed dispatches: 0/45 turns measured · — without')
        && text.includes('Sentient API only: 1111 prompt characters · about 2222 tool schema characters')
        && !text.includes('33 answered instantly') && !text.includes('Typical completed turn: 56 ms');
    });
    await legacy.page.close();
    mind.attributes.voice_timing_enabled = false;
    const disabled = await openPage(browser, fixture, true);
    await disabled.page.evaluate(() => window.__panel._show('mind', true));
    await settle(disabled.page);
    assert.equal(await disabled.page.evaluate(() => window.__panel.shadowRoot.textContent.includes('Observed dispatches:')), false);
    await disabled.page.close();
  } finally {
    await browser.close();
  }
});
