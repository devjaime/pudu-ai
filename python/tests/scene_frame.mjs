// Shared by the scene tests: an independent re-implementation of the camera, used to check that fitCamera frames a scene.
import assert from "node:assert/strict";

// Independent re-implementation of the three.js camera used by SpecScene3D (position orbits the target, lookAt target,
// vertical fov, spec z mirrored into world z) so the framing contract is checked without trusting the fitting code.
function projectWith(camera, fov, width, height) {
  const [cx, cy, cz] = camera.center;
  const target = [cx, cy, -cz];
  const cosP = Math.cos(camera.pitch);
  const dir = [Math.sin(camera.yaw) * cosP, Math.sin(camera.pitch), Math.cos(camera.yaw) * cosP];
  const position = target.map((value, i) => value + dir[i] * camera.distance);
  const forward = dir.map((value) => -value);
  const rightRaw = [-forward[2], 0, forward[0]];
  const rightLen = Math.hypot(...rightRaw);
  const right = rightRaw.map((value) => value / rightLen);
  const up = [
    right[1] * forward[2] - right[2] * forward[1],
    right[2] * forward[0] - right[0] * forward[2],
    right[0] * forward[1] - right[1] * forward[0],
  ];
  const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
  const tanV = Math.tan((fov * Math.PI) / 360);
  const tanH = tanV * (width / height);
  return (point) => {
    const rel = point.map((value, i) => value - position[i]);
    const depth = dot(rel, forward);
    return { depth, x: (dot(rel, right) / (depth * tanH) * 0.5 + 0.5) * width, y: (-dot(rel, up) / (depth * tanV) * 0.5 + 0.5) * height };
  };
}

const FRAME_VIEWPORTS = [
  { name: "1920x1080", width: 1534, height: 462, charPx: 8.4, linePx: 20 },
  { name: "1366x768", width: 1244, height: 328, charPx: 8.4, linePx: 20 },
  { name: "390x844", width: 345, height: 361, charPx: 5.9, linePx: 14 },
];

export function assertScenesFramed(model, specs) {
  const fov = 30;
  for (const viewport of FRAME_VIEWPORTS) {
    for (const [kind, list] of Object.entries(specs)) {
      for (const [step, spec] of list.entries()) {
        const where = `${kind}:${step}@${viewport.name}`;
        const camera = model.fitCamera(spec, { ...viewport, fov });
        assert.ok(Number.isFinite(camera.distance) && camera.distance > 0, `${where} distance`);
        assert.equal(camera.center.length, 3);
        const project = projectWith(camera, fov, viewport.width, viewport.height);
        let [minX, maxX, minY, maxY] = [Infinity, -Infinity, Infinity, -Infinity];
        const take = (x, y) => { minX = Math.min(minX, x); maxX = Math.max(maxX, x); minY = Math.min(minY, y); maxY = Math.max(maxY, y); };
        for (const box of spec.boxes) {
          if (box.opacity <= 0.05) continue;
          for (const dx of [-1, 1]) for (const dy of [-1, 1]) for (const dz of [-1, 1]) {
            const point = project([box.x + (dx * box.w) / 2, box.y + (dy * box.h) / 2, -(box.z + (dz * box.d) / 2)]);
            assert.ok(point.depth > 0.1, `${where}:${box.id} in front of the camera`);
            take(point.x, point.y);
          }
          if (box.label) {
            const anchor = model.labelAnchor(box);
            const point = project([anchor.point[0], anchor.point[1], -anchor.point[2]]);
            const textWidth = box.label.length * viewport.charPx;
            const [left, right] = anchor.align === "end" ? [point.x - textWidth, point.x]
              : anchor.align === "start" ? [point.x + 6, point.x + 6 + textWidth] : [point.x - textWidth / 2, point.x + textWidth / 2];
            take(left, point.y - 6 - viewport.linePx);
            take(right, point.y - 6);
          }
        }
        assert.ok(minX >= 8 && maxX <= viewport.width - 8, `${where} horizontal ${minX.toFixed(0)}..${maxX.toFixed(0)} of ${viewport.width}`);
        assert.ok(minY >= 8 && maxY <= viewport.height - 8, `${where} vertical ${minY.toFixed(0)}..${maxY.toFixed(0)} of ${viewport.height}`);
        const fillX = (maxX - minX) / viewport.width;
        const fillY = (maxY - minY) / viewport.height;
        assert.ok(Math.max(fillX, fillY) >= 0.6, `${where} is not zoomed out needlessly (fill ${fillX.toFixed(2)}/${fillY.toFixed(2)})`);
      }
    }
  }
}
