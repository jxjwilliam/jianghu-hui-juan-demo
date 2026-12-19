#!/usr/bin/env python3
"""江湖绘卷 · 本地 AI 武侠评书连环画工作坊"""
import json, os, random, re, secrets, subprocess, threading, time, webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import unquote, urlparse
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
DEMO_ROOT = Path('/Users/william.jiang/Samsung/playground-2026/Codex/volcengine/outputs')
VOLCENGINE_COMMAND = Path('/Volumes/SamsungT7/playground-2026/Codex/volcengine/volcengine.command')


def load_env():
    env = ROOT / '.env'
    if not env.exists():
        return
    for line in env.read_text(encoding='utf-8').splitlines():
        line = line.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        k, v = line.split('=', 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


load_env()

root = ROOT / 'books'
QVOICE = Path.home() / 'my-voice/qwen3-clone-voices/qvoice'
VOICE = 'yuan-zh'
OLLAMA = 'http://127.0.0.1:11434'
STORY_MODEL = os.environ.get('STORY_MODEL', 'jinyong:latest')
ADAPT_MODEL = os.environ.get('ADAPT_MODEL', 'qwen3.5:latest')
ARK_URL = 'https://ark.cn-beijing.volces.com/api/plan/v3/images/generations'
SEEDREAM_MODEL = os.environ.get('SEEDREAM_MODEL', 'doubao-seedream-5.0-flash')
SEEDREAM_ENABLED = os.environ.get('ENABLE_SEEDREAM') == '1'
PAPER_SEEDS = ['渡口的一把破伞', '镖局收到的空箱', '雪夜无人敲响的钟', '茶棚里的一碗冷面', '戏台上的一柄真剑']

lock = threading.Lock()
tts_lock = threading.Lock()
image_lock = threading.Lock()
jobs = {}


# ---------------------------------------------------------------- storage
def save(d, b):
    f = d / 'draft.tmp'
    f.write_text(json.dumps(b, ensure_ascii=False, indent=2), encoding='utf-8')
    f.replace(d / 'book.json')


def next_book_id():
    root.mkdir(exist_ok=True)
    nums = [int(p.name) for p in root.iterdir() if p.is_dir() and p.name.isdigit()]
    return f'{max(nums, default=0) + 1:03d}'


def book_dir(bid):
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', bid or ''):
        raise KeyError('无效的书号')
    d = root / bid
    if not d.is_dir():
        raise KeyError('这本书不存在')
    return d


def load_book(d):
    return json.loads((d / 'book.json').read_text(encoding='utf-8'))


def find_image(d, i):
    for ext in ('png', 'jpg', 'jpeg', 'webp'):
        f = d / f'{i}.{ext}'
        if f.is_file():
            return f
    return None


def find_audio(d, i):
    f = d / f'{i}.wav'
    return f if f.is_file() else None


def book_list():
    items = []
    root.mkdir(exist_ok=True)
    for d in sorted(root.iterdir()):
        if not (d.is_dir() and (d / 'book.json').is_file()):
            continue
        try:
            b = load_book(d)
        except Exception:
            continue
        pages = b.get('pages', [])
        cover = None
        for i in range(len(pages)):
            img = find_image(d, i)
            if img:
                cover = f'/api/books/{d.name}/image/{i}'
                break
        has_audio = sum(1 for i in range(len(pages)) if find_audio(d, i))
        items.append({
            'id': d.name,
            'title': b.get('title') or '无题',
            'pages': len(pages),
            'audio': has_audio,
            'cover': cover,
            'created': b.get('created', ''),
        })
    items.sort(key=lambda x: x['id'], reverse=True)
    return items


def book_detail(bid):
    d = book_dir(bid)
    b = load_book(d)
    out = []
    for i, p in enumerate(b.get('pages', [])):
        img = find_image(d, i)
        au = find_audio(d, i)
        out.append({
            'text': p.get('text', ''),
            'scene': p.get('scene', ''),
            'has_audio': bool(au),
            'has_image': bool(img),
            'audio_url': f'/api/books/{bid}/audio/{i}?v={int(au.stat().st_mtime)}' if au else None,
            'image_url': f'/api/books/{bid}/image/{i}?v={int(img.stat().st_mtime)}' if img else None,
        })
    return {
        'id': bid,
        'title': b.get('title') or '无题',
        'created': b.get('created', ''),
        'pages': out,
        'seedream_enabled': SEEDREAM_ENABLED,
    }


def demo_items():
    if not DEMO_ROOT.is_dir():
        return []
    allowed = {
        '.png': '图片', '.jpg': '图片', '.jpeg': '图片', '.webp': '图片',
        '.mp3': '音频', '.wav': '音频', '.txt': '文本', '.json': 'JSON',
        '.html': '网页 Demo', '.py': 'Python Demo',
    }
    items = []
    for f in sorted(DEMO_ROOT.iterdir(), key=lambda x: x.name.lower()):
        if f.is_file() and f.suffix.lower() in allowed:
            items.append({'name': f.name, 'kind': allowed[f.suffix.lower()], 'url': '/api/demos/file/' + f.name})
    return items


def demo_file(name):
    path = (DEMO_ROOT / unquote(name)).resolve()
    if path.parent != DEMO_ROOT.resolve() or not path.is_file():
        raise KeyError('Demo 文件不存在')
    return path


def start_volcengine_demo():
    if not VOLCENGINE_COMMAND.is_file():
        raise RuntimeError(f'找不到火山引擎启动命令：{VOLCENGINE_COMMAND}')
    subprocess.Popen(['/bin/zsh', str(VOLCENGINE_COMMAND)], cwd=str(VOLCENGINE_COMMAND.parent),
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    return 'http://127.0.0.1:49185/'


# ---------------------------------------------------------------- jobs
def start_job(fn):
    jid = secrets.token_hex(6)
    job = {'id': jid, 'status': 'running', 'message': '准备中…', 'result': None, 'error': None}
    jobs[jid] = job

    def run():
        try:
            res = fn(lambda m: job.update(message=m))
            job['result'] = res
            job['status'] = 'done'
        except Exception as e:
            job['error'] = str(e)
            job['status'] = 'failed'

    threading.Thread(target=run, daemon=True).start()
    return jid


# ---------------------------------------------------------------- ollama
def ollama_generate(model, prompt, *, num_predict=2000, temperature=0.7, think=None, timeout=900):
    payload = {
        'model': model,
        'prompt': prompt,
        'stream': False,
        'options': {'num_predict': num_predict, 'temperature': temperature},
        'keep_alive': '5m',
    }
    if think is not None:
        payload['think'] = think
    url = f'{OLLAMA}/api/generate'
    for attempt in range(2):
        try:
            req = Request(url, json.dumps(payload).encode('utf-8'), {'Content-Type': 'application/json'})
            with urlopen(req, timeout=timeout) as r:
                return json.load(r).get('response', '')
        except HTTPError as e:
            body = e.read().decode('utf-8', 'replace')[:300]
            if e.code == 400 and 'think' in payload and attempt == 0:
                payload.pop('think')
                continue
            raise RuntimeError(f'Ollama 返回错误 {e.code}: {body}')
        except Exception as e:
            raise RuntimeError(f'无法连接本机 Ollama（请确认 ollama 正在运行）: {e}')


def supports_think_toggle(model):
    return any(k in model.lower() for k in ('qwen3.5', 'glm-4', 'qwen3:'))


def extract_json(s):
    s = (s or '').strip()
    s = re.sub(r'^```(?:json)?\s*', '', s)
    s = re.sub(r'\s*```$', '', s)
    i, j = s.find('{'), s.rfind('}')
    if i < 0 or j <= i:
        raise ValueError('模型没有返回 JSON 对象')
    return json.loads(s[i:j + 1])


def adapt(d, target_pages=16, update=None):
    raw = (d / 'raw.txt').read_text(encoding='utf-8')
    last_err = None
    for attempt in range(2):
        extra = ''
        if attempt and last_err:
            extra = f'\n注意：上一次输出不合格（{last_err}）。这次必须严格输出完整JSON，恰好{target_pages}页，不能只写几页。'
        prompt = (
            '你是一位传统连环画脚本作者。请把下面小说改编成小人书分镜脚本，保留主要情节，修补逻辑，并补一个完整结局。'
            f'要求：恰好{target_pages}页；每页 text 是50到90字的中文评书解说，语气像《三国演义》连环画旁白；'
            '每页 scene 是40到80字的中文白描画面描述，写清人物固定外貌和服装；'
            f'只输出一个JSON对象，格式为{{"title":"书名","pages":[{{"text":"...","scene":"..."}}]}}，共{target_pages}个元素，不要任何其他文字。'
            + extra + '\n\n原稿：\n' + raw
        )
        think = False if supports_think_toggle(ADAPT_MODEL) else None
        s = ollama_generate(ADAPT_MODEL, prompt, num_predict=4000, temperature=0.6, think=think)
        try:
            b = extract_json(s)
            pages = []
            for p in b.get('pages', []) if isinstance(b.get('pages'), list) else []:
                if isinstance(p, dict):
                    t = str(p.get('text', '')).strip()
                    sc = str(p.get('scene', '')).strip()
                    if t and sc:
                        pages.append({'text': t, 'scene': sc})
            if len(pages) < 8:
                last_err = f'只写了{len(pages)}页'
                continue
            if len(pages) > 20:
                last_err = f'写了{len(pages)}页，超过20页'
                continue
            title = str(b.get('title') or '无题').strip()[:60] or '无题'
            book = {'title': title, 'pages': pages, 'created': datetime.now().isoformat(timespec='seconds')}
            save(d, book)
            (d / 'story.txt').write_text('\n'.join(f"{p['text']}|{p['scene']}" for p in pages), encoding='utf-8')
            return book
        except Exception as e:
            last_err = f'JSON解析失败: {e}'
    raise ValueError(f'本地模型改编失败（{last_err}），原稿已保存')


def create_book(update=None):
    update = update or (lambda m: None)
    update('本地金庸模型正在构思小说…')
    d = root / next_book_id()
    d.mkdir(parents=True)
    seed = random.choice(PAPER_SEEDS)
    prompt = f'以{seed}为引子，创作原创古代武侠短篇小说，八百字内写完，有伏笔有结局。只写正文。'
    raw = ollama_generate(STORY_MODEL, prompt, num_predict=1500, temperature=0.78)
    if not raw.strip():
        raise RuntimeError('金庸模型没有返回内容')
    (d / 'raw.txt').write_text(raw, encoding='utf-8')
    update('本地模型正在改编成小人书分镜…')
    target_pages = random.randint(10, 20)
    book = adapt(d, target_pages=target_pages, update=update)
    return {'id': d.name, 'title': book['title'], 'pages': len(book['pages'])}


# ---------------------------------------------------------------- TTS
def tts_page(d, i, text):
    if not QVOICE.is_file():
        raise RuntimeError(f'找不到配音工具：{QVOICE}')
    with tts_lock:
        tmp = d / f'.tts-{i}-{secrets.token_hex(3)}.wav'
        try:
            r = subprocess.run(
                [str(QVOICE), 'say', VOICE, '--text', text, '--out', str(tmp)],
                capture_output=True, text=True, timeout=900,
                env={**os.environ, 'PATH': '/opt/homebrew/bin:/usr/local/bin:' + os.environ.get('PATH', '')},
            )
            if r.returncode != 0 or not tmp.is_file():
                msg = (r.stderr or r.stdout or '').strip()[-400:]
                raise RuntimeError(f'配音失败：{msg or "未知错误"}')
            tmp.replace(d / f'{i}.wav')
        finally:
            if tmp.exists():
                tmp.unlink()


def tts_all(bid, update, force=False):
    d = book_dir(bid)
    book = load_book(d)
    pages = book.get('pages', [])
    for i, p in enumerate(pages):
        if not force and find_audio(d, i):
            continue
        update(f'正在配音 第 {i + 1}/{len(pages)} 页…')
        tts_page(d, i, p['text'])
    update('配音完成')
    return {'id': bid}


# ---------------------------------------------------------------- Seedream (gated)
STYLE_PREFIX = '中国传统经典连环画《三国演义》风格，严格黑白，不加彩色或彩色光照，黑白白描，钢笔细线勾勒，传统人物绣像与衣纹，古典建筑山水细节丰富，横幅构图，泛黄旧书纸张，墨线深浅和轻微印刷磨损，像《雨夜三声》第一页。'
STYLE_SUFFIX = '严格禁止任何彩色、彩色服装、彩色背景、文字、标题、对白、印章或水印，只保留黑白墨线与旧书纸张层次。'


def seedream_prompt(scene, characters=()):
    if isinstance(characters, dict):
        characters = [{'name': k, 'appearance': v} for k, v in characters.items()]
    character_notes = [
        f"{c.get('name')}固定造型：{c.get('appearance')}"
        for c in characters
        if c.get('name') and c.get('name') in scene
    ]
    continuity = '；'.join(character_notes)
    if continuity:
        continuity = f'人物造型必须保持一致：{continuity}。'
    return f'{STYLE_PREFIX}{continuity}画面内容：{scene}。{STYLE_SUFFIX}'


def seedream_keys():
    keys = []
    for name in ('VOLCENGINE_API_KEY', 'ARK_API_KEY'):
        value = os.environ.get(name, '').strip()
        if value and value not in keys:
            keys.append(value)
    return keys


def generate_image(bid, i):
    if not SEEDREAM_ENABLED:
        raise PermissionError('云端 Seedream 生图尚未授权启用。此功能会消耗火山方舟额度，需要用户确认后手动设置 ENABLE_SEEDREAM=1 再重启。')
    keys = seedream_keys()
    if not keys:
        raise RuntimeError('未在 .env 中找到 VOLCENGINE_API_KEY 或 ARK_API_KEY')
    d = book_dir(bid)
    book = load_book(d)
    pages = book.get('pages', [])
    if not (0 <= i < len(pages)):
        raise KeyError('页码不存在')
    characters = book.get('characters', [])
    if not characters:
        cp = d / 'characters.json'
        if cp.exists():
            try:
                characters = json.loads(cp.read_text(encoding='utf-8'))
            except Exception:
                characters = []
    prompt = seedream_prompt(pages[i]['scene'], characters)
    with image_lock:
        body = json.dumps({
            'model': SEEDREAM_MODEL,
            'prompt': prompt,
            'size': '2560x1440',
            'response_format': 'url',
        }).encode('utf-8')
        data = None
        auth_errors = []
        for key in keys:
            req = Request(ARK_URL, body, {
                'Content-Type': 'application/json',
                'Authorization': 'Bearer ' + key,
            })
            try:
                with urlopen(req, timeout=180) as r:
                    data = json.load(r)
                break
            except HTTPError as e:
                detail = e.read().decode('utf-8', 'replace')[:300]
                if e.code in (401, 403):
                    auth_errors.append(f'{e.code}: {detail}')
                    continue
                raise RuntimeError(f'Seedream 请求失败 {e.code}: {detail}')
        if data is None:
            raise RuntimeError('Seedream 认证失败，已按 VOLCENGINE_API_KEY、ARK_API_KEY 顺序尝试：' + ' | '.join(auth_errors))
        url = (data.get('data') or [{}])[0].get('url')
        if not url:
            raise RuntimeError(f'Seedream 未返回图片地址: {str(data)[:200]}')
        img = urlopen(url, timeout=120).read()
        out = d / f'{i}.jpg'
        out.write_bytes(img)
        (d / f'{i}.prompt.txt').write_text(prompt, encoding='utf-8')
    return {'id': bid, 'page': i}


def illustrate_all(bid, update):
    d = book_dir(bid)
    pages = load_book(d).get('pages', [])
    for i in range(len(pages)):
        if find_image(d, i):
            continue
        update(f'正在绘制 第 {i + 1}/{len(pages)} 页…')
        generate_image(bid, i)
    return {'id': bid}


# ---------------------------------------------------------------- HTTP
class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def _send(self, code, body, ctype='application/json; charset=utf-8'):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode('utf-8')
        elif isinstance(body, str):
            body = body.encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _json_body(self):
        n = int(self.headers.get('Content-Length') or 0)
        if not n:
            return {}
        try:
            return json.loads(self.rfile.read(n).decode('utf-8'))
        except Exception:
            return {}

    def _file(self, path, ctype):
        data = path.read_bytes()
        self.send_response(200)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_GET(self):
        path = urlparse(self.path).path
        try:
            if path == '/' or path == '/index.html':
                return self._send(200, PAGE, 'text/html; charset=utf-8')
            if path == '/demos':
                return self._send(200, DEMO_PAGE, 'text/html; charset=utf-8')
            if path == '/api/books':
                return self._send(200, {'books': book_list(), 'seedream_enabled': SEEDREAM_ENABLED})
            if path == '/api/demos':
                return self._send(200, {'items': demo_items()})
            if path == '/api/demos/start':
                return self._send(200, {'url': start_volcengine_demo(), 'command': str(VOLCENGINE_COMMAND)})
            m = re.fullmatch(r'/api/demos/file/(.+)', path)
            if m:
                f = demo_file(m.group(1))
                ctype = {
                    '.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.webp': 'image/webp',
                    '.mp3': 'audio/mpeg', '.wav': 'audio/wav', '.txt': 'text/plain; charset=utf-8',
                    '.json': 'application/json; charset=utf-8', '.html': 'text/html; charset=utf-8',
                    '.py': 'text/plain; charset=utf-8',
                }[f.suffix.lower()]
                return self._file(f, ctype)
            m = re.fullmatch(r'/api/books/([^/]+)', path)
            if m:
                return self._send(200, book_detail(m.group(1)))
            m = re.fullmatch(r'/api/books/([^/]+)/(audio|image)/(\d+)', path)
            if m:
                bid, kind, i = m.group(1), m.group(2), int(m.group(3))
                d = book_dir(bid)
                if kind == 'audio':
                    f = find_audio(d, i)
                    if not f:
                        return self._send(404, {'error': '本页还没有配音'})
                    return self._file(f, 'audio/wav')
                f = find_image(d, i)
                if not f:
                    return self._send(404, {'error': '本页还没有插图'})
                ctype = {'png': 'image/png', 'jpg': 'image/jpeg', 'jpeg': 'image/jpeg', 'webp': 'image/webp'}[f.suffix[1:].lower()]
                return self._file(f, ctype)
            m = re.fullmatch(r'/api/jobs/([^/]+)', path)
            if m:
                j = jobs.get(m.group(1))
                if not j:
                    return self._send(404, {'error': '任务不存在'})
                return self._send(200, j)
            return self._send(404, {'error': '未找到'})
        except KeyError as e:
            return self._send(404, {'error': str(e.args[0] if e.args else e)})
        except Exception as e:
            return self._send(500, {'error': str(e)})

    def do_POST(self):
        path = urlparse(self.path).path
        try:
            if path == '/api/books/create':
                jid = start_job(lambda update: create_book(update))
                return self._send(200, {'job': jid})
            m = re.fullmatch(r'/api/books/([^/]+)/tts/(\d+)', path)
            if m:
                bid, i = m.group(1), int(m.group(2))
                d = book_dir(bid)
                pages = load_book(d).get('pages', [])
                if not (0 <= i < len(pages)):
                    return self._send(404, {'error': '页码不存在'})
                jid = start_job(lambda update: (update(f'正在为第 {i + 1} 页配音…'), tts_page(d, i, pages[i]['text']))[1])
                return self._send(200, {'job': jid})
            m = re.fullmatch(r'/api/books/([^/]+)/tts-all', path)
            if m:
                force = bool(self._json_body().get('force'))
                bid = m.group(1)
                jid = start_job(lambda update: tts_all(bid, update, force=force))
                return self._send(200, {'job': jid})
            m = re.fullmatch(r'/api/books/([^/]+)/edit/(\d+)', path)
            if m:
                bid, i = m.group(1), int(m.group(2))
                d = book_dir(bid)
                book = load_book(d)
                pages = book.get('pages', [])
                if not (0 <= i < len(pages)):
                    return self._send(404, {'error': '页码不存在'})
                body = self._json_body()
                text = str(body.get('text', '')).strip()
                scene = str(body.get('scene', '')).strip()
                if not text or not scene:
                    return self._send(400, {'error': '解说词和画面描述都不能为空'})
                pages[i] = {'text': text, 'scene': scene}
                save(d, book)
                (d / 'story.txt').write_text('\n'.join(f"{p['text']}|{p['scene']}" for p in book['pages']), encoding='utf-8')
                return self._send(200, {'ok': True})
            m = re.fullmatch(r'/api/books/([^/]+)/illustrate/(\d+)', path)
            if m:
                if not SEEDREAM_ENABLED:
                    return self._send(403, {'error': '云端 Seedream 生图尚未授权启用，会消耗火山方舟额度。'})
                bid, i = m.group(1), int(m.group(2))
                jid = start_job(lambda update: (update(f'正在绘制第 {i + 1} 页…'), generate_image(bid, i))[1])
                return self._send(200, {'job': jid})
            m = re.fullmatch(r'/api/books/([^/]+)/illustrate-all', path)
            if m:
                if not SEEDREAM_ENABLED:
                    return self._send(403, {'error': '云端 Seedream 生图尚未授权启用，会消耗火山方舟额度。'})
                bid = m.group(1)
                jid = start_job(lambda update: illustrate_all(bid, update))
                return self._send(200, {'job': jid})
            return self._send(404, {'error': '未找到'})
        except KeyError as e:
            return self._send(404, {'error': str(e.args[0] if e.args else e)})
        except Exception as e:
            return self._send(500, {'error': str(e)})


PAGE = r'''<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>江湖绘卷</title>
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'%3E%3Crect width='64' height='64' rx='10' fill='%239b2c21'/%3E%3Crect x='7' y='7' width='50' height='50' rx='7' fill='none' stroke='%23f4ead7' stroke-width='3'/%3E%3Ctext x='32' y='43' text-anchor='middle' font-size='34' font-family='serif' fill='%23f4ead7'%3E卷%3C/text%3E%3C/svg%3E">
<style>
:root{--paper:#f4ead7;--paper2:#e8dcc3;--ink:#2b2018;--red:#9b2c21;--gold:#a67c3d;--line:#c9b892}
*{box-sizing:border-box}
html,body{margin:0;height:100%;color:var(--ink);font-family:"Songti SC","STSong","Noto Serif SC","Kaiti SC",serif}
body{background:#241a14 radial-gradient(circle at 30% 10%,#4a372a,#1d1510 70%);display:flex;overflow:hidden}
button{font-family:inherit;cursor:pointer}
button:disabled{cursor:not-allowed;opacity:.45}
aside{width:270px;min-width:270px;height:100%;background:linear-gradient(180deg,#2f2119,#241812);border-right:1px solid #5b4330;display:flex;flex-direction:column;color:#f3e6cf}
.brand{padding:22px 20px 14px;border-bottom:1px solid #5b4330}
.brand h1{margin:0;font-size:27px;letter-spacing:5px;color:#f7d99b;font-weight:700;display:flex;align-items:center;gap:9px}
.brand-mark{width:34px;height:34px;border:2px solid #d96a54;border-radius:7px;display:inline-flex;align-items:center;justify-content:center;color:#f7d99b;font-size:22px;letter-spacing:0;line-height:1;box-shadow:inset 0 0 0 2px #6d2d22}
.brand p{margin:6px 0 0;font-size:12px;color:#bfa98a;letter-spacing:1.5px}
.side-actions{padding:14px 14px 10px;display:flex;flex-direction:column;gap:8px}
.voice-entry{margin:4px 14px 12px;padding:10px 11px;border:1px solid #5b4330;border-radius:7px;background:#2a1d16;color:#d8c09b;font-size:12px;line-height:1.55}
.voice-entry b{display:block;color:#f0d39c;font-size:13px;margin-bottom:3px}
.voice-entry code{display:block;color:#b49a7b;font-size:10px;word-break:break-all;margin-top:4px}
.demo-entry{margin:4px 14px 12px;padding:10px 11px;border:1px solid #5b4330;border-radius:7px;background:#2a1d16;color:#d8c09b;font-size:12px;line-height:1.55}
.demo-entry b{display:block;color:#f0d39c;font-size:13px;margin-bottom:5px}
.demo-list{display:flex;flex-direction:column;gap:3px;max-height:180px;overflow:auto}
.demo-list a{color:#cdb38d;text-decoration:none;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;font-size:11px}
.demo-list a:hover{color:#fff0ca}
.ancillary-info{flex:0 0 auto;border-top:1px solid #4a3628;padding:8px 0 6px;opacity:.72}
.ancillary-toggle{width:100%;display:flex;align-items:center;justify-content:space-between;border:0;background:transparent;color:#a99273;padding:5px 14px;font:inherit;font-size:11px;letter-spacing:2px;text-align:left;cursor:pointer}
.ancillary-toggle:hover{color:#e3cca7}
.ancillary-toggle .chevron{font-size:12px;transition:transform .15s ease}
.ancillary-info.open .chevron{transform:rotate(180deg)}
.ancillary-details{display:none;max-height:30vh;overflow-y:auto;padding-top:3px}
.ancillary-info.open .ancillary-details{display:block}
.ancillary-info .voice-entry,.ancillary-info .demo-entry{margin:4px 14px 9px;background:#261b15;border-color:#493629}
.ancillary-info .voice-entry b,.ancillary-info .demo-entry b{color:#d2b98e}
.ancillary-info .btn{font-size:11px;padding:5px 8px}
.btn{border:1px solid var(--gold);background:linear-gradient(180deg,#b73326,#842018);color:#fff6e6;border-radius:8px;padding:10px 12px;font-size:14px;letter-spacing:1px}
.btn:hover:not(:disabled){filter:brightness(1.1)}
.btn.ghost{background:transparent;color:#e9d4ae;border-color:#7d6246}
.btn.small{padding:6px 10px;font-size:12px;border-radius:6px}
.shelf{flex:1;overflow-y:auto;padding:6px 10px 18px}
.shelf-title{font-size:11px;color:#9b8367;letter-spacing:2px;padding:8px 6px}
.book-card{display:flex;gap:10px;padding:9px;border-radius:8px;cursor:pointer;align-items:center;margin-bottom:4px;border:1px solid transparent}
.book-card:hover{background:#3b2a1f}
.book-card.active{background:#402d20;border-color:#8a6b47}
.book-cover{width:38px;height:52px;border-radius:3px;background:linear-gradient(135deg,#e6d4ac,#c8ae7e);display:flex;align-items:center;justify-content:center;font-size:18px;color:#6e4a2a;flex-shrink:0;overflow:hidden;border:1px solid #a98b5c}
.book-cover img{width:100%;height:100%;object-fit:cover}
.book-meta{min-width:0}
.book-meta b{display:block;font-size:14px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;color:#f1dfc1}
.book-meta small{color:#a99173;font-size:11px}
main{flex:1;height:100%;overflow-y:auto;padding:26px 30px 40px;display:flex;flex-direction:column;align-items:center}
.reader{width:min(1040px,100%)}
.topbar{display:flex;align-items:flex-end;justify-content:space-between;gap:16px;margin-bottom:14px}
.topbar h2{margin:0;font-size:30px;letter-spacing:4px;color:#f5deb3;font-weight:700}
.topbar .sub{color:#b79f80;font-size:12px;margin-top:4px;letter-spacing:1px}
.top-actions{display:flex;gap:8px;flex-wrap:wrap;justify-content:flex-end}
.book{background:var(--paper) linear-gradient(90deg,rgba(120,85,40,.06) 1px,transparent 1px),linear-gradient(rgba(120,85,40,.05) 1px,transparent 1px);background-size:28px 28px;border:1px solid #d8c7a2;box-shadow:0 18px 50px rgba(0,0,0,.55),inset 0 0 60px rgba(160,120,60,.12);border-radius:6px;padding:22px 22px 18px;position:relative}
.page-head{display:flex;justify-content:space-between;color:#7a5a3a;font-size:12px;letter-spacing:2px;margin-bottom:10px}
.art{position:relative;aspect-ratio:16/9;width:100%;background:#efe3cb;border:1.5px solid #3b2b1e;box-shadow:inset 0 0 0 4px #f6ecd9,inset 0 0 0 5px #bda77f;overflow:hidden;display:flex;align-items:center;justify-content:center}
.art img{width:100%;height:100%;object-fit:cover;display:block}
.placeholder{width:100%;height:100%;display:flex;flex-direction:column;align-items:center;justify-content:center;padding:26px 60px;text-align:center;position:relative;background:radial-gradient(ellipse at 50% 35%,#f8f0de,#e6d7b8)}
.placeholder svg{position:absolute;inset:0;width:100%;height:100%;opacity:.22}
.placeholder .tag{font-size:12px;letter-spacing:4px;color:#8a6c4b;border:1px solid #b49a72;padding:3px 10px;border-radius:999px;margin-bottom:12px;background:rgba(255,250,238,.7)}
.placeholder .scene{font-size:18px;line-height:1.8;max-width:680px;color:#4b3624;background:rgba(255,250,238,.72);padding:8px 14px;border-radius:4px}
.placeholder .hint{position:absolute;bottom:12px;font-size:11px;color:#967b59;letter-spacing:1px}
.narration{margin:16px 4px 6px;padding:14px 16px 12px;border-top:1px solid var(--line);border-bottom:1px solid var(--line);background:rgba(255,250,238,.38)}
.section-label{display:none}
.caption{margin:0;font-size:18px;line-height:1.85;text-align:justify;letter-spacing:.8px;text-indent:2em;min-height:70px;color:#4b3624}
.caption .num{color:inherit;font-weight:700;margin-right:4px}
.page-audio{width:100%;height:34px;margin-top:10px;accent-color:var(--red)}
.controls{display:flex;align-items:center;justify-content:space-between;gap:12px;margin-top:14px;flex-wrap:wrap}
.nav{display:flex;gap:8px;align-items:center}
.pager{color:#e3cca7;font-size:13px;letter-spacing:1px;min-width:110px;text-align:center}
.sound{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.toggle{display:flex;align-items:center;gap:6px;color:#ead8b8;font-size:13px;cursor:pointer;user-select:none}
.toggle input{accent-color:#d04b38;width:15px;height:15px}
#status{min-height:20px;color:#e7c98f;font-size:13px;margin-top:8px;letter-spacing:1px}
.empty{width:min(760px,100%);margin:auto;text-align:center;color:#e8d6b6;padding:60px 20px}
.empty .seal{width:96px;height:96px;margin:0 auto 22px;border:2px solid #c0533f;border-radius:8px;display:flex;align-items:center;justify-content:center;color:#d96a54;font-size:34px;letter-spacing:0;background:rgba(155,44,33,.12)}
.empty h2{font-size:26px;letter-spacing:5px;margin:0 0 12px}
.empty p{color:#bca687;line-height:1.9;font-size:14px}
.mask{position:fixed;inset:0;background:rgba(15,10,7,.72);display:none;align-items:center;justify-content:center;z-index:50;padding:20px}
.mask.show{display:flex}
.panel{background:var(--paper);border-radius:8px;max-width:620px;width:100%;padding:22px;box-shadow:0 20px 70px rgba(0,0,0,.6);border:1px solid #d7c29a}
.panel h3{margin:0 0 14px;font-size:20px;letter-spacing:2px}
.panel label{display:block;font-size:13px;color:#6a4f34;margin:12px 0 5px;letter-spacing:1px}
.panel textarea{width:100%;border:1px solid #c5b18a;background:#fbf6ea;border-radius:5px;padding:10px;font-family:inherit;font-size:15px;line-height:1.7;resize:vertical}
.panel textarea.scene{min-height:76px;font-size:14px;color:#5a4632}
.panel .row{display:flex;justify-content:flex-end;gap:8px;margin-top:16px}
.toast{position:fixed;left:50%;bottom:30px;transform:translateX(-50%);background:#2d1e15;color:#fbf0d9;border:1px solid #8a6b47;padding:10px 18px;border-radius:8px;font-size:14px;z-index:80;opacity:0;transition:opacity .2s;pointer-events:none;max-width:80vw}
.toast.show{opacity:1}
.mobile-player{display:none}
@media(max-width:820px){
  html,body{height:auto;min-height:100%;overflow-x:hidden;overflow-y:auto}
  body{display:block}
  aside{width:100%;min-width:0;height:auto;border-right:0;border-bottom:1px solid #5b4330}
  .brand{padding:14px 16px 10px;display:flex;align-items:center;gap:10px}
  .brand h1{font-size:22px;letter-spacing:3px}
  .brand p{margin:0;font-size:11px}
  .side-actions{padding:10px 12px;display:grid;grid-template-columns:1fr 1fr;gap:8px}
  .side-actions .btn{padding:9px 7px;font-size:13px}
  .shelf-title{padding:7px 14px 5px}
  .shelf{display:flex;gap:8px;overflow-x:auto;overflow-y:hidden;padding:4px 12px 12px;scroll-snap-type:x proximity}
  .shelf .book-card{min-width:178px;max-width:178px;margin:0;padding:8px;scroll-snap-align:start}
  .book-cover{width:34px;height:48px}
  .book-meta b{font-size:13px}
  .ancillary-info{border-top:1px solid #4a3628}
  main{width:auto;height:auto;min-height:70vh;overflow:visible;padding:16px 10px 28px;display:block}
  .reader{width:100%}
  .topbar{align-items:flex-start;margin:0 2px 10px;gap:8px}
  .topbar h2{font-size:24px;letter-spacing:2px;line-height:1.25}
  .topbar .sub{font-size:11px}
  .top-actions{gap:5px}
  .top-actions .btn{padding:6px 7px;font-size:11px;letter-spacing:0}
  .book{padding:10px 9px 12px;border-radius:5px}
  .page-head{font-size:11px;margin-bottom:7px}
  .caption{font-size:16px;line-height:1.8;letter-spacing:.3px;min-height:0;margin:12px 2px 4px;padding:12px 10px}
  .narration{margin:10px 0 4px;padding:0;background:transparent;border:0}
  .page-audio{height:34px;margin-top:8px}
  .controls{margin-top:10px;gap:8px}
  .controls .nav,.controls .sound #btn-tts,.controls .sound #btn-edit,.controls .sound #btn-ill,.controls .sound #chk-auto{display:none}
  .controls .sound{width:100%;justify-content:center}
  .controls .sound #btn-play{display:block;width:100%;font-size:15px;padding:10px}
  .top-actions{display:none}
  .pager{font-size:12px;min-width:80px}
  .nav .btn{padding:7px 9px;font-size:12px}
  #status{font-size:12px}
  .mobile-player{position:fixed;inset:0;z-index:100;background:#17100c;color:#f4ead7;display:none;flex-direction:column;padding:env(safe-area-inset-top) 14px env(safe-area-inset-bottom);overflow:auto}
  .mobile-player.show{display:flex}
  .mobile-player-bar{display:flex;align-items:center;justify-content:space-between;gap:10px;padding:12px 0}
  .mobile-player-title{font-size:16px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  .mobile-player-page{color:#bda27e;font-size:12px;white-space:nowrap}
  .mobile-player-art{width:100%;aspect-ratio:16/9;background:#e9ddc7;border:1px solid #9b7d53;display:flex;align-items:center;justify-content:center;overflow:hidden;margin-top:8px}
  .mobile-player-art img{width:100%;height:100%;object-fit:cover}
  .mobile-player-caption{font-size:18px;line-height:1.9;text-align:justify;padding:18px 6px;flex:1}
  .mobile-player audio{width:100%;height:38px;margin:8px 0 12px}
  .mobile-player-actions{display:flex;gap:8px;padding:0 0 14px}
  .mobile-player-actions .btn{flex:1;padding:11px 8px;font-size:14px}
}
</style>
</head>
<body>
<aside>
  <div class="brand"><h1><span class="brand-mark">卷</span>江湖绘卷</h1><p>AI 武侠评书连环画工坊</p></div>
  <div class="side-actions">
    <button class="btn" id="btn-create">✦ 随机创作新书</button>
    <button class="btn ghost" id="btn-refresh">刷新书架</button>
  </div>
  <div class="shelf-title">我的书架</div>
  <div class="shelf" id="shelf"></div>
  <div class="ancillary-info">
    <button class="ancillary-toggle" id="btn-ancillary" aria-expanded="false">
      <span>附属信息</span><span class="chevron">⌄</span>
    </button>
    <div class="ancillary-details" id="ancillary-details">
      <div class="voice-entry" title="GPT-SoVITS 训练权重目录">
        <b>声音模型</b>
        <div>GPT‑SoVITS 权重目录</div>
        <code>/Users/william.jiang/my-tests/poc-wuxia/yuan_kuocheng-5/</code>
        <div>当前配音：Qwen3‑TTS · yuan-zh</div>
      </div>
      <div class="voice-entry" title="火山引擎工具目录">
        <b>火山引擎工具</b>
        <code>/Users/william.jiang/Samsung/playground-2026/Codex/volcengine</code>
        <div>Seedream 配置与调用工具</div>
        <button class="btn ghost small" id="btn-volc-path">复制目录路径</button>
      </div>
      <div class="demo-entry">
        <b>参考 Demos</b>
        <div>在独立页面查看火山引擎 outputs</div>
        <button class="btn ghost small" id="btn-demo-start">启动并打开 Demos</button>
      </div>
    </div>
  </div>
</aside>
<main id="main">
  <div class="empty">
    <div class="seal">卷</div>
    <h2>江湖绘卷</h2>
    <p>点一下「随机创作新书」，让本机金庸模型写一篇原创武侠短篇，再改编成传统小人书分镜，配以袁阔成评书风格配音。</p>
  </div>
</main>

<div class="mask" id="edit-mask">
  <div class="panel">
    <h3>修改本页</h3>
    <label>评书解说词</label>
    <textarea id="edit-text" rows="4"></textarea>
    <label>画面描述（分镜）</label>
    <textarea id="edit-scene" class="scene" rows="3"></textarea>
    <div class="row">
      <button class="btn ghost" id="edit-cancel">取消</button>
      <button class="btn" id="edit-save">保存</button>
    </div>
  </div>
</div>
<div class="toast" id="toast"></div>
<audio id="audio"></audio>
<div class="mobile-player" id="mobile-player" aria-hidden="true">
  <div class="mobile-player-bar">
    <button class="btn ghost small" id="mobile-back">‹ 返回</button>
    <div class="mobile-player-title" id="mobile-title"></div>
    <div class="mobile-player-page" id="mobile-page"></div>
  </div>
  <div class="mobile-player-art" id="mobile-art"></div>
  <div class="mobile-player-caption" id="mobile-caption"></div>
  <audio id="mobile-audio" controls preload="metadata"></audio>
  <div class="mobile-player-actions">
    <button class="btn" id="mobile-pause">Ⅱ 暂停</button>
  </div>
</div>
<script>
const S = {books:[], book:null, idx:0, seedreamEnabled:false, autoplay:false, busy:false, pollTimer:null};
const $ = id => document.getElementById(id);
const el = (tag, cls, html) => { const e=document.createElement(tag); if(cls) e.className=cls; if(html!==undefined) e.innerHTML=html; return e; };
function toggleAncillary(){
  const panel=$('btn-ancillary').parentElement;
  const open=panel.classList.toggle('open');
  $('btn-ancillary').setAttribute('aria-expanded', String(open));
}
function toast(msg){ const t=$('toast'); t.textContent=msg; t.classList.add('show'); clearTimeout(t._t); t._t=setTimeout(()=>t.classList.remove('show'),3200); }
async function api(url, method='GET', body){
  const opts={method, headers:{}};
  if(body!==undefined){ opts.headers['Content-Type']='application/json'; opts.body=JSON.stringify(body); }
  const r = await fetch(url, opts);
  let data={}; try{ data=await r.json(); }catch(e){}
  if(!r.ok) throw new Error(data.error || ('请求失败 '+r.status));
  return data;
}
function pollJob(jid, onMsg){
  return new Promise((resolve,reject)=>{
    const tick=async()=>{
      try{
        const j=await api('/api/jobs/'+jid);
        if(onMsg) onMsg(j.message||'');
        if(j.status==='done') return resolve(j.result);
        if(j.status==='failed') return reject(new Error(j.error||'任务失败'));
        S.pollTimer=setTimeout(tick, 900);
      }catch(e){ reject(e); }
    };
    tick();
  });
}
function setStatus(m){ const s=$('status'); if(s) s.textContent=m||''; }

async function loadBooks(){
  const d = await api('/api/books');
  S.books = d.books; S.seedreamEnabled = d.seedream_enabled;
  renderShelf();
}
function renderShelf(){
  const shelf=$('shelf'); shelf.innerHTML='';
  if(!S.books.length){ shelf.appendChild(el('div','shelf-title','还没有书，点上方「随机创作新书」')); return; }
  for(const b of S.books){
    const card=el('div','book-card'+(S.book&&S.book.id===b.id?' active':''));
    const cov=el('div','book-cover', b.cover?`<img src="${b.cover}">`:'卷');
    const meta=el('div','book-meta',`<b>${esc(b.title)}</b><small>${b.pages} 页 · 配音 ${b.audio}/${b.pages}</small>`);
    card.appendChild(cov); card.appendChild(meta);
    card.onclick=()=>openBook(b.id);
    shelf.appendChild(card);
  }
}
function esc(s){ return String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])); }

async function openBook(id){
  try{
    S.book = await api('/api/books/'+encodeURIComponent(id));
    S.idx = 0; S.busy=false; if($('audio')) $('audio').pause(); if($('page-audio')) $('page-audio').pause();
    renderShelf(); renderReader();
  }catch(e){ toast(e.message); }
}

function renderReader(){
  const main=$('main');
  if(!S.book){ return; }
  const b=S.book, p=b.pages[S.idx], n=b.pages.length;
  main.innerHTML='';
  const wrap=el('div','reader');
  wrap.innerHTML=`
    <div class="topbar">
      <div><h2>${esc(b.title)}</h2><div class="sub">江湖绘卷 · 共 ${n} 页</div></div>
      <div class="top-actions">
        ${b.pages.some(p=>!p.has_audio)?'<button class="btn small" id="btn-tts-all">补齐缺少的配音</button>':''}
        ${S.seedreamEnabled&&b.pages.some(p=>!p.has_image)?'<button class="btn small" id="btn-ill-all">补齐缺少的插图</button>':''}
      </div>
    </div>
    <div class="book">
      <div class="page-head"><span>第 ${S.idx+1} 页 / 共 ${n} 页</span><span>江湖绘卷</span></div>
      <div class="art" id="art"></div>
      <div class="narration">
        <div class="caption"><span class="num">${toCN(S.idx+1)}、</span>${esc(p.text)}</div>
        <audio class="page-audio" id="page-audio" controls preload="metadata" ${p.has_audio&&p.audio_url?`src="${p.audio_url}"`:''}></audio>
      </div>
      <div class="controls">
        <div class="nav">
          <button class="btn ghost small" id="btn-prev" ${S.idx===0?'disabled':''}>◀ 上一页</button>
          <span class="pager">${S.idx+1} / ${n}</span>
          <button class="btn ghost small" id="btn-next" ${S.idx===n-1?'disabled':''}>下一页 ▶</button>
        </div>
        <div class="sound">
          <button class="btn small" id="btn-play" ${p.has_audio?'':'disabled'}>${p.has_audio?'▶ 播放本页':'尚未配音'}</button>
          ${p.has_audio?'':'<button class="btn ghost small" id="btn-tts" '+(S.busy?'disabled':'')+'>生成配音</button>'}
          <label class="toggle"><input type="checkbox" id="chk-auto" ${S.autoplay?'checked':''}>自动连播</label>
          <button class="btn ghost small" id="btn-edit">修改本页</button>
          ${!S.seedreamEnabled?'':`<button class="btn ghost small" id="btn-ill">${p.has_image?'重新绘图':'生成插图'}</button>`}
        </div>
      </div>
      <div id="status"></div>
    </div>`;
  main.appendChild(wrap);
  renderArt();
  bindReader();
}
function toCN(n){ const a='零一二三四五六七八九'; if(n<=10) return n===10?'十':a[n]; if(n<20) return '十'+a[n-10]; return a[Math.floor(n/10)]+'十'+(n%10?a[n%10]:''); }
function renderArt(){
  const p=S.book.pages[S.idx], art=$('art');
  if(p.has_image && p.image_url){
    art.innerHTML=`<img src="${p.image_url}" alt="第 ${S.idx+1} 页插图">`;
  }else{
    art.innerHTML=`<div class="placeholder">
      <svg viewBox="0 0 800 450" preserveAspectRatio="xMidYMid slice" fill="none" stroke="#4b3624" stroke-width="1.5">
        <path d="M0 360 Q120 250 220 330 T430 310 T640 340 T800 300 V450 H0 Z" fill="#d8c6a4" opacity=".5"/>
        <path d="M0 400 Q160 330 300 385 T560 370 T800 390 V450 H0 Z" fill="#c9b590" opacity=".5"/>
        <circle cx="640" cy="105" r="46"/>
        <path d="M430 430 q20 -110 70 -150 q12 -10 24 0 q50 40 70 150" />
        <path d="M520 250 h-90 M520 250 h90 M470 330 h100" />
        <path d="M95 175 q30 -25 60 0 q30 -25 60 0 M580 200 q25 -20 50 0 q25 -20 50 0" opacity=".6"/>
        <path d="M0 80 q90 18 180 0 t180 0 t180 0 t180 0 t80 0" opacity=".35"/>
      </svg>
      <div class="tag">画 面 待 绘</div>
      <div class="scene">${esc(p.scene)}</div>
      <div class="hint">${S.seedreamEnabled?'点击「生成插图」由 Seedream 绘制':'云端 Seedream 绘图待授权后启用'}</div>
    </div>`;
  }
}
function bindReader(){
  const p=S.book.pages[S.idx], n=S.book.pages.length;
  $('btn-prev').onclick=()=>go(-1);
  $('btn-next').onclick=()=>go(1);
  $('btn-play').onclick=()=>isMobile()?openMobilePlayer():playCurrent();
  $('btn-edit').onclick=openEdit;
  $('chk-auto').onchange=e=>{ S.autoplay=e.target.checked; };
  if($('btn-tts')) $('btn-tts').onclick=()=>runTTS(false);
  if($('btn-tts-all')) $('btn-tts-all').onclick=()=>runTTS(true, false);
  if($('btn-ill')) $('btn-ill').onclick=()=>runIllustrate(false);
  if($('btn-ill-all')) $('btn-ill-all').onclick=()=>runIllustrate(true);
  const pageAudio=$('page-audio');
  if(pageAudio) pageAudio.onended=()=>{ if(S.autoplay && S.book && S.idx < S.book.pages.length-1) go(1); };
}
function isMobile(){ return window.matchMedia('(max-width: 820px)').matches; }
function openMobilePlayer(){
  const panel=$('mobile-player');
  panel.classList.add('show'); panel.setAttribute('aria-hidden','false');
  renderMobilePage();
  $('mobile-pause').textContent='Ⅱ 暂停';
  const a=$('mobile-audio');
  a.play().catch(()=>toast('请点击播放按钮开始自动播放'));
}
function closeMobilePlayer(){
  const a=$('mobile-audio'); a.pause();
  $('mobile-player').classList.remove('show'); $('mobile-player').setAttribute('aria-hidden','true');
}
function renderMobilePage(){
  const p=S.book.pages[S.idx], panel=$('mobile-player'), art=$('mobile-art');
  $('mobile-title').textContent=S.book.title;
  $('mobile-page').textContent=`${S.idx+1} / ${S.book.pages.length}`;
  $('mobile-caption').innerHTML=`<span class="num">${toCN(S.idx+1)}、</span>${esc(p.text)}`;
  art.innerHTML=p.has_image&&p.image_url?`<img src="${p.image_url}" alt="第 ${S.idx+1} 页插图">`:`<div class="scene">${esc(p.scene)}</div>`;
  const a=$('mobile-audio'); a.src=p.has_audio&&p.audio_url?p.audio_url:'';
  a.onended=()=>{ if(S.idx<S.book.pages.length-1){ S.idx++; renderMobilePage(); a.play().catch(()=>{}); } else { $('mobile-pause').textContent='已播放完'; } };
}
function go(delta){
  const n=S.book.pages.length, nxt=S.idx+delta;
  if(nxt<0||nxt>=n) return;
  S.idx=nxt; if($('audio')) $('audio').pause(); if($('page-audio')) $('page-audio').pause(); renderReader();
  if(S.autoplay) playCurrent();
}
function playCurrent(){
  const p=S.book.pages[S.idx], a=$('page-audio');
  if(!p.has_audio||!p.audio_url){ toast('本页尚未配音'); return; }
  a.src=p.audio_url;
  a.play().catch(e=>toast('播放失败：'+e.message));
}
async function runTTS(all, force){
  if(S.busy) return;
  S.busy=true; renderReader();
  try{
    const url = all ? `/api/books/${S.book.id}/tts-all` : `/api/books/${S.book.id}/tts/${S.idx}`;
    const {job} = await api(url,'POST', all?{force:!!force}:{});
    await pollJob(job, m=>setStatus(m));
    const keepIdx=S.idx;
    S.book=await api('/api/books/'+S.book.id);
    S.idx=Math.min(keepIdx,S.book.pages.length-1);
    S.busy=false; await loadBooks(); renderReader();
    toast(force?'已全部重新配音':'配音完成');
  }catch(e){ S.busy=false; renderReader(); setStatus('配音失败：'+e.message); toast(e.message); }
}
async function runIllustrate(all){
  if(S.busy) return;
  if(!S.seedreamEnabled){ toast('云端 Seedream 生图尚未授权启用'); return; }
  const msg = all ? '将调用火山方舟 Seedream 为全书未绘制的页面生成插图，可能会消耗额度。确定继续吗？' : '将调用火山方舟 Seedream 绘制本页插图，可能会消耗额度。确定继续吗？';
  if(!confirm(msg)) return;
  S.busy=true; renderReader();
  try{
    const url = all ? `/api/books/${S.book.id}/illustrate-all` : `/api/books/${S.book.id}/illustrate/${S.idx}`;
    const {job} = await api(url,'POST',{});
    await pollJob(job, m=>setStatus(m));
    const keepIdx=S.idx;
    S.book=await api('/api/books/'+S.book.id);
    S.idx=Math.min(keepIdx,S.book.pages.length-1);
    S.busy=false; await loadBooks(); renderReader();
    toast('插图完成');
  }catch(e){ S.busy=false; renderReader(); setStatus('绘图失败：'+e.message); toast(e.message); }
}
function openEdit(){
  const p=S.book.pages[S.idx];
  $('edit-text').value=p.text; $('edit-scene').value=p.scene;
  $('edit-mask').classList.add('show');
}
$('edit-cancel').onclick=()=>$('edit-mask').classList.remove('show');
$('edit-save').onclick=async()=>{
  try{
    await api(`/api/books/${S.book.id}/edit/${S.idx}`,'POST',{text:$('edit-text').value, scene:$('edit-scene').value});
    $('edit-mask').classList.remove('show');
    const keepIdx=S.idx;
    S.book=await api('/api/books/'+S.book.id);
    S.idx=keepIdx; renderReader(); toast('已保存。解说词改动后请重新配音。');
  }catch(e){ toast(e.message); }
};
$('btn-create').onclick=async()=>{
  if(S.busy) return;
  S.busy=true; const btn=$('btn-create'); btn.disabled=true; btn.textContent='正在创作…';
  try{
    const {job}=await api('/api/books/create','POST',{});
    const res=await pollJob(job, m=>{ btn.textContent=m; });
    await loadBooks(); await openBook(res.id);
    toast(`新书《${res.title}》已完成，共 ${res.pages} 页`);
  }catch(e){ toast('创作失败：'+e.message); }
  finally{ S.busy=false; btn.disabled=false; btn.textContent='✦ 随机创作新书'; }
};
$('btn-refresh').onclick=()=>loadBooks().then(()=>toast('书架已刷新'));
$('btn-ancillary').onclick=toggleAncillary;
$('mobile-back').onclick=closeMobilePlayer;
$('mobile-pause').onclick=()=>{ const a=$('mobile-audio'); if(a.paused){ a.play(); $('mobile-pause').textContent='Ⅱ 暂停'; }else{ a.pause(); $('mobile-pause').textContent='▶ 继续'; } };
$('btn-volc-path').onclick=async()=>{
  const path='/Users/william.jiang/Samsung/playground-2026/Codex/volcengine';
  try{ await navigator.clipboard.writeText(path); toast('已复制火山引擎工具目录路径'); }
  catch(e){ toast(path); }
};
$('btn-demo-start').onclick=async()=>{
  try{ const d=await api('/api/demos/start'); window.open(d.url,'_blank'); toast('已启动火山引擎 Demos'); }
  catch(e){ toast(e.message); }
};
document.addEventListener('keydown',e=>{
  if(!S.book||$('edit-mask').classList.contains('show')) return;
  if(e.key==='ArrowLeft') go(-1);
  if(e.key==='ArrowRight') go(1);
  if(e.key===' '){ e.preventDefault(); const a=$('page-audio'); if(a && a.paused) playCurrent(); else if(a) a.pause(); }
});
loadBooks().then(()=>{ if(S.books.length) openBook(S.books[0].id); }).catch(e=>toast(e.message));
</script>
</body>
</html>'''


DEMO_PAGE = r'''<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>火山引擎参考 Demos</title><link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'%3E%3Crect width='64' height='64' rx='10' fill='%239b2c21'/%3E%3Crect x='7' y='7' width='50' height='50' rx='7' fill='none' stroke='%23f4ead7' stroke-width='3'/%3E%3Ctext x='32' y='43' text-anchor='middle' font-size='34' font-family='serif' fill='%23f4ead7'%3E卷%3C/text%3E%3C/svg%3E">
<style>
body{margin:0;background:#241a14;color:#f4ead7;font-family:"Songti SC","STSong",serif}
header{padding:28px 5vw;border-bottom:1px solid #624832;background:#2f2119}h1{margin:0;color:#f4d79c;letter-spacing:4px;display:flex;align-items:center;gap:10px}.mark{width:36px;height:36px;border:2px solid #d96a54;border-radius:7px;display:inline-flex;align-items:center;justify-content:center;color:#f4d79c;font-size:23px;letter-spacing:0}header p{color:#c6aa83;margin:8px 0 0}
main{width:min(1300px,90vw);margin:28px auto}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:18px}
article{background:#f4ead7;color:#2b2018;border-radius:8px;padding:12px;box-shadow:0 8px 24px #0006}article img,article audio{width:100%;border-radius:5px}h2{font-size:17px;margin:8px 0;color:#6d2d22;word-break:break-all}p,pre{font-family:inherit;white-space:pre-wrap;word-break:break-word;line-height:1.65;font-size:13px}pre{max-height:260px;overflow:auto;background:#ede0c7;padding:9px;border-radius:4px}a{color:#8d3425}
.empty{padding:50px;text-align:center;color:#c8ad86}
</style></head><body><header><h1><span class="mark">卷</span>火山引擎参考 Demos</h1><p>来自 /Users/william.jiang/Samsung/playground-2026/Codex/volcengine/outputs，仅用于参考浏览</p></header><main><div id="grid" class="grid"><div class="empty">正在读取 Demos…</div></div></main>
<script>
async function load(){const grid=document.getElementById('grid');try{const d=await fetch('/api/demos').then(r=>r.json());grid.innerHTML='';for(const x of d.items){const a=document.createElement('article'), url=x.url;const title=document.createElement('h2');title.textContent=x.name;a.append(title);if(x.kind==='图片'){const i=document.createElement('img');i.src=url;i.loading='lazy';a.append(i)}else if(x.kind==='音频'){const au=document.createElement('audio');au.controls=true;au.src=url;a.append(au)}else if(x.kind==='网页 Demo'){const link=document.createElement('a');link.href=url;link.target='_blank';link.textContent='在新标签页打开 HTML Demo';a.append(link)}else{const pre=document.createElement('pre');fetch(url).then(r=>r.text()).then(t=>pre.textContent=t.slice(0,12000));a.append(pre)}grid.append(a)}if(!d.items.length)grid.innerHTML='<div class="empty">暂无可展示文件</div>'}catch(e){grid.innerHTML='<div class="empty">Demos 读取失败</div>'}}load();
</script></body></html>'''


def main():
    load_env()
    root.mkdir(exist_ok=True)
    port = int(os.environ.get('PORT', '8787'))
    server = None
    for p in range(port, port + 20):
        try:
            host = os.environ.get('HOST', '0.0.0.0')
            server = ThreadingHTTPServer((host, p), Handler)
            port = p
            break
        except OSError:
            continue
    if server is None:
        raise SystemExit('没有可用端口')
    url = f'http://127.0.0.1:{port}/'
    print(f'江湖绘卷已启动：{url}')
    threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    main()
