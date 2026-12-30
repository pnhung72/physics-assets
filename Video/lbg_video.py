# -*- coding: utf-8 -*-
"""
Chương trình dựng và đăng video bài giảng tự động (chạy trên máy tính của thầy Hùng).

  python lbg_video.py --check                 kiểm tra môi trường (Python, ffmpeg, font, cấu hình, mạng, YouTube)
  python lbg_video.py                         xử lý các bài đang chờ trong hàng đợi rồi thoát
  python lbg_video.py --watch                 như trên nhưng hết quota thì ngủ đợi đến giờ được thử lại
  python lbg_video.py --json bg-10-1-1.json --dry-run
                                              dựng thử video từ 1 file JSON trên máy, KHÔNG đăng, KHÔNG đụng hàng đợi
  python lbg_video.py --json bg-10-1-1.json --dry-run --script kichban.json
                                              dựng lại từ kịch bản đã có/đã sửa tay (không gọi Gemini)
  python lbg_video.py --sync-drive            tải các thư mục Drive ("drive_folders" trong config.json) về media/_drive
  python lbg_video.py --pause | --resume      tạm dừng / chạy tiếp hàng đợi (giống nút trên trang web)
  Tạo tệp PAUSE.txt cạnh chương trình = tạm dừng ngay trên máy; xoá tệp = chạy tiếp.
"""
import argparse, asyncio, html, json, os, re, shutil, subprocess, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
try: import lbg_media          # ảnh, clip, thí nghiệm ảo: tệp lbg_media.py cạnh chương trình
except Exception as _e: lbg_media = None; print('(Không nạp được lbg_media.py, video dựng không có đa phương tiện: %s)' % _e)
try: import lbg_math           # công thức toán chuẩn: tệp lbg_math.py cạnh chương trình (cần matplotlib)
except Exception as _e: lbg_math = None; print('(Không nạp được lbg_math.py, công thức vẽ bằng chữ thường: %s)' % _e)
CFG_PATH = HERE / 'config.json'
WORK = HERE / 'work'
PAUSE_FILE = HERE / 'PAUSE.txt'      # tạo tệp này (hoặc bấm Tạm dừng trên trang web) để chương trình ngừng nhận bài mới
W, H = 1920, 1080

# ----------------------------------------------------------------------------- cấu hình
def load_cfg():
    if not CFG_PATH.exists():
        sys.exit('Chưa có config.json. Sao chép config.example.json thành config.json rồi điền thông tin (xem HUONG_DAN.md).')
    cfg = json.loads(CFG_PATH.read_text(encoding='utf-8'))
    cfg.setdefault('voice', 'vi-VN-HoaiMyNeural'); cfg.setdefault('rate', '+0%')
    cfg.setdefault('privacy', 'unlisted'); cfg.setdefault('channel_name', 'Vật lí Thầy Hùng')
    cfg.setdefault('client_secret', 'client_secret.json'); cfg.setdefault('font', '')
    cfg.setdefault('fps', 24)
    cfg.setdefault('gemini_key', os.environ.get('GEMINI_API_KEY', '')); cfg.setdefault('gemini_model', 'gemini-flash-latest')
    return cfg

# ----------------------------------------------------------------------------- giọng nói nhiều nhân vật
SPEAKERS = ('thay', 'hs_nu', 'hs_nam')

def voice_for(cfg, speaker):
    """Trả về (giọng, tốc độ, cao độ) cho từng nhân vật."""
    if speaker == 'hs_nu':
        return cfg.get('voice_nu', 'vi-VN-HoaiMyNeural'), cfg.get('rate_nu', '+5%'), cfg.get('pitch_nu', '+0Hz')
    if speaker == 'hs_nam':
        return cfg.get('voice_nam', 'vi-VN-NamMinhNeural'), cfg.get('rate_nam', '+8%'), cfg.get('pitch_nam', '+30Hz')
    return cfg.get('voice_thay', 'vi-VN-NamMinhNeural'), cfg.get('rate', '+0%'), cfg.get('pitch_thay', '+0Hz')

# ----------------------------------------------------------------------------- gọi Apps Script
def http_json(url, params, timeout=300):
    import requests
    r = requests.get(url, params=params, timeout=timeout)
    try:
        return r.json()
    except Exception:
        raise RuntimeError('Máy chủ không trả về JSON (HTTP %s): %s' % (r.status_code, r.text[:200]))

def lbg(cfg, action, **kw):
    p = dict(action=action, token=cfg['token'], t=int(time.time() * 1000)); p.update(kw)
    r = http_json(cfg['lbg_url'], p)
    if r.get('status') != 'success':
        raise RuntimeError('lbg %s: %s' % (action, r.get('message') or r.get('code') or r))
    return r

# ----------------------------------------------------------------------------- tách văn bản từ JSON bài
def html_to_text(s):
    s = re.sub(r'(?i)<\s*br\s*/?>', '\n', str(s or ''))
    s = re.sub(r'(?i)</\s*(p|div|li|tr|h\d)\s*>', '\n', s)
    s = re.sub(r'(?i)<\s*li[^>]*>', '• ', s)
    s = re.sub(r'<[^>]+>', '', s)
    s = html.unescape(s)
    return re.sub(r'[ \t]+', ' ', re.sub(r'\n\s*\n+', '\n', s)).strip()

def _strs(x):
    if x is None: return []
    if isinstance(x, str): return [html_to_text(x)] if x.strip() else []
    if isinstance(x, dict): return [t for v in x.values() for t in _strs(v)]
    if isinstance(x, list): return [t for v in x for t in _strs(v)]
    return [str(x)]

def _build_blocks_old(lesson):
    """Trả về list các khối {heading, paras}. Mỗi khối sau đó được chia thành các trang slide."""
    pc = (lesson or {}).get('pageContent') or {}
    blocks = []
    hd = pc.get('header') or {}
    title = hd.get('title') or lesson.get('title') or 'Bài giảng'
    paras = _strs(hd.get('description')) + [i.get('text', '') for i in (hd.get('info') or []) if isinstance(i, dict) and i.get('text')]
    blocks.append({'heading': title, 'paras': paras, 'intro': True})

    ob = pc.get('objectives') or {}
    ps = []
    for key, lab in (('knowledge', 'Kiến thức'), ('skills', 'Năng lực'), ('qualities', 'Phẩm chất')):
        items = _strs(ob.get(key))
        if items:
            ps.append(lab + ':'); ps += ['• ' + t for t in items]
    if ps: blocks.append({'heading': 'Mục tiêu bài học', 'paras': ps})

    for st in ((pc.get('organization') or {}).get('steps') or []):
        if not isinstance(st, dict): continue
        ps = []
        if st.get('goal'): ps.append('Mục tiêu: ' + html_to_text(st['goal']))
        if st.get('content'): ps.append('Nội dung: ' + html_to_text(st['content']))
        ta = _strs(st.get('teacherActivities'))
        if ta: ps.append('Hoạt động của giáo viên:'); ps += ['• ' + t for t in ta]
        sa = _strs(st.get('studentActivities'))
        if sa: ps.append('Hoạt động của học sinh:'); ps += ['• ' + t for t in sa]
        if st.get('product'): ps.append('Sản phẩm: ' + html_to_text(st['product']))
        pts = _strs(st.get('points'))
        if pts: ps += ['• ' + t for t in pts]
        h = str(st.get('title') or 'Hoạt động')
        d = str(st.get('duration') or '').strip()
        if d and not re.match(r'^0\s*phút', d): h += ' (' + d + ')'
        if ps: blocks.append({'heading': h, 'paras': ps})

    board = html_to_text((pc.get('boardContent') or {}).get('content'))
    if len(board) > 20:
        blocks.append({'heading': 'Nội dung ghi bảng', 'paras': [p for p in board.split('\n') if p.strip()][:25]})
    sols = [s for s in (pc.get('solutions') or []) if isinstance(s, dict)]
    for s in sols[:3]:
        body = html_to_text(s.get('content'))
        if len(body) > 20: blocks.append({'heading': s.get('title') or 'Bài tập vận dụng', 'paras': [p for p in body.split('\n') if p.strip()][:20]})
    blocks.append({'heading': 'Tổng kết', 'paras': ['Các em xem lại nội dung bài học, hoàn thành các nhiệm vụ được giao và chuẩn bị cho bài sau.', 'Cảm ơn các em đã theo dõi. Hẹn gặp lại trong bài học tiếp theo.'], 'outro': True})
    return blocks

def _cdbt_steps(items, out):
    for s in (items or []):
        if isinstance(s, dict): out += ['• ' + t for t in _strs(s)]
        else: out += _strs(s)

def _cdbt_blocks(lesson):
    """SCRIPT56: chuyên đề bài tập (header, theory, problemTypes) -> các khối để dựng video."""
    pc = (lesson or {}).get('pageContent') or {}
    hd = pc.get('header') or {}
    title = hd.get('title') or lesson.get('title') or 'Chuyên đề bài tập'
    blocks = [{'heading': title, 'paras': _strs(hd.get('description')) + [i.get('text', '') for i in (hd.get('info') or []) if isinstance(i, dict) and i.get('text')], 'intro': True}]
    ct = (pc.get('theory') or {}).get('content') or {}
    ps = []
    _cdbt_steps(ct.get('points'), ps)
    ps += _strs(ct.get('formulas'))
    if ps: blocks.append({'heading': html_to_text(ct.get('heading')) or 'Tóm tắt lí thuyết', 'paras': ps})
    for pt in (pc.get('problemTypes') or []):
        if not isinstance(pt, dict): continue
        name = html_to_text(pt.get('title')) or 'Dạng bài'
        m = pt.get('methods') or {}
        ps = ['Phương pháp giải:']
        _cdbt_steps(m.get('steps'), ps)
        if m.get('note'): ps.append('Lưu ý: ' + html_to_text(m['note']))
        blocks.append({'heading': name, 'paras': ps})
        for k, ex in enumerate((pt.get('examples') or [])[:2]):
            if not isinstance(ex, dict): continue
            ps = ['Đề bài: ' + html_to_text(ex.get('problem'))]
            _cdbt_steps(ex.get('solution'), ps)
            blocks.append({'heading': name.split(':')[0] + ' – Bài mẫu ' + str(k + 1), 'paras': ps})
    blocks.append({'heading': 'Tổng kết', 'paras': ['Các em xem lại phần lí thuyết và phương pháp giải từng dạng, tự làm lại các bài mẫu rồi luyện tập thêm.', 'Cảm ơn các em đã theo dõi. Hẹn gặp lại trong chuyên đề tiếp theo.'], 'outro': True})
    return blocks

def build_blocks(lesson):
    pc = (lesson or {}).get('pageContent') or {}
    if pc.get('problemTypes') and not pc.get('organization'): return _cdbt_blocks(lesson)
    return _build_blocks_old(lesson)

def find_font(cfg, bold=False):
    names = [cfg.get('font')] if cfg.get('font') and not bold else []
    cands = (['C:/Windows/Fonts/segoeuib.ttf', 'C:/Windows/Fonts/arialbd.ttf', '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf', '/System/Library/Fonts/Supplemental/Arial Bold.ttf']
             if bold else ['C:/Windows/Fonts/segoeui.ttf', 'C:/Windows/Fonts/arial.ttf', '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', '/System/Library/Fonts/Supplemental/Arial.ttf'])
    for p in names + cands:
        if p and Path(p).exists(): return p
    raise RuntimeError('Không tìm thấy font có tiếng Việt. Điền đường dẫn font .ttf vào "font" trong config.json.')

# ----------------------------------------------------------------------------- kịch bản giảng bài (Gemini)
class GeminiQuota(Exception): pass

KINDS = ('point', 'formula', 'question', 'answer', 'note')

def lesson_text(lesson):
    out = []
    for b in build_blocks(lesson):
        if b.get('outro'): continue
        out.append('## ' + b['heading']); out += [p for p in b['paras'] if p.strip()]
    return '\n'.join(out)[:16000]

def media_prompt(res):
    if not res: return 'Bài này chưa có hình ảnh hay thí nghiệm kèm theo, luôn để "".'
    lines = '\n'.join('  * "%s"  (%s)' % (r, k) for r, k in res)
    return ('Bài này có sẵn các tài nguyên sau (hình ảnh, clip, mô phỏng, video):\n' + lines +
            '\n  Đặt MỖI tài nguyên đúng một lần, ở beat đang giới thiệu hoặc hướng dẫn quan sát nó, bằng cách ghi nguyên văn tham chiếu trong ngoặc kép ở trên vào "media". '
            'Beat đó phải nói rõ các em cần quan sát gì hoặc thử thay đổi điều gì (nếu là mô phỏng thì dặn các em tự mở bằng mã QR hiện trên màn hình và tự thử). Không tự bịa tài nguyên khác.' + ('\n  Tài nguyên ghi "dùng cho Dạng k" thì đặt trong phần giảng của đúng Dạng k; ghi "dùng cho phần lí thuyết" thì đặt ở phần tóm tắt lí thuyết.' if any('dùng cho' in k for r, k in res) else ''))

