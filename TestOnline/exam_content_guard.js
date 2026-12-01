/* =====================================================================
   exam_content_guard.js — CHẶN CÂU TRÙNG NỘI DUNG / Ý NGOÀI CHƯƠNG TRÌNH / Ý THIẾU NGỮ CẢNH (v1.0) — TestOnline
   File BỔ SUNG: không sửa bất kì file nào đã có. Chỉ móc vào hàm của trang (giống exam_fill_guard.js).

   Nhúng 1 dòng trong TestOline20, ngay SAU exam_fill_guard.js (ghim theo commit):
     <script src="https://cdn.jsdelivr.net/gh/pnhung72/physics-assets@COMMIT/TestOnline/exam_content_guard.js"></script>

   Nguyên nhân gốc đã tìm thấy trong mã trang (TestOline20):
     1. Chế độ "Đúng/Sai tính theo ý" (tfResolveSlots/tfCollectItems) ghép 4 ý từ các câu gốc khác nhau,
        câu dẫn bị thay bằng dòng chung "Xét tính đúng/sai của các phát biểu sau:". Khoá chống lặp chỉ là
        "ID câu#số ý" nên cùng một nội dung nằm ở 2 bản ghi khác ID vẫn lọt vào cùng một câu.
     2. Khi thiếu ý, trang tự "nới lỏng" bộ lọc độc lập (TF_STRICT_INDEPENDENT = tắt) và lấy ý của câu có
        phần dẫn dài / có số — là những ý phụ thuộc ngữ cảnh ("Công thức sử dụng là…", "Đồ thị là…").
     3. Khi bật chế độ theo ý, trang BỎ QUA bước chống trùng nội dung (generateTestWithNoDuplicates).
     4. exam_qa_gate.js chỉ CẢNH BÁO (W) khi hai câu trùng đề bài trong cùng mã, nên đề vẫn được xuất.
     5. Không có bước nào kiểm tra "ý này có thuộc chương trình lớp đang kiểm tra không".

   File này làm 4 việc:
     A. tfCollectItems: loại ý trùng NỘI DUNG (không chỉ trùng ID); loại ý chứa nội dung ngoài chương trình
        của lớp; ưu tiên ý tự đứng được (không phụ thuộc câu dẫn đã bị bỏ).
     B. tfResolveSlots: sau khi ghép, rà lại lần cuối và báo ý nào còn thiếu ngữ cảnh / trùng.
     C. generateOriginalExamFromMatrix: sau khi đề gốc đủ câu, loại câu trùng nội dung (đề bài + đáp án,
        bất kể thứ tự đáp án) và câu ngoài chương trình, rồi bù bằng câu khác cùng ô ma trận trong ngân hàng.
     D. Cảnh báo câu "gần trùng ý" (cùng dạng, đổi tên vật/số) để bạn xem — không tự xoá.

   Lỗi của file này không làm hỏng việc tạo đề: mọi bước đều bọc try/catch, lỗi thì bỏ qua và ghi Console.
   Tuỳ chỉnh (đặt TRƯỚC khi nạp file này):
     window.EXAMCONTENT_CONFIG = {
       ctxMode: 'prefer',                 // 'prefer' (mặc định): ưu tiên ý tự đứng được, hết thì vẫn dùng + cảnh báo
                                          // 'block': chặn hẳn ý phụ thuộc ngữ cảnh
       scope: { '10': [ /từ khoá cần cấm/i, 'hoặc chuỗi thường' ] }   // CỘNG THÊM vào danh sách mặc định
     };
   ===================================================================== */
