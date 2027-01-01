/* The layout editor's live 3D view: the floor being drawn, built the same way the house view builds it, beside the plan. */
import {T} from "./vendor/three-r170.js";
import {buildFloor, NO_PICTURE} from "./sentient-dashboard-house-model.js";
import {houseOf, squeeze} from "./sentient-dashboard-house-plan.js";

export function preview(canvas, hass, stock) {
  const uni = {uLook:{value:1}, uRes:{value:new T.Vector2()}, uPx:{value:1}, uT:{value:0}, uRain:{value:0}, uM:{value:40}, uOut:{value:1}, uLow:{value:new T.Vector2(-3, .1)}, uPic:{value:NO_PICTURE}};
  const gl = new T.WebGLRenderer({canvas, antialias:true, alpha:true, premultipliedAlpha:true});
  gl.setClearColor(0, 0);
  const scene = new T.Scene(), cam = new T.PerspectiveCamera(20, 1, 100, 12000);
  let floor = null, points = [], turn = .35, last = "";
  const free = () => {
    if (!floor) return;
    scene.remove(floor.group);
    floor.group.traverse((o) => { o.geometry?.dispose(); o.material?.dispose(); });
    floor = null;
  };
  function paint() {
    const W = canvas.clientWidth, V = canvas.clientHeight;
    if (!floor || !W || !V) return;
    const ratio = Math.min(2, window.devicePixelRatio || 1), tilt = .9, D = V / 2 / Math.tan(Math.PI / 18);
    gl.setPixelRatio(ratio); gl.setSize(W, V, false);
    uni.uPx.value = ratio; uni.uRes.value.set(W, V);
    cam.aspect = W / V; cam.position.set(0, 0, D); cam.near = D * .3; cam.far = D * 2.4; cam.updateProjectionMatrix();
    /* as big as it goes: measured flat, then the few per cent that nearness adds are left as a margin */
    const ct = Math.cos(tilt), st = Math.sin(tilt), c = Math.cos(turn), n = Math.sin(turn);
    const flat = points.map(([x, y, z]) => { const X = x * c + z * n, Z = z * c - x * n; return [X, y * ct - Z * st]; });
    const xs = flat.map((p) => p[0]), ys = flat.map((p) => p[1]), wide = Math.max(...xs) - Math.min(...xs), high = Math.max(...ys) - Math.min(...ys);
    const s = Math.min(W / wide, V / high) * .86;
    uni.uM.value = s;
    floor.group.scale.setScalar(s);
    floor.group.rotation.set(tilt, turn, 0);
    floor.group.position.set(-(Math.max(...xs) + Math.min(...xs)) / 2 * s, -(Math.max(...ys) + Math.min(...ys)) / 2 * s, 0);
    gl.render(scene, cam);
  }
  return {
    /* the plan as it stands now; nothing is built again unless it or the floor has changed */
    show(plan, f) {
      const key = `${f}|${JSON.stringify(plan)}`;
      if (key === last) return paint();
      last = key;
      free();
      try {
        const home = squeeze(houseOf(hass, stock, JSON.parse(JSON.stringify(plan))));
        floor = buildFloor(home, f, uni);
        for (let i = 0; i < floor.count; i++) floor.bake(i);
        floor.done();
        floor.u.uDim.value = 1; floor.u.uFade.value = .45;
        floor.group.rotation.order = "XYZ";
        const inside = floor.rooms.filter((room) => !room.out).map((room) => room.r), shown = inside.length ? inside : floor.rooms.map((room) => room.r);
        points = shown.flatMap(([a, b, c, d]) => [0, 1.1].flatMap((y) => [[a, y, b], [c, y, b], [a, y, d], [c, y, d]]));
        scene.add(floor.group);
        paint();
      } catch (error) {   // a layout half way through being drawn may not build: the plan beside it is still right
        free(); gl.clear();
        console.warn("Sentient layout preview", error);
      }
    },
    turn(by) { turn += by; paint(); },
    close() { free(); gl.dispose(); gl.forceContextLoss(); },
  };
}