def _script_prompt_orig(lesson, item, res=()):
    loai = {'cd': 'chuyên đề học tập Vật lí', 'cdbt': 'chuyên đề bài tập Vật lí (tổng hợp lí thuyết và phương pháp giải các dạng bài tập)'}.get(item.get('kind'), 'bài học Vật lí')
    return """Bạn là một thầy giáo Vật lí THPT giàu kinh nghiệm, đang quay video bài giảng cho học sinh lớp %s (Chương trình GDPT 2018). Đây là %s: "%s".
Dưới đây là giáo án (kế hoạch bài dạy) của bài. Hãy viết KỊCH BẢN VIDEO để thầy GIẢNG BÀI như đang đứng lớp, KHÔNG đọc lại giáo án.

YÊU CẦU SƯ PHẠM
1. Xưng "thầy", gọi "các em". Giọng tự nhiên, gần gũi, rõ ràng, có nhấn mạnh ý chính. Câu ngắn, dễ nghe.
2. Mở bài bằng một tình huống thực tế hoặc câu hỏi gợi mở làm các em tò mò, rồi nêu mục tiêu bài học bằng lời đơn giản.
3. Mỗi khái niệm/định luật: nêu vấn đề -> dẫn dắt -> định nghĩa/công thức -> giải thích ý nghĩa từng đại lượng và đơn vị -> ví dụ đời sống -> lưu ý sai lầm học sinh hay mắc.
4. Có ít nhất 3 câu hỏi dừng cho học sinh suy nghĩ (kind "question", "think" từ 5 đến 8 giây), ngay sau đó một học sinh (speaker "hs_nu" hoặc "hs_nam", luân phiên giữa các câu hỏi) trả lời ở beat kind "answer" (lời học sinh ngắn, tối đa 20 từ, có thể nêu cả cách nghĩ sai thường gặp), rồi thầy nhận xét và chốt đáp án đúng ở beat kế tiếp.
5. Có ít nhất 1 bài tập mẫu giải từng bước, có số liệu cụ thể, ghi rõ đơn vị, kiểm tra lại kết quả.
6. Kết thúc: tổng kết đúng 3 ý chính, dặn các em việc cần làm (xem lại, làm bài tập, chuẩn bị bài sau).
7. Bám sát nội dung giáo án (mục tiêu, các hoạt động, ghi bảng, bài tập). Kiến thức phải chính xác, không bịa số liệu. Không nhắc tới "hoạt động của giáo viên", "hoạt động của học sinh", "sản phẩm", "mục tiêu hoạt động": hãy chuyển các nội dung đó thành lời giảng và câu hỏi.
8. Nếu giáo án có tích hợp kĩ năng số/AI thì lồng vào một đoạn ngắn tự nhiên (ví dụ dùng mô phỏng, tra cứu, kiểm chứng kết quả).
9. DẠY HỌC THEO HƯỚNG NGHIÊN CỨU BÀI HỌC (chú trọng quan sát việc học của học sinh), dùng các beat kind mới:
   - 1 đến 2 beat "predict" (think 10 đến 15): trước khi nêu kết luận của một hiện tượng hay định luật quan trọng, thầy đặt tình huống để các em ghi DỰ ĐOÁN và LÍ DO vào vở; beat kế tiếp thầy kiểm chứng và chỉ ra quan niệm sai thường gặp.
   - 1 đến 2 beat "pair" (think 30 đến 45): thầy nêu câu hỏi gợi mở để các em thảo luận cặp đôi hoặc nhóm nhỏ, rồi thầy tổng hợp các ý kiến.
   - Nếu bài có mô phỏng hoặc thí nghiệm: 1 beat "worksheet" (think 45 đến 90) hiện phiếu học tập để các em tự ghi số liệu và tự rút ra quy luật. Chữ show của beat này viết dạng bảng: các ô trong một hàng cách nhau bằng dấu |, các hàng cách nhau bằng dấu ;, hàng đầu là tiêu đề, ô học sinh cần điền ghi dấu ?. Ví dụ: "Góc ném | v₀ (m/s) | Tầm xa L (m); 30° | 20 | ?; 45° | 20 | ?; 60° | 20 | ?".
   - Cuối bài, 1 beat "reflect" (think 15 đến 25): hai câu hỏi ngắn, em hiểu rõ nhất điều gì và còn băn khoăn điều gì, dặn các em ghi lại để thầy điều chỉnh bài giảng.
   Ở các beat này, lời nói phải nêu rõ các em cần làm gì và dặn dừng video để làm.

ĐỊNH DẠNG ĐẦU RA: chỉ trả về một JSON hợp lệ, không thêm chữ nào khác:
{"scenes":[{"title":"tiêu đề ngắn của phần (tối đa 60 ký tự)","beats":[{"speaker":"thay","say":"lời nói","show":"chữ hiện trên màn hình","kind":"point","think":0,"media":""}]}]}
- scenes: 6 đến 10 phần. Mỗi phần có 5 đến 14 beats. Tổng lời nói khoảng 1300 đến 1900 từ (video 8 đến 12 phút).
- speaker: "thay" (thầy, là mặc định), "hs_nu" hoặc "hs_nam" (học sinh nữ hoặc nam). Học sinh chỉ nói khi trả lời câu hỏi hoặc nêu thắc mắc ngắn; còn lại là thầy.
- say: 1 đến 3 câu, tối đa 45 từ, viết đúng cách ĐỌC thành tiếng: không ký hiệu toán, không LaTeX, không HTML. Công thức đọc bằng lời (ví dụ "v bằng s chia t"), đơn vị đọc bằng lời (ví dụ "mét trên giây"), số đọc bình thường.
- show: chữ ngắn hiện lên màn hình cùng lúc với lời nói (tối đa 70 ký tự), có thể để "" nếu không cần. Công thức viết bằng LaTeX đặt giữa hai dấu đô la, phần chữ tiếng Việt để NGOÀI dấu đô la. Ví dụ: "Tầm xa: $L=v_0 t=v_0\\\\sqrt{\\\\frac{2H}{g}}$" hoặc "$a=\\\\frac{\\\\Delta v}{\\\\Delta t}$". Vì đầu ra là JSON nên MỌI dấu gạch ngược phải viết gấp đôi (\\\\frac, \\\\sqrt, \\\\alpha). Chỉ dùng lệnh đơn giản: \\\\frac, \\\\sqrt, dấu _ và ^, \\\\sin, \\\\cos, \\\\alpha, \\\\Delta, \\\\cdot, \\\\times, \\\\approx; KHÔNG dùng \\\\dfrac, \\\\text, \\\\begin. Đơn vị đặt trong \\\\mathrm{}, ví dụ $v=20\\\\,\\\\mathrm{m/s}$. KHÔNG dùng HTML. Beat đầu tiên của mỗi phần (trừ phần mở đầu) nên có show là ý chính của phần đó.
- kind: "point" (ý chính), "formula" (công thức/định luật), "question" (câu hỏi cho học sinh), "answer" (đáp án/giải đáp), "note" (lưu ý, sai lầm thường gặp), "predict" (dự đoán), "pair" (thảo luận cặp đôi/nhóm), "worksheet" (phiếu học tập), "reflect" (suy ngẫm cuối bài).
- think: số giây dừng cho học sinh suy nghĩ, chỉ đặt khác 0 ở beat kind "question" (5 đến 8), "predict" (10 đến 15), "pair" (30 đến 45), "worksheet" (45 đến 90), "reflect" (15 đến 25). Các beat khác để 0.
- media: chuỗi rỗng "" ở hầu hết beat. %s
GIÁO ÁN:
%s
""" % (item.get('grade', ''), loai, (lesson.get('title') or item.get('label', '')), media_prompt(res), lesson_text(lesson))

def _clean(s):
    return re.sub(r'\s+', ' ', html_to_text(s)).strip()

_NCK_THINK = {'predict': 10.0, 'pair': 40.0, 'worksheet': 60.0, 'reflect': 20.0}      # số giây dừng mặc định
_NCK_KINDS = tuple(_NCK_THINK)

def _unctl(s):
    """Gemini quên viết gấp đôi dấu gạch ngược: \\frac thành ký tự điều khiển. Trả lại thành \\frac."""
    s = str(s or '')
    if '$' in s:
        for a, b in (('\x0c', '\\f'), ('\x08', '\\b'), ('\t', '\\t'), ('\r', '\\r'), ('\n', '\\n')): s = s.replace(a, b)
    return s

_TEX_ALIAS = [(r'\\dfrac|\\tfrac', r'\frac'), (r'\\le(?![A-Za-z])', r'\leq'), (r'\\ge(?![A-Za-z])', r'\geq'),
              (r'\\ne(?![A-Za-z])', r'\neq'), (r'\\operatorname', r'\mathrm'), (r'\\displaystyle\s*', ''),
              (r'\\lbrace', r'\{'), (r'\\rbrace', r'\}'), (r'\\dots(?![A-Za-z])', r'\ldots')]
def tex_alias(s):
    """Đổi lệnh LaTeX viết tắt (\\le, \\ge, \\ne, \\dfrac...) sang dạng matplotlib hiểu; chỉ động vào phần nằm giữa các dấu $."""
    s = str(s or '')
    if '$' not in s: return s
    def fix(m):
        t = m.group(0)
        for pat, rp in _TEX_ALIAS: t = re.sub(pat, lambda _m, rp=rp: rp, t)
        return t
    return re.sub(r'\$[^$]+\$', fix, s)

def _fix_show(s, kind):
    """Công thức Unicode cũ -> LaTeX (tắt bằng biến môi trường LBG_AUTOTEX=0); giữ nguyên công thức đã có $...$."""
    if lbg_math and kind == 'formula' and '$' not in s and os.environ.get('LBG_AUTOTEX', '1') != '0':
        s = lbg_math.auto_tex(s)
    s = tex_alias(s)
    return s[:260] if ('|' in s and ';' in s) else (s[:170] if '$' in s else s[:90])

def _fix_nl(s):
    """Gemini viet \\n (hai gach) nen con lai \n chu: doi thanh xuong dong that, chi ngoai cap $...$ (trong $ giu nguyen \neq, \nu...)."""
    s = str(s or '')
    if '\\n' not in s: return s
    parts = s.split('$')
    for i in range(0, len(parts), 2): parts[i] = parts[i].replace('\\n', '\n')
    return '$'.join(parts)

def norm_script(data):
    scenes = data.get('scenes') if isinstance(data, dict) else data
    out = []
    for sc in scenes or []:
        if not isinstance(sc, dict): continue
        beats = []
        for b in sc.get('beats') or []:
            if not isinstance(b, dict): continue
            say = _clean(_fix_nl(b.get('say')))
            if not say: continue
            kind = b.get('kind') if b.get('kind') in tuple(KINDS) + _NCK_KINDS else 'point'
            try: think = max(0.0, min(90.0, float(b.get('think') or 0)))
            except Exception: think = 0.0
            if (kind == 'question' or kind in _NCK_THINK) and not think: think = _NCK_THINK.get(kind, 6.0)
            if kind != 'question' and kind not in _NCK_THINK: think = 0.0
            sp = b.get('speaker') if b.get('speaker') in SPEAKERS else 'thay'
            beats.append({'say': say, 'show': _fix_show(_clean(_fix_nl(_unctl(b.get('show'))).replace('\n', '; ')), kind), 'kind': kind, 'think': think, 'speaker': sp, 'media': str(b.get('media') or '').strip(), 'hinh': (b.get('hinh') if isinstance(b.get('hinh'), dict) else None)})
        if beats: out.append({'title': _clean(sc.get('title'))[:70] or 'Bài giảng', 'beats': beats})
    n = sum(len(s['beats']) for s in out)
    if len(out) < 3 or n < 12: raise ValueError('Kịch bản quá ngắn (%d phần, %d beat)' % (len(out), n))
    return out

def gemini_text(cfg, prompt):
    import requests
    key = (cfg.get('gemini_key') or '').strip()
    if not key: raise RuntimeError('Chưa có "gemini_key" trong config.json (dán khoá Gemini API, xem HUONG_DAN.md).')
    models = [m0 for m0 in [cfg.get('gemini_model')] if m0 and m0 not in ('gemini-flash-latest', 'gemini-3.8-flash')]
    for m in ('gemini-3.5-flash', 'gemini-3.6-flash', 'gemini-3-flash-preview', 'gemini-3.7-flash', 'gemini-3.5-flash-lite', 'gemini-3.1-flash-lite'):
        if m not in models: models.append(m)
    body = {'contents': [{'role': 'user', 'parts': [{'text': prompt}]}],
            'generationConfig': {'temperature': 0.7, 'responseMimeType': 'application/json', 'maxOutputTokens': 30000}}
    last = ''
    q429 = ''
    for model in models:
        url = 'https://generativelanguage.googleapis.com/v1beta/models/%s:generateContent' % model
        for k in range(4):
            try: r = requests.post(url, headers={'x-goog-api-key': key, 'Content-Type': 'application/json'}, json=body, timeout=300)
            except Exception as e: last = str(e); time.sleep(10 * (k + 1)); continue
            if r.status_code == 200:
                try:
                    j = r.json(); parts = j['candidates'][0]['content']['parts']
                    txt = ''.join(p.get('text', '') for p in parts)
                    if txt.strip(): return txt
                    last = 'Gemini trả về rỗng (%s)' % (j['candidates'][0].get('finishReason'))
                except Exception as e: last = 'Gemini trả về dữ liệu lạ: %s' % e
                break
            if r.status_code == 404: last = 'model %s không tồn tại' % model; break      # thử model kế tiếp
            if r.status_code == 429:
                last = 'HTTP 429: ' + r.text[:200]
                if k < 2 and not re.search(r'per day|PerDay', r.text, re.I): time.sleep(25 * (k + 1)); continue
                q429 = last; break      # het quota model nay: thu model ke tiep
            if r.status_code in (500, 502, 503, 504): last = 'HTTP %s (máy chủ Gemini bận)' % r.status_code; time.sleep(15 * (k + 1)); continue
            if r.status_code in (400, 401, 403): raise RuntimeError('Gemini từ chối (HTTP %s): %s' % (r.status_code, r.text[:300]))
            last = 'HTTP %s: %s' % (r.status_code, r.text[:200]); break
    if q429: raise GeminiQuota(q429)
    raise RuntimeError('Không gọi được Gemini: %s' % last)

# ===== SCRIPT58: chuyên đề bài tập (cdbt): kịch bản có phần "Dạng k" để tính mốc video từng dạng =====
_CDBT_RULE = (
    '8. CẤU TRÚC CHUYÊN ĐỀ BÀI TẬP (BẮT BUỘC). Đây là một tiết chuyên đề bài tập: chỉ ôn nhanh lí thuyết rồi dạy phương pháp giải và giải bài mẫu từng dạng. '
    'KHÔNG lồng kĩ năng số, AI, phiếu học tập hay đoạn dự đoán, thảo luận nhóm. Các phần (scenes) theo đúng thứ tự sau:\n'
    '   - Phần "Mở đầu": nêu ngắn các dạng bài sẽ học.\n'
    '   - Phần "Lí thuyết cần nhớ": nhắc lại công thức và ý chính cần dùng.\n'
    '%s'
    '   - Phần cuối "Tổng kết": tổng kết và dặn dò; tiêu đề phần này KHÔNG được bắt đầu bằng chữ "Dạng".\n'
    '   Mỗi dạng gồm 1 đến 2 phần liên tiếp. Tiêu đề của MỌI phần thuộc dạng k phải BẮT ĐẦU bằng "Dạng k" '
    '(ví dụ "Dạng 2: Cộng vận tốc", "Dạng 2 – Bài mẫu"). Mỗi dạng phải nói trọn vẹn để xem riêng được: nhắc ngắn loại bài, nêu phương pháp giải từng bước, rồi giải bài mẫu có số liệu và đơn vị. '
    'Không đưa nội dung của dạng này vào phần của dạng khác.\n'
    '   Tài nguyên đa phương tiện có ghi "dùng cho Dạng k" CHỈ được đặt ở beat thuộc phần có tiêu đề bắt đầu bằng đúng "Dạng k" đó; tài nguyên ghi "dùng cho phần lí thuyết" CHỈ được đặt ở phần "Lí thuyết cần nhớ". Nếu không có beat phù hợp thì bỏ tài nguyên đó, không đặt sai phần.\n'
)

def _cdbt_dang_titles(lesson):
    pc = (lesson or {}).get('pageContent') or {}
    out = []
    for pt in (pc.get('problemTypes') or []):
        if not isinstance(pt, dict): continue
        t = html_to_text(pt.get('title')) or 'Dạng bài'
        out.append(re.sub(r'^\s*[Dd][ạa]ng\s*\d+\s*[:.\-–—]?\s*', '', t).strip() or t)
    return out