(function () {
  'use strict';
  if (window.EXAMCONTENT) return;

  /* ------------------------------------------------------------------ */
  /* Cấu hình                                                            */
  /* ------------------------------------------------------------------ */
  var CFG = {
    ctxMode: 'prefer',
    minStemLen: 25,          // đề bài ngắn hơn mức này không dùng để kết luận trùng
    dupOptsJaccard: 0.75,    // cùng đề bài + tập đáp án giống ≥ mức này => trùng
    dupStemJaccard: 0.85,    // đề bài gần giống ≥ mức này (và đáp án giống ≥ 0.5) => trùng
    nearStemJaccard: 0.5,    // đề bài giống ≥ mức này nhưng < dupStemJaccard => chỉ cảnh báo "gần trùng ý"
    minItemLen: 15,          // ý Đúng/Sai ngắn hơn mức này không dùng để kết luận trùng
    notify: true,
    /* Nội dung KHÔNG thuộc chương trình của lớp (Vật lí). Khoá = lớp. Chỉnh thoải mái. */
    scope: {
      '10': [
        /con\s*lắc/,
        /dao\s*động\s*điều\s*hò[aà]/,
        /chu\s*k[ìỳi]\s*(của\s*)?(dao\s*động|con\s*lắc)/,
        /tần\s*số\s*(của\s*)?dao\s*động/,
        /biên\s*độ\s*dao\s*động/,
        /4\s*π\s*(²|\^\s*\{?2\}?)/,
        /4\s*\\pi/,
        /sóng\s*(cơ|điện\s*từ|dừng|âm)/,
        /điện\s*trường/,
        /từ\s*trường/,
        /cảm\s*ứng\s*điện\s*từ/,
        /dòng\s*điện\s*xoay\s*chiều/,
        /hạt\s*nhân/,
        /phóng\s*xạ/,
        /khí\s*lí\s*tưởng/,
        /định\s*luật\s*(boyle|charles|boyle\s*-\s*mariotte)/
      ]
    },
    /* Ý Đúng/Sai mở đầu bằng cụm này là ý PHỤ THUỘC câu dẫn (câu dẫn bị bỏ khi ghép ý). */
    context: [
      /^công\s*thức\s*(sử\s*dụng|trên|này|tính\s*được)/,
      /^đồ\s*thị\s*(là|có|này|trên|biểu\s*diễn)/,
      /^độ\s*dốc\s*của\s*đồ\s*thị/,
      /^(kết\s*quả|giá\s*trị|đại\s*lượng)\s*(này|trên|đo\s*được|thu\s*được)/,
      /^(số\s*liệu|bảng\s*số\s*liệu)/,
      /^(vật|xe|chất\s*điểm|hai\s*vật)\s*(này|trên)/
    ]
  };
  (function mergeUser() {
    var u = window.EXAMCONTENT_CONFIG; if (!u) return;
    Object.keys(u).forEach(function (k) {
      if (k === 'scope' && u.scope) {
        Object.keys(u.scope).forEach(function (g) {
          CFG.scope[g] = (CFG.scope[g] || []).concat((u.scope[g] || []).map(function (x) {
            return x instanceof RegExp ? x : new RegExp(String(x).replace(/[.*+?^${}()|[\]\\]/g, '\\$&'));
          }));
        });
      } else if (k === 'context' && u.context) {
        CFG.context = CFG.context.concat(u.context);
      } else CFG[k] = u[k];
    });
  })();

  /* ------------------------------------------------------------------ */
  /* Chuẩn hoá văn bản                                                   */
  /* ------------------------------------------------------------------ */
  function plain(s) {
    return String(s == null ? '' : s).replace(/<[^>]*>/g, ' ').replace(/&nbsp;/g, ' ').replace(/\$/g, '')
      .normalize('NFC').toLowerCase();
  }
  function key(s) { return plain(s).replace(/[.,;:!?()\[\]{}"'“”‘’]/g, ' ').replace(/\s+/g, ' ').trim(); }
  function toks(s) { return key(s).split(' ').filter(function (w) { return w.length > 1; }); }
  function jacc(a, b) {
    if (!a.length || !b.length) return 0;
    var A = {}, B = {}, i, inter = 0, uni = 0, k;
    for (i = 0; i < a.length; i++) A[a[i]] = 1;
    for (i = 0; i < b.length; i++) B[b[i]] = 1;
    for (k in A) { uni++; if (B[k]) inter++; }
    for (k in B) if (!A[k]) uni++;
    return uni ? inter / uni : 0;
  }
  function nType(t) { return t === 'essay-multi' ? 'essay_multi' : t; }
  function say(msg, kind) {
    try { console.warn('[EXAMCONTENT] ' + msg); } catch (e) {}
    if (!CFG.notify) return;
    try { if (typeof showNotification === 'function') showNotification(msg, kind || 'warning'); } catch (e) {}
  }

  /* ------------------------------------------------------------------ */
  /* Phạm vi chương trình + ngữ cảnh                                     */
  /* ------------------------------------------------------------------ */
  function scopeHit(text, grade) {
    var list = CFG.scope[String(grade)]; if (!list || !list.length) return '';
    var t = plain(text);
    for (var i = 0; i < list.length; i++) { var m = t.match(list[i]); if (m) return m[0].trim(); }
    return '';
  }
  function needsContext(text) {
    var t = plain(text).replace(/\s+/g, ' ').trim();
    for (var i = 0; i < CFG.context.length; i++) if (CFG.context[i].test(t)) return true;
    return false;
  }

  /* ------------------------------------------------------------------ */
  /* Dấu vân tay câu hỏi                                                 */
  /* ------------------------------------------------------------------ */
  function stemOf(q) { return q.questionText || q.mainQuestion || q.question || ''; }
  function arr(x) { return Array.isArray(x) ? x : []; }
  function choiceKeys(q) {
    return arr(q.choices).map(function (c) { return key(c && (c.choice != null ? c.choice : c.text) || ''); }).filter(Boolean);
  }
  function subKeys(q) { return arr(q.subQuestions).map(function (s) { return key(s && s.question); }).filter(Boolean); }
  function fullText(q) {
    return [stemOf(q)].concat(arr(q.choices).map(function (c) { return c && (c.choice != null ? c.choice : c.text) || ''; }))
      .concat(arr(q.subQuestions).map(function (s) { return s && s.question || ''; })).join(' ');
  }
  function fp(q) {
    var st = key(stemOf(q));
    return {
      q: q, type: nType(q.type), stem: st, stemT: toks(stemOf(q)),
      opts: choiceKeys(q).sort(), subs: subKeys(q), concept: String(q.concept || q.conceptId || '')
    };
  }
  /** Trả về lí do nếu A và B trùng nội dung; '' nếu không. */
  function dupReason(a, b) {
    if (a.concept && a.concept === b.concept) return 'cùng khái niệm (' + a.concept + ')';
    if (a.type === 'trueFalse' || b.type === 'trueFalse') {
      if (a.type !== b.type) return '';
      for (var i = 0; i < a.subs.length; i++) {
        if (a.subs[i].length >= CFG.minItemLen && b.subs.indexOf(a.subs[i]) >= 0) return 'trùng ý Đúng/Sai: "' + a.subs[i].slice(0, 50) + '…"';
      }
      return '';
    }
    if (a.type !== b.type) return '';
    if (a.stem.length < CFG.minStemLen || b.stem.length < CFG.minStemLen) return '';
    var oj = (a.opts.length && b.opts.length) ? jacc(a.opts, b.opts) : 1;
    if (a.stem === b.stem && oj >= CFG.dupOptsJaccard) return 'trùng đề bài và đáp án (đáp án chỉ đổi thứ tự)';
    var sj = jacc(a.stemT, b.stemT);
    if (sj >= CFG.dupStemJaccard && oj >= 0.5) return 'gần như trùng đề bài (' + Math.round(sj * 100) + '%)';
    return '';
  }
  function nearReason(a, b) {
    if (a.type !== b.type || a.type === 'trueFalse') return '';
    if (a.stem.length < CFG.minStemLen || b.stem.length < CFG.minStemLen) return '';
    var sj = jacc(a.stemT, b.stemT);
    if (sj >= CFG.nearStemJaccard && sj < CFG.dupStemJaccard) return 'cùng dạng, chỉ đổi tên vật/số (' + Math.round(sj * 100) + '% từ giống nhau)';
    return '';
  }

  /* ------------------------------------------------------------------ */
  /* Quét một đề                                                         */
  /* ------------------------------------------------------------------ */
  var PARTS = ['I', 'II', 'III', 'IV'];
  function allQs(exam) {
    var a = [];
    PARTS.forEach(function (p) { arr(exam && exam.parts && exam.parts[p]).forEach(function (q, i) { if (q) a.push({ part: p, idx: i, q: q }); }); });
    return a;
  }
  /** Tìm câu cần loại (bad) và câu chỉ cần cảnh báo (warn). Không sửa đề. */
  function check(exam) {
    var kept = [], bad = [], warn = [];
    allQs(exam).forEach(function (it) {
      var q = it.q, f = fp(q), why = '', hit = scopeHit(fullText(q), q.grade);
      if (hit) why = 'ngoài chương trình lớp ' + q.grade + ' ("' + hit + '")';
      for (var i = 0; !why && i < kept.length; i++) {
        var r = dupReason(f, kept[i]);
        if (r) why = r + ' — trùng với câu ' + (kept[i].q.number || ('#' + (i + 1)));
      }
      if (why) {
        if (q._composite) warn.push({ part: it.part, q: q, why: why });   // câu Đúng/Sai ghép ý: chỉ báo, ý đã được lọc ở tfCollectItems
        else bad.push({ part: it.part, q: q, why: why });
        if (q._composite) kept.push(f);
        return;
      }
      for (var j = 0; j < kept.length; j++) {
        var n = nearReason(f, kept[j]);
        if (n) { warn.push({ part: it.part, q: q, why: 'gần trùng ý với câu ' + (kept[j].q.number || '?') + ': ' + n }); break; }
      }
      kept.push(f);
    });
    return { bad: bad, warn: warn };
  }

  /* ------------------------------------------------------------------ */
  /* Bù câu thay thế (tự đủ, không phụ thuộc biến nội bộ của file khác)  */
  /* ------------------------------------------------------------------ */
  function bank() { try { return Object.keys(allQuestions || {}).map(function (k) { return allQuestions[k]; }); } catch (e) { return []; } }
  function lessonOfQ(q) {
    if (q.lesson !== undefined && q.lesson !== null && String(q.lesson) !== '') return String(q.lesson);
    var m = String(q.topic || '').match(/(\d+)/); return m ? m[1] : '';
  }
  function sameLesson(q, lesson) { try { return examSameLesson(q, lesson); } catch (e) { return lessonOfQ(q) === String(lesson); } }
  function usedIds(exam) {
    var s = {};
    allQs(exam).forEach(function (it) {
      var q = it.q; s[q.ID] = 1; if (q._srcId != null) s[q._srcId] = 1;
      arr(q.subQuestions).forEach(function (x) { if (x && x._srcId != null) s[x._srcId] = 1; });
    });
    return s;
  }
  function renumber(exam) {
    var n = 1; exam.partRanges = {};
    PARTS.forEach(function (pk) {
      var a = exam.parts[pk];
      if (a && a.length) { exam.partRanges[pk] = { start: n, end: n + a.length - 1, count: a.length }; a.forEach(function (q) { q.number = n++; }); }
    });
  }
  function slotOfQ(q) { return [q.grade, q.chapter, lessonOfQ(q)].join('_') + '|' + nType(q.type) + '|' + String(q.level || '').toUpperCase(); }

  function refill(exam, removed, bannedIds) {
    var added = [], failed = [], pool = bank();
    var clean = (typeof cleanQuestionText === 'function') ? cleanQuestionText : function (x) { return x; };
    removed.forEach(function (b) {
      var q0 = b.q, used = usedIds(exam), keptFps = allQs(exam).map(function (it) { return fp(it.q); });
      var cands = pool.filter(function (c) {
        if (!c || c._borrowed || used[c.ID] || bannedIds[c.ID]) return false;
        if (String(c.grade) !== String(q0.grade) || String(c.chapter) !== String(q0.chapter) || !sameLesson(c, lessonOfQ(q0))) return false;
        if (nType(c.type) !== nType(q0.type) || String(c.level || '').toUpperCase() !== String(q0.level || '').toUpperCase()) return false;
        if (scopeHit(fullText(c), c.grade)) return false;
        var f = fp(c);
        for (var i = 0; i < keptFps.length; i++) if (dupReason(f, keptFps[i])) return false;
        return true;
      });
      if (!cands.length) { failed.push(b); return; }
      var pick = cands[Math.floor(Math.random() * cands.length)];
      var part = window.ExamRules && window.ExamRules.partOf(pick.type);
      if (!part) { failed.push(b); return; }
      exam.parts[part] = exam.parts[part] || [];
      exam.parts[part].push(Object.assign({}, pick, {
        _slot: slotOfQ(pick), questionText: clean(pick.mainQuestion || pick.question || ''),
        choices: pick.choices || [], subQuestions: pick.subQuestions || [], answer: pick.answer || '', parts: pick.parts || {},
        score: window.ExamRules.pointsOf(pick.type)
      }));
      added.push(pick.ID);
    });
    return { added: added, failed: failed };
  }

  /** Rà một đề gốc: loại câu trùng / ngoài chương trình, bù câu thay thế. */
  function processExam(exam, code) {
    if (!exam || !exam.parts) return exam;
    var res = check(exam);
    var report = { code: code, removed: [], added: [], failed: [], warn: [] };
    if (res.bad.length) {
      var banned = {};
      res.bad.forEach(function (b) {
        banned[b.q.ID] = 1;
        var arr1 = exam.parts[b.part], i = arr1.indexOf(b.q);
        if (i >= 0) arr1.splice(i, 1);
        report.removed.push({ id: b.q.ID, why: b.why });
      });
      var r = refill(exam, res.bad, banned);
      report.added = r.added; report.failed = r.failed.map(function (b) { return { id: b.q.ID, why: b.why }; });
      try { renumber(exam); } catch (e) {}
      try { if (window.AIPROG && window.AIPROG.reconcile) window.AIPROG.reconcile(exam, code); } catch (e) {}
      var lines = report.removed.map(function (x) { return x.id + ': ' + x.why; });
      say('Đề ' + (code || '') + ': đã loại ' + report.removed.length + ' câu (' + lines.slice(0, 3).join(' | ') + (lines.length > 3 ? ' …' : '') + '), bù được ' + report.added.length + '.' +
        (report.failed.length ? ' CÒN THIẾU ' + report.failed.length + ' câu vì ngân hàng không có câu thay phù hợp.' : ''), report.failed.length ? 'error' : 'warning');
    }
    report.warn = res.warn.map(function (w) { return { id: w.q.ID, why: w.why }; });
    if (report.warn.length) say('Đề ' + (code || '') + ' cần xem lại: ' + report.warn.slice(0, 3).map(function (w) { return w.id + ' — ' + w.why; }).join(' | ') + (report.warn.length > 3 ? ' …' : ''), 'warning');
    exam._contentGuard = report;
    (window.EXAMCONTENT.reports = window.EXAMCONTENT.reports || []).push(report);
    return exam;
  }

  /* ------------------------------------------------------------------ */
  /* Móc vào trang                                                       */
  /* ------------------------------------------------------------------ */
  function installTFCollect() {
    var orig = window.tfCollectItems;
    if (typeof orig !== 'function' || orig.__ecg) return false;
    var w = function (lessonQs, level, usedKeys, loose) {
      var items = orig.apply(this, arguments) || [], out = [];
      items.forEach(function (it) {
        var q = it.q, txt = stemOf(q) + ' ' + (it.s && it.s.question);
        if (scopeHit(txt, q.grade)) return;                              // ngoài chương trình
        var ck = 'C:' + key(it.s && it.s.question);                      // khoá THEO NỘI DUNG
        if (usedKeys && usedKeys.has(ck)) return;                        // đã có ý cùng nội dung trong đề
        it.key = ck;                                                     // tfResolveSlots sẽ ghi khoá này vào usedKeys
        out.push(it);
      });
      if (!usedKeys) return out;                                         // lời gọi chỉ để ĐẾM: giữ nguyên số ý khả dụng
      var free = out.filter(function (it) { return !needsContext(it.s && it.s.question); });
      if (CFG.ctxMode === 'block') return free;
      if (!loose) return (free.length || window.TF_STRICT_INDEPENDENT === true) ? (free.length ? free : out) : free;
      return free.length ? free : out;
    };
    w.__ecg = true; w.__orig = orig;
    window.tfCollectItems = w;
    try { (0, eval)('tfCollectItems = window.tfCollectItems'); } catch (e) {}
    return window.tfCollectItems === w;
  }
  function installTFResolve() {
    var orig = window.tfResolveSlots;
    if (typeof orig !== 'function' || orig.__ecg) return false;
    var w = function () {
      var res = orig.apply(this, arguments), seen = {}, ctx = [], dup = [];
      (res || []).forEach(function (q) {
        arr(q.subQuestions).forEach(function (s) {
          var k = key(s && s.question);
          if (k.length >= CFG.minItemLen) { if (seen[k]) dup.push(k.slice(0, 40)); seen[k] = 1; }
          if (needsContext(s && s.question)) ctx.push((s._srcId != null ? s._srcId : '?') + '#' + ((s._srcIdx | 0) + 1));
        });
      });
      if (dup.length) say('Đúng/Sai: vẫn còn ý trùng nội dung: "' + dup.join('", "') + '". Hãy xoá/đổi ý này.', 'error');
      if (ctx.length) say('Đúng/Sai: ' + ctx.length + ' ý có thể phụ thuộc câu dẫn đã bị bỏ khi ghép (nguồn: ' + ctx.join(', ') + '). Nên thay ý khác hoặc bật "Chỉ dùng ý độc lập".', 'warning');
      return res;
    };
    w.__ecg = true; w.__orig = orig;
    window.tfResolveSlots = w;
    try { (0, eval)('tfResolveSlots = window.tfResolveSlots'); } catch (e) {}
    return window.tfResolveSlots === w;
  }
  var tries = 0;
  function installExam() {
    var orig = window.generateOriginalExamFromMatrix;
    if (typeof orig !== 'function' || orig.__ecg) return !!(orig && orig.__ecg);
    if (!orig.__exg && tries < 20) return false;                         // đợi exam_fill_guard.js móc xong để mình chạy SAU nó
    var w = async function (code) {
      var ex = await orig.apply(this, arguments);
      try { processExam(ex, code); } catch (e) { console.warn('EXAMCONTENT:', e); }
      return ex;
    };
    w.__ecg = true; w.__orig = orig;
    window.generateOriginalExamFromMatrix = w;
    return true;
  }

  window.EXAMCONTENT = {
    version: '1.0', config: CFG, check: check, processExam: processExam,
    scopeHit: scopeHit, needsContext: needsContext, key: key, fingerprint: fp, dupReason: dupReason
  };

  var okA = false, okB = false, okC = false;
  (function go() {
    tries++;
    try { okA = okA || installTFCollect(); } catch (e) { console.warn('EXAMCONTENT tfCollectItems:', e); }
    try { okB = okB || installTFResolve(); } catch (e) { console.warn('EXAMCONTENT tfResolveSlots:', e); }
    try { okC = okC || installExam(); } catch (e) { console.warn('EXAMCONTENT generateOriginalExamFromMatrix:', e); }
    if (!(okA && okB && okC) && tries < 40) setTimeout(go, 500);
    else if (!(okA && okB && okC)) console.warn('exam_content_guard.js: chưa móc được ' + [!okA && 'tfCollectItems', !okB && 'tfResolveSlots', !okC && 'generateOriginalExamFromMatrix'].filter(Boolean).join(', '));
    else console.log('[EXAMCONTENT] v1.0 đã kích hoạt.');
  })();
})();
