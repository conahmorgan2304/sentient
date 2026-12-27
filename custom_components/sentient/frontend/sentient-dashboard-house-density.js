/* Adaptive house rendering policy. Keep the chosen density and back-off while the page is open, but
 * measure frame intervals separately for each view. A pure clock-driven policy makes recovery
 * testable without depending on a busy browser runner's real rendering speed. */
const SHARPEST = 1.5, SOFTEST = .85, SMOOTH = 21;
const CALM = 10_000, PATIENT = 1_800_000;

export function createHouseDensity(pixelRatio) {
  let sharp = SHARPEST, tried = null, resting = 0, smoothly = 0, wait = CALM;
  const sharper = () => Math.min(SHARPEST, pixelRatio());
  const density = () => Math.min(pixelRatio(), sharp);

  function probe() {
    let frameAt = 0, frames = 0, spent = 0;
    return {
      reset() { frames = spent = 0; },
      // True when the renderer should resize. Ignore pauses and the first few frames after a change.
      observe(now) {
        const took = now - frameAt;
        frameAt = now;
        if (now < resting || took <= 0 || took > 1000) return false;
        if (++frames <= 10) return false;
        spent += took;
        if (frames < 50) return false;
        const each = spent / (frames - 10), was = tried;
        smoothly = each > SMOOTH ? 0 : smoothly + spent;
        frames = spent = 0;
        tried = null;
        if (was?.up && each > SMOOTH) { sharp = was.sharp; wait = Math.min(PATIENT, wait * 3); smoothly = 0; }
        else if (was && !was.up && each > was.each * .93) { sharp = was.sharp; resting = now + wait; wait = Math.min(PATIENT, wait * 3); }
        else if (each > SMOOTH && density() > SOFTEST) { tried = {each, sharp}; sharp = Math.max(SOFTEST, density() * .8); }
        else if (density() < sharper() && smoothly >= wait) { tried = {each, sharp, up:true}; sharp = Math.min(sharper(), density() / .8); smoothly = 0; }
        else { if (density() >= sharper() && smoothly >= PATIENT / 3) wait = CALM; return false; }
        return true;
      },
    };
  }
  return {density, probe};
}
