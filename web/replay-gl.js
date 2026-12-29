// The 3D picture of the chase view in plain WebGL2: sky, ground, the ridden line, barriers and mounds, bike and rider,
// and a teacher lap as a see-through bike with a dashed line.
// The helmet view puts the camera on the rider's head (RidePose eye, turned by replay_core's simple_head).
// Coordinates are metres from the course origin (x east, y north, z up); the camera comes from replay_core
// (position, world -> camera rotation with x right / y down / z forward, fx fy cx cy for a 1280 x 720 picture).
(() => {
  "use strict";
  const W = 1280, H = 720, NEAR = 0.3, FAR = 3000, RAD = 180 / Math.PI;
  const HELMET_NEAR = 0.05, HELMET_NEAR_BIKE = 0.03; // the tank and the bars come within tens of cm of the head
  const LINE_HALF = 0.12, LINE_BACK = 6, LINE_AHEAD = 80; // the same as chase.py --wide
  // helmet view: a teacher at the rider's own place would fill the picture, so it fades out between these distances [m]
  const GHOST_GONE = 1.5, GHOST_SOLID = 2.5;
  const GHOST_HALF = 0.09, DASH = [3.0, 1.6]; // the teacher line: period and painted part [m]
  const COLORS = [[240, 240, 240], [40, 200, 60], [235, 40, 40]]; // throttle closed, partial, near full

  // World -> clip space, column-major. The picture is 1280 x 720; a canvas of another shape sees more around it.
  function matrix(R, pos, K, width, height, near = NEAR) {
    const s = Math.min(width / W, height / H), vw = width / s, vh = height / s;
    const [fx, fy, cx, cy] = [K[0], K[1], K[2] + (vw - W) / 2, K[3] + (vh - H) / 2];
    const t = [0, 1, 2].map((r) => -(R[3 * r] * pos[0] + R[3 * r + 1] * pos[1] + R[3 * r + 2] * pos[2]));
    const row = (r) => [R[3 * r], R[3 * r + 1], R[3 * r + 2], t[r]]; // camera x, y, z of a world point
    const x = row(0), y = row(1), z = row(2);
    const a = (FAR + near) / (FAR - near), b = (-2 * FAR * near) / (FAR - near);
    const rows = [
      x.map((v, i) => (2 * (fx * v + cx * z[i])) / vw - z[i]),
      y.map((v, i) => z[i] - (2 * (fy * v + cy * z[i])) / vh),
      z.map((v, i) => a * v + (i === 3 ? b : 0)),
      z,
    ];
    const m = new Float32Array(16);
    for (let c = 0; c < 4; c++) for (let r = 0; r < 4; r++) m[4 * c + r] = rows[r][c];
    return { m, view: [vw, vh] };
  }

  const HEAD = "#version 300 es\nprecision highp float;\n";
  const NOISE = `
float hash(vec2 p) { return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
float noise(vec2 p) {
  vec2 i = floor(p), f = fract(p); f = f * f * (3.0 - 2.0 * f);
  return mix(mix(hash(i), hash(i + vec2(1, 0)), f.x), mix(hash(i + vec2(0, 1)), hash(i + vec2(1, 1)), f.x), f.y) * 2.0 - 1.0;
}`;
  const PROGRAMS = {
    sky: [`in vec2 p; out vec2 q; void main() { q = p; gl_Position = vec4(p, 0.0, 1.0); }`,
      `in vec2 q; uniform float vh; out vec4 o;
void main() {
  float v = clamp(((1.0 - q.y) * 0.5 * vh - (vh - ${H}.0) * 0.5) / ${H}.0, 0.0, 1.0);
  o = vec4(mix(vec3(110, 150, 200), vec3(195, 215, 235), v) / 255.0, 1.0);
}`],
    // kind 0 grass, 1 asphalt, 2 flat paint. Far ground fades into the haze as in the PC picture.
    ground: [`in vec3 p; in vec3 c; in float k; uniform mat4 m; out vec3 w; flat out vec3 col; flat out float kind;
void main() { w = p; col = c; kind = k; gl_Position = m * vec4(p, 1.0); }`,
      `in vec3 w; flat in vec3 col; flat in float kind; uniform vec3 eye; out vec4 o; ${NOISE}
void main() {
  vec3 c = col * 255.0;
  float fine = clamp(1.0 - length(fwidth(w.xy)) * 3.0, 0.0, 1.0);
  if (kind < 0.5) {
    float g = 10.0 * noise(w.xy / 3.0) + 6.0 * fine * noise(w.xy / 0.3) + 8.0 * mod(floor((w.x - w.y) / 6.0), 2.0);
    c += g * vec3(0.7, 1.0, 0.6);
  } else if (kind < 1.5) {
    c += 7.0 * fine * noise(w.xy / 0.15) + 5.0 * noise(w.xy / 2.0);
  }
  float fog = clamp((distance(w.xy, eye.xy) - 120.0) / 200.0, 0.0, 1.0);
  o = vec4(mix(clamp(c / 255.0, 0.0, 1.0), vec3(190, 200, 205) / 255.0, fog), 1.0);
}`],
    line: [`in vec3 p; in vec3 c; in float s; uniform mat4 m; out float at; flat out vec3 col;
void main() { at = s; col = c; gl_Position = m * vec4(p, 1.0); }`,
      `in float at; flat in vec3 col; uniform vec2 range, dash; out vec4 o;
void main() { if (at < range.x || at > range.y || (dash.x > 0.0 && mod(at, dash.x) >= dash.y)) discard; o = vec4(col, 1.0); }`],
    solid: [`in vec3 p; in vec3 c; uniform mat4 m; flat out vec3 col; void main() { col = c; gl_Position = m * vec4(p, 1.0); }`,
      `flat in vec3 col; out vec4 o; void main() { o = vec4(col, 1.0); }`],
    // bike and rider: the face direction comes from screen derivatives, the light is that of rider_model.draw_mesh
    bike: [`in vec3 p; in vec3 c; uniform mat4 m; out vec3 w; flat out vec3 col; void main() { w = p; col = c; gl_Position = m * vec4(p, 1.0); }`,
      `in vec3 w; flat in vec3 col; uniform vec3 light; uniform int shadow; out vec4 o;
void main() {
  if (shadow == 1) { o = vec4(0.0, 0.0, 0.0, 0.5); return; }
  vec3 n = normalize(cross(dFdx(w), dFdy(w)));
  float lum = 0.48 + 0.10 * n.z + 0.55 * max(dot(n, light), 0.0);
  o = vec4(clamp(col * lum, 0.0, 1.0), 1.0);
}`],
  };

  // Everything that does not move, as vertex arrays.
  function groundData(scene) {
    const tri = scene.ground_tri.data, color = scene.ground_color.data, n = tri.length / 6;
    const pos = new Float32Array((n + 2) * 9), col = new Uint8Array((n + 2) * 9), kind = new Float32Array((n + 2) * 3);
    const E = 3000, big = [-E, -E, E, -E, E, E, -E, -E, E, E, -E, E]; // grass under everything
    for (let i = 0; i < 6; i++) {
      pos.set([big[2 * i], big[2 * i + 1], 0], 3 * i);
      col.set([85, 140, 70], 3 * i);
    }
    for (let t = 0; t < n; t++) {
      const rgb = color.subarray(3 * t, 3 * t + 3);
      const asphalt = rgb[0] === 88 && rgb[1] === 88 && rgb[2] === 88;
      for (let j = 0; j < 3; j++) {
        const v = 6 + 3 * t + j;
        pos.set([tri[6 * t + 2 * j], tri[6 * t + 2 * j + 1], 0], 3 * v);
        col.set(rgb, 3 * v);
        kind[v] = asphalt ? 1 : 2;
      }
    }
    return { pos, col, kind, n: (n + 2) * 3 };
  }

  // barrier boxes (8 corners, 5 faces) and mounds (quads), with the dark outlines of the barriers
  function sceneryData(scene) {
    const pos = [], col = [], edge = [], edgeCol = [];
    const push = (P, C, p, c) => { P.push(p[0], p[1], p[2]); C.push(c[0], c[1], c[2]); };
    const quad = (q, c) => { for (const i of [0, 1, 2, 0, 2, 3]) push(pos, col, q[i], c); };
    const FACES = [[0, 1, 5, 4], [1, 2, 6, 5], [2, 3, 7, 6], [3, 0, 4, 7], [4, 5, 6, 7]];
    const mid = (a, b) => [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2, (a[2] + b[2]) / 2];
    if (scene.terrain_quad) {
      const Q = scene.terrain_quad.data;
      for (let i = 0; i < Q.length / 12; i++) {
        quad([0, 1, 2, 3].map((k) => Q.subarray(12 * i + 3 * k, 12 * i + 3 * k + 3)), scene.terrain_color.data.subarray(3 * i, 3 * i + 3));
      }
    }
    if (scene.barrier_box) {
      const B = scene.barrier_box.data;
      for (let i = 0; i < B.length / 24; i++) {
        const V = [0, 1, 2, 3, 4, 5, 6, 7].map((k) => B.subarray(24 * i + 3 * k, 24 * i + 3 * k + 3));
        FACES.forEach((face, f) => {
          const q = face.map((k) => V[k]);
          quad(q, scene.barrier_color.data.subarray(15 * i + 3 * f, 15 * i + 3 * f + 3));
          for (let k = 0; k < 4; k++) { push(edge, edgeCol, q[k], [40, 40, 40]); push(edge, edgeCol, q[(k + 1) % 4], [40, 40, 40]); }
          if (scene.barrier_tire.data[i] && f < 4) { // two tyres on top of each other
            push(edge, edgeCol, mid(q[0], q[3]), [60, 60, 60]);
            push(edge, edgeCol, mid(q[1], q[2]), [60, 60, 60]);
          }
        });
      }
    }
    return { pos: new Float32Array(pos), col: new Uint8Array(col), edge: new Float32Array(edge), edgeCol: new Uint8Array(edgeCol) };
  }

  // the line of the rear tyre as one fixed ribbon; which part shows is decided in the shader
  function lineData(rear, yaw, s, cls, half = LINE_HALF) {
    const M = s.length, quads = Math.floor((M - 1) / 2);
    const pos = new Float32Array(quads * 18), col = new Uint8Array(quads * 18), at = new Float32Array(quads * 6);
    const side = (i, k) => [rear[3 * i] - k * half * Math.sin(yaw[i]), rear[3 * i + 1] + k * half * Math.cos(yaw[i]), rear[3 * i + 2]];
    for (let q = 0; q < quads; q++) {
      const i = 2 * q, j = Math.min(i + 2, M - 1);
      const corners = [[i, 1], [j, 1], [j, -1], [i, 1], [j, -1], [i, -1]];
      corners.forEach(([n, k], c) => {
        pos.set(side(n, k), 18 * q + 3 * c);
        col.set(COLORS[cls[i]], 18 * q + 3 * c);
        at[6 * q + c] = s[n];
      });
    }
    return { pos, col, at, n: quads * 6 };
  }

  class Renderer {
    constructor(canvas, model) {
      this.canvas = canvas;
      this.model = window.RidePose.makeModel(model, "self");
      this.ghostModel = window.RidePose.makeModel(model, "ghost");
      this.ghostOpacity = model.ghost_opacity;
      this.light = model.light;
      this.gl = canvas.getContext("webgl2", { alpha: false, antialias: true, stencil: true });
      if (!this.gl) throw new Error("この端末では WebGL2 が使えません");
      this.scene = this.ride = this.ghost = null;
      this.view = "chase"; // or "helmet"
      this.build();
    }

    // (re)creates everything on the graphics side; also after a lost context
    build() {
      const gl = this.gl;
      this.programs = {};
      for (const [name, [vs, fs]] of Object.entries(PROGRAMS)) {
        const p = gl.createProgram();
        for (const [type, src] of [[gl.VERTEX_SHADER, vs], [gl.FRAGMENT_SHADER, fs]]) {
          const h = gl.createShader(type);
          gl.shaderSource(h, HEAD + src);
          gl.compileShader(h);
          if (!gl.getShaderParameter(h, gl.COMPILE_STATUS)) throw new Error(`${name}: ${gl.getShaderInfoLog(h)}`);
          gl.attachShader(p, h);
        }
        gl.linkProgram(p);
        if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(`${name}: ${gl.getProgramInfoLog(p)}`);
        const u = {};
        for (const n of ["m", "eye", "vh", "range", "dash", "light", "shadow"]) u[n] = gl.getUniformLocation(p, n);
        this.programs[name] = { p, u };
      }
      this.sky = this.mesh("sky", { p: [new Float32Array([-1, -1, 3, -1, -1, 3]), 2] });
      this.mine = this.figure(this.model);
      this.own = this.figure(this.model.helmet); // the rider's own bike as seen from the helmet
      this.other = this.figure(this.ghostModel);
      this.body = this.mesh("bike", { p: [this.mine.flat, 3], c: [this.mine.colors, 3] });
      for (const f of [this.mine, this.own]) {
        f.shade = new Float32Array(f.flat.length);
        f.shadow = this.mesh("bike", { p: [f.shade, 3], c: [f.colors, 3] });
      }
      this.ownBody = this.mesh("bike", { p: [this.own.flat, 3], c: [this.own.colors, 3] });
      this.ghostBody = this.mesh("bike", { p: [this.other.flat, 3], c: [this.other.colors, 3] });
      this.line = this.ghostLine = null;
      if (this.scene) this.setScene(this.scene);
      const ghost = this.ghost; // setRide drops it
      if (this.ride) this.setRide(this.ride, this.meta);
      this.setGhost(ghost);
    }

    // the arrays of one bike and rider: vertices of a frame, the same by triangle corner, the colour of each
    figure(model) {
      const n = model.faces.length;
      const colors = new Uint8Array(n * 9);
      for (let f = 0; f < n / 3; f++) for (let j = 0; j < 3; j++) colors.set(model.colors.subarray(3 * f, 3 * f + 3), 9 * f + 3 * j);
      return { model, verts: new Float32Array(model.nVerts * 3), flat: new Float32Array(n * 9), colors, pose: [] };
    }

    mesh(program, attrs) {
      const gl = this.gl, vao = gl.createVertexArray(), buffers = {};
      gl.bindVertexArray(vao);
      for (const [name, [data, size]] of Object.entries(attrs)) {
        const loc = gl.getAttribLocation(this.programs[program].p, name);
        buffers[name] = gl.createBuffer();
        gl.bindBuffer(gl.ARRAY_BUFFER, buffers[name]);
        gl.bufferData(gl.ARRAY_BUFFER, data, gl.STATIC_DRAW);
        if (loc < 0) continue;
        gl.enableVertexAttribArray(loc);
        gl.vertexAttribPointer(loc, size, data instanceof Uint8Array ? gl.UNSIGNED_BYTE : gl.FLOAT, data instanceof Uint8Array, 0, 0);
      }
      gl.bindVertexArray(null);
      return { vao, buffers, n: Object.values(attrs)[0][0].length / Object.values(attrs)[0][1] };
    }

    free(mesh) {
      if (!mesh) return;
      this.gl.deleteVertexArray(mesh.vao);
      Object.values(mesh.buffers).forEach((b) => this.gl.deleteBuffer(b));
    }

    setScene(scene) {
      const g = groundData(scene), s = sceneryData(scene); // first: if this fails, the old scene stays
      this.scene = scene;
      [this.ground, this.solids, this.edges].forEach((m) => this.free(m));
      this.ground = this.mesh("ground", { p: [g.pos, 3], c: [g.col, 3], k: [g.kind, 1] });
      this.solids = this.mesh("solid", { p: [s.pos, 3], c: [s.col, 3] });
      this.edges = this.mesh("solid", { p: [s.edge, 3], c: [s.edgeCol, 3] });
    }

    // ride, meta: the arrays and values of replay_core.to_browser
    setRide(ride, meta) {
      this.ride = ride;
      this.meta = meta;
      this.setGhost(null); // a teacher belongs to the lap it was matched to
      this.free(this.line);
      this.line = this.lineMesh(ride, "bikes.0.", LINE_HALF);
      this.mine.pose = this.own.pose = poseArrays(ride, "bikes.0.");
    }

    // ghost: the arrays of replay_core.to_browser_ghost, or null
    setGhost(ghost) {
      this.free(this.ghostLine);
      this.ghost = ghost;
      this.ghostLine = ghost && this.lineMesh(ghost, "ghost.", GHOST_HALF);
      this.other.pose = ghost ? poseArrays(ghost, "ghost.") : [];
    }

    lineMesh(arrays, prefix, half) {
      const a = (name) => arrays[prefix + "line." + name].data;
      const d = lineData(a("rear"), a("yaw"), a("s"), a("cls"), half);
      return this.mesh("line", { p: [d.pos, 3], c: [d.col, 3], s: [d.at, 1] });
    }

    // position, rotation and lens of frame i in the chosen view
    camera(i) {
      const a = (name, k) => this.ride[name].data.subarray(k * i, k * i + k);
      if (this.view !== "helmet") return { R: a("cam.R", 9), pos: a("cam.pos", 3), K: a("cam.K", 4), near: NEAR };
      const s = this.stateAt(this.mine, this.ride, "bikes.0.", i);
      const pos = this.model.eye(s.q, s.phi, s.pitch, s.x, s.y, s.yaw, this.meta.helmet.mount);
      return { R: a("cam.helmet_R", 9), pos, K: this.meta.helmet.K, near: HELMET_NEAR };
    }

    // the matrix used to draw frame i on a canvas of this size (also used by the check against Python)
    matrix(i) {
      const c = this.camera(i);
      return matrix(c.R, c.pos, c.K, this.canvas.width, this.canvas.height, c.near);
    }

    // where one bike is and how its rider sits in frame i
    stateAt(figure, arrays, prefix, i) {
      const a = (name) => arrays[prefix + name].data;
      const q = {}, p = a("pos");
      for (const [name, v] of figure.pose) q[name] = v[i];
      return { q, phi: a("phi")[i] * RAD, pitch: a("pitch")[i], x: p[2 * i], y: p[2 * i + 1], yaw: a("yaw")[i] };
    }

    // bike and rider of frame i into the buffer of mesh; returns how far its middle is from the eye
    pose_(figure, arrays, prefix, mesh, i, eye) {
      const s = this.stateAt(figure, arrays, prefix, i);
      const V = figure.verts, F = figure.model.faces, flat = figure.flat;
      figure.model.vertices(s.q, s.phi, s.pitch, s.x, s.y, s.yaw, V);
      for (let k = 0; k < F.length; k++) {
        const s = 3 * F[k], d = 3 * k;
        flat[d] = V[s]; flat[d + 1] = V[s + 1]; flat[d + 2] = V[s + 2];
      }
      this.upload(mesh, flat);
      const mid = [0, 0, 0];
      for (let k = 0; k < V.length; k++) mid[k % 3] += V[k];
      return Math.hypot(...mid.map((v, k) => v / (V.length / 3) - eye[k]));
    }

    // the shadow of the rider's own bike on the ground, from the corners pose_ wrote
    cast(figure) {
      const P = figure.flat, S = figure.shade, [lx, ly, lz] = this.light;
      for (let d = 0; d < P.length; d += 3) {
        const h = Math.max(P[d + 2], 0) / lz;
        S[d] = P[d] - lx * h; S[d + 1] = P[d + 1] - ly * h; S[d + 2] = P[d + 2] - lz * h;
      }
      this.upload(figure.shadow, S);
    }

    upload(mesh, data) {
      const gl = this.gl;
      gl.bindBuffer(gl.ARRAY_BUFFER, mesh.buffers.p);
      gl.bufferData(gl.ARRAY_BUFFER, data, gl.DYNAMIC_DRAW);
    }

    draw(i) {
      const gl = this.gl;
      if (!this.ride || !this.scene || gl.isContextLost()) return;
      const cam = this.camera(i), eye = cam.pos, helmet = this.view === "helmet";
      const { m, view } = matrix(cam.R, eye, cam.K, this.canvas.width, this.canvas.height, cam.near);
      const close = helmet ? matrix(cam.R, eye, cam.K, this.canvas.width, this.canvas.height, HELMET_NEAR_BIKE).m : m;
      const mine = helmet ? this.own : this.mine, body = helmet ? this.ownBody : this.body;
      const use = (name, mesh) => {
        const pr = this.programs[name];
        gl.useProgram(pr.p);
        if (pr.u.m) gl.uniformMatrix4fv(pr.u.m, false, m);
        gl.bindVertexArray(mesh.vao);
        return pr.u;
      };
      const far = this.pose_(mine, this.ride, "bikes.0.", body, i, eye);
      const ghostFar = this.ghost ? this.pose_(this.other, this.ghost, "ghost.", this.ghostBody, i, eye) : null;
      this.cast(mine);
      gl.viewport(0, 0, this.canvas.width, this.canvas.height);
      gl.disable(gl.DEPTH_TEST);
      gl.disable(gl.BLEND);
      gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT | gl.STENCIL_BUFFER_BIT);
      gl.uniform1f(use("sky", this.sky).vh, view[1]);
      gl.drawArrays(gl.TRIANGLES, 0, 3);
      // ground and line: painted in order, no depth
      gl.uniform3fv(use("ground", this.ground).eye, eye);
      gl.drawArrays(gl.TRIANGLES, 0, this.ground.n);
      const line = (mesh, s, dash) => {
        const u = use("line", mesh);
        gl.uniform2f(u.range, s - LINE_BACK, s + LINE_AHEAD);
        gl.uniform2f(u.dash, ...dash);
        gl.drawArrays(gl.TRIANGLES, 0, mesh.n);
      };
      // the teacher line first: where they cross, the rider's own stays on top
      if (this.ghost) line(this.ghostLine, this.ghost["hud.ghost_s"].data[i], DASH);
      line(this.line, this.ride["bikes.0.s"].data[i], [0, 0]);
      // barriers and mounds
      gl.enable(gl.DEPTH_TEST);
      gl.depthFunc(gl.LEQUAL);
      gl.enable(gl.POLYGON_OFFSET_FILL);
      gl.polygonOffset(1, 1);
      use("solid", this.solids);
      gl.drawArrays(gl.TRIANGLES, 0, this.solids.n);
      gl.disable(gl.POLYGON_OFFSET_FILL);
      use("solid", this.edges);
      gl.drawArrays(gl.LINES, 0, this.edges.n);
      // the shadow, once per pixel
      gl.disable(gl.DEPTH_TEST);
      gl.enable(gl.BLEND);
      gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
      gl.enable(gl.STENCIL_TEST);
      gl.stencilFunc(gl.NOTEQUAL, 1, 255);
      gl.stencilOp(gl.KEEP, gl.KEEP, gl.REPLACE);
      gl.uniform1i(use("bike", mine.shadow).shadow, 1);
      gl.drawArrays(gl.TRIANGLES, 0, mine.shadow.n);
      gl.disable(gl.STENCIL_TEST);
      gl.disable(gl.BLEND);
      // bike and rider in front of the scenery, the farther one first
      const bike = (mesh) => {
        const u = use("bike", mesh);
        gl.uniformMatrix4fv(u.m, false, close);
        gl.uniform1i(u.shadow, 0);
        gl.uniform3fv(u.light, this.light);
        gl.drawArrays(gl.TRIANGLES, 0, mesh.n);
      };
      const own = () => {
        gl.clear(gl.DEPTH_BUFFER_BIT);
        gl.enable(gl.DEPTH_TEST);
        bike(body);
      };
      const teacher = () => { // depth first, so that only its front faces show through once
        gl.clear(gl.DEPTH_BUFFER_BIT);
        gl.enable(gl.DEPTH_TEST);
        gl.colorMask(false, false, false, false);
        bike(this.ghostBody);
        gl.colorMask(true, true, true, true);
        gl.enable(gl.BLEND);
        gl.blendColor(0, 0, 0, this.ghostOpacity * solid);
        gl.blendFunc(gl.CONSTANT_ALPHA, gl.ONE_MINUS_CONSTANT_ALPHA);
        bike(this.ghostBody);
        gl.disable(gl.BLEND);
      };
      // from the helmet the own bike is always the nearest thing; the line and the gap stay when the teacher is hidden
      const solid = helmet && ghostFar !== null ? Math.min(Math.max((ghostFar - GHOST_GONE) / (GHOST_SOLID - GHOST_GONE), 0), 1) : 1;
      this.ghostShown = ghostFar === null ? null : { far: ghostFar, solid }; // for the page check
      const order = ghostFar === null || solid === 0 ? [own] : helmet || ghostFar > far ? [teacher, own] : [own, teacher];
      order.forEach((paint) => paint());
      gl.bindVertexArray(null);
    }
  }

  function poseArrays(arrays, prefix) {
    const head = prefix + "pose.";
    return Object.keys(arrays).filter((k) => k.startsWith(head)).map((k) => [k.slice(head.length), arrays[k].data]);
  }

  window.RideGL = { matrix, lineData, groundData, sceneryData, Renderer };
})();
