/* Run as a DevTools snippet in a dedicated test dashboard. No data is sent anywhere. */
(() => {
  const checkpoints = [0, 30, 60, 120, 240, 480];
  const ids = new WeakMap();
  const mediaSources = new WeakMap();
  let nextId = 0;
  const identity = (object) => {
    if (!object) return null;
    if (!ids.has(object)) ids.set(object, ++nextId);
    return ids.get(object);
  };
  const round = (value) => Math.round(value * 10) / 10;
  const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

  function find(root, selector) {
    if (!root) return null;
    const direct = root.querySelector(selector);
    if (direct) return direct;
    for (const child of root.querySelectorAll("*")) {
      const nested = find(child.shadowRoot, selector);
      if (nested) return nested;
    }
    return null;
  }

  function cameraPlayers(card) {
    return Array.from(card._streams.values(), ({card: native, holder}) => {
      const video = find(native?.shadowRoot || holder, "video");
      const mjpeg = find(native?.shadowRoot, "ha-mjpeg-player");
      return {native, player: video || find(mjpeg?.shadowRoot, "img")};
    });
  }

  function cameraSnapshot(card) {
    return cameraPlayers(card).map(({native, player}) => {
      const media = player instanceof HTMLVideoElement;
      const source = player?.srcObject || player?.currentSrc;
      if (source && mediaSources.get(player)?.value !== source) {
        mediaSources.set(player, {value:source, id:++nextId});
      }
      const quality = media && player.getVideoPlaybackQuality?.();
      return {
        card:identity(native), connected:Boolean(native?.isConnected),
        player:identity(player), source:source ? mediaSources.get(player).id : null,
        ready:media ? player.readyState : null, paused:media ? player.paused : null,
        decoded:quality?.totalVideoFrames ?? null, dropped:quality?.droppedVideoFrames ?? null,
      };
    });
  }

  function snapshot(card) {
    const holo = card._holo;
    const info = holo?.r.info;
    const targets = holo ? [
      holo.comp.renderTarget1, holo.comp.renderTarget2, holo.bloom.renderTargetBright,
      ...holo.bloom.renderTargetsHorizontal, ...holo.bloom.renderTargetsVertical,
    ] : [];
    const materials = new Set();
    holo?.s.traverse(({material}) => {
      if (Array.isArray(material)) material.forEach((item) => materials.add(item));
      else if (material) materials.add(material);
    });
    return {
      hidden:document.hidden, rafPending:Boolean(card._raf), renderer:identity(holo), page:card._page,
      heapBytes:performance.memory?.usedJSHeapSize ?? null,
      dashboardElements:card.shadowRoot.querySelectorAll("*").length,
      timerTotals:card._timerTotals?.size || 0, visibleTimers:card._timers?.length || 0,
      queuedPulses:card._activationBursts.length + (holo?.synapseQueue.length || 0),
      activePulseSources:holo?.synapseSources.size ?? null,
      shockPool:holo?.shockPool.length ?? null,
      gpu:holo ? {
        dpr:holo.r.getPixelRatio(), drawingBuffer:[holo.c.width, holo.c.height],
        geometries:info.memory.geometries, textures:info.memory.textures,
        sceneMaterials:materials.size, programs:info.programs.length, draws:info.render.calls,
        targets:targets.map(({width, height, samples}) => [width, height, samples]),
      } : null,
      cameras:cameraSnapshot(card),
    };
  }

  function distribution(buffer, count) {
    const sorted = buffer.slice(0, count).sort();
    const at = (p) => count ? round(sorted[Math.ceil(count * p) - 1]) : null;
    return {p50:at(.5), p95:at(.95), max:at(1)};
  }

  async function sample(card, ms = 8000) {
    if (!(ms > 0 && ms <= 10000)) throw Error("Use a sampling window of at most 10 seconds");
    const holo = card._holo;
    const intervals = new Float64Array(1024), costs = new Float64Array(1024);
    const mutations = {clock:0, badge:0, canvas:0};
    const calls = {draws:0, gradients:0, rendererResize:0, bloomResize:0};
    const badge = card._summary.querySelector("small");
    const observer = new MutationObserver(countMutations);
    function countMutations(records) {
      for (const {target} of records) {
        if (target === card._time) mutations.clock++;
        else if (target === badge) mutations.badge++;
        else mutations.canvas++;
      }
    }
    for (const node of [card._time, badge]) observer.observe(node, {childList:true});
    for (const node of [card._wires?.canvas, holo?.c]) {
      if (node) observer.observe(node, {attributes:true, attributeFilter:["width", "height"]});
    }
    const undo = [];
    function wrap(object, method, observed) {
      if (!object) return;
      const original = object[method];
      if (typeof original !== "function") return;
      const own = Object.hasOwn(object, method);
      object[method] = function (...args) { return observed(original, this, args); };
      undo.push(() => {
        if (own) object[method] = original;
        else delete object[method];
      });
    }
    const count = (key) => (fn, self, args) => {
      calls[key]++;
      return fn.apply(self, args);
    };
    let last = 0;
    const before = snapshot(card);
    try {
      wrap(card._wires, "createLinearGradient", count("gradients"));
      wrap(card._wires, "createRadialGradient", count("gradients"));
      wrap(holo?.r, "setSize", count("rendererResize"));
      wrap(holo?.bloom, "setSize", count("bloomResize"));
      wrap(holo, "render", (fn, self, args) => {
        const start = performance.now();
        const i = calls.draws++;
        if (i > 0 && i <= intervals.length) intervals[i - 1] = start - last;
        last = start;
        try { return fn.apply(self, args); }
        finally { if (i < costs.length) costs[i] = performance.now() - start; }
      });
      await sleep(ms);
    } finally {
      countMutations(observer.takeRecords());
      observer.disconnect();
      for (const restore of undo.reverse()) restore();
    }
    return {
      before, after:snapshot(card), calls, mutations,
      frameIntervalMs:distribution(intervals, Math.min(intervals.length, Math.max(0, calls.draws - 1))),
      renderSubmissionMs:distribution(costs, Math.min(costs.length, calls.draws)),
    };
  }

  function firstFrame(player, start) {
    if (!(player instanceof HTMLVideoElement) || !player.requestVideoFrameCallback) return null;
    const alreadyDecoded = player.readyState >= HTMLMediaElement.HAVE_CURRENT_DATA;
    return new Promise((resolve) => {
      const id = player.requestVideoFrameCallback(() => {
        clearTimeout(timeout);
        resolve({alreadyDecoded, nextFrameMs:round(performance.now() - start)});
      });
      const timeout = setTimeout(() => {
        player.cancelVideoFrameCallback(id);
        resolve({alreadyDecoded, nextFrameMs:null});
      }, 3000);
    });
  }

  async function waitFor(test, ms) {
    const deadline = performance.now() + ms;
    while (!test() && performance.now() < deadline) await sleep(25);
    return Boolean(test());
  }

  async function navigation(card) {
    const root = card.shadowRoot;
    const before = cameraSnapshot(card);
    const show = async (selector, ready) => {
      const button = root.querySelector(selector);
      if (!button) return null;
      const start = performance.now();
      button.click();
      if (!await waitFor(ready, 2000)) throw Error("Dashboard did not open the camera view");
      const openMs = round(performance.now() - start);
      const frames = await Promise.all(cameraPlayers(card).map(({player}) => firstFrame(player, start)));
      return {openMs, frames, cameras:cameraSnapshot(card)};
    };
    const vision = await show('.navs [data-page="cameras"]', () => card._page === "cameras" && !card._cameraDeck.inert);
    root.querySelector('.navs [data-page="home"]').click();
    if (!await waitFor(() => card._page === "home", 2000)) throw Error("Dashboard did not return home");
    const drawer = await show('.tiles [data-group="cameras"]', () => card._open === "cameras" && !card._cameraDeck.inert);
    if (drawer) root.querySelector("[data-close]").click();
    return {before, vision, drawer, after:cameraSnapshot(card)};
  }

  // Run separately from the unattended soak so the renderer survives the full duration first.
  async function contextRecovery(card) {
    const holo = card._holo;
    const extension = holo?.r.getContext().getExtension("WEBGL_lose_context");
    if (!extension) return {supported:false};
    const before = snapshot(card);
    const start = performance.now();
    extension.loseContext();
    const recovered = await waitFor(() => card._holo && card._holo !== holo && card._holo.r.info.render.calls > 0, 45000);
    return {supported:true, recovered, ms:round(performance.now() - start), before, after:snapshot(card)};
  }

  async function run(card, {minutes = checkpoints, sampleMs = 8000, signal, onCheckpoint} = {}) {
    if (minutes.length > checkpoints.length || minutes.some((value, i) =>
      !Number.isFinite(value) || value < 0 || value > 480 || (i && value <= minutes[i - 1]))) {
      throw Error("Use up to six increasing checkpoints within eight hours");
    }
    if (card?._page !== "home" || !card.isConnected || document.hidden) throw Error("Start on visible Overview");
    const started = performance.now();
    const entries = [];
    const visibility = {hidden:0, resumed:0};
    let contextLosses = 0;
    const onContextLoss = () => { contextLosses++; };
    const onVisibility = () => {
      const name = document.hidden ? "hidden" : "resumed";
      visibility[name]++;
      visibility[name + "RafPending"] = Boolean(card._raf);
    };
    document.addEventListener("visibilitychange", onVisibility);
    card.shadowRoot.addEventListener("webglcontextlost", onContextLoss, true);
    try {
      for (const minute of minutes) {
        await new Promise((resolve) => {
          if (signal?.aborted) { resolve(); return; }
          function done() {
            clearTimeout(timer);
            signal?.removeEventListener("abort", done);
            resolve();
          }
          const timer = setTimeout(done, Math.max(0, minute * 60000 - (performance.now() - started)));
          signal?.addEventListener("abort", done, {once:true});
        });
        if (signal?.aborted || !card.isConnected) break;
        const entry = {minute, actualMinute:round((performance.now() - started) / 60000), contextLosses, ...visibility};
        if (document.hidden || card._page !== "home") entry.skipped = snapshot(card);
        else {
          entry.sample = await sample(card, sampleMs);
          entry.navigation = await navigation(card);
        }
        entries.push(entry);
        onCheckpoint?.(entry);
      }
    } finally {
      document.removeEventListener("visibilitychange", onVisibility);
      card.shadowRoot.removeEventListener("webglcontextlost", onContextLoss, true);
    }
    return entries;
  }

  window.sentientDashboardSoak = {snapshot, sample, navigation, contextRecovery, run};
})();