_MO_DAU_NHANH = ('MỞ BÀI NHANH (bắt buộc): KHÔNG chào hỏi dài, KHÔNG giới thiệu bản thân, KHÔNG nêu mục tiêu bài trước khi có câu hỏi. '
                 'Beat đầu tiên (không quá 18 từ, think = 0) là một CÂU HỎI hoặc tình huống gây tò mò, kind "question". '
                 'Mục tiêu bài học nêu sau câu hỏi đó, tối đa 2 câu.\n\n')

def _add_mo_dau(p):
    return p.replace('ĐỊNH DẠNG ĐẦU RA', _MO_DAU_NHANH + 'ĐỊNH DẠNG ĐẦU RA', 1)

def script_prompt(lesson, item, res=()):
    return _add_mo_dau(_script_prompt_nhom(lesson, item, res))

def _script_prompt_nhom(lesson, item, res=()):
    p = _script_prompt_orig(lesson, item, res)
    if (item or {}).get('kind') not in ('cdbt', 'ot'): return p
    try:
        lines = ''.join('   - Dạng %d: %s\n' % (i + 1, n) for i, n in enumerate(_cdbt_dang_titles(lesson)))
        rule = _CDBT_RULE % lines
        q = re.sub(r'(?ms)^8\. .*?(?=^ĐỊNH DẠNG ĐẦU RA)', lambda m: rule + '\n', p, count=1)
        if q == p: q = p.replace('ĐỊNH DẠNG ĐẦU RA', rule + '\nĐỊNH DẠNG ĐẦU RA', 1)
        q = re.sub(r'(?m)^- scenes: [^\n]*$', lambda m: '- scenes: đúng theo CẤU TRÚC CHUYÊN ĐỀ BÀI TẬP ở trên. Mỗi phần có 5 đến 14 beats. Tổng lời nói khoảng 1500 đến 2600 từ (video 10 đến 15 phút).', q, count=1)
        return _add_ket_ngan(_add_hinh_rule(q.replace('giáo án (kế hoạch bài dạy) của bài', 'nội dung chuyên đề bài tập')))
    except Exception as e:
        print('   (kịch bản cd-bt) giữ nguyên lời nhắc chung: %s' % e)
        return p

def make_script(cfg, lesson, item, wd, script_file=None):
    """Trả về list các phần giảng. Kịch bản được lưu lại ở kichban.json để lần sau (hoặc khi đăng YouTube lỗi) không phải gọi Gemini lại."""
    wd.mkdir(parents=True, exist_ok=True)
    cache = wd / 'kichban.json'
    if (item or {}).get('kind') == 'gd':  # LBG_GD
        src0 = Path(script_file) if script_file else (cache if cache.exists() else None)  # LBG_GD
        if src0: print('   dùng kịch bản có sẵn:', src0); return norm_script(json.loads(src0.read_text(encoding='utf-8')))  # LBG_GD
        import lbg_giaide  # LBG_GD
        sc0 = lbg_giaide.make_scenes(sys.modules[__name__], cfg, lesson, item, wd)  # LBG_GD
        cache.write_text(json.dumps({'scenes': sc0}, ensure_ascii=False, indent=1), encoding='utf-8')  # LBG_GD
        return sc0  # LBG_GD
    res = lbg_media.list_resources(lesson, item.get('label', ''), cfg) if lbg_media else []
    if res and not script_file and not cache.exists(): print('   tài nguyên đa phương tiện của bài: %d' % len(res))
    src = Path(script_file) if script_file else (cache if cache.exists() else None)
    if src:
        print('   dùng kịch bản có sẵn:', src); return norm_script(json.loads(src.read_text(encoding='utf-8')))
    last = None
    for k in range(3):
        print('   nhờ Gemini viết kịch bản giảng bài...%s' % ('' if k == 0 else ' (lần %d)' % (k + 1)))
        txt = gemini_text(cfg, script_prompt(lesson, item, res))
        txt = re.sub(r'^\s*```(?:json)?\s*|\s*```\s*$', '', txt.strip())
        try:
            sc = norm_script(json.loads(txt)); cache.write_text(json.dumps({'scenes': sc}, ensure_ascii=False, indent=1), encoding='utf-8')
            n = sum(len(s['beats']) for s in sc); words = sum(len(b['say'].split()) for s in sc for b in s['beats'])
            print('   kịch bản: %d phần, %d beat, khoảng %d từ' % (len(sc), n, words)); return sc
        except Exception as e:
            last = e; print('   kịch bản chưa dùng được:', e)
    raise RuntimeError('Gemini không trả về kịch bản hợp lệ: %s' % last)
    # ----------------------------------------------------------------------------- vẽ slide (hiện dần từng ý theo lời giảng)
# LBG_GANDU: kiem tra tu lieu truoc va sau khi viet kich ban
_make_script_goc = make_script


def make_script(cfg, lesson, item, wd, script_file=None):
    if lbg_media and not script_file and hasattr(lbg_media, 'truoc_kich_ban'): lbg_media.truoc_kich_ban(item, wd)
    sc = _make_script_goc(cfg, lesson, item, wd, script_file)
    if lbg_media and hasattr(lbg_media, 'gan_du'): sc = lbg_media.gan_du(sc, item, wd)
    return sc



