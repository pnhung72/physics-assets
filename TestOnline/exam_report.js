/*! exam_report.js (v1.0) — BÁO CÁO KIỂM SOÁT ĐỀ + ĐÁP ÁN cho TestOline
 *  File BỔ SUNG, không sửa file khác (trừ 1 dòng trong exam_qa_gate.js để lấy được báo cáo gồm cả kết quả AI).
 *
 *  Nhúng 1 dòng, SAU exam_qa_gate.js (ghim theo commit):
 *    <script src="https://cdn.jsdelivr.net/gh/pnhung72/physics-assets@COMMIT/TestOnline/exam_report.js"></script>
 *
 *  Việc làm: bọc ExamQA.gate. Sau mỗi lần kiểm tra (trước khi xuất đề), gom kết quả thành 1 file
 *  BaoCao_KiemSoat_<ngày giờ>.txt gồm 3 nhóm:
 *    1. CHÍNH XÁC KHOA HỌC     2. ĐỊNH DẠNG – CHÍNH TẢ     3. ĐÚNG QUY CHẾ – QUY ĐỊNH
 *  mỗi mục có: mức độ, mã đề, phần, câu, ID, lý do, cách xem lại; cuối file có khối "NHỜ AI SOÁT" cho từng nhóm.
 *
 *  Tuỳ chỉnh (đặt TRƯỚC khi nạp file này):
 *    window.EXAMREPORT_CFG = {
 *      structure: { I:{n:18,pt:0.25}, II:{n:4,pt:1}, III:{n:6,pt:0.25}, IV:{n:0,pt:0} },  // null = không kiểm cấu trúc
 *      totalPoints: 10,
 *      limits: { B:[20,80], H:[10,50], VD:[0,30], VDC:[0,10] },   // % điểm theo mức độ
 *      download: true,      // tự tải file báo cáo
 *      onBlocked: true      // vẫn tải báo cáo khi người dùng chọn "Quay lại sửa"
 *    };
 *  Lỗi của file này không làm hỏng việc xuất đề (mọi bước bọc try/catch).
 */
