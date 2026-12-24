// The Ask box: a question about a camera spot is answered by looking (issue #515); everything else goes to the agent.
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const { openPage } = require("./panel_harness.cjs");

const fixture = { answers: [], entities: {}, states: {} };

for (const admin of [true, false]) {
  test(`the Ask box ${admin ? "looks at a spot before asking the agent" : "goes straight to the agent for a non-administrator"}`, async () => {
    const browser = await chromium.launch();
    try {
      const { page } = await openPage(browser, fixture, admin);
      const got = await page.evaluate(async () => {
        const p = window.__panel, sent = [], said = [];
        p._agentId = "conversation.other"; p._cid = null;
        const real = p._$.bind(p), input = document.createElement("input"), reply = document.createElement("div");
        p._$ = (id) => (id === "ask" ? input : id === "reply" ? reply : real(id));
        p._hass.callWS = async (m) => {
          sent.push([m.type, m.text, m.agent_id, m.conversation_id]);
          if (m.type === "sentient/ask_spot") {
            if (m.text === "Is it broken?") throw new Error("Unknown command");
            return m.text.includes("driveway") ? { answer: "A dark <car>.", conversation_id: "c1" } : { answer: null, conversation_id: null };
          }
          return { conversation_id: "c1", response: { speech: { plain: { speech: "From the agent." } } } };
        };
        for (const text of ["Is there a car on the driveway?", "What colour is it?", "Is it broken?", "Turn on the lamp"]) {
          input.value = text; await p._ask(); said.push(reply.querySelector(".a").textContent);
        }
        return { sent, said };
      });
      const agent = (text, cid) => ["conversation/process", text, "conversation.other", cid], look = (text, cid) => ["sentient/ask_spot", text, "conversation.other", cid];
      const car = "Is there a car on the driveway?", colour = "What colour is it?", none = undefined;
      assert.deepEqual(got.said, [admin ? "A dark <car>." : "From the agent.", "From the agent.", "From the agent.", "From the agent."]);
      assert.deepEqual(got.sent, admin
        ? [look(car, none), look(colour, "c1"), agent(colour, "c1"), look("Is it broken?", "c1"), agent("Is it broken?", "c1"), agent("Turn on the lamp", "c1")]
        : [agent(car, none), agent(colour, "c1"), agent("Is it broken?", "c1"), agent("Turn on the lamp", "c1")]);
    } finally { await browser.close(); }
  });
}