class Painter:
    LINE_H, AREA_TOP, AREA_H, MAXW = 60, 225, 690, W - 2 * 130
    COL = {'point': ('#e63946', None, None), 'formula': ('#1d3557', '#e8f0fe', '#1d3557'), 'question': ('#f77f00', '#fff1e0', '#f77f00'),
           'answer': ('#2a9d8f', '#e6f6f3', '#2a9d8f'), 'note': ('#7b2cbf', '#f3e8ff', '#7b2cbf')}
    MEDIA_BOX = (130, 205, 1660, 655)      # x, y, rộng, cao: khớp lbg_media.BOX_W/BOX_H
    PREFIX = {'question': 'Câu hỏi: ', 'answer': 'Đáp án: ', 'note': 'Lưu ý: '}

    def __init__(self, cfg, label):
        from PIL import ImageFont, Image, ImageDraw
        self.cfg, self.label = cfg, label
        self.f_title = ImageFont.truetype(find_font(cfg, True), 54); self.f_body = ImageFont.truetype(find_font(cfg), 44)
        self.f_bold = ImageFont.truetype(find_font(cfg, True), 46); self.f_small = ImageFont.truetype(find_font(cfg), 28)
        self.f_big = ImageFont.truetype(find_font(cfg, True), 76)
        self.meas = ImageDraw.Draw(Image.new('RGB', (10, 10)))
        self.av = self.load_avatar(); self.animate = self.av is not None and bool(cfg.get('avatar_anim', True))

    AV = 170                      # đường kính ảnh thầy
    AX, AY = W - 110 - (170 + 16), 2

    def load_avatar(self):
        """Cắt vuông + cắt tròn ảnh thầy (config 'avatar' hoặc thay.png/jpg). Không có ảnh thì trả None, video vẫn dựng."""
        from PIL import Image, ImageDraw
        names = [self.cfg.get('avatar')] if self.cfg.get('avatar') else []
        for n in names + ['thay.png', 'thay.jpg', 'thay.jpeg']:
            p = HERE / n
            if not p.exists(): continue
            try:
                im = Image.open(p).convert('RGB'); w, h = im.size
                cr = self.cfg.get('avatar_crop')      # tuỳ chọn [x, y, cạnh] theo tỉ lệ ảnh, ví dụ [0.08, 0.07, 0.84]
                if cr: x0, y0, s = int(cr[0] * w), int(cr[1] * h), int(cr[2] * w)
                else: s = int(min(w, h) * 0.84); x0 = (w - s) // 2; y0 = int(h * 0.07)
                s = min(s, w, h); x0 = max(0, min(x0, w - s)); y0 = max(0, min(y0, h - s))
                im = im.crop((x0, y0, x0 + s, y0 + s)).resize((self.AV, self.AV), Image.LANCZOS)
                big = Image.new('RGBA', (self.AV + 16, self.AV + 16), (0, 0, 0, 0))
                ImageDraw.Draw(big).ellipse([0, 0, self.AV + 15, self.AV + 15], fill='#e63946')
                m = Image.new('L', (self.AV * 4, self.AV * 4), 0)
                ImageDraw.Draw(m).ellipse([0, 0, self.AV * 4 - 1, self.AV * 4 - 1], fill=255)
                big.paste(im, (8, 8), m.resize((self.AV, self.AV), Image.LANCZOS))
                self.dim = big.copy(); self.dim.putalpha(big.getchannel('A').point(lambda v: int(v * 0.4)))
                print('   dùng ảnh thầy:', p.name)
                return big
            except Exception as e:
                print('   không đọc được ảnh thầy %s: %s' % (n, e))
        print('   CẢNH BÁO: không tìm thấy ảnh thầy (thay.png) trong', HERE)
        return None

    def font_of(self, it): return self.f_bold if it['kind'] == 'formula' else self.f_body
    def wrap(self, text, font, maxw):
        lines, cur = [], ''
        for w in text.split():
            t = (cur + ' ' + w).strip()
            if self.meas.textlength(t, font=font) <= maxw: cur = t
            else:
                if cur: lines.append(cur)
                cur = w
        if cur: lines.append(cur)
        return lines or ['']
    def prep(self, it):    # tính sẵn các dòng và chiều cao của 1 ý
        k = it['kind']; pre = self.PREFIX.get(k, ''); body = tex_alias(it['text'])
        if pre and body.lower().startswith(pre.strip().lower()): body = body[len(pre.strip()):].lstrip(' :')   # tránh "Dự đoán: Dự đoán: ..."
        it['text'] = body; text = pre + body; boxed = k != 'point'
        ml = self.MAXW - (80 if boxed else 44)
        it['lines'] = self.wrap(text, self.font_of(it), ml)
        it['h'] = len(it['lines']) * self.LINE_H + (36 if boxed else 0) + 16
        it['rich'] = None; it['table'] = None
        if k == 'worksheet' and '|' in it['text'] and ';' in it['text']:      # bảng: hàng cách nhau dấu ;, ô cách nhau dấu |
            rows = [[c.strip() for c in r.split('|')] for r in it['text'].split(';') if r.strip()]
            if len(rows) >= 2 and max(len(r) for r in rows) >= 2:
                it['table'] = rows; it['h'] = 64 + len(rows) * 66 + 36 + 16
        if lbg_math and not it['table']: text = lbg_math._boc(text)
        if lbg_math and '$' in text and not it['table']:
            try:
                fo = self.font_of(it); rl = lbg_math.wrap_rich(text, fo, ml)
                it['rich'] = rl; it['lh'] = [max(self.LINE_H, lbg_math.line_height(l, fo) + 10) for l in rl]
                it['h'] = sum(it['lh']) + (36 if boxed else 0) + 16
            except Exception as e:
                it['rich'] = None; print('   (công thức) không dựng được, dùng chữ thường: %s' % e)
        return it

    def add(self, shown, it):    # thêm 1 ý; nếu tràn trang thì bắt đầu trang mới trong cùng phần
        it = self.prep(it)
        if sum(x['h'] for x in shown) + it['h'] > self.AREA_H: shown = []
        return shown + [it]

    def _rich(self, img, it, x, top, align, color):
        fo = self.font_of(it); cy = top
        for ln, lh in zip(it['rich'], it['lh']):
            lbg_math.draw_line(img, ln, fo, color, x, cy, lh, align); cy += lh

    THINK_TXT = {'predict': 'Ghi dự đoán vào vở: %d giây...', 'pair': 'Thảo luận cặp đôi: %d giây...',
                 'worksheet': 'Làm phiếu học tập: %d giây...', 'reflect': 'Viết suy ngẫm vào vở: %d giây...'}

    def think_text(self, think):
        return self.THINK_TXT.get(getattr(self, 'cur_kind', ''), 'Dừng lại, suy nghĩ khoảng %d giây...') % round(think)

    def _table(self, d, img, it, y, newest, edge, txtcol):
        """Phiếu học tập: hàng đầu là tiêu đề, các ô còn lại để học sinh điền."""
        rows = it['table']; n = max(len(r) for r in rows)
        x0, x1 = 160, W - 160; cw = (x1 - x0) / float(n); rh = 66; ty = y + 78
        d.text((160, y + 16), 'Phiếu học tập (ghi vào vở):', font=self.f_bold, fill=edge if newest else '#6b7280')
        line = edge if newest else '#9ca3af'
        for r, row in enumerate(rows):
            for c in range(n):
                cell = row[c] if c < len(row) else ''
                if lbg_math: cell = lbg_math._boc(cell)
                bx0, by0 = x0 + c * cw, ty + r * rh
                d.rectangle([bx0, by0, bx0 + cw, by0 + rh], fill='#cfeaf1' if r == 0 else 'white', outline=line, width=2)
                f = self.f_bold if r == 0 else self.f_body
                if d.textlength(re.sub(r'\\[A-Za-z]+|[${}^_\\]', '', cell), font=f) > cw - 24: f = self.f_small
                if lbg_math and '$' in cell:
                    try:
                        lbg_math.draw_line(img, lbg_math.wrap_rich(cell, f, 10 ** 6)[0], f, txtcol, int(bx0 + cw / 2), by0, rh, 'center'); continue
                    except Exception: cell = cell.replace('$', '')
                d.text((bx0 + cw / 2, by0 + rh / 2), cell, font=f, fill=txtcol, anchor='mm')

    def draw_media(self, d, img, media, caption):
        from PIL import Image
        bx, by, bw, bh = self.MEDIA_BOX
        if media['kind'] == 'image':
            im = Image.open(media['path']).convert('RGB'); im.thumbnail((bw, bh), Image.LANCZOS)
            x, y = bx + (bw - im.width) // 2, by + (bh - im.height) // 2
            d.rectangle([x - 4, y - 4, x + im.width + 3, y + im.height + 3], outline='#1d3557', width=4); img.paste(im, (x, y))
        else:      # video: để ô đen, ffmpeg chèn clip vào đúng khung này
            d.rectangle([bx, by, bx + bw, by + bh], fill='black')
        cap = caption
        cap = tex_alias(cap)
        if lbg_math and cap: cap = lbg_math._boc(cap)
        if lbg_math and cap and '$' in cap:
            try:
                lbg_math.draw_line(img, lbg_math.wrap_rich(cap, self.f_body, 10 ** 6)[0], self.f_body, '#111111', W // 2, 867, 60, 'center'); return
            except Exception: cap = cap.replace('$', '')
        while cap and d.textlength(cap, font=self.f_body) > W - 260 and len(cap) > 10: cap = cap[:-2].rstrip()
        if cap != caption: cap += '…'
        if cap: d.text((W // 2, 897), cap, font=self.f_body, fill='#111111', anchor='mm')

    def draw(self, scene_title, lesson_title, grade, shown, think, idx, total, path, media=None, caption='', speaker='thay'):
        from PIL import Image, ImageDraw
        img = Image.new('RGB', (W, H), '#f4f7fb'); d = ImageDraw.Draw(img)
        d.rectangle([0, 0, W, 170], fill='#1d3557'); d.rectangle([0, 170, W, 182], fill='#e63946')
        t = scene_title
        while d.textlength(t, font=self.f_title) > self.AX - 160 and len(t) > 10: t = t[:-2].rstrip()
        if t != scene_title: t += '…'
        d.text((110, 85), t, font=self.f_title, fill='white', anchor='lm')
        if media:      # ảnh/clip: chiếm khung giữa, chữ của beat thành chú thích bên dưới
            self.draw_media(d, img, media, caption); shown = []
        elif not shown:     # thẻ tiêu đề
            lines = self.wrap(lesson_title, self.f_big, W - 360); y = 470 - len(lines) * 50
            for ln in lines: d.text((W // 2, y), ln, font=self.f_big, fill='#1d3557', anchor='mm'); y += 100
            if grade: d.text((W // 2, y + 20), 'Vật lí %s' % grade, font=self.f_title, fill='#e63946', anchor='mm')
        y = self.AREA_TOP
        for n, it in enumerate(shown):
            newest = n == len(shown) - 1; k = it['kind']; accent, fill, edge = self.COL[k]
            txtcol = '#111111' if newest else '#6b7280'; f = self.font_of(it)
            if k == 'point':
                d.ellipse([130, y + 22, 146, y + 38], fill=accent if newest else '#c9ced6')
                if it.get('rich'):
                    self._rich(img, it, 174, y, 'left', txtcol); y += it['h']; continue
                for i, ln in enumerate(it['lines']): d.text((174, y + i * self.LINE_H), ln, font=f, fill=txtcol)
            else:
                hh = it['h'] - 16
                d.rounded_rectangle([120, y, W - 120, y + hh], radius=18, fill=fill, outline=edge if newest else '#c9ced6', width=5 if newest else 2)
                if it.get('table'):
                    self._table(d, img, it, y, newest, edge, txtcol); y += it['h']; continue
                if it.get('rich'):
                    if k == 'formula': self._rich(img, it, W // 2, y + 18, 'center', edge if newest else txtcol)
                    else: self._rich(img, it, 160, y + 18, 'left', txtcol)
                    y += it['h']; continue
                for i, ln in enumerate(it['lines']):
                    if k == 'formula': d.text((W // 2, y + 18 + i * self.LINE_H + 30), ln, font=f, fill=txtcol if not newest else edge, anchor='mm')
                    else: d.text((160, y + 18 + i * self.LINE_H), ln, font=f, fill=txtcol)
            y += it['h']
        if think:
            d.rounded_rectangle([W // 2 - 520, 935, W // 2 + 520, 993], radius=28, fill='#f77f00')
            d.text((W // 2, 964), self.think_text(think), font=self.f_body, fill='white', anchor='mm')
        d.rectangle([0, H - 8, int(W * idx / max(1, total)), H], fill='#e63946')
        d.text((110, H - 50), '%s  •  %s' % (self.cfg['channel_name'], (lesson_title or self.label) if re.match(r'^gd-\d+-(hsgqg|tst|apho|eupho|ipho|khac)1-\d+$', str(self.label)) else self.label), font=self.f_small, fill='#667085', anchor='lm')  # LBG_HSG_FOOT
        d.text((W - 110, H - 50), '%d / %d' % (idx, total), font=self.f_small, fill='#667085', anchor='rm')
        if self.av is not None:
            if speaker == 'thay':
                if not self.animate: img.paste(self.av, (self.AX, self.AY), self.av)      # khi có hoạt hoạ, ảnh thầy được ffmpeg chèn vào sau
            else:      # học sinh nói: ảnh thầy mờ đi, hiện thẻ báo ai đang trả lời
                img.paste(self.dim, (self.AX, self.AY), self.dim)
                d.rounded_rectangle([self.AX - 330, 184, self.AX - 10, 222], radius=19, fill='#f77f00')
                d.text((self.AX - 170, 203), 'Bạn nữ trả lời' if speaker == 'hs_nu' else 'Bạn nam trả lời', font=self.f_small, fill='white', anchor='mm')
        img.save(path, 'PNG')

Painter.COL.update({'predict': ('#d97706', '#fef3c7', '#d97706'), 'pair': ('#be185d', '#fce7f3', '#be185d'),
                    'worksheet': ('#0e7490', '#e0f7fa', '#0e7490'), 'reflect': ('#4338ca', '#e0e7ff', '#4338ca')})
Painter.PREFIX.update({'predict': 'Dự đoán: ', 'pair': 'Thảo luận: ', 'reflect': 'Suy ngẫm: '})

def _draw_end(self, url, path):
    """Thẻ cuối video: mời làm quiz lấy điểm cộng + mã QR (cần: pip install qrcode; không có thì chỉ hiện địa chỉ)."""
    from PIL import Image, ImageDraw
    img = Image.new('RGB', (W, H), '#f4f7fb'); d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W, 170], fill='#1d3557'); d.rectangle([0, 170, W, 182], fill='#e63946')
    d.text((110, 85), 'Cảm ơn các em đã theo dõi', font=self.f_title, fill='white', anchor='lm')
    y = 235
    for ln in self.wrap('Làm quiz cuối bài, nhận điểm cộng vào sổ', self.f_big, 720):
        d.text((130, y), ln, font=self.f_big, fill='#1d3557'); y += 92
    y += 24
    for t in ('Mở bài giảng, học đủ các phần', 'Làm Quiz và bấm Lưu kết quả', 'Nộp bài, tối đa +1 điểm mỗi bài'):
        d.ellipse([130, y + 16, 150, y + 36], fill='#e63946'); d.text((174, y), t, font=self.f_body, fill='#111111'); y += 70
    label = re.sub(r'^https?://', '', url.split('?')[0]).rstrip('/')
    d.rounded_rectangle([130, y + 30, 830, y + 150], radius=10, fill='#c92a38')
    d.text((480, y + 90), label, font=self.f_bold, fill='white', anchor='mm')
    try:
        import qrcode
        q = qrcode.make(url).convert('RGB').resize((320, 320), Image.NEAREST)
        img.paste(q, (870, 300)); d.text((1030, 650), 'Quét mã vào đúng bài', font=self.f_small, fill='#3b4d68', anchor='mm')
    except Exception:
        pass
    d.text((110, H - 50), '%s  •  %s' % (self.cfg['channel_name'], self.label), font=self.f_small, fill='#667085', anchor='lm')
    img.save(path, 'PNG')

_THUMB_N = [0]   # so dang bai cho chip tren bia
_THUMB_THEME = {
    '10': dict(bg1='#1e7fc8', bg2='#63cde8', acc='#ffc233', badge_fg='#0b3558', tag_bg='#ffffff', tag_fg='#0b3558', stroke='#0a2f55', dots=False),
    '11': dict(bg1='#f4511e', bg2='#ffa000', acc='#27d3c0', badge_fg='#06363d', tag_bg='#fff3b0', tag_fg='#7a2200', stroke='#6e1f00', dots=True),
    '12': dict(bg1='#0a3b2e', bg2='#17604a', acc='#e3b341', badge_fg='#1a1405', tag_bg='#e3b341', tag_fg='#1a1405', stroke='#04150f', dots=False),
}

def _chuan_hoa_bia(t):
    t = re.sub(r'(?i)v\u1eadt l\u00fd', lambda m: m.group(0)[:-1] + ('\u00ed' if m.group(0)[-1] == '\u00fd' else '\u00cd'), t or '')
    return re.sub(r'(?i)d\u0111\u0111h', 'dao \u0111\u1ed9ng \u0111i\u1ec1u h\u00f2a', t)


def _thumb_short_title(t):
    return _thumb_short_title_goc(_chuan_hoa_bia(t))


def _thumb_short_title_goc(t):
    """Rut gon tieu de cho anh bia: bo 'Vat li 10:', 'Bai 1:' va phan sau dau gach/ngoac."""
    t0 = (t or '').strip()
    t = re.sub(r'(?i)^v[\u1eada]t l[\u00edi]\s*\d*\s*[:\-\u2013]?\s*', '', t0)
    t = re.sub(r'(?i)^b[\u00e0a]i\s*\d+\s*[:.\-\u2013]?\s*', '', t)
    t = re.sub(r'(?i)^\s*[ôo]n t[ậa]p\s+[a-z]{0,3}\d?\s*[–\-]?\s*l[ớo]p\s*\d+\s*[:.\-–]?\s*', '', t)  # _BO_LAP_ON_TAP
    t = re.split(r'\s\|\s|\(', t)[0].strip()  # _GIU_GACH
    t = re.sub(r'(?i)\s[\u2013\-]\s*v[\u1eada]t l[\u00edi\u00fd].*$', '', t).strip()
    t = t.rstrip(' .,;:')  # _BO_CHAM
    return (t or t0).upper()

def _thumb_avatar(self, size, ring, accent):
    """Anh thay cat tron, do phan giai cao. Khong co anh thi tra None."""
    from PIL import Image, ImageDraw
    names = [self.cfg.get('avatar')] if self.cfg.get('avatar') else []
    _ex = sorted(q.name for q in HERE.glob('thay_*.png')) + sorted(q.name for q in HERE.glob('thay_*.jpg'))
    if _ex and not names:
        _pool = (['thay.png'] + _ex) if (HERE / 'thay.png').exists() else _ex
        names = [_pool[sum(map(ord, str(getattr(self, 'label', '')))) % len(_pool)]]
    for n in names + ['thay.png', 'thay.jpg', 'thay.jpeg']:
        p = HERE / n
        if not p.exists(): continue
        try:
            im = Image.open(p).convert('RGB'); w, h = im.size
            cr = self.cfg.get('avatar_crop')
            if cr: x0, y0, s = int(cr[0] * w), int(cr[1] * h), int(cr[2] * w)
            else: s = int(min(w, h) * 0.84); x0 = (w - s) // 2; y0 = int(h * 0.07)
            s = min(s, w, h); x0 = max(0, min(x0, w - s)); y0 = max(0, min(y0, h - s))
            im = im.crop((x0, y0, x0 + s, y0 + s)).resize((size, size), Image.LANCZOS)
            big = Image.new('RGBA', (size + 2 * ring, size + 2 * ring), (0, 0, 0, 0))
            ImageDraw.Draw(big).ellipse([0, 0, size + 2 * ring - 1, size + 2 * ring - 1], fill=accent)
            m = Image.new('L', (size * 4, size * 4), 0)
            ImageDraw.Draw(m).ellipse([0, 0, size * 4 - 1, size * 4 - 1], fill=255)
            big.paste(im, (ring, ring), m.resize((size, size), Image.LANCZOS))
            return big
        except Exception as e:
            print('   khong doc duoc anh thay %s: %s' % (n, e))
    return None

def _thumb_widths(n, lh, y0, left, cx, cy, R, gap, cap, pad):
    """Do rong toi da cua tung dong chu: hep lai o cho gan hinh tron anh thay (theo duong cong)."""
    ws = []
    for i in range(n):
        ya = y0 + i * lh + lh * 0.12; yb = y0 + (i + 1) * lh - lh * 0.08
        dy = 0 if ya <= cy <= yb else min(abs(ya - cy), abs(yb - cy))
        lim = cap if dy >= R else min(cap, cx - (R * R - dy * dy) ** 0.5 - gap - left)
        ws.append(max(1, lim - pad))
    return ws

def _thumb_break(words, wlen, n, ws):
    """Chia words thanh dung n dong (dong i rong toi da ws[i]) sao cho can nhat. Tra ve (cost, lines) hoac None."""
    from functools import lru_cache
    N = len(words); INF = float('inf')
    @lru_cache(None)
    def best(i, k):
        if k == n: return (0.0, ()) if i == N else (INF, ())
        if i >= N: return (INF, ())
        res = (INF, ())
        for j in range(i + 1, N + 1):
            w = wlen(' '.join(words[i:j]))
            if w > ws[k]: break
            if k == n - 1 and j != N: continue
            sub = best(j, k + 1)
            if sub[0] == INF: continue
            c = ((ws[k] - w) / ws[k]) ** 2 + sub[0]
            if c < res[0]: res = (c, (j,) + sub[1])
        return res
    c, cuts = best(0, 0)
    if c == INF: return None
    lines, i = [], 0
    for j in cuts:
        lines.append(' '.join(words[i:j])); i = j
    return c, lines

def _draw_thumb(self, title, grade, path):
    """Anh bia YouTube 1280x720: nen rieng moi lop, chu tieu de om theo duong cong anh thay, can giua doc."""
    from PIL import Image, ImageDraw, ImageFont
    th = _THUMB_THEME.get(str(grade).strip(), _THUMB_THEME['10']); acc = th['acc']
    W, H = 1280, 720
    AV, RING, AVX, AVY = 470, 10, 770, 215
    R = AV // 2 + RING; cx = AVX + R; cy = AVY + R
    try:
        mask = Image.linear_gradient('L').resize((W, H))
        img = Image.composite(Image.new('RGB', (W, H), th['bg2']), Image.new('RGB', (W, H), th['bg1']), mask)
    except Exception:
        img = Image.new('RGB', (W, H), th['bg1'])
    glow = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(glow).ellipse([cx - 300, cy - 300, cx + 300, cy + 300], fill=(255, 255, 255, 38))
    img = Image.alpha_composite(img.convert('RGBA'), glow); d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W - 1, H - 1], outline=acc, width=22)  # _VIEN_KHUNG: vien vang du 4 canh
    if th.get('dots'):
        for (x, y, r, col) in [(1180, 120, 12, acc), (1232, 215, 8, '#fff3b0'), (700, 118, 9, '#fff3b0'),
                               (1222, 648, 16, acc), (1150, 690, 9, '#fff3b0'), (40, 690, 0, acc)]:
            if r: d.ellipse([x - r, y - r, x + r, y + r], fill=col)

    fp = find_font(self.cfg, True)
    fbadge = ImageFont.truetype(fp, 64)
    badge = ('V\u1eacT L\u00cd %s' % grade) if grade else 'V\u1eacT L\u00cd'
    _hb = re.match(r'^gd-\d+-(hsgqg|tst|apho|eupho|ipho|khac)1-\d+$', str(getattr(self, 'label', '')))  # LBG_HSG_BADGE
    if _hb: badge = {'hsgqg': 'HSG QUỐC GIA', 'tst': 'CHỌN ĐỘI TUYỂN', 'apho': 'APHO', 'eupho': 'EUPHO', 'ipho': 'IPHO', 'khac': 'OLYMPIC VẬT LÍ'}[_hb.group(1)]
    bw = int(d.textlength(badge, font=fbadge)) + 70
    d.rounded_rectangle([60, 50, 60 + bw, 150], radius=18, fill=acc)
    d.text((60 + bw // 2, 100), badge, font=fbadge, fill=th['badge_fg'], anchor='mm')
    if 3 <= _THUMB_N[0] <= 40:
        _cn = '%d DẠNG BÀI' % _THUMB_N[0]; _fc = ImageFont.truetype(fp, 52)
        _cw = int(d.textlength(_cn, font=_fc)) + 60
        d.rounded_rectangle([60 + bw + 24, 50, 60 + bw + 24 + _cw, 150], radius=18, fill=th['tag_bg'])
        d.text((60 + bw + 24 + _cw // 2, 100), _cn, font=_fc, fill=th['tag_fg'], anchor='mm')

    ch_, bai_ = _ch_bai({'label': self.label})
    _mb = re.match(r'(?i)^\s*b[\u00e0a]i\s*(\d+)', title or '')  # _BAI_TU_TIEU_DE
    if ch_ and str(self.label).lower().startswith('cd-') and _mb: bai_ = _mb.group(1)
    tag = ('CH\u01af\u01a0NG %s \u00b7 B\u00c0I %s' % (ch_, bai_)) if ch_ else ''
    mbt = re.match(r'^cd-bt-\d+-(\d+)$', str(self.label), re.I)
    if not tag and mbt: tag = 'B\u00c0I T\u1eacP \u00b7 B\u00c0I %s' % mbt.group(1)
    mot = re.match(r'(?i)^On_Tap_\d+_(\w+)', str(self.label))
    if not tag and mot: tag = '\u00d4N T\u1eacP \u00b7 %s' % mot.group(1).upper()

    text = _thumb_short_title(title); words = text.split()
    zt, zb = (170, 565) if tag else (170, 660); zc = (zt + zb) / 2
    def _pick(ws_):
        for allow_orphan in (False, True):
            for size in range(130, 56, -4):
                f = ImageFont.truetype(fp, size); lh = int(size * 1.14)
                wl = lambda s, f=f: d.textlength(s, font=f)
                cands = []
                for n in range(1, 6):
                    if n > len(ws_) or n * lh > (zb - zt): continue
                    y0 = zc - n * lh / 2
                    wsd = _thumb_widths(n, lh, y0, 60, cx, cy, R, 34, 720, 14)
                    r = _thumb_break(ws_, wl, n, wsd)
                    if not r: continue
                    cc, lines = r
                    if not allow_orphan and n >= 2:
                        lens = [wl(x) for x in lines]
                        if lens[-1] < 0.4 * max(lens): continue
                    cands.append((cc, n, lines, y0))
                if cands:
                    cc, n, lines, y0 = min(cands, key=lambda t: (t[0], t[1]))
                    return (f, lh, lines, y0)
        return None
    chosen = _pick(words)
    if not chosen:
        alts = []
        for i, w in enumerate(words[:-1]):
            if w.endswith('.') and i >= 1:
                alts.append(words[:i] + [w.rstrip('.')]); break
        for k in range(len(words) - 1, 2, -1):
            alts.append(words[:k - 1] + [words[k - 1].rstrip('.,;:') + '\u2026'])
        for alt in alts:
            chosen = _pick(alt)
            if chosen:
                print('   anh bia: rut gon "%s" -> "%s"' % (text, ' '.join(alt))); break
    if not chosen:
        w2 = words[:3]; w2[-1] = w2[-1].rstrip('.,;:') + '\u2026'
        chosen = _pick(w2)
        print('   anh bia: CAN KIEM TRA TAY "%s"' % text)
    if not chosen:
        f = ImageFont.truetype(fp, 58); lh = int(58 * 1.14)
        chosen = (f, lh, [words[0][:12] + '\u2026'], zc - lh / 2)
    f, lh, lines, y0 = chosen
    for i, ln in enumerate(lines):
        d.text((60, y0 + (i + 0.5) * lh), ln, font=f, fill='white', stroke_width=6, stroke_fill=th['stroke'], anchor='lm')

    if tag:
        ft = ImageFont.truetype(fp, 44)
        tw = int(d.textlength(tag, font=ft)) + 60
        d.rounded_rectangle([60, 590, 60 + tw, 665], radius=14, fill=th['tag_bg'])
        d.text((60 + tw // 2, 628), tag, font=ft, fill=th['tag_fg'], anchor='mm')

    av = _thumb_avatar(self, AV, RING, acc)
    if av is not None: img.paste(av, (AVX, AVY), av)
    d = ImageDraw.Draw(img)
    d.text((1240, 40), self.cfg['channel_name'], font=self.f_small, fill='white',
           stroke_width=2, stroke_fill=th['stroke'], anchor='rm')
    img.convert('RGB').save(path, 'JPEG', quality=92)


Painter.draw_end = _draw_end
try:
    import lbg_theme
    lbg_theme.install(Painter, W, H)
except Exception as _e:
    lbg_theme = None
    print('(giao dien moi khong nap duoc, dung giao dien cu: %s)' % _e)
Painter.draw_thumb = _draw_thumb

try:
    import lbg_avatar
except Exception as _e:
    lbg_avatar = None
    print('(avatar video khong nap duoc, dung anh thay: %s)' % _e)

def _avatar_wire(P, b, idx, dur, speak, fps, workdir, cfg, av_png, src, inp, out):
    """Chen anh thay: dung clip video (lbg_avatar) neu co; thieu clip hoac loi thi quay ve anh tinh nhun nhu cu."""
    if lbg_avatar:
        try:
            r = lbg_avatar.make(P, b, idx, dur, speak, fps, workdir, cfg)
            if r:
                return (['-i', str(r[0]), '-loop', '1', '-framerate', str(fps), '-i', str(r[1])],
                        lbg_avatar.overlay_fc(src, inp, out, P.AX, P.AY))
        except Exception as _e:
            print('   (avatar video loi, dung anh tinh: %s)' % str(_e)[:200])
    return ['-loop', '1', '-framerate', str(fps), '-i', str(av_png)], avatar_fc(src, inp, speak, out)

def avatar_fc(src, inp, speak, out):
    """Bộ lọc ffmpeg: ảnh thầy nhún nhẹ và phồng nhẹ trong lúc thầy nói, hết lời thì đứng yên."""
    r = (Painter.AV + 16) / 2.0
    cx, cy = Painter.AX + r, Painter.AY + r
    on = 'lt(t,%.2f)' % (speak + 0.15)
    k = '%s*abs(sin(2*PI*2.3*t))*(0.65+0.35*sin(2*PI*0.9*t))' % on
    return ("[%s]scale=w='2*round(%.1f*(1+0.03*%s))':h='2*round(%.1f*(1+0.03*%s))':eval=frame[avp];"
            "%s[avp]overlay=x='%.1f-w/2':y='%.1f-h/2+6*%s':eval=frame%s") % (inp, r, k, r, k, src, cx, cy, k, out)

def probe_dur(path):
    r = run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', str(path)])
    try: return float(r.stdout.decode().strip())
    except Exception: return 0.0

def site_link(cfg, item, content='video'):
    """Địa chỉ trang kèm tham số utm: Google Analytics (nếu trang đã cài) sẽ cho biết bài nào, vị trí nào dẫn người xem về trang."""
    base = ((cfg.get('site_url') or 'https://thayhungp.blogspot.com/').strip()).rstrip('/') + '/'
    return '%s?utm_source=youtube&utm_medium=video&utm_campaign=%s&utm_content=%s' % (base, item.get('label') or 'bai-giang', content)

def cta_text(cfg, item):
    if re.match(r'^gd-\d+-(hsgqg|tst|apho|eupho|ipho|khac)1-\d+$', str(item.get('label') or '')):  # LBG_HSG_CTA
        return '▶ Học theo dạng bài và đề HSG Vật lí: https://pnhung72.github.io/bdhsg-vatli/\n▶ Đăng kí kênh để xem các bài tiếp theo.'
    return ('▶ Làm quiz cuối bài, nhận điểm cộng vào sổ: %s\n▶ Đăng kí kênh để xem các bài tiếp theo.' % site_link(cfg, item, 'description'))

def quality_gate(cfg, mp4):
    """Cổng chặn trước khi đăng: video quá ngắn, không có tiếng hoặc tệp quá nhỏ thì KHÔNG đăng."""
    dur = probe_dur(mp4); mb = Path(mp4).stat().st_size / 1e6
    r = run(['ffprobe', '-v', 'error', '-select_streams', 'a', '-show_entries', 'stream=codec_type', '-of', 'csv=p=0', str(mp4)])
    problems = []
    if dur < float(cfg.get('min_minutes', 3)) * 60: problems.append('video chỉ dài %.1f phút' % (dur / 60))
    if 'audio' not in r.stdout.decode(): problems.append('không có âm thanh')
    if mb < 5: problems.append('tệp quá nhỏ (%.1f MB)' % mb)
    if problems: raise RuntimeError('Không đạt kiểm tra trước khi đăng: ' + '; '.join(problems) + '. Xoá work\\<bài>\\final.mp4 để dựng lại.')
    print('   ✔ kiểm tra trước khi đăng: %.1f phút, %.0f MB, có tiếng' % (dur / 60, mb))

# ===== SCRIPT58: mốc video từng dạng của chuyên đề bài tập =====
def _cdbt_segments(chapters, t_end, n):
    import math
    seg, prev = {}, None
    for i, c in enumerate(chapters):
        m = re.match(r'\s*d[ạa]ng\s*(\d+)', str(c.get('title') or ''), re.I)
        k = int(m.group(1)) if m else None
        if k is not None:
            e = chapters[i + 1]['t'] if i + 1 < len(chapters) else t_end
            if k in seg:
                if prev != k: return None
                seg[k][1] = e
            else:
                seg[k] = [c['t'], e]
        prev = k
    if n < 1 or sorted(seg) != list(range(1, n + 1)): return None
    out = []
    for k in range(1, n + 1):
        s, e = int(seg[k][0]), int(math.ceil(seg[k][1]))
        if e - s < 5: return None
        out.append([k, s, e])
    return out

def _cdbt_write_dang(workdir, chapters, t_end, lesson):
    pc = (lesson or {}).get('pageContent') or {}
    n = len([p for p in (pc.get('problemTypes') or []) if isinstance(p, dict)])
    segs = _cdbt_segments(chapters, t_end, n)
    f = Path(workdir) / 'dang.json'
    if segs:
        f.write_text(json.dumps(segs), encoding='utf-8'); print('   video từng dạng: %d mốc %s' % (len(segs), segs))
    else:
        if f.exists(): f.unlink()
        print('   (video từng dạng) tiêu đề các phần không khớp %d dạng, chỉ gắn video tổng hợp. Tiêu đề: %s' % (n, [c.get('title') for c in chapters]))

def _cdbt_dang_kw(wd, item):
    if (item or {}).get('kind') not in ('cdbt', 'ot'): return {}
    try:
        segs = json.loads((Path(wd) / 'dang.json').read_text(encoding='utf-8'))
        return {'dang': json.dumps(segs, separators=(',', ':'))} if segs else {}
    except Exception:
        return {}

_GENERIC_TITLE = re.compile(r'^\s*(mở đầu|khởi động|giới thiệu|bài giảng|chuyên đề bài tập|chuyên đề)\s*[.:]?\s*$', re.I)

_OT_KY = {'CK1': 'học kì 1', 'CK2': 'học kì 2', 'GK1': 'giữa kì 1', 'GK2': 'giữa kì 2'}

def _ot_title(base, item, lesson, suf, title):
    # tieu de on tap co tu khoa tim kiem va so dang bai that (YouTube Studio goi y)
    if (item or {}).get('kind') != 'ot': return title
    m = re.match(r'(?i)^\s*Ôn tập\s+([A-Z]{2})\s*(\d)\s*[–-]\s*Lớp\s*(\d+)', base)
    if not m: return title
    pre, num, g = m.group(1).upper(), m.group(2), m.group(3)
    ky = ('kiểm tra thường xuyên (TX%s)' % num) if pre == 'TX' else _OT_KY.get(pre + num, pre + num)
    try: n = len(_cdbt_dang_titles(lesson))
    except Exception: n = 0
    core = 'Ôn tập %s – Lớp %s: %s' % (ky, g, ('%d dạng bài trọng tâm' % n) if 3 <= n <= 40 else 'các dạng bài trọng tâm')
    new = core[:max(10, 100 - len(suf))].rstrip() + suf
    print('   tiêu đề ôn tập: %s' % new)
    return new

def _write_challenge(workdir, scenes):
    # chon 1 cau hoi thu thach (cau hoi/du doan cuoi cung cua thay) de dua vao mo ta va the cuoi
    f = Path(workdir) / 'challenge.txt'
    pick = ''
    for sc in reversed(scenes):
        for b in reversed(sc['beats']):
            if b.get('kind') not in ('question', 'predict') or b.get('speaker', 'thay') != 'thay': continue
            show, say = str(b.get('show') or ''), str(b.get('say') or '')
            if '?' in show and '$' not in show and len(show.split()) >= 4: pick = show
            elif '?' in say:
                pick = say.split(':', 1)[1].strip() if ':' in say.split('?')[0] else say
            if pick: break
        if pick: break
    pick = re.sub(r'[<>]', '', pick).strip()[:220]
    if pick: f.write_text(pick, encoding='utf-8')
    elif f.exists(): f.unlink()

def _ot_desc(desc, wd):
    try: ch = (Path(wd) / 'challenge.txt').read_text(encoding='utf-8').strip()
    except Exception: return desc
    if not ch: return desc
    head, nl, rest = desc.partition('\n')
    return (head + '\n❓ Thử sức: ' + ch + '\nViết đáp án vào phần bình luận, thầy sẽ phản hồi nhé!' + nl + rest)[:4500]

def _end_say(workdir):
    try: has = bool((Path(workdir) / 'challenge.txt').read_text(encoding='utf-8').strip())
    except Exception: has = False
    if has: return 'Các em viết đáp án câu hỏi thử thách vào phần bình luận, và làm quiz cuối bài trên trang web của thầy nhé.'
    return 'Các em vào trang web của thầy làm quiz cuối bài để nhận điểm cộng nhé.'

_KET_NGAN = ('KẾT BÀI NGẮN (bắt buộc): phần cuối cùng (Tổng kết) chỉ có tối đa 3 beat, mỗi beat không quá 25 từ; chốt đúng 3 ý cần nhớ, '
             'KHÔNG dặn dò dài, KHÔNG kêu gọi làm bài trên web hay đăng kí kênh (thẻ cuối video đã có). '
             'Ngay trước phần Tổng kết, đặt 1 beat kind "question" (speaker "thay") là CÂU HỎI THỬ THÁCH ngắn, có đáp án cụ thể, '
             'để học sinh tự giải và viết đáp án vào phần bình luận; KHÔNG nêu đáp án trong video.\n\n')

def _add_ket_ngan(p):
    return p.replace('ĐỊNH DẠNG ĐẦU RA', _KET_NGAN + 'ĐỊNH DẠNG ĐẦU RA', 1)


def _video_title(lesson, item, label):
    # tiêu đề video: bỏ tiêu đề chung chung ("Mở đầu"); chuyên đề bài tập thiếu tên thì ghép số bài và tên dạng bài
    lesson = lesson or {}; item = item or {}
    hd = (lesson.get('pageContent') or {}).get('header') or {}
    good = []
    for c in (hd.get('title'), lesson.get('title'), item.get('title')):
        t = _nice_title(html_to_text(str(c))) if c else ''
        if t and not _GENERIC_TITLE.match(t): good.append(t)
    if good: return good[0]
    if item.get('kind') == 'cdbt':
        m = re.search(r'-(\d+)$', str(label)); dang = _cdbt_dang_titles(lesson)
        return ('Bài %s' % m.group(1) if m else 'Bài tập') + ((': ' + '; '.join(dang[:2])) if dang else '')
    return _nice_title(str(hd.get('title') or lesson.get('title') or label))

def _nice_title(s):
    """Tiêu đề IN HOA -> chữ thường có hoa đầu câu; giữ hoa chữ đầu sau 'Bài N.' (trước đây thành 'Bài 10. thực hành')."""
    s = str(s or '').strip()
    if s.isupper(): s = s.capitalize()
    return re.sub(r'^((?:Bài|Chủ đề|Chuyên đề)\s*\d*[.:]?\s*)(\w)', lambda m: m.group(1) + m.group(2).upper(), s, flags=re.I)

def _final_mix(workdir):
    """Ghép các đoạn, rồi xuất lần cuối: giữ nguyên hình, chuẩn hóa âm lượng -16 LUFS, AAC 192k 48kHz, faststart."""
    wd = Path(workdir)
    run(['ffmpeg', '-y', '-f', 'concat', '-safe', '0', '-i', 'list.txt', '-c', 'copy', 'tmp_concat.mp4'], cwd=str(wd))
    try:
        run(['ffmpeg', '-y', '-i', 'tmp_concat.mp4', '-c:v', 'copy', '-af', 'loudnorm=I=-16:TP=-1.5:LRA=11', '-c:a', 'aac', '-b:a', '192k', '-ar', '48000', '-ac', '2', '-movflags', '+faststart', 'final.part.mp4'], cwd=str(wd))
        if not (wd / 'final.part.mp4').exists() or (wd / 'final.part.mp4').stat().st_size < 10000: raise RuntimeError('final.mp4 không hợp lệ')
        (wd / 'final.part.mp4').replace(wd / 'final.mp4')
        (wd / 'tmp_concat.mp4').unlink()
    except Exception as e:
        print('   (chuẩn hóa âm lượng) bỏ qua: %s' % e)
        (wd / 'tmp_concat.mp4').replace(wd / 'final.mp4')

_HINH_RULE = """HÌNH MINH HỌA BẰNG MÃ (chỉ cho bài tập có số liệu): ở beat đọc đề của mỗi bài mẫu (kind "point"), thêm khóa "hinh" là một đối tượng, chọn đúng một loại:
   - {"loai":"nem_ngang","H":20,"v0":15,"g":10}  (H: độ cao theo mét, v0: vận tốc đầu theo m/s)
   - {"loai":"luc","luc":[{"ten":"F1","do":10,"goc":0,"gt":"10 N"},{"ten":"F2","do":10,"goc":90,"gt":"10 N"},{"ten":"F","do":14.1,"goc":45,"gt":"?"}]}  (goc: góc so với trục ngang, ngược chiều kim đồng hồ; đại lượng cần tìm ghi gt là ?)
   - {"loai":"do_thi","truc_x":"t (s)","truc_y":"x (m)","diem":[[0,0],[2,10],[4,20]]}  (chỉ cho chuyển động thẳng, đồ thị là đường thẳng hoặc gấp khúc)
    - {"loai":"do_thi_ham","ham":"cos","A":5,"T":0.5,"phi_do":60,"so_chu_ki":2,"truc_y":"x (cm)"}  (dành cho dao động điều hòa x = A.cos(2*pi*t/T + phi); ham là "cos" hoặc "sin"; phi_do là pha ban đầu theo độ; T = 2*pi/omega; TUYỆT ĐỐI không tự liệt kê điểm, chương trình tự vẽ đường hình sin)
   Số liệu trong hinh phải đúng đề bài. Không có loại nào phù hợp thì bỏ khóa hinh. Mỗi bài mẫu tối đa 1 hình, và không dùng hinh ở beat đã có media. Lời nói ở beat đó nên dặn các em nhìn hình để xác định đại lượng đã cho và đại lượng cần tìm."""

def _add_hinh_rule(p):
    return p.replace('ĐỊNH DẠNG ĐẦU RA', _HINH_RULE + '\n\nĐỊNH DẠNG ĐẦU RA', 1)

def _hinh_png(spec, workdir, idx, cfg):
    """Vẽ sơ đồ minh họa từ mô tả (lbg_hinh.py) vào khung đa phương tiện."""
    if spec.get('anh'):      # LBG_HINHDE: hình cắt sẵn từ đề
        return {'kind': 'image', 'path': spec['anh']}
    import lbg_hinh
    out = Path(workdir) / ('s%03d_hinh.png' % idx)
    lbg_hinh.draw(spec, find_font(cfg), str(out))
    return {'kind': 'image', 'path': str(out)}

def _beat_done(mp3, mp4):
    """Doan da dung xong o lan chay truoc (mp3 + mp4 hop le, mp4 moi hon mp3): bo qua de chay lai khong mat cong."""
    try:
        if not (mp3.exists() and mp4.exists()): return False
        if mp3.stat().st_size < 1000 or mp4.stat().st_size < 10000: return False
        if mp4.stat().st_mtime < mp3.stat().st_mtime: return False
        return float(probe_dur(mp4)) > 0.5
    except Exception:
        return False

def build_video(lesson, label, cfg, workdir, item, fake_voice=False, script_file=None):
    final = workdir / 'final.mp4'
    if final.exists() and final.stat().st_size > 10000:
        print('   dùng lại video đã dựng:', final); return final
    scenes = make_script(cfg, lesson, item, workdir, script_file)
    total = sum(len(s['beats']) for s in scenes)
    print('   dựng %d đoạn' % total)
    title = _video_title(lesson, item, label)
    title = _nice_title(title)
    P = Painter(cfg, label); segs, chapters, t_acc, idx = [], [], 0.0, 0
    if lbg_theme:
        try: lbg_theme.prepare(P, title)
        except Exception as _e: print('   (giao dien moi: prepare loi: %s)' % _e)
    fps = int(cfg.get('fps', 24)); fonts = (find_font(cfg), find_font(cfg, True)); used, skipped = [], []
    av_png = workdir / 'avatar.png'
    if P.animate: P.av.save(av_png)
    for _si, sc in enumerate(scenes):
        P.cur_ctx = (_si, len(scenes), item.get('kind'), 1, 1)
        shown = []; chapters.append({'t': round(t_acc, 1), 'title': sc['title']})
        for b in sc['beats']:
            idx += 1
            if b['show']: shown = P.add(shown, {'kind': b['kind'], 'text': b['show']})
            P.cur_kind = b['kind']
            png, mp3, mp4 = workdir / ('s%03d.png' % idx), workdir / ('s%03d.mp3' % idx), workdir / ('s%03d.mp4' % idx)
            med = None
            if b.get('media') and lbg_media:
                med = lbg_media.resolve(b['media'], cfg, label, fonts)
                (used if med else skipped).append(b['media'])
            if not med and b.get('hinh'):
                try: med = _hinh_png(b['hinh'], workdir, idx, cfg)
                except Exception as e: print('   (hình minh họa) bỏ qua: %s' % str(e)[:120])
            P.draw(sc['title'], title, ('' if re.match(r'^gd-\d+-(hsgqg|tst|apho|eupho|ipho|khac)1-\d+$', str(item.get('label') or '')) else item.get('grade', '')), shown, b['think'], idx, total, png, media=med, caption=b['show'], speaker=b.get('speaker', 'thay'))
            if cfg.get('resume', True) and _beat_done(mp3, mp4): t_acc += probe_dur(mp4); segs.append(mp4); print('   doan %d/%d da co san, bo qua' % (idx, total)); continue
            if not ((workdir / 'giu_giong.txt').exists() and mp3.exists() and mp3.stat().st_size > 1000): tts(speakable(b['say']) or sc['title'], cfg, mp3, fake_voice, b.get('speaker', 'thay'))  # LBG_GIU_GIONG
            speak = probe_dur(mp3); anim = P.animate and b.get('speaker', 'thay') == 'thay'
            mp4_dich, mp4 = mp4, mp4.with_name(mp4.stem + '.part.mp4')
            enc = ['-c:v', 'libx264', '-preset', str(cfg.get('x264_preset', 'medium')), '-crf', str(cfg.get('crf', 18)), '-pix_fmt', 'yuv420p', '-r', str(fps), '-g', str(fps * 2), '-c:a', 'aac', '-b:a', '160k', '-ar', '44100', '-ac', '2']
            if med and med['kind'] == 'video':
                dur = max(probe_dur(mp3) + 0.6 + b['think'], min(med.get('dur') or 0, float(cfg.get('clip_max', 25))))
                bx, by, bw, bh = Painter.MEDIA_BOX
                fc = '[1:v]fps=%d,scale=%d:%d:force_original_aspect_ratio=decrease[v1];[0:v][v1]overlay=x=%d+(%d-w)/2:y=%d+(%d-h)/2[v]' % (fps, bw, bh, bx, bw, by, bh)
                av_in, vlab = [], '[v]'
                if anim:
                    av_in, _fa = _avatar_wire(P, b, idx, dur, speak, fps, workdir, cfg, av_png, '[v]', '3:v', '[vv]'); fc += ';' + _fa; vlab = '[vv]'
                run(['ffmpeg', '-y', '-loop', '1', '-framerate', str(fps), '-i', str(png), '-stream_loop', '-1', '-i', med['path'], '-i', str(mp3)] + av_in + [
                     '-filter_complex', fc, '-map', vlab, '-map', '2:a', '-af', 'apad=whole_dur=%.2f' % dur, '-t', '%.2f' % dur] + enc + [str(mp4)])
            else:
                if anim:
                    dur = speak + 0.6 + b['think']
                    av_in, _fa = _avatar_wire(P, b, idx, dur, speak, fps, workdir, cfg, av_png, '[0:v]', '2:v', '[v]'); fc = _fa + ';[1:a]apad=whole_dur=%.2f[a]' % dur
                    run(['ffmpeg', '-y', '-loop', '1', '-framerate', str(fps), '-i', str(png), '-i', str(mp3), *av_in,
                         '-filter_complex', fc, '-map', '[v]', '-map', '[a]', '-t', '%.2f' % dur, '-tune', 'stillimage'] + enc + [str(mp4)])
                else:
                    run(['ffmpeg', '-y', '-loop', '1', '-framerate', str(fps), '-i', str(png), '-i', str(mp3), '-af', 'apad=pad_dur=%.2f' % (0.6 + b['think']), '-shortest',
                         '-tune', 'stillimage', '-vf', 'scale=%d:%d' % (W, H)] + enc + [str(mp4)])
            mp4.replace(mp4_dich); mp4 = mp4_dich
            t_acc += probe_dur(mp4); segs.append(mp4); print('   đoạn %d/%d xong' % (idx, total), end='\r')
    if item.get('kind') in ('cdbt', 'ot'):      # SCRIPT58: mốc từng dạng để gắn video vào json
        try: _cdbt_write_dang(workdir, chapters, t_acc, lesson)
        except Exception as e: print('   (video từng dạng) bỏ qua: %s' % e)
    try: _write_challenge(workdir, scenes)
    except Exception as e: print('   (câu hỏi thử thách) bỏ qua: %s' % e)
    if cfg.get('end_card', True):      # thẻ cuối: lời mời làm quiz + mã QR. Tắt bằng "end_card": false trong config.json
        try:
            png, mp3, mp4 = workdir / 'send.png', workdir / 'send.mp3', workdir / 'send.mp4'
            P.draw_end(site_link(cfg, item, 'endcard'), png)
            tts(_end_say(workdir), cfg, mp3, fake_voice, 'thay')
            run(['ffmpeg', '-y', '-loop', '1', '-framerate', str(fps), '-i', str(png), '-i', str(mp3), '-af', 'apad=pad_dur=%.2f' % float(cfg.get('end_card_sec', 6)), '-shortest',
                 '-tune', 'stillimage', '-vf', 'scale=%d:%d' % (W, H)] + enc + [str(mp4)])
            t_acc += probe_dur(mp4); segs.append(mp4)
        except Exception as e:
            print('   (thẻ cuối) bỏ qua: %s' % e)
    lst = workdir / 'list.txt'
    lst.write_text(''.join("file '%s'\n" % p.name for p in segs), encoding='utf-8')
    _final_mix(workdir)
    (workdir / 'chapters.json').write_text(json.dumps(chapters, ensure_ascii=False), encoding='utf-8')
    for p in workdir.glob('s*.*'): p.unlink()
    print('\n   video: %s (%.1f MB, %.1f phút)' % (final, final.stat().st_size / 1e6, t_acc / 60))
    if used or skipped: print('   đa phương tiện: dùng %d, bỏ qua %d%s' % (len(used), len(skipped), (' (' + '; '.join(skipped)[:200] + ')') if skipped else ''))
    return final

def chapter_text(workdir):
    """Mục lục cho phần mô tả YouTube (YouTube cần mốc đầu 0:00, ít nhất 3 mục, mỗi mục từ 10 giây)."""
    try: ch = json.loads((Path(workdir) / 'chapters.json').read_text(encoding='utf-8'))
    except Exception: return ''
    keep = []
    for i, c in enumerate(ch):
        nxt = ch[i + 1]['t'] if i + 1 < len(ch) else c['t'] + 999
        if nxt - c['t'] >= 10 or not keep and i == 0: keep.append(c)
    if len(keep) < 3: return ''
    keep[0] = dict(keep[0], t=0)
    f = lambda s: '%d:%02d' % (int(s) // 60, int(s) % 60)
    return 'Mục lục:\n' + '\n'.join('%s %s' % (f(c['t']), c['title']) for c in keep)

def _doc_t(s):
    """Chu t, T dung mot minh (t1, t_2, delta t...) doc la 'tê'. Chu tren man hinh khong doi."""
    import unicodedata
    s = unicodedata.normalize('NFC', s)
    s = re.sub(r'(?<![^\W\d_])[tT]_?(?=\d)', ' tê ', s)
    return re.sub(r'(?<![^\W\d_])[tT](?![^\W\d_])_?', ' tê ', s)

def speakable(s):
    for _i in range(3):
        s = re.sub(r'\\d?frac\s*\{([^{}]*)\}\s*\{([^{}]*)\}', r' \1 trên \2 ', s)
    s = re.sub(r'\\sqrt\s*\{([^{}]*)\}', r' căn bậc hai của \1 ', s)
    s = re.sub(r'\\?text\s*\{', ' ', s)
    s = re.sub(r'_\s*\{', ' ', s)
    s = re.sub(r'\^\s*\{', ' mũ ', s)
    s = s.replace('{', ' ').replace('}', ' ').replace('\\', ' ')
    s = re.sub(r'\s+', ' ', s).strip()
    for _k, _v in (('Δ', ' delta '), ('δ', ' đen ta '), ('Ω', ' ôm '), ('ω', ' ô mê ga '), ('μ', ' mi crô '), ('µ', ' mi crô '), ('λ', ' lam đa '), ('π', ' pi '), ('α', ' an pha '), ('β', ' bê ta '), ('γ', ' ga ma '), ('θ', ' tê ta '), ('φ', ' phi '), ('ρ', ' rô '), ('σ', ' xích ma '), ('τ', ' tau '), ('ε', ' ép xi lon ')):
        s = s.replace(_k, _v)
    for _k, _v in (('CK', 'cuối kì'), ('GK', 'giữa kì'), ('TX', 'thường xuyên'), ('HK', 'học kì')):
        s = re.sub(r'(?<![A-Za-zÀ-ỹ])%s\s*-?\s*([1-4])(?!\d)' % _k, _v + r' \1', s)
    s = re.sub(r'\)\s+(\w)', lambda m: '. ' + m.group(1) if m.group(1).isupper() else m.group(0), s)
    rep = [('²', ' bình phương'), ('³', ' lập phương'), ('°C', ' độ C'), ('%', ' phần trăm'), ('×', ' nhân '), ('·', ' nhân '), ('→', ' suy ra '), ('≈', ' xấp xỉ '), ('≥', ' lớn hơn hoặc bằng '), ('≤', ' nhỏ hơn hoặc bằng '), ('=', ' bằng '), ('Δ', ' đen ta '), ('λ', ' lam đa '), ('ρ', ' rô '), ('ω', ' ô mê ga '), ('π', ' pi '), ('"', ''), ('$', ''), ('\\', ' '), ('(', ', '), (')', ', ')]
    for a, b in rep: s = s.replace(a, b)
    s = re.sub(r'(?<=\w)/(?=\w)', ' trên ', s)
    s = _doc_t(s)
    s = re.sub(r'\s+', ' ', s)
    s = re.sub(r'\s+([,.;:!?])', r'\1', s)
    s = re.sub(r'[,.;:](?:\s*[,.;:])+', lambda m: m.group(0).strip()[-1], s)
    return s.strip(' ,')

def run(cmd, **kw):
    r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **kw)
    if r.returncode != 0: raise RuntimeError('Lệnh lỗi: %s\n%s' % (' '.join(map(str, cmd[:3])), r.stderr.decode('utf-8', 'ignore')[-600:]))
    return r

def tts(text, cfg, out_mp3, fake=False, speaker='thay'):
    if fake:   # chỉ để thử đường ống khi không có mạng: im lặng, độ dài theo số từ
        secs = max(2.0, len(text.split()) / 2.6)
        run(['ffmpeg', '-y', '-f', 'lavfi', '-i', 'anullsrc=r=24000:cl=mono', '-t', '%.2f' % secs, '-q:a', '9', str(out_mp3)]); return
    import lbg_tts
    vo, ra, pi = voice_for(cfg, speaker)
    lbg_tts.synth(text, vo, ra, pi, out_mp3, tries=int(cfg.get('tts_tries', 10)))
    # ----------------------------------------------------------------------------- YouTube
class QuotaError(Exception): pass
class AuthError(RuntimeError): pass      # token YouTube chết/chưa đăng nhập: cần chạy dang_nhap_lai.bat

def yt_service(cfg, interactive=True):
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build
    scopes = ['https://www.googleapis.com/auth/youtube.upload']
    tok, cs = HERE / 'token.json', HERE / cfg['client_secret']
    _full = 'https://www.googleapis.com/auth/youtube'
    try: have = (json.loads(tok.read_text(encoding='utf-8')).get('scopes') or []) if tok.exists() else []
    except Exception: have = []
    if _full in have: scopes = scopes + [_full]
    elif interactive and tok.exists():      # đăng nhập lại để xin thêm quyền danh sách phát
        try: tok.replace(tok.with_name('token.json.old_upload'))
        except Exception: pass
    creds = Credentials.from_authorized_user_file(str(tok), scopes) if tok.exists() else None
    if creds and creds.expired and creds.refresh_token:
        try: creds.refresh(Request())
        except Exception as e:      # invalid_grant: Token has been expired or revoked
            print('   ⚠ token YouTube không làm mới được (%s)' % str(e)[:80])
            try: tok.replace(tok.with_name('token.json.old'))
            except Exception: pass
            creds = None
    if not creds or not creds.valid:
        if not interactive: raise AuthError('Chưa đăng nhập YouTube (token hết hạn hoặc bị thu hồi). Chạy dang_nhap_lai.bat')
        if not cs.exists(): raise RuntimeError('Thiếu %s (tải từ Google Cloud Console, xem HUONG_DAN.md).' % cs.name)
        creds = InstalledAppFlow.from_client_secrets_file(str(cs), [scopes[0], _full]).run_local_server(port=0)
    tok.write_text(creds.to_json(), encoding='utf-8')
    return build('youtube', 'v3', credentials=creds)

def _playlist_title(cfg, item):
    """cd-bt-<lớp>-<bài>: 1 danh sách cho cả lớp. bg-/cd-<lớp>-<chương>-<bài>: mỗi chương 1 danh sách."""
    g = item.get('grade', ''); k = item.get('kind')
    m = re.match(r'^(?:bg|cd)-\d+-(\d+)-\d+$', str(item.get('label', '')), re.I)
    ch = m.group(1) if m else str(item.get('chuong', '') or '').strip()
    _hp = re.match(r'^gd-\d+-(hsgqg|tst|apho|eupho|ipho|khac)1-\d+$', str(item.get('label') or ''))  # LBG_HSG_PL
    if _hp: return {'hsgqg': 'Giải đề HSG quốc gia', 'tst': 'Giải đề chọn đội tuyển', 'apho': 'Giải đề APhO', 'eupho': 'Giải đề EuPhO', 'ipho': 'Giải đề IPhO', 'khac': 'Giải đề Olympic Vật lí'}[_hp.group(1)]
    if k == 'gd': return 'V\u1eadt l\u00ed %s \u2013 Gi\u1ea3i \u0111\u1ec1' % g  # LBG_GD
    if k == 'ot': return 'V\u1eadt l\u00ed %s \u2013 \u00d4n t\u1eadp ki\u1ec3m tra' % g
    if k == 'cdbt': return 'Vật lí %s – Chuyên đề bài tập' % g
    if k == 'cd': return ('Vật lí %s – Chuyên đề học tập – Chương %s' % (g, ch)) if ch else ('Vật lí %s – Chuyên đề học tập' % g)
    bk = cfg.get('book', 'Kết nối tri thức')
    return ('Vật lí %s – Chương %s – Bài giảng %s' % (g, ch, bk)) if ch else ('Vật lí %s – Bài giảng %s' % (g, bk))

def _playlist_add(yt, cfg, item, vid):
    """Thêm video vào danh sách phát theo khối lớp/loại bài (tự tạo nếu chưa có). Lỗi chỉ cảnh báo, không làm hỏng việc đăng."""
    if not cfg.get('playlists', True): return
    title = _playlist_title(cfg, item); cache_f = HERE / 'playlists.json'
    try: cache = json.loads(cache_f.read_text(encoding='utf-8'))
    except Exception: cache = {}
    try:
        pid = cache.get(title)
        if not pid:
            page = None
            while True:
                r = yt.playlists().list(part='snippet', mine=True, maxResults=50, pageToken=page).execute()
                for it in r.get('items', []):
                    if it['snippet']['title'] == title: pid = it['id']
                page = r.get('nextPageToken')
                if pid or not page: break
            if not pid:
                body = {'snippet': {'title': title, 'description': 'Danh sách phát %s, theo chương trình GDPT 2018. %s' % (title, cfg.get('channel_name', '')), 'defaultLanguage': 'vi'},
                        'status': {'privacyStatus': cfg.get('playlist_privacy', cfg.get('privacy', 'unlisted'))}}
                pid = yt.playlists().insert(part='snippet,status', body=body).execute()['id']
                print('   đã tạo danh sách phát: %s' % title)
            cache[title] = pid
            cache_f.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding='utf-8')
        yt.playlistItems().insert(part='snippet', body={'snippet': {'playlistId': pid, 'resourceId': {'kind': 'youtube#video', 'videoId': vid}}}).execute()
        print('   đã thêm vào danh sách phát: %s' % title)
    except Exception as e:
        if cache.pop(title, None) is not None:
            try: cache_f.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding='utf-8')
            except Exception: pass
        print('   (cảnh báo) chưa thêm được vào danh sách phát (cần chạy --login để xin quyền?): %s' % str(e)[:140])

def _ch_bai(item):
    m = re.match(r'^(?:bg|cd)-\d+-(\d+)-(\d+)$', str(item.get('label', '')), re.I)
    return (m.group(1), m.group(2)) if m else ('', '')

def upload(cfg, mp4, lesson, item):
    from googleapiclient.errors import HttpError
    from googleapiclient.http import MediaFileUpload
    yt = yt_service(cfg, interactive=False)
    pc = lesson.get('pageContent') or {}; hd = pc.get('header') or {}
    base = _video_title(lesson, item, item['label'])
    base = _nice_title(base)
    bk = cfg.get('book', 'Kết nối tri thức') if item.get('kind') in ('bg', 'cd') else ''; ch_, bai_ = _ch_bai(item); suf = ' | Vật lí %s%s%s' % (item['grade'], (' Chương ' + ch_) if ch_ else '', (' ' + bk) if bk else ''); cd_ = item.get('kind') == 'cdbt'; suf = '' if cd_ else suf; title = (('Chuyên đề bài tập Vật lí %s: %s' % (item['grade'], base)) if cd_ else base)[:max(10, 100 - len(suf))].rstrip() + suf
    try: title = _ot_title(base, item, lesson, suf, title)
    except Exception as _e: print('   (tiêu đề ôn tập) giữ tiêu đề cũ: %s' % _e)
    _hsg = re.match(r'^gd-\d+-(hsgqg|tst|apho|eupho|ipho|khac)1-\d+$', str(item.get('label') or ''))  # LBG_HSG_TITLE
    if _hsg:
        _s = ' | ' + {'hsgqg': 'Học sinh giỏi quốc gia', 'tst': 'Chọn đội tuyển', 'apho': 'APhO', 'eupho': 'EuPhO', 'ipho': 'IPhO', 'khac': 'Kì thi khác'}[_hsg.group(1)]
        title = base[:100 - len(_s)].rstrip() + _s
    _nam = (lesson.get('giaide') or {}).get('namHoc')  # LBG_CHINHTHUC
    if _nam:
        _s = ' | Chính thức_%s' % _nam
        title = base[:100 - len(_s)].rstrip() + _s
    chap = chapter_text(Path(mp4).parent)
    head = 'Bài giảng %s, Vật lí %s%s%s (Chương trình GDPT 2018).' % (base, item['grade'], (' chương ' + ch_) if ch_ else '', (' ' + bk) if bk else ''); desc = (head + '\n' + cta_text(cfg, item) + '\n\n' + html_to_text(hd.get('description')) + ('\n\n' + chap if chap else '') + '\n\n' + 'Video bài giảng %s.' % cfg['channel_name'])[:4500]
    desc = _ot_desc(desc, Path(mp4).parent)
    if _nam:  # LBG_CHINHTHUC
        _link = (lesson.get('giaide') or {}).get('linkDe')
        desc = ('Đề kiểm tra chính thức năm học %s.\n' % _nam + ('▶ Link đề kiểm tra: %s\n' % _link if _link else '') + desc)[:4900]
    if _hsg:  # LBG_HSG_HEAD
        desc = re.sub(r', Vật lí \d+[^\n]*?\(Chương trình GDPT 2018\)\.', '.', desc, count=1)
    try:  # link danh sach phat
        _pid = json.loads((HERE / 'playlists.json').read_text(encoding='utf-8')).get(_playlist_title(cfg, item))
        if _pid and cfg.get('playlists', True):
            _h, _, _r = desc.partition('\n'); desc = (_h + '\n▶ Xem cả danh sách phát theo thứ tự: https://www.youtube.com/playlist?list=' + _pid + '\n' + _r)[:4900]
    except Exception: pass
    try:      # LBG_DETHI: link file de cho video giai de
        import lbg_dethi
        desc = lbg_dethi.add(desc, item, Path(mp4).parent)
    except Exception as _e: print('   (đề thi) bỏ qua: %s' % _e)
    body = {'snippet': {'title': title, 'description': desc, 'tags': ['Vật lí', 'Vật lí %s' % item['grade'], 'bài giảng', cfg['channel_name'], base[:60].replace(',', ' ')] + (['Vật lí %s %s' % (item['grade'], bk), bk] if bk else []) + (['Vật lí %s chương %s' % (item['grade'], ch_), 'Vật lí %s bài %s' % (item['grade'], bai_)] if ch_ else []), 'categoryId': '27', 'defaultLanguage': 'vi', 'defaultAudioLanguage': 'vi'},
            'status': {'privacyStatus': cfg['privacy'], 'selfDeclaredMadeForKids': False}}
    req = yt.videos().insert(part='snippet,status', body=body, media_body=MediaFileUpload(str(mp4), chunksize=8 * 1024 * 1024, resumable=True, mimetype='video/mp4'))
    resp = None
    try:
        while resp is None:
            st, resp = req.next_chunk()
            if st: print('   đăng lên YouTube: %d%%' % int(st.progress() * 100), end='\r')
    except HttpError as e:
        txt = (e.content or b'').decode('utf-8', 'ignore')
        if e.resp.status in (400, 403) and re.search(r'quotaExceeded|uploadLimitExceeded|dailyLimitExceeded|rateLimitExceeded', txt):
            raise QuotaError(re.sub(r'\s+', ' ', txt)[:200])
        raise RuntimeError('YouTube trả lỗi %s: %s' % (e.resp.status, txt[:300]))
    print()
    try:      # ảnh bìa riêng (tăng tỉ lệ bấm xem). Kênh cần xác minh số điện thoại mới đặt được ảnh bìa riêng
        try: _THUMB_N[0] = len(_cdbt_dang_titles(lesson)) if item.get('kind') in ('cdbt', 'ot') else 0
        except Exception: _THUMB_N[0] = 0
        tp = Path(mp4).parent / 'thumb.jpg'; Painter(cfg, item['label']).draw_thumb(base, item.get('grade', ''), tp)
        yt.thumbnails().set(videoId=resp['id'], media_body=MediaFileUpload(str(tp), mimetype='image/jpeg')).execute(); print('   đã gắn ảnh bìa')
    except Exception as e:
        print('   (cảnh báo) chưa gắn được ảnh bìa: %s' % str(e)[:140])
    _playlist_add(yt, cfg, item, resp['id']); return resp['id']

def watchable(vid, tries=8, wait=20):
    import requests
    url = 'https://www.youtube.com/oembed'
    for k in range(tries):
        try:
            if requests.get(url, params={'url': 'https://www.youtube.com/watch?v=' + vid, 'format': 'json'}, timeout=30).status_code == 200: return True
        except Exception: pass
        time.sleep(wait)
    return False

def attach(cfg, item, vid):
    """Gọi nút ghi video có sẵn (QuanLyBaiGiangApi: qlbgGhiVideo). Lỗi ở đây không làm mất video: Apps Script lbg vẫn tự ghi JSON khi báo xong."""
    if not cfg.get('ql_url'): return False
    if item.get('kind') == 'gd': return False  # LBG_GD
    if item.get('kind') in ('cdbt', 'ot'): return False
    loai = 'baiGiang' if item['kind'] == 'bg' else 'cdVatLi'
    try:
        j = http_json(cfg['ql_url'], dict(action='qlbgGhiVideo', loai=loai, lop=item['grade'], value='%s|%s' % (item['chuong'], item['bai']), video=vid, token=cfg['token']), 120)
        if j.get('success'): print('   đã gắn video vào', j.get('fileName')); return True
        print('   (cảnh báo) nút ghi video báo:', j.get('error'))
    except Exception as e:
        print('   (cảnh báo) không gọi được nút ghi video:', e)
    return False

# ----------------------------------------------------------------------------- xử lý 1 bài / vòng lặp
def auth_stop(cfg, label, e):
    print('   ⏸ YouTube cần đăng nhập lại: %s' % str(e)[:160])
    print('   → Chạy dang_nhap_lai.bat, xong chạy lại chay_video.bat. Bài %s được trả về hàng đợi, video đã dựng (nếu có) vẫn giữ.' % label)
    try: lbg(cfg, 'vqRelease', label=label)
    except Exception as e2: print('   (không trả được bài về hàng đợi):', e2)
    return 'auth'

def process(cfg, item, lesson, keep):
    label = item['label']; print('▶ %s – %s' % (label, item.get('title', '')))
    wd = WORK / label
    try:
        yt_service(cfg, interactive=False)      # kiểm tra đăng nhập YouTube TRƯỚC khi tốn công dựng video
        if lesson.get('chinhthuc'):  # LBG_CHINHTHUC
            import lbg_chinhthuc
            lesson = lbg_chinhthuc.tu_hang_doi(cfg, lesson, item)
        mp4 = build_video(lesson, label, cfg, wd, item)
        quality_gate(cfg, mp4)
        vid = upload(cfg, mp4, lesson, item)
        dkw = _cdbt_dang_kw(wd, item)      # SCRIPT58
        print('   đã đăng:', vid, '→ kiểm tra xem được...')
        if not watchable(vid):
            lbg(cfg, 'vqReport', label=label, result='private', youtubeId=vid, **dkw, message='Đã đăng (%s) nhưng chưa xem được: dự án API chưa xác minh nên video bị khoá riêng tư, hoặc YouTube còn đang xử lý. Kiểm tra rồi gắn tay.' % cfg['privacy'])
            print('   ⚠ video chưa xem được, đã ghi trạng thái "Cần kiểm tra"'); return 'private'
        if cfg.get('auto_attach'):      # kiểu cũ: gắn thẳng vào bài, không chờ duyệt
            attach(cfg, item, vid); lbg(cfg, 'vqReport', label=label, result='done', youtubeId=vid, **dkw); print('   ✔ xong, đã gắn vào bài')
        else:      # mặc định: video chờ thầy xem và duyệt rồi mới gắn (bấm "Duyệt và gắn" trên trang Lịch báo giảng)
            lbg(cfg, 'vqReport', label=label, result='review', youtubeId=vid, **dkw, message='Video đã đăng, chờ thầy xem và duyệt.')
            print('   ✔ xong, video chờ duyệt:', 'https://www.youtube.com/watch?v=' + vid)
        try:  # Short 9:16 (lbg_short.py), chi chay khi config.json co "short": true
            import lbg_short as _lbg_short
            import sys as _sys_short
            _lbg_short.run(_sys_short.modules[__name__], cfg, item, lesson, wd, vid)
        except Exception as _e_short:
            print('   (Short) bo qua: %s' % _e_short)
        if not keep: shutil.rmtree(wd, ignore_errors=True)
        return 'done'
    except AuthError as e:
        return auth_stop(cfg, label, e)
    except GeminiQuota as e:
        when = int((time.time() + 30 * 60) * 1000)
        lbg(cfg, 'vqReport', label=label, result='quota', retryAt=when, message='Hết quota Gemini: ' + str(e)[:160])
        print('   ⏸ hết quota Gemini, hẹn thử lại sau 30 phút'); return 'gquota'
    except QuotaError as e:
        r = lbg(cfg, 'vqReport', label=label, result='quota', message=str(e))
        t = time.strftime('%d/%m %H:%M', time.localtime(r['row']['retryAt'] / 1000))
        print('   ⏸ hết quota YouTube, hẹn thử lại lúc', t); return 'quota'
    except Exception as e:
        if 'invalid_grant' in str(e): return auth_stop(cfg, label, e)      # token chết giữa lúc đăng
        print('   ✘ lỗi:', e)
        try: lbg(cfg, 'vqReport', label=label, result='error', message=str(e)[:300])
        except Exception as e2: print('   (không báo được lỗi lên máy chủ):', e2)
        return 'error'

def sleep_for(sec):     # ngủ từng đoạn ngắn để Ctrl+C dừng được ngay
    end = time.time() + sec
    while time.time() < end: time.sleep(min(15, max(0.1, end - time.time())))

def main_loop(cfg, watch, keep):
    done, was_paused = 0, False
    while True:
        local_pause = PAUSE_FILE.exists(); r = {}
        if not local_pause:
            try: r = lbg(cfg, 'vqNext')
            except Exception as e:
                if not watch: raise
                print('Không hỏi được hàng đợi (%s). Thử lại sau 1 phút...' % e); sleep_for(60); continue
        if local_pause or r.get('paused'):
            if not watch: print('Đang tạm dừng (%s). Thoát.' % ('tệp PAUSE.txt' if local_pause else 'nút trên trang web')); break
            if not was_paused: print('⏸ Tạm dừng (%s). Bài đang làm đã xong, không nhận bài mới. Sửa mã thoải mái; chạy tiếp bằng cách %s.' % (('tệp PAUSE.txt', 'xoá PAUSE.txt') if local_pause else ('nút trên trang web', 'bấm Chạy tiếp trên trang web'))); was_paused = True
            sleep_for(60); continue
        if was_paused: print('▶ Chạy tiếp.'); was_paused = False
        if r.get('retry'): continue
        if not r.get('item'):
            c = r.get('counts', {}); print('Hết việc đến hạn. Hàng đợi: %s' % ', '.join('%s=%s' % kv for kv in c.items()))
            nxt = r.get('nextRetryAt')
            if watch and nxt:
                print('Ngủ đến %s...' % time.strftime('%d/%m %H:%M', time.localtime(nxt / 1000))); sleep_for(max(30, nxt / 1000 - time.time() + 5)); continue
            break
        try: res = process(cfg, r['item'], r['lesson'], keep)
        except KeyboardInterrupt:      # Ctrl+C giữa chừng: trả bài về hàng đợi để lần sau làm ngay
            try: lbg(cfg, 'vqRelease', label=r['item']['label'])
            except Exception: pass
            print('\nĐã dừng giữa chừng, bài %s được trả về hàng đợi.' % r['item']['label']); raise
        if res == 'auth': break      # cần người đăng nhập lại, chạy tiếp cũng vô ích
        if res in ('quota', 'gquota'):
            if watch:
                if res == 'gquota': print('Chờ 30 phút rồi thử lại (hết quota Gemini)...'); sleep_for(30 * 60)
                continue
            print('Dừng: hết quota %s. Chạy lại chương trình sau giờ hẹn.' % ('Gemini' if res == 'gquota' else 'YouTube')); break
        done += res == 'done'
    print('Đã đăng %d video trong lần chạy này.' % done)

# ----------------------------------------------------------------------------- kiểm tra môi trường
def check():
    ok = lambda b, s, hint='': print(('  ✔ ' if b else '  ✘ ') + s + ('' if b else ('   → ' + hint if hint else '')))
    print('Python', sys.version.split()[0]); ok(sys.version_info >= (3, 9), 'Python từ 3.9 trở lên', 'Cài Python mới từ python.org')
    for mod, pip in (('requests', 'requests'), ('PIL', 'Pillow'), ('edge_tts', 'edge-tts'), ('googleapiclient', 'google-api-python-client'), ('google_auth_oauthlib', 'google-auth-oauthlib')):
        try: __import__(mod); ok(True, 'thư viện ' + pip)
        except Exception: ok(False, 'thư viện ' + pip, 'pip install ' + pip)
    for exe in ('ffmpeg', 'ffprobe'):
        try: v = subprocess.run([exe, '-version'], stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout.decode().splitlines()[0]; ok(True, v)
        except Exception: ok(False, exe + ' chưa cài hoặc chưa nằm trong PATH', 'Mở PowerShell: winget install Gyan.FFmpeg  (rồi đóng và mở lại cửa sổ)')
    cfg = None
    try: cfg = load_cfg(); ok(True, 'config.json')
    except SystemExit as e: ok(False, str(e))
    if cfg:
        try: print('  font:', find_font(cfg))
        except Exception as e: ok(False, str(e))
        for k in ('lbg_url', 'token'): ok(bool(cfg.get(k)), 'config: ' + k, 'điền vào config.json')
        ok(bool((cfg.get('gemini_key') or '').strip()), 'config: gemini_key (khoá Gemini viết kịch bản giảng bài)', 'thêm dòng "gemini_key": "..." vào config.json')
        try:
            r = lbg(cfg, 'vqList'); ok(True, 'kết nối Apps Script, hàng đợi: %s' % r.get('counts'))
            ok('paused' in r, 'Apps Script có nút tạm dừng (lbg_SCRIPT30)', 'dán lbg_SCRIPT30 và triển khai phiên bản mới'); 
            if r.get('paused'): print('  ⏸ hàng đợi đang TẠM DỪNG (bấm Chạy tiếp trên trang web hoặc chạy: python lbg_video.py --resume)')
        except Exception as e: ok(False, 'kết nối Apps Script: %s' % e, 'kiểm tra lbg_url, token, và đã triển khai lbg_SCRIPT30 chưa')
        ok((HERE / cfg['client_secret']).exists(), cfg['client_secret'], 'tải khoá OAuth từ Google Cloud (xem HUONG_DAN.md)')
        ok((HERE / 'token.json').exists(), 'đã đăng nhập YouTube (token.json)', 'chạy: python lbg_video.py --login')
    if lbg_media and cfg: lbg_media.check(cfg, ok)
    elif not lbg_media: ok(False, 'lbg_media.py', 'để tệp lbg_media.py cạnh lbg_video.py')
    if PAUSE_FILE.exists(): print('  ⏸ Có tệp PAUSE.txt: chương trình sẽ không nhận bài mới. Xoá tệp để chạy tiếp.')

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--check', action='store_true'); ap.add_argument('--login', action='store_true')
    ap.add_argument('--watch', action='store_true'); ap.add_argument('--keep', action='store_true', help='giữ file video sau khi đăng')
    ap.add_argument('--pause', action='store_true', help='tạm dừng hàng đợi (như nút trên trang web)'); ap.add_argument('--resume', action='store_true', help='chạy tiếp hàng đợi')
    ap.add_argument('--sync-drive', action='store_true', help='tải các thư mục Drive về media\\_drive')
    ap.add_argument('--json'); ap.add_argument('--dry-run', action='store_true'); ap.add_argument('--script', help='dùng kịch bản kichban.json có sẵn thay vì gọi Gemini')
    ap.add_argument('--fake-voice', action='store_true', help='chỉ để thử khi không có mạng')
    a = ap.parse_args()
    if a.check: check(); return
    cfg = load_cfg()
    if a.pause or a.resume:
        r = lbg(cfg, 'vqPause' if a.pause else 'vqResume'); print('Đã tạm dừng hàng đợi.' if r.get('paused') else 'Đã chạy tiếp hàng đợi.'); return
    if a.sync_drive:
        if lbg_media: lbg_media.sync_drive(cfg)
        return
    if a.login: yt_service(cfg); print('Đã đăng nhập YouTube, lưu token.json.'); return
    if a.json:
        lesson = json.loads(Path(a.json).read_text(encoding='utf-8')); label = lesson.get('label') or Path(a.json).stem
        m = re.match(r'^(bg|cd)-(\d+)-', label, re.I); m2 = re.match(r'^cd-bt-(\d+)-', label, re.I); m3 = re.match(r'^On_Tap_(\d+)_', label, re.I); item = {'label': label, 'kind': ('cdbt' if m2 else ('ot' if m3 else (m.group(1).lower() if m else 'bg'))), 'grade': (m2.group(1) if m2 else (m3.group(1) if m3 else (m.group(2) if m else ''))), 'title': lesson.get('title', '')}
        if lesson.get('kind') == 'gd' or str(label).upper().startswith('GD_'): item = {'label': label, 'kind': 'gd', 'grade': str(lesson.get('lop') or (lesson.get('giaide') or {}).get('lop') or ''), 'title': lesson.get('title', '')}  # LBG_GD
        wd = HERE / 'thu' / label
        if not a.dry_run: sys.exit('Với --json hãy thêm --dry-run (chỉ dựng thử, không đăng).')
        print('Dựng thử', label); out = build_video(lesson, label, cfg, wd, item, a.fake_voice, a.script); print('Xem thử:', out); return
    try: main_loop(cfg, a.watch, a.keep)
    except KeyboardInterrupt: print('Đã dừng theo yêu cầu (Ctrl+C).')

if __name__ == '__main__':
    main()