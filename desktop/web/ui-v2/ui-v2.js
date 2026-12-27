/* ==========================================================================
   Infinity Music Downloader · UI v2 控制器（2026-12-27）
   只做外观 / 导航 / 抽屉开合 / 持久化；不改搜索、下载、播放、播放列表、AI 业务逻辑。
   - 持久化：localStorage['imd.ui.v2']（不写服务端 config.json）
   - 导航项调用既有按钮 #btnJobs / #btnLibrary / #btnPlaylists / #btnAssistant
   - 背景流体 canvas 由 ui-v2/fluid.js 驱动；本文件只写设置与壁纸、状态徽章
   ========================================================================== */
(function () {
  'use strict';
  if (window.__imdUiV2) return;

  var STORE_KEY = 'imd.ui.v2';
  var DEFAULTS = { wallpaper: 'window', dim: 35, blur: 3, glass: 'standard', flow: true, followCover: true };
  var WALL = {
    window: { wide: 'ui-v2/assets/wallpapers/wall_window_16x9.png', narrow: 'ui-v2/assets/wallpapers/wall_window_9x16.png' },
    rooftop: { wide: 'ui-v2/assets/wallpapers/wall_rooftop_16x9.png', narrow: 'ui-v2/assets/wallpapers/wall_rooftop_9x16.png' }
  };
  var root = document.documentElement;

  function clampNum(v, lo, hi, d) {
    var n = Number(v);
    if (!isFinite(n)) return d;
    return Math.min(hi, Math.max(lo, n));
  }
  function load() {
    var s = {};
    for (var k in DEFAULTS) s[k] = DEFAULTS[k];
    try {
      var raw = localStorage.getItem(STORE_KEY);
      if (raw) {
        var o = JSON.parse(raw) || {};
        if (o.wallpaper === 'window' || o.wallpaper === 'rooftop') s.wallpaper = o.wallpaper;
        if (o.glass === 'clear' || o.glass === 'standard' || o.glass === 'tinted') s.glass = o.glass;
        s.dim = clampNum(o.dim, 0, 60, DEFAULTS.dim);
        s.blur = clampNum(o.blur, 0, 12, DEFAULTS.blur);
        if (typeof o.flow === 'boolean') s.flow = o.flow;
        if (typeof o.followCover === 'boolean') s.followCover = o.followCover;
      }
    } catch (e) { /* 隐私模式 / 坏 JSON → 默认 */ }
    return s;
  }
  var st = load();

  function save() { try { localStorage.setItem(STORE_KEY, JSON.stringify(st)); } catch (e) {} }

  function $(id) { return document.getElementById(id); }

  /* —— 外观：设置 html 属性 / CSS 变量 / 壁纸 src —— */
  function applyWallpaperSrc(force) {
    var w = WALL[st.wallpaper] || WALL.window;
    var wide = $('uiWallWide'), narrow = $('uiWallNarrow');
    if (wide && (force || wide.getAttribute('src') !== w.wide)) wide.setAttribute('src', w.wide);
    if (narrow && (force || narrow.getAttribute('src') !== w.narrow)) narrow.setAttribute('src', w.narrow);
    var pv = $('wpPreview');
    if (pv) {
      pv.classList.toggle('pv-window', st.wallpaper === 'window');
      pv.classList.toggle('pv-rooftop', st.wallpaper === 'rooftop');
    }
  }
  function applyAppearance() {
    root.setAttribute('data-theme', 'dark');
    root.setAttribute('data-glass', st.glass);
    root.setAttribute('data-flow', st.flow ? 'on' : 'off');
    root.style.setProperty('--ui-dim', String(st.dim / 100));
    root.style.setProperty('--ui-blur', st.blur + 'px');
    applyWallpaperSrc(false);
    syncControls();
  }
  function syncControls() {
    var on = $('wp-window'), ro = $('wp-rooftop');
    if (on) on.checked = st.wallpaper === 'window';
    if (ro) ro.checked = st.wallpaper === 'rooftop';
    var dim = $('wpDim'), blur = $('wpBlur');
    if (dim) { dim.value = String(st.dim); var dl = $('wpDimVal'); if (dl) dl.textContent = st.dim + '%'; }
    if (blur) { blur.value = String(st.blur); var bl = $('wpBlurVal'); if (bl) bl.textContent = st.blur + 'px'; }
    ['clear', 'standard', 'tinted'].forEach(function (g) { var el = $('g-' + g); if (el) el.checked = (st.glass === g); });
    var fl = $('flowToggle'); if (fl) fl.checked = !!st.flow;
    var fc = $('followCover'); if (fc) fc.checked = !!st.followCover;
  }

  /* —— 导航 —— */
  var navItems = function () { return Array.prototype.slice.call(document.querySelectorAll('.nav-item[data-nav]')); };
  function setActive(name) {
    navItems().forEach(function (b) { b.classList.toggle('is-active', b.getAttribute('data-nav') === name); });
  }
  function syncActive() {
    var sm = $('settingsMask'), ap = $('assistantPanel'), jp = $('jobPanel'), pm = $('playlistsMask'), mm = $('modalMask');
    if (sm && !sm.classList.contains('hidden')) return setActive('settings');
    if (ap && ap.classList.contains('open')) return setActive('ai');
    if (jp && jp.classList.contains('open')) return setActive('tasks');
    if (pm && !pm.classList.contains('hidden')) return setActive('playlists');
    if (mm && !mm.classList.contains('hidden')) {
      var t = $('modalTitle');
      if (t && /曲库/.test(t.textContent || '')) return setActive('library');
      return setActive('search');
    }
    setActive('search');
  }
  function closeOwnMasks() {
    var a = $('wallpaperMask'), b = $('settingsMask');
    if (a) a.classList.add('hidden');
    if (b) b.classList.add('hidden');
  }
  function closeOverlaysForSearch() {
    var jp = $('jobPanel'); if (jp && jp.classList.contains('open')) { var jc = $('jobClose'); if (jc) jc.click(); }
    var ap = $('assistantPanel'); if (ap && ap.classList.contains('open')) { var ac = $('btnAssistantClose'); if (ac) ac.click(); }
    var pm = $('playlistsMask'); if (pm && !pm.classList.contains('hidden')) { var pc = $('playlistsClose'); if (pc) pc.click(); }
    var mm = $('modalMask'); if (mm && !mm.classList.contains('hidden')) { var mc = $('modalClose'); if (mc) mc.click(); }
    closeOwnMasks();
  }
  function initNav() {
    navItems().forEach(function (btn) {
      btn.addEventListener('click', function () {
        var nav = btn.getAttribute('data-nav');
        document.body.classList.remove('nav-open');
        if (nav === 'search') {
          closeOverlaysForSearch();
          try { window.scrollTo({ top: 0, behavior: 'smooth' }); } catch (e) { window.scrollTo(0, 0); }
          setActive('search');
        } else if (nav === 'tasks') { var b = $('btnJobs'); if (b) b.click(); setActive('tasks'); }
        else if (nav === 'library') { var l = $('btnLibrary'); if (l) l.click(); setActive('library'); }
        else if (nav === 'playlists') { var p = $('btnPlaylists'); if (p) p.click(); setActive('playlists'); }
        else if (nav === 'ai') { var a = $('btnAssistant'); if (a) a.click(); setActive('ai'); }
        else if (nav === 'settings') { openSettings(); }
      });
    });
    var menu = $('btnUiMenu');
    if (menu) menu.addEventListener('click', function () { document.body.classList.toggle('nav-open'); });
    var scrim = $('uiScrim');
    if (scrim) scrim.addEventListener('click', function () { document.body.classList.remove('nav-open'); });
  }

  /* —— 壁纸抽屉 —— */
  function openWallpaper() { var m = $('wallpaperMask'); if (m) m.classList.remove('hidden'); }
  function closeWallpaper() { var m = $('wallpaperMask'); if (m) m.classList.add('hidden'); }
  function initWallpaper() {
    var btn = $('btnWallpaper'); if (btn) btn.addEventListener('click', openWallpaper);
    var mc = $('wpClose'), done = $('wpDone'), mask = $('wallpaperMask');
    if (mc) mc.addEventListener('click', closeWallpaper);
    if (done) done.addEventListener('click', closeWallpaper);
    if (mask) mask.addEventListener('click', function (e) { if (e.target === mask) closeWallpaper(); });

    ['wp-window', 'wp-rooftop'].forEach(function (id) {
      var el = $(id);
      if (el) el.addEventListener('change', function () {
        if (!el.checked) return;
        st.wallpaper = (id === 'wp-rooftop') ? 'rooftop' : 'window';
        save(); applyWallpaperSrc(true);
      });
    });
    var dim = $('wpDim');
    if (dim) dim.addEventListener('input', function () {
      st.dim = clampNum(dim.value, 0, 60, 35); var v = $('wpDimVal'); if (v) v.textContent = st.dim + '%';
      root.style.setProperty('--ui-dim', String(st.dim / 100)); save();
    });
    var blur = $('wpBlur');
    if (blur) blur.addEventListener('input', function () {
      st.blur = clampNum(blur.value, 0, 12, 3); var v = $('wpBlurVal'); if (v) v.textContent = st.blur + 'px';
      root.style.setProperty('--ui-blur', st.blur + 'px'); save();
    });
    ['clear', 'standard', 'tinted'].forEach(function (g) {
      var el = $('g-' + g);
      if (el) el.addEventListener('change', function () { if (el.checked) { st.glass = g; save(); root.setAttribute('data-glass', g); } });
    });
    var fl = $('flowToggle');
    if (fl) fl.addEventListener('change', function () {
      st.flow = !!fl.checked; save(); root.setAttribute('data-flow', st.flow ? 'on' : 'off');
      if (window.IMDFluid && typeof window.IMDFluid.setFlow === 'function') window.IMDFluid.setFlow(st.flow);
    });
    var fc = $('followCover');
    if (fc) fc.addEventListener('change', function () { st.followCover = !!fc.checked; save(); if (st.followCover) applyCover(true); });
    var reset = $('wpReset');
    if (reset) reset.addEventListener('click', function () {
      st = {}; for (var k in DEFAULTS) st[k] = DEFAULTS[k]; save(); applyAppearance();
      if (window.IMDFluid && typeof window.IMDFluid.setFlow === 'function') window.IMDFluid.setFlow(st.flow);
    });
  }

  /* —— 设置面板 —— */
  function openSettings() { var m = $('settingsMask'); if (m) m.classList.remove('hidden'); }
  function closeSettings() { var m = $('settingsMask'); if (m) m.classList.add('hidden'); }
  function initSettings() {
    var btn = $('btnSettings'); if (btn) btn.addEventListener('click', openSettings);
    var mask = $('settingsMask');
    if (mask) mask.addEventListener('click', function (e) { if (e.target === mask) closeSettings(); });
    var mc = $('settingsClose'); if (mc) mc.addEventListener('click', closeSettings);
    Array.prototype.forEach.call(document.querySelectorAll('[data-ui-action]'), function (el) {
      el.addEventListener('click', function () {
        var act = el.getAttribute('data-ui-action');
        if (act === 'wallpaper') { closeSettings(); openWallpaper(); }
        else if (act === 'dir') { closeSettings(); var d = $('btnDir2'); if (d) d.click(); }
        else if (act === 'agent') { closeSettings(); var a = $('btnAgent'); if (a) a.click(); }
        else if (act === 'exit') { closeSettings(); var x = $('btnExit'); if (x) x.click(); }
      });
    });
    var ver = $('settingsVer');
    if (ver) {
      fetch('/api/ping').then(function (r) { return r.json(); }).then(function (j) {
        if (j && j.version) ver.textContent = '版本 ' + j.version;
      }).catch(function () {});
    }
    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape') {
        var wm = $('wallpaperMask'), sm = $('settingsMask');
        if (sm && !sm.classList.contains('hidden')) closeSettings();
        else if (wm && !wm.classList.contains('hidden')) closeWallpaper();
        else document.body.classList.remove('nav-open');
      }
    });
  }

  /* —— 壁纸显示：仅搜索 · 单曲（其余视图只看流体光斑） —— */
  function updateWall() {
    var hero = $('hero'), album = $('viewAlbum');
    var tab = document.querySelector('#modeTabs .mode-tab.active');
    var mode = tab ? tab.getAttribute('data-mode') : 'song';
    var onSearch = !!(hero && !hero.classList.contains('hidden'));
    var onAlbum = !!(album && !album.classList.contains('hidden'));
    var on = onSearch && !onAlbum && mode === 'song';
    document.body.classList.toggle('ui-wall-on', on);
    document.body.classList.toggle('ui-not-search', !on);
  }

  /* —— 侧栏状态徽章（只读 DOM，不改 state） —— */
  var BADGE = {
    idle: 'ui-v2/assets/badge/badge_idle_face_108.png',
    downloading: 'ui-v2/assets/badge/badge_downloading_face_108.png',
    done: 'ui-v2/assets/badge/badge_done_face_108.png',
    fail: 'ui-v2/assets/badge/badge_fail_face_108.png'
  };
  var lastBadge = '';
  function updateSideStatus() {
    var badgeImg = $('sideBadge'), name = $('sideStateName'), sub = $('sideStateSub'), cnt = $('navTaskCount');
    if (!badgeImg) return;
    var jb = $('jobsBadge');
    var activeN = 0;
    if (jb && !jb.classList.contains('hidden')) activeN = parseInt(jb.textContent || '0', 10) || 0;
    var pill = $('jobStatusPill');
    var cls = pill ? (' ' + pill.className + ' ') : '';
    var state = 'idle';
    if (activeN > 0) state = 'downloading';
    else if (/\bcompleted\b/.test(cls)) state = 'done';
    else if (/\bfailed\b/.test(cls)) state = 'fail';
    if (lastBadge !== state) {
      lastBadge = state;
      badgeImg.setAttribute('src', BADGE[state]);
    }
    var title = $('jobTitle');
    if (name) name.textContent = state === 'downloading' ? '下载中' : state === 'done' ? '已完成' : state === 'fail' ? '任务失败' : '待机';
    if (sub) sub.textContent = state === 'downloading'
      ? ((title && title.textContent.trim()) || '任务运行中')
      : state === 'done' ? '任务已完成' : state === 'fail' ? '点任务查看详情' : '无任务在跑';
    if (cnt) cnt.textContent = state === 'downloading' ? String(activeN) : '';
    document.body.classList.toggle('ui-has-active-job', state === 'downloading');
  }

  /* —— 跟随封面取色 → 流体光斑 —— */
  var coverTimer = 0;
  function currentCover() {
    var img = $('playerCover');
    if (img && !img.hidden && img.getAttribute('src')) return img.src;
    var big = $('playerBigCover');
    if (big && !big.hidden && big.getAttribute('src')) return big.src;
    return '';
  }
  function applyCover(force) {
    if (!st.followCover) return;
    var cv = $('uiFluid'); if (!cv || !window.IMDFluid || typeof window.IMDFluid.setCover !== 'function') return;
    var src = currentCover();
    if (!src) return;
    if (!force && cv.getAttribute('data-cover-src') === src) return;
    cv.setAttribute('data-cover-src', src);
    window.IMDFluid.setCover(src, '#2C3D6D');
  }
  function scheduleCover() { clearTimeout(coverTimer); coverTimer = setTimeout(function () { applyCover(false); }, 240); }

  /* —— 观察：壁纸视图 / 侧栏 active / 状态徽章 / 封面 —— */
  function observe() {
    if (!window.MutationObserver) return;
    var raf = 0;
    function schedule(fn) { return function () { if (raf) return; raf = requestAnimationFrame(function () { raf = 0; fn(); }); }; }
    var schedWall = schedule(function () { updateWall(); });
    var schedActive = schedule(function () { syncActive(); });
    var schedStatus = schedule(function () { updateSideStatus(); });
    var schedCover = schedule(function () { scheduleCover(); });

    var watch = function (el, opts, fn) { if (el) new MutationObserver(fn).observe(el, opts); };
    ['hero', 'viewAlbum'].forEach(function (id) { watch($(id), { attributes: true, attributeFilter: ['class', 'hidden', 'style'] }, schedWall); });
    var mt = $('modeTabs');
    if (mt) new MutationObserver(schedWall).observe(mt, { attributes: true, subtree: true, attributeFilter: ['class'] });
    ['jobPanel', 'assistantPanel', 'playlistsMask', 'settingsMask', 'modalMask', 'wallpaperMask'].forEach(function (id) {
      watch($(id), { attributes: true, attributeFilter: ['class'] }, schedActive);
    });
    var titleEl = $('modalTitle');
    if (titleEl) new MutationObserver(schedActive).observe(titleEl, { childList: true, characterData: true, subtree: true });
    var jp = $('jobPanel');
    if (jp) new MutationObserver(schedStatus).observe(jp, { childList: true, characterData: true, subtree: true, attributes: true, attributeFilter: ['class', 'style'] });
    var jb = $('jobsBadge');
    if (jb) new MutationObserver(schedStatus).observe(jb, { childList: true, characterData: true, subtree: true, attributes: true, attributeFilter: ['class', 'style'] });
    var pc = $('playerCover');
    if (pc) new MutationObserver(schedCover).observe(pc, { attributes: true, attributeFilter: ['src', 'hidden', 'style'] });
    var pbc = $('playerBigCover');
    if (pbc) new MutationObserver(schedCover).observe(pbc, { attributes: true, attributeFilter: ['src', 'hidden', 'style'] });
  }

  function init() {
    applyAppearance();
    initNav();
    initWallpaper();
    initSettings();
    updateWall();
    syncActive();
    updateSideStatus();
    applyCover(true);
    observe();
    window.__imdUiV2 = { get: function () { return JSON.parse(JSON.stringify(st)); }, openWallpaper: openWallpaper, openSettings: openSettings };
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