(function (root) {
  'use strict';
  if (root.ExamReport) return;

  var CFG = Object.assign({
    structure: { I: { n: 18, pt: 0.25 }, II: { n: 4, pt: 1 }, III: { n: 6, pt: 0.25 }, IV: { n: 0, pt: 0 } },
    totalPoints: 10,
    limits: { B: [20, 80], H: [10, 50], VD: [0, 30], VDC: [0, 10] },
    download: true,
    onBlocked: true,
    maxPromptItems: 40
  }, root.EXAMREPORT_CFG || {});

  var PARTS = ['I', 'II', 'III', 'IV'];
  var SOL_KEYS = ['solution', 'explanation', 'loiGiai', 'huongDan'];
  var G_SCI = 'sci', G_FMT = 'fmt', G_REG = 'reg';
  var G_NAME = { sci: '1. CHÍNH XÁC KHOA HỌC', fmt: '2. ĐỊNH DẠNG – CHÍNH TẢ', reg: '3. ĐÚNG QUY CHẾ – QUY ĐỊNH CHUYÊN MÔN' };

  /* ---- phân nhóm theo mã lỗi của ExamQA (mã lạ: đoán theo nhãn / nội dung) ---- */
  var CODE_GROUP = {
    solmismatch: G_SCI, mc1: G_SCI, noans: G_SCI, tfval: G_SCI, tfsame: G_SCI, dupchoice: G_SCI, ansnum: G_SCI,
    empty: G_FMT, prefix: G_FMT, chprefix: G_FMT, shuffle: G_FMT, math: G_FMT, variant: G_FMT, decimal: G_FMT, duptext: G_FMT,
    mc4: G_REG, tf4: G_REG, ans4: G_REG, count: G_REG, level: G_REG, dupcode: G_REG, dupid: G_REG, samevariant: G_REG, abcd: G_REG, none: G_REG, type: G_REG
  };
  var WHY = {
    solmismatch: 'Đối chiếu lời giải với đáp án đang được đánh dấu đúng; có thể do xáo trộn phương án làm lệch nhãn.',
    mc1: 'Mở câu trong ngân hàng, kiểm tra đúng 1 phương án được đánh dấu đúng.',
    noans: 'Bổ sung đáp án trong ngân hàng câu hỏi.',
    tfval: 'Sửa giá trị đáp án của ý về Đúng hoặc Sai.',
    tfsame: 'Cả 4 ý cùng đáp án: kiểm tra có phải sai sót khi soạn không.',
    dupchoice: 'Hai phương án giống nhau: sửa để chỉ có 1 đáp án đúng.',
    ansnum: 'Phiếu trả lời ngắn chỉ nhận số: sửa đáp án về dạng số.',
    empty: 'Điền nội dung còn thiếu hoặc loại câu khỏi ma trận.',
    prefix: 'Xoá tiền tố "Câu N:" trong đề bài.',
    chprefix: 'Xoá tiền tố "A." trong phương án.',
    shuffle: 'Viết lại phương án để không tham chiếu phương án khác.',
    math: 'Mở công thức, kiểm tra ngoặc, dấu $ và cú pháp LaTeX.',
    variant: 'Thống nhất một cách viết trong cả gói đề.',
    decimal: 'Thống nhất dấu thập phân trong cả gói đề.',
    duptext: 'Hai câu cùng đề bài trong một mã: thay một câu.',
    mc4: 'Trắc nghiệm phải đủ 4 phương án.',
    tf4: 'Đúng/Sai phải đủ 4 ý.',
    ans4: 'Phiếu trả lời ngắn chỉ có 4 ô.',
    count: 'Các mã đề phải cùng số câu mỗi phần.',
    level: 'Các mã đề phải cùng phân bố mức độ nhận thức.',
    dupcode: 'Mỗi mã đề phải duy nhất.',
    dupid: 'Một câu không được dùng 2 lần trong cùng đề.',
    samevariant: 'Hai mã giống hệt nhau không chống chép bài.',
    abcd: 'Đáp án Phần I lệch về một nhãn: kiểm tra việc xáo trộn.'
  };

  /* ------------------------------ tiện ích ------------------------------ */
  function arr(a) { return Array.isArray(a) ? a : []; }
  function firstOf(a) { return Array.isArray(a) ? a[0] : a; }
  function typeOf(q) { return q && q.type === 'essay-multi' ? 'essay_multi' : (q ? q.type : ''); }
  function plain(s) {
    return String(s == null ? '' : s).replace(/<img[^>]*>/gi, ' [HÌNH] ').replace(/<[^>]+>/g, ' ')
      .replace(/&nbsp;/gi, ' ').replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&amp;/g, '&').replace(/\s+/g, ' ').trim();
  }
  function cut(s, n) { s = String(s == null ? '' : s); return s.length > n ? s.slice(0, n) + '…' : s; }
  function exLabel(ex, n) { return (ex && ex.code != null && ex.code !== '') ? ex.code : (ex && (ex.name || ex.id)) || ('#' + ((n || 0) + 1)); }
  function stemOf(q) { return q.mainQuestion || q.question || q.questionText || ''; }
  function solOf(q) { for (var i = 0; i < SOL_KEYS.length; i++) if (typeof q[SOL_KEYS[i]] === 'string' && q[SOL_KEYS[i]].trim()) return q[SOL_KEYS[i]]; return ''; }
  function isTrue(v) { if (v === true || v === 1) return true; return ['true', 'đúng', 'dung', 'đ', '1'].indexOf(String(v == null ? '' : v).toLowerCase().trim()) !== -1; }
  function whereOf(lab, p, i, q) { return 'Mã ' + lab + ' · Phần ' + p + ' · Câu ' + (i + 1) + (q && q.ID ? ' (ID ' + q.ID + ')' : ''); }
  function pad(n) { return (n < 10 ? '0' : '') + n; }
  function stamp(d) { return d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate()) + '_' + pad(d.getHours()) + '-' + pad(d.getMinutes()) + '-' + pad(d.getSeconds()); }
  function vnDate(d) { return pad(d.getDate()) + '/' + pad(d.getMonth() + 1) + '/' + d.getFullYear() + ' ' + pad(d.getHours()) + ':' + pad(d.getMinutes()); }

  function listOf(pkgs) { return arr(pkgs).filter(function (e) { return e && e.parts; }); }

  function indexQuestions(list) {
    var map = {};
    list.forEach(function (ex, n) {
      var lab = exLabel(ex, n);
      PARTS.forEach(function (p) {
        arr(ex.parts[p]).forEach(function (q, i) { if (q) map[whereOf(lab, p, i, q)] = { q: q, lab: lab, part: p, idx: i }; });
      });
    });
    return map;
  }

  function lookup(map, where) {
    if (map[where]) return map[where];
    var m = /Mã\s+(\S+)\s+·\s+Phần\s+(\S+)\s+·\s+Câu\s+(\d+)/.exec(String(where));
    if (!m) return null;
    var k = Object.keys(map);
    for (var i = 0; i < k.length; i++) {
      var e = map[k[i]];
      if (String(e.lab) === m[1] && e.part === m[2] && e.idx === Number(m[3]) - 1) return e;
    }
    return null;
  }

  function groupOf(item) {
    var code = String(item.code || '');
    if (/^ai/i.test(code)) return /chính tả|dấu|viết hoa|dùng từ|ngữ pháp|câu văn|khoảng trắng/i.test(item.msg || '') ? G_FMT : G_SCI;
    if (CODE_GROUP[code]) return CODE_GROUP[code];
    var cat = String(item.cat || '');
    if (/khoa|đơn vị|đáp án|lời giải/i.test(cat)) return G_SCI;
    if (/cấu trúc|quy|số lượng|ma trận/i.test(cat)) return G_REG;
    return G_FMT;
  }

  /* ------------------------ kiểm tra bổ sung của file này ------------------------ */
  var PH = /transparent\.(gif|png)|blank\.(gif|png)|^about:blank/i;
  function imgTags(html) { return String(html == null ? '' : html).match(/<img\b[^>]*>/gi) || []; }
  function srcOf(tag) { var m = tag.match(/\ssrc\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))/i); return m ? String(m[1] || m[2] || m[3] || '').trim() : ''; }
  function htmlFields(q) {
    var out = [stemOf(q)];
    arr(q.choices).forEach(function (c) { out.push((c && (c.choice || c.text)) || ''); });
    arr(q.subQuestions).forEach(function (s) { out.push((s && s.question) || ''); });
    SOL_KEYS.forEach(function (k) { if (typeof q[k] === 'string') out.push(q[k]); });
    return out;
  }
  var FIG_REF = /(hình\s*(vẽ|bên|dưới|trên|sau)|đồ\s*thị\s*(bên|dưới|sau|trên)|như\s*(hình|đồ\s*thị)|theo\s*(hình|đồ\s*thị)|sơ\s*đồ\s*(bên|dưới|sau))/i;

  function extraChecks(list, add, map) {
    var S = CFG.structure, doneId = {};
    function once(code, q) { if (q.ID == null) return true; var k = code + '#' + q.ID; if (doneId[k]) return false; doneId[k] = 1; return true; }
    list.forEach(function (ex, n) {
      var lab = exLabel(ex, n);
      // --- cấu trúc đề theo quy chế ---
      if (S) {
        var total = 0, byLevel = { B: 0, H: 0, VD: 0, VDC: 0 }, noLevel = 0;
        PARTS.forEach(function (p) {
          var cnt = arr(ex.parts[p]).filter(Boolean).length, rule = S[p];
          if (!rule) return;
          if (cnt !== rule.n) add('E', G_REG, 'cfg-count', 'Mã ' + lab + ' · Phần ' + p, 'có ' + cnt + ' câu, quy chế cấu hình là ' + rule.n + ' câu.', 'Điều chỉnh ma trận hoặc chỉnh EXAMREPORT_CFG.structure nếu quy chế năm nay khác.');
          arr(ex.parts[p]).forEach(function (q) {
            if (!q) return;
            total += rule.pt;
            var L = String(q.level || '').toUpperCase().trim();
            if (byLevel[L] !== undefined) byLevel[L] += rule.pt; else noLevel++;
          });
        });
        if (Math.abs(total - CFG.totalPoints) > 1e-6) add('E', G_REG, 'cfg-total', 'Mã ' + lab, 'tổng điểm tính theo cấu hình = ' + total + ' (cần ' + CFG.totalPoints + ').', 'Kiểm tra số câu và điểm mỗi câu.');
        if (noLevel) add('W', G_REG, 'cfg-nolevel', 'Mã ' + lab, noLevel + ' câu không có mức độ nhận thức (B/H/VD/VDC), không tính được tỉ lệ.', 'Gán mức độ cho câu trong ngân hàng.');
        if (total > 0) Object.keys(CFG.limits).forEach(function (L) {
          var pc = byLevel[L] * 100 / total, lim = CFG.limits[L];
          if (pc < lim[0] - 1e-6 || pc > lim[1] + 1e-6) add('W', G_REG, 'cfg-level', 'Mã ' + lab, 'mức ' + L + ' chiếm ' + (Math.round(pc * 10) / 10) + '% điểm, ngoài khoảng ' + lim[0] + '–' + lim[1] + '%.', 'Xem lại ma trận mức độ.');
        });
      }
      // --- thiếu câu so với ma trận (từ exam_fill_guard) ---
      try {
        if (!ex.isShuffled && root.EXAMGUARD && root.EXAMGUARD.computeShort) {
          var info = root.EXAMGUARD.computeShort(ex);
          if (info && info.short && info.short.length) add('E', G_REG, 'short', 'Mã ' + lab, 'còn thiếu ' + info.short.length + ' ô so với ma trận: ' + cut(JSON.stringify(info.short.slice(0, 3)), 200), 'Đăng nhập Admin để AI tạo câu thiếu, hoặc bổ sung ngân hàng.');
        }
      } catch (e) {}
      // --- từng câu: hình hỏng, nhắc hình mà không có hình, thiếu lời giải ---
      PARTS.forEach(function (p) {
        arr(ex.parts[p]).forEach(function (q, i) {
          if (!q) return;
          var where = whereOf(lab, p, i, q), fields = htmlFields(q), all = fields.join(' ');
          var bad = 0, tags = [];
          fields.forEach(function (f) { imgTags(f).forEach(function (t) { tags.push(t); if (!srcOf(t) || PH.test(srcOf(t))) bad++; }); });
          if (bad && once('img', q)) add('E', G_FMT, 'img', where, bad + ' hình đang là ảnh giữ chỗ/không có đường dẫn nên file Word sẽ thiếu hình.', 'Mở Hình thiếu (hinh_thieu.js) để bổ sung.');
          if (once('figref', q) && !tags.length && !/<table/i.test(all) && FIG_REF.test(plain(stemOf(q)))) add('W', G_SCI, 'figref', where, 'đề bài nhắc đến hình/đồ thị nhưng câu không có ảnh hoặc bảng.', 'Xem câu: có thể thiếu hình, học sinh không đủ dữ kiện.');
          if (once('nosol', q) && !plain(solOf(q)) && typeOf(q) !== 'trueFalse') add('W', G_SCI, 'nosol', where, 'chưa có lời giải/hướng dẫn, không có cơ sở đối chiếu đáp án.', 'Bổ sung lời giải trong ngân hàng.');
        });
      });
    });
  }

  /* ------------------------------ dựng báo cáo ------------------------------ */
  function renderQ(e) {
    var q = e.q, t = typeOf(q), L = [];
    L.push('   Đề: ' + cut(plain(stemOf(q)), 600));
    if (t === 'multipleChoice') arr(q.choices).forEach(function (c, i) {
      var ok = c && (c.isCorrect === true || isTrue(c.answer));
      L.push('   ' + 'ABCDEF'.charAt(i) + (ok ? ' (ĐÁP ÁN) ' : ' ') + cut(plain(c && (c.choice || c.text)), 220));
    });
    else if (t === 'trueFalse') arr(q.subQuestions).forEach(function (s, i) {
      L.push('   ' + String.fromCharCode(97 + i) + ') [' + (s && isTrue(s.answer) ? 'Đúng' : 'Sai') + '] ' + cut(plain(s && s.question), 260));
    });
    else L.push('   Đáp án: ' + cut(plain(firstOf(q.answer)), 120));
    var sol = plain(solOf(q));
    L.push('   Lời giải đang lưu: ' + (sol ? cut(sol, 500) : '(chưa có)'));
    return L.join('\n');
  }

  function build(pkgs, rep, ctx) {
    ctx = ctx || {};
    var list = listOf(pkgs), map = indexQuestions(list), entries = [], seen = {};
    function add(level, group, code, where, msg, how) {
      var k = level + '|' + group + '|' + code + '|' + where + '|' + msg;
      if (seen[k]) return; seen[k] = 1;
      entries.push({ level: level, group: group, code: code, where: where, msg: msg, how: how || WHY[code] || '' });
    }
    if (rep) {
      arr(rep.errors).forEach(function (r) { add('E', groupOf(r), r.code, r.where, r.msg); });
      arr(rep.warns).forEach(function (r) { add('W', groupOf(r), r.code, r.where, r.msg); });
      arr(rep.infos).forEach(function (r) { add('I', groupOf(r), r.code, r.where, r.msg); });
    }
    try { extraChecks(list, add, map); } catch (e) { try { console.warn('[ExamReport] kiểm tra bổ sung lỗi:', e); } catch (e2) {} }

    var order = { E: 0, W: 1, I: 2 };
    entries.sort(function (a, b) { return order[a.level] - order[b.level]; });
    var d = new Date(), out = [];
    var labels = list.map(function (e, n) { return exLabel(e, n); });
    var cnt = {}; [G_SCI, G_FMT, G_REG].forEach(function (g) { cnt[g] = { E: 0, W: 0, I: 0 }; });
    entries.forEach(function (e) { cnt[e.group][e.level]++; });
    var totE = entries.filter(function (e) { return e.level === 'E'; }).length;

    out.push('BÁO CÁO KIỂM SOÁT ĐỀ VÀ ĐÁP ÁN — ' + (ctx.examName || 'Gói đề') + ' — ' + vnDate(d));
    out.push('Các mã đề trong gói (' + labels.length + '): ' + labels.join(', '));
    out.push('KẾT LUẬN SƠ BỘ: ' + (totE ? 'CÓ ' + totE + ' LỖI cần xem trước khi dùng đề.' : 'không có lỗi mức LỖI; vẫn nên đọc các CẢNH BÁO.'));
    out.push('');
    out.push('Tóm tắt (LỖI / CẢNH BÁO / GHI CHÚ):');
    [G_SCI, G_FMT, G_REG].forEach(function (g) { out.push('  ' + G_NAME[g] + ': ' + cnt[g].E + ' / ' + cnt[g].W + ' / ' + cnt[g].I); });
    out.push('');
    out.push('GIỚI HẠN CỦA BÁO CÁO (đọc kĩ):');
    if (ctx.noHook) out.push('  - BÁO CÁO NÀY CHƯA GỒM KẾT QUẢ AI (chưa sửa 1 dòng lastReport trong exam_qa_gate.js), chỉ có kiểm tra bằng quy tắc. Nhóm 1 chưa phải xác nhận đúng khoa học.');
    else if (!ctx.aiRan) out.push('  - AI CHƯA CHẠY lần này (chưa đăng nhập Admin hoặc đã tắt). Nhóm 1 chỉ mới kiểm bằng quy tắc, KHÔNG phải xác nhận đúng khoa học. Hãy dùng khối "NHỜ AI SOÁT" ở cuối.');
    else out.push('  - AI đã tự giải lại và soát lỗi, nhưng AI vẫn có thể sai: các câu VD/VDC, câu có số liệu nên tự giải lại một lần.');
    out.push('  - Báo cáo không thay được việc đọc đề cuối cùng bằng mắt người; không phát hiện được mọi sai sót khoa học.');
    out.push('  - Nhóm 3 so với cấu hình: Phần I = ' + (CFG.structure ? CFG.structure.I.n : '?') + ' câu, II = ' + (CFG.structure ? CFG.structure.II.n : '?') + ', III = ' + (CFG.structure ? CFG.structure.III.n : '?') + ', tổng ' + CFG.totalPoints + ' điểm, giới hạn mức độ ' + JSON.stringify(CFG.limits) + '. Nếu quy chế khác, chỉnh window.EXAMREPORT_CFG.');
    out.push('  - Không kiểm được: đề đúng yêu cầu cần đạt của bài (yccd), đúng ngữ cảnh học sinh đã học. Dùng khối nhờ AI nhóm 3 kèm tài liệu quy chế.');
    out.push('');

    var lvName = { E: 'LỖI', W: 'CẢNH BÁO', I: 'GHI CHÚ' };
    [G_SCI, G_FMT, G_REG].forEach(function (g) {
      var items = entries.filter(function (e) { return e.group === g; });
      out.push('='.repeat(70));
      out.push(G_NAME[g] + '  (' + items.length + ' mục)');
      out.push('='.repeat(70));
      if (!items.length) out.push('  (không phát hiện mục nào theo các kiểm tra hiện có)');
      items.forEach(function (e, i) {
        out.push((i + 1) + '. [' + lvName[e.level] + '] ' + e.where);
        out.push('   Vấn đề: ' + e.msg);
        if (e.how) out.push('   Cách xem lại: ' + e.how);
      });
      out.push('');
    });

    // ---- khối nhờ AI ----
    out.push('#'.repeat(70));
    out.push('NHỜ AI SOÁT — dán từng khối vào Gemini/ChatGPT/Claude');
    out.push('#'.repeat(70));
    [G_SCI, G_FMT].forEach(function (g) {
      var byKey = {}, order2 = [];
      entries.filter(function (e) { return e.group === g && e.level !== 'I'; }).forEach(function (e) {
        var ref = lookup(map, e.where); if (!ref) return;
        var k = ref.q.ID != null ? 'ID ' + ref.q.ID : e.where;
        if (!byKey[k]) { byKey[k] = { ref: ref, codes: [], notes: [] }; order2.push(k); }
        if (byKey[k].codes.indexOf(ref.lab) === -1) byKey[k].codes.push(ref.lab);
        if (byKey[k].notes.indexOf(e.msg) === -1) byKey[k].notes.push(e.msg);
      });
      out.push('');
      out.push('----- KHỐI AI: ' + G_NAME[g] + ' (' + order2.length + ' câu) -----');
      if (!order2.length) { out.push('(không có câu cần nhờ AI)'); return; }
      if (g === G_SCI) {
        out.push('Bạn là giáo viên Vật lí THPT (Chương trình GDPT 2018, bộ Kết nối tri thức). Với MỖI câu dưới đây:');
        out.push('(1) tự giải độc lập, chưa nhìn đáp án; (2) so với đáp án/lời giải đang lưu; (3) kiểm tra đơn vị, số liệu, dữ kiện thừa/thiếu, có đúng 1 phương án đúng.');
        out.push('Trả về bảng: ID | Kết luận (ĐÚNG / SAI / NGHI NGỜ) | Lí do ngắn | Cách sửa cụ thể. Không viết lại câu nếu nó đúng.');
      } else {
        out.push('Bạn là biên tập viên tiếng Việt và định dạng đề thi Vật lí. Với MỖI câu dưới đây, chỉ ra lỗi chính tả, dấu câu, viết hoa, đơn vị (ghi đúng kí hiệu SI), công thức LaTeX, tiền tố thừa.');
        out.push('Trả về bảng: ID | Vị trí lỗi | Câu gốc | Câu sửa. Không đổi nội dung khoa học.');
      }
      order2.slice(0, CFG.maxPromptItems).forEach(function (k, i) {
        var b = byKey[k];
        out.push('');
        out.push('[' + (i + 1) + '] ' + k + ' — xuất hiện ở mã đề: ' + b.codes.join(', '));
        out.push('   Phát hiện trước đó: ' + b.notes.join(' | '));
        out.push(renderQ(b.ref));
      });
      if (order2.length > CFG.maxPromptItems) out.push('\n(còn ' + (order2.length - CFG.maxPromptItems) + ' câu nữa — xem danh sách ở các nhóm trên)');
    });
    var regItems = entries.filter(function (e) { return e.group === G_REG && e.level !== 'I'; });
    out.push('');
    out.push('----- KHỐI AI: ' + G_NAME[G_REG] + ' (' + regItems.length + ' mục) -----');
    out.push('Bạn là tổ trưởng chuyên môn Vật lí THPT. Dưới đây là các điểm lệch cấu trúc đề so với cấu hình. Hãy đối chiếu với quy chế/hướng dẫn kiểm tra đánh giá tôi dán ở cuối (cấu trúc đề, thang điểm, tỉ lệ mức độ, ma trận, yêu cầu cần đạt) và cho biết mục nào thực sự vi phạm, mục nào chấp nhận được, cách xử lí.');
    regItems.slice(0, 60).forEach(function (e, i) { out.push('  ' + (i + 1) + '. ' + e.where + ': ' + e.msg); });
    out.push('[DÁN QUY CHẾ / KẾ HOẠCH KIỂM TRA CỦA TỔ VÀO ĐÂY]');
    out.push('');
    return { text: out.join('\n'), entries: entries, counts: cnt, errors: totE };
  }

  function save(text, name) {
    var blob = new Blob(['\ufeff' + text], { type: 'text/plain;charset=utf-8' });
    var a = document.createElement('a'), url = URL.createObjectURL(blob);
    a.href = url; a.download = name; document.body.appendChild(a); a.click(); document.body.removeChild(a);
    setTimeout(function () { URL.revokeObjectURL(url); }, 2000);
  }

  function aiAvailable() {
    try { return root.EXAM_QA_AI_VERIFY !== false && typeof root.aiGetKey === 'function' && !!root.aiGetKey(); } catch (e) { return false; }
  }

  var API = { version: '1.0', build: build, save: save, last: null, cfg: CFG };
  root.ExamReport = API;

  /* ------------------------------ móc vào ExamQA.gate ------------------------------ */
  function install() {
    var Q = root.ExamQA;
    if (!Q || typeof Q.gate !== 'function') return false;
    if (Q.gate.__examReport) return true;
    var orig = Q.gate;
    var w = async function (pkgs, opts) {
      try { Q.lastReport = null; } catch (e) {}
      var ok = await orig.apply(this, arguments);
      try {
        var rep = Q.lastReport, hooked = !!rep;
        if (!rep && typeof Q.inspect === 'function') rep = Q.inspect(pkgs, opts || {});
        var res = build(pkgs, rep, { examName: opts && opts.examName, aiRan: aiAvailable() && !!Q.lastReport, noHook: !Q.lastReport });
        API.last = res;
        if (CFG.download && typeof document !== 'undefined' && (ok || CFG.onBlocked)) {
          save(res.text, 'BaoCao_KiemSoat_' + stamp(new Date()) + '.txt');
        }
      } catch (e) { try { console.warn('[ExamReport] bỏ qua:', e); } catch (e2) {} }
      return ok;
    };
    w.__examReport = true;
    Q.gate = w;
    return true;
  }

  var tries = 0;
  (function loop() {
    if (install() || ++tries > 60) return;
    setTimeout(loop, 500);
  })();
})(typeof window !== 'undefined' ? window : globalThis);
