/* ⑥ v2 · 流体光斑（WebGL）+ 流动/静止模式切换 + 封面取色
   ----------------------------------------------------------------------------
   为什么要 WebGL：实测（定案 §2.10）——纯 CSS 渐变色块漂移在 3060 Ti 上 165 fps，
   但那只是"漂移"，不是"流动"。真正的液态（域扭曲 + 融合）用着色器在显卡上算，
   半分辨率渲染，肉眼无差别，几乎不占 CPU。

   两个模式（html[data-flow]）：
     on  流动：着色器逐帧跑；玻璃用**纯模糊**（不折射）——折射遇到逐帧变化的背景会掉到 18 fps
     off 静止：着色器只画一帧；玻璃开**真实轮廓折射**（折射在静止背景上被缓存，165 fps）
   切换由 IMDFluid.setFlow(bool) 驱动；?flow=off 可在地址栏强制。

   封面取色：data-cover-src 指向封面图时，取 8×8 平均色并提亮作为光斑主色。
   file:// 下读像素会被浏览器拦（canvas 污染），此时回退到 data-c1。

   降级：没有 WebGL → 用 CSS 渐变色块（.fluid-fallback）；prefers-reduced-motion → 强制静止。
   ========================================================================== */
(function () {
  'use strict';

  var root = document.documentElement;
  var reduceMotion = window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches;

  /* ---------- 颜色工具 ---------- */
  function hexToRgb(hex) {
    var h = String(hex || '#4F84BC').replace('#', '');
    if (h.length === 3) h = h[0] + h[0] + h[1] + h[1] + h[2] + h[2];
    return [parseInt(h.slice(0, 2), 16) / 255, parseInt(h.slice(2, 4), 16) / 255, parseInt(h.slice(4, 6), 16) / 255];
  }
  function rgbToHex(c) {
    return '#' + c.map(function (v) {
      return ('0' + Math.max(0, Math.min(255, Math.round(v * 255))).toString(16)).slice(-2);
    }).join('');
  }
  /* 封面平均色 → 提亮成"光"：把最暗通道抬到 0.18、最亮通道拉到 1.0，保留色相 */
  function lift(c) {
    var max = Math.max(c[0], c[1], c[2]), min = Math.min(c[0], c[1], c[2]);
    var span = Math.max(max - min, 1e-3);
    return c.map(function (v) { return 0.18 + 0.82 * (v - min) / span; });
  }
  function coverColor(img) {
    try {
      var cv = document.createElement('canvas'); cv.width = cv.height = 8;
      var cx = cv.getContext('2d'); cx.drawImage(img, 0, 0, 8, 8);
      var d = cx.getImageData(0, 0, 8, 8).data, r = 0, g = 0, b = 0, n = 0;
      for (var i = 0; i < d.length; i += 4) { r += d[i]; g += d[i + 1]; b += d[i + 2]; n++; }
      return lift([r / n / 255, g / n / 255, b / n / 255]);
    } catch (e) { return null; }   /* file:// 下 getImageData 会被拦 → 调用方回退 data-c1 */
  }

  /* ---------- 着色器 ---------- */
  var VERT = [
    'attribute vec2 p;',
    'void main(){ gl_Position = vec4(p, 0.0, 1.0); }'
  ].join('\n');

  var FRAG = [
    'precision mediump float;',
    'uniform vec2 uRes; uniform float uTime; uniform vec3 uC1; uniform vec3 uC2; uniform float uAlpha;',
    'float hash(vec2 p){ return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453123); }',
    'float noise(vec2 p){',
    '  vec2 i = floor(p), f = fract(p); f = f * f * (3.0 - 2.0 * f);',
    '  return mix(mix(hash(i), hash(i + vec2(1.0, 0.0)), f.x),',
    '             mix(hash(i + vec2(0.0, 1.0)), hash(i + vec2(1.0, 1.0)), f.x), f.y);',
    '}',
    'float blob(vec2 p, vec2 c, float r){ return smoothstep(1.0, 0.0, length(p - c) / r); }',
    'void main(){',
    '  vec2 uv = gl_FragCoord.xy / uRes;',
    '  float asp = uRes.x / uRes.y;',
    '  vec2 p = vec2(uv.x * asp, uv.y);',
    '  float t = uTime;',
    /* 两层域扭曲 → 液态流动 */
    '  vec2 w = p;',
    '  w += 0.30 * vec2(noise(p * 1.3 + vec2(t * 0.11, t * 0.07)),',
    '                   noise(p * 1.3 + vec2(-t * 0.09, t * 0.13) + 4.2));',
    '  w += 0.14 * vec2(noise(w * 2.7 + vec2(t * 0.21, -t * 0.17) + 9.1),',
    '                   noise(w * 2.7 + vec2(-t * 0.19, t * 0.23) + 1.7));',
    '  float a1 = 0.0, a2 = 0.0;',
    '  a1 += blob(w, vec2(asp * (0.22 + 0.16 * sin(t * 0.21)), 0.70 + 0.16 * cos(t * 0.17)), 0.52);',
    '  a1 += blob(w, vec2(asp * (0.62 + 0.18 * sin(t * 0.13 + 2.0)), 0.34 + 0.20 * cos(t * 0.19 + 1.0)), 0.46);',
    '  a1 += blob(w, vec2(asp * (0.88 + 0.14 * sin(t * 0.16 + 4.0)), 0.76 + 0.14 * cos(t * 0.23 + 3.0)), 0.50);',
    '  a2 += blob(w, vec2(asp * (0.42 + 0.20 * cos(t * 0.15)), 0.22 + 0.12 * sin(t * 0.25)), 0.40);',
    '  a2 += blob(w, vec2(asp * (0.76 + 0.16 * cos(t * 0.18 + 1.0)), 0.56 + 0.20 * sin(t * 0.14 + 2.0)), 0.38);',
    '  float shimmer = pow(noise(w * 3.2 + vec2(t * 0.35, -t * 0.28)), 4.0);',
    '  vec3 col = uC1 * min(a1, 1.0) + uC2 * min(a2, 1.0);',
    '  col += vec3(0.90, 0.95, 1.00) * shimmer * 0.10;',
    '  gl_FragColor = vec4(col * uAlpha, uAlpha);',   /* 预乘 alpha：否则 data-alpha 不生效 */
    '}'
  ].join('\n');

  function compile(gl, type, src) {
    var s = gl.createShader(type);
    gl.shaderSource(s, src); gl.compileShader(s);
    return gl.getShaderParameter(s, gl.COMPILE_STATUS) ? s : null;
  }

  /* ---------- 一个流体层 ---------- */
  function Fluid(canvas) {
    this.canvas = canvas;
    this.scale = parseFloat(canvas.getAttribute('data-scale') || '0.5');   /* 半分辨率 */
    this.alpha = parseFloat(canvas.getAttribute('data-alpha') || '0.7');
    this.c1 = hexToRgb(canvas.getAttribute('data-c1') || '#4F84BC');
    this.c2 = hexToRgb(canvas.getAttribute('data-c2') || '#2C3D6D');
    this.t0 = performance.now();
    this.raf = 0;
    this.gl = null;
    this.init();
  }

  Fluid.prototype.init = function () {
    var gl = null;
    try {
      gl = this.canvas.getContext('webgl', { alpha: true, antialias: false, premultipliedAlpha: true,
                                            powerPreference: 'low-power' });
    } catch (e) { gl = null; }
    if (!gl) { this.fallback(); return; }
    var vs = compile(gl, gl.VERTEX_SHADER, VERT), fs = compile(gl, gl.FRAGMENT_SHADER, FRAG);
    if (!vs || !fs) { this.fallback(); return; }
    var prog = gl.createProgram();
    gl.attachShader(prog, vs); gl.attachShader(prog, fs); gl.linkProgram(prog);
    if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) { this.fallback(); return; }
    gl.useProgram(prog);
    var buf = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, buf);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
    var loc = gl.getAttribLocation(prog, 'p');
    gl.enableVertexAttribArray(loc);
    gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);
    this.gl = gl; this.prog = prog;
    this.uRes = gl.getUniformLocation(prog, 'uRes');
    this.uTime = gl.getUniformLocation(prog, 'uTime');
    this.uC1 = gl.getUniformLocation(prog, 'uC1');
    this.uC2 = gl.getUniformLocation(prog, 'uC2');
    this.uAlpha = gl.getUniformLocation(prog, 'uAlpha');
    this.resize();
    var self = this;
    window.addEventListener('resize', function () { self.resize(); self.draw(); });
  };

  Fluid.prototype.resize = function () {
    if (!this.gl) return;
    var r = this.canvas.getBoundingClientRect();
    var w = Math.max(2, Math.round(r.width * this.scale)), h = Math.max(2, Math.round(r.height * this.scale));
    if (this.canvas.width !== w || this.canvas.height !== h) { this.canvas.width = w; this.canvas.height = h; }
    this.gl.viewport(0, 0, this.canvas.width, this.canvas.height);
  };

  Fluid.prototype.draw = function (time) {
    var gl = this.gl; if (!gl) return;
    var t = (time === undefined ? performance.now() : time) - this.t0;
    gl.uniform2f(this.uRes, this.canvas.width, this.canvas.height);
    gl.uniform1f(this.uTime, t / 1000);
    gl.uniform3f(this.uC1, this.c1[0], this.c1[1], this.c1[2]);
    gl.uniform3f(this.uC2, this.c2[0], this.c2[1], this.c2[2]);
    gl.uniform1f(this.uAlpha, this.alpha);
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
  };

  Fluid.prototype.start = function () {
    if (!this.gl || this.raf) return;
    var self = this;
    (function loop(now) { self.draw(now); self.raf = requestAnimationFrame(loop); })(performance.now());
  };
  Fluid.prototype.stop = function () {
    if (this.raf) { cancelAnimationFrame(this.raf); this.raf = 0; }
    if (this.gl) this.draw();   /* 停在一帧上，背景从此静止 → 折射可以被缓存 */
  };
  Fluid.prototype.setColors = function (c1, c2) {
    if (c1) this.c1 = c1; if (c2) this.c2 = c2;
    if (!this.raf) this.draw();
  };
  Fluid.prototype.fallback = function () {
    var host = this.canvas.parentNode;
    if (!host || host.querySelector('.fluid-fallback')) return;
    var d = document.createElement('div');
    d.className = 'fluid-fallback';
    d.style.setProperty('--c1', rgbToHex(this.c1));
    d.style.setProperty('--c2', rgbToHex(this.c2));
    host.insertBefore(d, this.canvas);
    this.canvas.style.display = 'none';
  };

  /* ---------- 模式切换 ---------- */
  var fluids = [];

  function glassElements() { return Array.prototype.slice.call(document.querySelectorAll('.glass, .glass-clear')); }

  function applyGlassMode(flowing) {
    glassElements().forEach(function (el) {
      if (flowing) { el.removeAttribute('data-refract'); el.classList.add('norefract'); }
      else { el.classList.remove('norefract'); el.setAttribute('data-refract', ''); }
    });
    if (window.LiquidGlassRefraction && window.LiquidGlassRefraction.refresh) {
      window.LiquidGlassRefraction.refresh();
    }
  }

  function setFlow(on) {
    if (reduceMotion) on = false;
    root.setAttribute('data-flow', on ? 'on' : 'off');
    fluids.forEach(function (f) { on ? f.start() : f.stop(); });
    applyGlassMode(on);
    var box = document.getElementById('flowToggle');
    if (box) box.checked = !!on;
  }

  function setCover(src, c2) {
    var img = new Image();
    img.onload = function () {
      var c1 = coverColor(img);
      if (!c1) return;                       /* 被拦 → 保留 data-c1 */
      fluids.forEach(function (f) { f.setColors(c1, c2 ? hexToRgb(c2) : null); });
    };
    img.src = src;
  }

  function mount() {
    Array.prototype.forEach.call(document.querySelectorAll('canvas.fluid'), function (cv) {
      var f = new Fluid(cv);
      fluids.push(f);
      var src = cv.getAttribute('data-cover-src');
      if (src) setCover(src, cv.getAttribute('data-c2'));
    });
    var forced = new URLSearchParams(location.search).get('flow');
    var box = document.getElementById('flowToggle');
    if (box) box.addEventListener('change', function () { setFlow(box.checked); });
    setFlow(forced ? forced !== 'off' : root.getAttribute('data-flow') !== 'off');
  }

  window.IMDFluid = { setFlow: setFlow, setCover: setCover, mount: mount, fluids: fluids };

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', mount);
  else mount();
})();
