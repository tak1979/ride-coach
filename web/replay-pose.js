// The rider and bike of the chase view: pose values -> joints -> cross-section rings -> mesh vertices.
// Coordinates: x forward, y left, z up [m], origin midway between the two contact patches.
// The mesh data (faces, colours, which ring each vertex sits on) comes from replay-model.json.
(() => {
  "use strict";
  const RAD = Math.PI / 180;

  // ---- vectors and 3x3 matrices; a matrix is [column0, column1, column2]
  const add = (a, b) => [a[0] + b[0], a[1] + b[1], a[2] + b[2]];
  const sub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
  const mul = (a, k) => [a[0] * k, a[1] * k, a[2] * k];
  const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
  const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
  const norm = (a) => Math.hypot(a[0], a[1], a[2]);
  const unit = (a) => mul(a, 1 / Math.max(norm(a), 1e-9));
  const mv = (A, v) => [0, 1, 2].map((i) => A[0][i] * v[0] + A[1][i] * v[1] + A[2][i] * v[2]);
  const mm = (A, B) => B.map((c) => mv(A, c));
  const tm = (A, B) => B.map((c) => [dot(A[0], c), dot(A[1], c), dot(A[2], c)]); // transpose(A) B

  // degrees. roll + = lean left, pitch + = fall forward, yaw + = turn left
  function rot(roll, pitch, yaw) {
    const r = -roll * RAD, p = pitch * RAD, y = yaw * RAD;
    const cr = Math.cos(r), sr = Math.sin(r), cp = Math.cos(p), sp = Math.sin(p), cy = Math.cos(y), sy = Math.sin(y);
    const Rz = [[cy, sy, 0], [-sy, cy, 0], [0, 0, 1]];
    const Ry = [[cp, 0, -sp], [0, 1, 0], [sp, 0, cp]];
    const Rx = [[1, 0, 0], [0, cr, sr], [0, -sr, cr]];
    return mm(mm(Rz, Ry), Rx);
  }

  // rotation matrix <-> rotation vector (the angles between body parts stay well below 180 degrees)
  function toVector(R) {
    const s = [R[1][2] - R[2][1], R[2][0] - R[0][2], R[0][1] - R[1][0]];
    const angle = Math.acos(Math.max(-1, Math.min(1, (R[0][0] + R[1][1] + R[2][2] - 1) / 2)));
    return mul(s, angle < 1e-6 ? 0.5 : angle / (2 * Math.sin(angle)));
  }

  function toMatrix(v) {
    const angle = norm(v);
    if (angle < 1e-12) return [[1, 0, 0], [0, 1, 0], [0, 0, 1]];
    const k = mul(v, 1 / angle), c = Math.cos(angle), s = Math.sin(angle);
    return [0, 1, 2].map((j) => {
      const e = [0, 0, 0];
      e[j] = 1;
      return add(add(mul(e, c), mul(cross(k, e), s)), mul(k, k[j] * (1 - c)));
    });
  }

  // z along the bone, y as close to `side` as possible
  function frameOf(d, side) {
    const z = unit(d), y = unit(sub(side, mul(z, dot(side, z))));
    return [cross(y, z), y, z];
  }

  // two bones from a towards c, the middle joint bent towards `pole`
  function ik(a, c, l1, l2, pole) {
    const d = sub(c, a);
    let L = norm(d);
    const miss = Math.max(0, L - (l1 + l2) * 0.999);
    const u = mul(d, 1 / L);
    L = Math.min(L, (l1 + l2) * 0.999);
    const k = (l1 * l1 - l2 * l2 + L * L) / (2 * L);
    const b = unit(sub(pole, mul(u, dot(pole, u))));
    return [add(add(a, mul(u, k)), mul(b, Math.sqrt(Math.max(l1 * l1 - k * k, 0)))), add(a, mul(u, L)), miss];
  }

  function bones(body, q, phiDeg) {
    const len = body.bones, hip0 = body.hip0, grip = body.grip, ankle = body.ankle;
    const Rp = rot(q.pelvis_roll, 4 + 0.65 * q.torso_pitch, q.pelvis_yaw);
    const Rt = rot(q.torso_roll, q.torso_pitch, q.torso_yaw);
    const Rh = rot(-q.head_level * phiDeg, q.head_pitch, q.head_yaw);
    const J = {}, R = { pelvis: Rp };
    J.pelvis = add(hip0, [q.pelvis_fwd, q.pelvis_in, q.pelvis_up]);
    const rel = toVector(tm(Rp, Rt));
    let prev = "pelvis";
    for (const [name, f] of [["spine1", 0.35], ["spine2", 0.75], ["chest", 1.0]]) { // bend the back a little at each bone
      J[name] = add(J[prev], mul(R[prev][2], len[prev]));
      R[name] = mm(Rp, toMatrix(mul(rel, f)));
      prev = name;
    }
    J.neck = add(J.chest, mul(R.chest[2], len.chest));
    R.neck = mm(Rt, toMatrix(mul(toVector(tm(Rt, Rh)), 0.25)));
    R.head = Rh;
    J.head = add(J.neck, mul(R.neck[2], len.neck));
    let miss = 0;
    for (const [sd, s] of [["l", 1], ["r", -1]]) {
      const m = (v) => [v[0], v[1] * s, v[2]];
      J["shoulder_" + sd] = add(J.neck, mv(R.chest, [0, s * body.shoulder_half, -0.035]));
      const e = q["elbow_" + sd] * RAD;
      let m1, m2;
      [J["elbow_" + sd], J["wrist_" + sd], m1] = ik(J["shoulder_" + sd], add(m(grip), [-0.05, 0, 0.02]), len.upper_arm, len.forearm,
        [-0.25, s * Math.sin(e), -Math.cos(e)]);
      J["grip_" + sd] = m(grip);
      J["hip_" + sd] = add(J.pelvis, mv(Rp, [0, s * body.hip_half, 0]));
      const k = q["knee_" + sd] * RAD;
      [J["knee_" + sd], J["ankle_" + sd], m2] = ik(J["hip_" + sd], m(ankle), len.thigh, len.shin, [Math.cos(k), s * Math.sin(k), 0.25]);
      const out = 0.35 * k;
      J["toe_" + sd] = add(J["ankle_" + sd], [0.19 * Math.cos(out), s * 0.19 * Math.sin(out), -0.07]);
      miss = Math.max(miss, m1, m2);
    }
    return { J, R, miss };
  }

  // Cross-section rings of the whole rider, in the order replay-model.json numbers them.
  // Each ring is 9 numbers: centre, then the two half axes. A vertex is centre + cos(a) axis1 + sin(a) axis2.
  function riderRings(body, detail, q, phiDeg, out) {
    const { J, R, miss } = bones(body, q, phiDeg);
    const gh = detail === "ghost";
    // the ghost has fewer corners per ring; widen the rings so the outline stays the same size
    const ext = (n) => {
      let c = 0, s = 0;
      for (let j = 0; j < n; j++) {
        const a = ((j + 0.5) * 2 * Math.PI) / n;
        c = Math.max(c, Math.abs(Math.cos(a)));
        s = Math.max(s, Math.abs(Math.sin(a)));
      }
      return (c + s) / 2;
    };
    const [kTorso, kHelm, kArm, kTube] = gh ? [ext(12) / ext(8), ext(16) / ext(12), (0.955 * ext(6)) / ext(4), (0.955 * ext(6)) / ext(4)] : [1, 1, 1, 1];
    const kBoot = gh ? ext(8) / ext(4) : 1;

    let n = 0;
    const push = (p, a1, a2, rx, ry) => {
      for (let i = 0; i < 3; i++) {
        out[n + i] = p[i];
        out[n + 3 + i] = a1[i] * rx;
        out[n + 6 + i] = a2[i] * ry;
      }
      n += 9;
    };
    const ring = (p, F, rx, ry) => push(p, F[0], F[1], rx, ry);
    const tube = (a, b, r, r2 = r) => {
      const d = sub(b, a);
      const F = frameOf(d, Math.abs(unit(d)[1]) < 0.9 ? [0, 1, 0] : [1, 0, 0]);
      ring(a, F, r, r);
      ring(b, F, r2, r2);
    };
    // a thin line on the body surface (lettering, piping); not on the ghost
    const line = (pts, r) => {
      if (!gh) for (let i = 0; i + 1 < pts.length; i++) tube(pts[i], pts[i + 1], r);
    };
    const limb = (a, b, c, side, sec1, sec2, k = 1) => {
      const F1 = frameOf(sub(b, a), side), F2 = frameOf(sub(c, b), side);
      const Fm = frameOf(add(unit(sub(b, a)), unit(sub(c, b))), side);
      for (const [f, r] of sec1) ring(add(a, mul(sub(b, a), f)), F1, r * k, r * k);
      const rm = sec1[sec1.length - 1][1] * 1.02 * k;
      ring(b, Fm, rm, rm);
      for (const [f, r] of sec2) ring(add(b, mul(sub(c, b), f)), F2, r * k, r * k);
    };

    const P = J.pelvis, X = R.pelvis;
    const secs = [[sub(P, mul(X[2], 0.1)), X, 0.095, 0.125], [P, X, 0.125, 0.17], [J.spine1, R.spine1, 0.11, 0.15],
      [J.spine2, R.spine2, 0.115, 0.158], [J.chest, R.chest, 0.13, 0.18], [add(J.chest, mul(R.chest[2], 0.1)), R.chest, 0.125, 0.195],
      [J.neck, R.chest, 0.08, 0.12], [add(J.neck, mul(R.neck[2], 0.05)), R.neck, 0.055, 0.058]];
    for (const [p, F, a, b] of secs) ring(p, F, a * kTorso, b * kTorso);
    const onBack = (k, y) => {
      const [p, F, a, b] = secs[k];
      return add(p, mv(F, [-a * Math.sqrt(Math.max(1 - (y / b) ** 2, 0)) - 0.002, y, 0]));
    };
    for (const s of [1, -1]) {
      line([2, 3, 4, 5].map((k) => onBack(k, s * 0.062)), 0.009);
      line([onBack(4, s * 0.085), onBack(5, s * 0.125)], 0.006);
    }

    // helmet
    const H = add(J.head, mul(R.head[2], 0.1)), Rh = R.head;
    for (const [z, r] of [[-0.13, 0.078], [-0.095, 0.108], [-0.05, 0.126], [0, 0.131], [0.045, 0.122], [0.085, 0.095], [0.112, 0.055]]) {
      ring(add(H, mv(Rh, [0.01, 0, z])), Rh, r * 1.1 * kHelm, r * kHelm);
    }
    const chin = add(H, mv(Rh, [0.12, 0, -0.07]));
    const kChin = gh ? ext(6) / ext(4) : 1;
    for (const y of [-0.06, 0.06]) push(add(chin, mul(Rh[1], y)), Rh[2], Rh[0], 0.035 * kChin, 0.04 * kChin);

    for (const [sd, s] of [["l", 1], ["r", -1]]) {
      const side = [0.001, s + 0.001, 0.001];
      const sh = J["shoulder_" + sd], el = J["elbow_" + sd], wr = J["wrist_" + sd], g = J["grip_" + sd];
      limb(sh, el, wr, [1, 0, 0.2], [[-0.1, 0.045], [0.05, 0.068], [0.5, 0.058], [0.9, 0.05]], [[0.15, 0.05], [0.5, 0.047], [1, 0.034]], kArm);
      const fa = unit(sub(wr, el)), o0 = [0, s * 0.8, 0.6];
      const outward = unit(sub(o0, mul(fa, dot(o0, fa))));
      const Fw = frameOf(sub(g, wr), [0, 1, 0]); // cuff to grip in one piece
      for (const [p, r] of [[sub(wr, mul(fa, 0.045)), 0.043], [sub(wr, mul(fa, 0.01)), 0.04], [g, 0.036]]) ring(p, Fw, r * kTube, r * kTube);
      tube(sub(g, [0, 0.045, 0]), add(g, [0, 0.045, 0]), 0.04 * kTube);
      tube(add(g, [0.012, -0.036, 0.02]), add(g, [0.012, 0.036, 0.02]), 0.03 * kTube);
      const fore = sub(wr, el);
      line([add(add(el, mul(fore, 0.35)), mul(outward, 0.047)), add(add(el, mul(fore, 0.75)), mul(outward, 0.042))], 0.009);

      const hip = J["hip_" + sd], kn = J["knee_" + sd], an = J["ankle_" + sd];
      limb(hip, kn, an, side, [[-0.05, 0.085], [0.12, 0.095], [0.5, 0.08], [0.9, 0.062]], [[0.12, 0.066], [0.4, 0.062], [0.62, 0.056]]);
      const th = unit(sub(kn, hip)), d = unit(sub(an, kn));
      const o = unit(sub(side, mul(th, dot(side, th))));
      const nk = unit(sub(th, d)); // knee protector on the outside of the bend
      tube(sub(add(kn, mul(nk, 0.045)), mul(d, 0.02)), add(add(kn, mul(nk, 0.055)), mul(d, 0.09)), 0.04 * kBoot, 0.03 * kBoot);
      const a = add(kn, mul(sub(an, kn), 0.55));
      tube(a, add(an, mul(d, 0.02)), 0.062 * kBoot, 0.052 * kBoot);
      if (!gh) tube(sub(a, mul(d, 0.012)), a, 0.064);
      tube(add(an, [-0.05, 0, -0.06]), J["toe_" + sd], 0.045 * 1.2, 0.036 * 1.2);
      line([0.3, 0.55, 0.8].map((f, i) => add(add(hip, mul(sub(kn, hip), f)), mul(o, [0.09, 0.081, 0.07][i]))), 0.01);
      const b0 = [-1, 0, 0.1];
      const rear = unit(sub(b0, mul(th, dot(b0, th))));
      line([add(P, mv(X, [-0.112, s * 0.085, 0.03])), add(P, mv(X, [-0.1, s * 0.09, -0.055])),
        add(add(add(hip, mul(th, 0.1)), mul(rear, 0.094)), mul(o, 0.03))], 0.007);
    }
    return { count: n / 9, miss };
  }

  const decode = (s) => Uint8Array.from(atob(s), (c) => c.charCodeAt(0));

  // One level of detail ("self" or "ghost") of bike + rider as a single mesh.
  function makeModel(model, detail) {
    const L = model.levels[detail];
    const view = (s, T) => new T(decode(s).buffer);
    const bikeVerts = view(L.bike.verts, Int16Array), bikeFaces = view(L.bike.faces, Uint16Array), weight = decode(L.bike.weight);
    const riderFaces = view(L.rider.faces, Uint16Array), ring = view(L.rider.ring, Uint16Array), angle = decode(L.rider.angle);
    const nBike = bikeVerts.length / 3, nRider = ring.length, nRings = L.rider.ring_m.length;
    const cos = new Float64Array(nRider), sin = new Float64Array(nRider);
    for (let i = 0; i < nRider; i++) {
      if (angle[i] === 255) continue; // the centre of an end cap
      const a = ((angle[i] + 0.5) * 2 * Math.PI) / L.rider.ring_m[ring[i]];
      cos[i] = Math.cos(a);
      sin[i] = Math.sin(a);
    }
    const faces = new Uint16Array(bikeFaces.length + riderFaces.length);
    faces.set(bikeFaces);
    for (let i = 0; i < riderFaces.length; i++) faces[bikeFaces.length + i] = riderFaces[i] + nBike;
    const bikeColor = decode(L.bike.color), riderColor = decode(L.rider.color);
    const colors = new Uint8Array(bikeColor.length + riderColor.length); // one RGB per face
    colors.set(bikeColor);
    colors.set(riderColor, bikeColor.length);
    const bikePart = decode(L.bike.part), riderPart = decode(L.rider.part);
    const parts = new Uint8Array(bikePart.length + riderPart.length); // per face, an index into model.parts
    parts.set(bikePart);
    parts.set(riderPart, bikePart.length);
    const rings = new Float64Array(nRings * 9);
    const extra = L.bike.liner; // parts drawn only in the helmet view (self only)
    const liner = extra ? view(extra.verts, Int16Array) : new Int16Array(0);
    const nBase = nBike + nRider;

    // lean, turn and place one point of the bike frame (x forward, y left, z up)
    function placer(phiDeg, x, y, yaw, out) {
      const cr = Math.cos(phiDeg * RAD), sr = -Math.sin(phiDeg * RAD);
      const cy = Math.cos(yaw), sy = Math.sin(yaw);
      const lift = model.crown * (1 - cr); // the tyre is round: the leaning bike rides a little higher
      return (i, px, py, pz) => {
        const ly = cr * py - sr * pz, lz = sr * py + cr * pz;
        out[3 * i] = cy * px - sy * ly + x;
        out[3 * i + 1] = sy * px + cy * ly + y;
        out[3 * i + 2] = lz + lift;
      };
    }

    // Writes nVerts * 3 numbers into `out`. phiDeg: bank (left +), pitchDeg: nose-down +, x, y, yaw [rad]: place on the course.
    function vertices(q, phiDeg, pitchDeg, x, y, yaw, out) {
      const { count, miss } = riderRings(model.body, detail, q, phiDeg, rings);
      if (count !== nRings) throw new Error("model and pose code do not match: " + count + " rings, expected " + nRings);
      const cp = Math.cos(pitchDeg * RAD), sp = Math.sin(pitchDeg * RAD);
      const put = placer(phiDeg, x, y, yaw, out);
      for (let i = 0; i < nBike; i++) {
        // wheels stay on the road; the rest pitches with the suspension by its weight
        const px = bikeVerts[3 * i] / 1000, py = bikeVerts[3 * i + 1] / 1000, pz = bikeVerts[3 * i + 2] / 1000, w = weight[i] / 255;
        put(i, px + (cp * px + sp * pz - px) * w, py, pz + (-sp * px + cp * pz - pz) * w);
      }
      for (let i = 0; i < nRider; i++) {
        const o = 9 * ring[i];
        const px = rings[o] + cos[i] * rings[o + 3] + (angle[i] === 255 ? 0 : sin[i] * rings[o + 6]);
        const py = rings[o + 1] + cos[i] * rings[o + 4] + sin[i] * rings[o + 7];
        const pz = rings[o + 2] + cos[i] * rings[o + 5] + sin[i] * rings[o + 8];
        put(nBike + i, cp * px + sp * pz, py, -sp * px + cp * pz);
      }
      if (out.length > 3 * nBase) { // the buffer of the helmet view has room for the liner
        for (let i = 0; i < liner.length / 3; i++) {
          const px = liner[3 * i] / 1000, py = liner[3 * i + 1] / 1000, pz = liner[3 * i + 2] / 1000;
          put(nBase + i, cp * px + sp * pz, py, -sp * px + cp * pz);
        }
      }
      return { miss };
    }

    // Where the camera of the helmet view is: `mount` [forward, left, up] from the middle of the rider's head.
    function eye(q, phiDeg, pitchDeg, x, y, yaw, mount) {
      const { J, R } = bones(model.body, q, phiDeg);
      const h = R.head; // its three axes: forward, left, up
      const p = [0, 1, 2].map((k) => J.head[k] + h[2][k] * 0.1 + h[0][k] * mount[0] + h[1][k] * mount[1] + h[2][k] * mount[2]);
      const cp = Math.cos(pitchDeg * RAD), sp = Math.sin(pitchDeg * RAD), out = [0, 0, 0];
      placer(phiDeg, x, y, yaw, out)(0, cp * p[0] + sp * p[2], p[1], -sp * p[0] + cp * p[2]);
      return out;
    }

    // The helmet view: the bike, the liner beside the tank, and of the rider only the arms (not the own head, body, legs).
    function helmetView() {
      const tri = [], col = [];
      const add = (f) => { tri.push(faces[3 * f], faces[3 * f + 1], faces[3 * f + 2]); col.push(colors[3 * f], colors[3 * f + 1], colors[3 * f + 2]); };
      const nBikeFaces = bikeFaces.length / 3;
      for (let f = 0; f < nBikeFaces; f++) add(f);
      const own = view(extra.faces, Uint16Array);
      for (let f = 0; f < own.length / 3; f++) {
        tri.push(nBase + own[3 * f], nBase + own[3 * f + 1], nBase + own[3 * f + 2]);
        col.push(...extra.color);
      }
      for (let f = nBikeFaces; f < faces.length / 3; f++) {
        const name = model.parts[parts[f]];
        if (!(name === "head" || name === "torso" || name === "line" || name.startsWith("leg_"))) add(f);
      }
      return { nVerts: nBase + liner.length / 3, faces: new Uint16Array(tri), colors: new Uint8Array(col), vertices };
    }
    return { nVerts: nBase, nBike, faces, colors, parts, partNames: model.parts, vertices, eye, helmet: extra ? helmetView() : null };
  }

  window.RidePose = { bones, makeModel };
})();
