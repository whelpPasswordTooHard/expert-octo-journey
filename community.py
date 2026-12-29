"""osu!standard 官方谱面检索、转换、本地配乐与独立选谱页。"""
import hashlib
import json
import math
import threading
import urllib.parse
import urllib.request
from pathlib import Path
from queue import Queue
from zipfile import ZipFile

from charts import chart_from_dict, load_chart_library

OSU_SCALE = 400 / 512  # 512×384 → 400×300
TURNS_PER_SPINNER = 2
START_OFFSET_S = 3.0  # 游玩开始后无操作的三秒准备时间
FIRST_LEAD_MULTIPLIER = 2  # 第一个音的预备提示时长翻倍

ROOT = Path(__file__).resolve().parent
SITE = 'https://osu.ppy.sh'
AUDIO = ('.ogg', '.mp3', '.wav')


def fetch(path):
    req = urllib.request.Request(SITE + path, headers={'User-Agent': 'PendulumPractice/1.0'})
    with urllib.request.urlopen(req, timeout=15) as response:
        data = response.read(8_000_001)
    if len(data) > 8_000_000:
        raise ValueError('谱面数据过大')
    return data


def search(query):
    url = '/beatmapsets/search?' + urllib.parse.urlencode({'q':query, 'm':0})
    sets = json.loads(fetch(url))['beatmapsets']
    return [(int(m['id']), f"{s['artist']} - {s['title']} · {m['version']} · {m['difficulty_rating']}★")
            for s in sets if not s.get('nsfw') for m in s.get('beatmaps', [])
            if m.get('mode') == 'osu' or m.get('mode_int') == 0]


def convert(raw, scale=OSU_SCALE):
    meta, times, lines = {}, [], []
    section = ''
    for line in raw.decode('utf-8-sig').splitlines():
        line = line.strip()
        if not line or line.startswith('//'):
            continue
        if line.startswith('['):
            section = line
        elif section == '[HitObjects]':
            lines.append(line.split(','))
        elif section == '[TimingPoints]':
            f = line.split(',')
            times.append((float(f[0]), float(f[1])))
        elif section in ('[General]', '[Metadata]', '[Difficulty]') and ':' in line:
            k,v = line.split(':',1)
            meta[k] = v.strip()
    if meta.get('Mode','0') != '0' or not lines:
        raise ValueError('仅支持 osu!standard 谱面')
    objects = []
    def point(x,y):
        return ((float(x)-256)*scale,(192-float(y))*scale)

    def circle(t,p,angle=None):
        objects.append(dict(type='target',time_s=t+START_OFFSET_S,x=p[0],y=p[1],direction_deg=angle,wait_mode=False))

    beat, sv, cursor = 500., 1., 0
    spinner = None
    spinner_end_ms = 0
    times.sort(key=lambda a:a[0])
    for f in sorted(lines,key=lambda row:float(row[2])):
        ms, kind = float(f[2]), int(f[3])
        if not 0 <= ms <= 3600000 or len(objects)>20000:
            raise ValueError('谱面时间或物件数超限')
        while cursor<len(times) and times[cursor][0]<=ms:
            b = times[cursor][1]
            if b>0:
                beat,sv=b,1.
            elif b<0:
                sv=max(.1,min(10.,-100/b))
            cursor+=1
        t=ms/1000
        p=point(*f[:2])
        if kind & 1:
            circle(t,p)
        elif kind & 8:
            end_ms = float(f[5])
            if not ms < end_ms <= 3600000:
                raise ValueError('转盘结束时间无效')
            # 按原谱毫秒比较，首尾相接的转盘分别保留。
            if spinner is not None and ms < spinner_end_ms:
                spinner_end_ms = max(spinner_end_ms, end_ms)
                spinner['duration_s'] = (spinner_end_ms - spinner_start_ms) / 1000
                spinner['max_turns'] += TURNS_PER_SPINNER
            else:
                spinner_start_ms, spinner_end_ms = ms, end_ms
                spinner = dict(type='spinner', start_time_s=t+START_OFFSET_S, x=p[0], y=p[1],
                               duration_s=(end_ms-ms)/1000, max_turns=TURNS_PER_SPINNER)
                objects.append(spinner)
        elif kind & 2:
            path=[p]
            for node in f[5].split('|')[1:]:
                if ':' in node:
                    q=point(*node.split(':'))
                    if q!=path[-1]:
                        path.append(q)
            repeat=int(f[6])
            if not 1<=repeat<=1000 or len(path)*repeat>20000:
                raise ValueError('滑条过长')
            span=beat*float(f[7])/(100000*float(meta.get('SliderMultiplier',1.4))*sv)
            length=sum(math.dist(a,b) for a,b in zip(path,path[1:]))
            for j in range(repeat):
                distance=0
                for a,b in zip(path,path[1:]):
                    circle(t+span*(j+distance/length),a,math.degrees(math.atan2(b[1]-a[1],b[0]-a[0]))%360)
                    distance+=math.dist(a,b)
                path.reverse()
            circle(t+span*repeat,path[0])
    first_target = min((o for o in objects if o['type'] == 'target'),
                       key=lambda o: o['time_s'], default=None)
    if first_target is not None:
        first_target['lead_multiplier'] = FIRST_LEAD_MULTIPLIER
    if any(max(abs(o['x']),abs(o['y']))>100000 or
           o.get('time_s',o.get('start_time_s',0))+o.get('duration_s',0)>3600+START_OFFSET_S for o in objects):
        raise ValueError('谱面超出导入范围')
    outside=sum(abs(o['x'])>320 or abs(o['y'])>180 for o in objects)
    name=meta.get('TitleUnicode') or meta.get('Title','导入谱面')
    data=dict(version=1,name=f"{name} [{meta.get('Version','')}] ×{scale:g}",
              description=f"官网格式 · {len(objects)} 个物件 · {outside} 个中心超出舞台",objects=objects)
    chart_from_dict(data)
    return data,meta


def install(raw,scale,folder,local_audio=None):
    data,meta=convert(raw,scale)
    key=hashlib.sha256(raw).hexdigest()[:16]
    path=folder/f'osu-{key}-{scale:g}.json'
    folder.mkdir(exist_ok=True,parents=True)
    if local_audio:
        suffix,buf=local_audio
        if suffix in AUDIO and len(buf)<=64000000:
            path.with_suffix(suffix).write_bytes(buf)
    path.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
    return path


def import_file(path,scale,folder):
    if path.suffix.lower()=='.osu':
        return [(path.name,install(path.read_bytes(),scale,folder))]
    out=[]
    with ZipFile(path) as z:
        files={n.lower():n for n in z.namelist()}
        for name in files.values():
            if not name.lower().endswith('.osu') or z.getinfo(name).file_size>8000000:
                continue
            raw=z.read(name)
            try:
                d,m=convert(raw,scale)
            except (ValueError,IndexError):
                continue
            audio=files.get(str(Path(name).parent/m.get('AudioFilename','')).lower())
            clip=None
            if audio and Path(audio).suffix.lower() in AUDIO and z.getinfo(audio).file_size<=64000000:
                clip=(Path(audio).suffix.lower(),z.read(audio))
            out.append((d['name'],install(raw,scale,folder,clip)))
            if len(out)>=24:
                break
    if not out:
        raise ValueError('包中没有可用的标准谱面')
    return out


def background(queue,func):
    def run():
        try:
            queue.put((True,func()))
        except Exception as e:
            queue.put((False,str(e)))
    threading.Thread(target=run,daemon=True).start()


class Browser:
    def __init__(self,app):
        self.app=app
        self.folder=app.charts[app.chart_index].source.parent if app.charts[app.chart_index].source else ROOT/'charts'
        self.query=''
        self.results=[]
        self.pos=0
        self.scale=OSU_SCALE
        self.busy=False
        self.queue=Queue()
        self.message='输入关键词后回车检索，也可拖入本地 .osu 或已授权的 .osz'

    def task(self,fn):
        self.busy=True
        self.message='正在处理…'
        background(self.queue,fn)

    def event(self,e):
        import pygame as pg
        if e.type==pg.KEYDOWN and e.key==pg.K_ESCAPE:
            self.app.screen_mode='menu'
            return
        if self.busy:
            return
        if e.type==pg.DROPFILE:
            p=Path(e.file)
            if p.suffix.lower() in ('.osz','.osu'):
                self.task(lambda:import_file(p,self.scale,self.folder))
        if e.type==pg.TEXTINPUT:
            self.query=(self.query+e.text)[:80]
        if e.type!=pg.KEYDOWN:
            return
        if e.key==pg.K_BACKSPACE:
            self.query=self.query[:-1]
        elif e.key==pg.K_RETURN:
            self.task(lambda:search(self.query))
        elif self.results and e.key in (pg.K_UP,pg.K_DOWN):
            self.pos=(self.pos+(1 if e.key==pg.K_DOWN else -1))%len(self.results)
        elif self.results and e.key==pg.K_F2:
            item,desc=self.results[self.pos]
            if isinstance(desc,Path):
                self.open(desc)
            else:
                self.task(lambda:install(fetch(f'/osu/{item}'),self.scale,self.folder))

    def open(self,p):
        app=self.app
        app.charts=load_chart_library(self.folder)
        app._load_chart(app._find_chart_index(p.name))
        app.screen_mode='menu'
        app.notice='已导入。选关页拖入授权音频可配对当前谱面。'

    def draw(self):
        if not self.queue.empty():
            ok,data=self.queue.get()
            self.busy=False
            if not ok:
                self.message='操作失败 · '+data
            elif isinstance(data,Path):
                self.open(data)
                return
            else:
                self.results=data
                self.pos=0
                self.message=f'本页 {len(data)} 张标准谱面 · 上下选择，F2 下载或打开'
        r=self.app.renderer
        r.screen.fill((18,24,34))
        def label(y,s,color=(236,242,251),size=13):
            r._draw_text_center(0,y,s[:44],size,color)
        label(151,'osu!   /   社区谱面',size=21)
        label(119,'搜索   '+self.query[-32:]+'▏',(204,248,101),16)
        label(91,self.message)
        start=self.pos//6*6
        for i,(k,v) in enumerate(self.results[start:start+6],start):
            label(59-(i-start)*27,('▶  ' if i==self.pos else '')+(k if isinstance(v,Path) else v),
                  (204,248,101) if i==self.pos else (190,205,220))
        label(-114,"中心对齐 · 400×300   |   本地音频可在选关页拖入")
        label(-147,'回车搜索   ↑↓ 选择   F2 导入   Esc 返回')


def demo_inputs(chart):
    """已验证解优先。密集谱的保底轨迹只是一种可复现的演示。"""
    from autoplay import controls, plan, replay
    source=chart.source
    digest=hashlib.sha256(source.read_bytes()).hexdigest()
    dest=source.parent.parent/'replays'/(source.stem+'.replay.json')
    if dest.exists():
        saved=json.loads(dest.read_text(encoding='utf-8'))
        if saved.get('sha256')==digest:
            replay(source,saved['moves'])
            return controls(saved['moves']), '自动演示 · 已验证 · 0%'
    if len(chart.objects)<=80 and max(o.appearance_time for o in chart.objects)<200:
        try:
            moves,result=plan(source,42,800)
        except (ValueError, ImportError):
            pass
        else:
            dest.parent.mkdir(exist_ok=True)
            dest.write_text(json.dumps(dict(chart=source.name,sha256=digest,fps=60,
                ramp_frames=24,seed=42,width=800,moves=moves,result=result)),encoding='utf-8')
            return controls(moves),'自动演示 · 已验证 · 0%'
    # 以滑块的可用范围为限，提前瞄准。遇到等待时仍由引擎判断是否解除。
    from game import Spinner
    frames=[]
    for o in sorted(chart.objects,key=lambda o:o.appearance_time):
        x=max(-195,min(195,round(o.x)))
        f=max(0,round(60*(o.appearance_time-1.2)))
        frames.append([f,x])
        if isinstance(o,Spinner):
            for k in range(int(o.duration_s*2)):
                frames.append([f+72+30*k,max(-195,min(195,x+(-1)**k*130))])
    frames.sort(key=lambda p:p[0])
    dest.parent.mkdir(exist_ok=True)
    (dest.parent/(source.stem+'.preview.json')).write_text(json.dumps(
        dict(sha256=digest,verified=False,fps=60,keyframes=frames)),encoding='utf-8')
    def inputs():
        x=0
        for i,(f,end) in enumerate(frames):
            until=frames[i+1][0] if i+1<len(frames) else f+100
            for _ in range(f,until):
                x+=max(-8,min(8,end-x))
                yield x
    from itertools import chain,repeat
    return chain(repeat(0,frames[0][0]),inputs()), '自动演示 · 试跑未验证 · 0%'


def audio_path(chart):
    if chart.source:
        paths = (chart.source.with_suffix(ext) for ext in AUDIO)
        return max((p for p in paths if p.is_file()),
                   key=lambda p: p.stat().st_mtime_ns, default=None)


def pair(chart,path):
    if not chart.source or not chart.source.stem.startswith('osu-'):
        raise ValueError('请先选择导入的社区谱面')
    if path.stat().st_size>64000000:
        raise ValueError('音频超过 64 MB')
    dest=chart.source.with_suffix(path.suffix.lower())
    dest.write_bytes(path.read_bytes())
    return '音频已配对：'+dest.name


def start_audio(chart,speed):
    import pygame
    path=audio_path(chart)
    if not path or not pygame.mixer.get_init():
        return None
    if speed==1:
        pygame.mixer.music.load(str(path))
        pygame.mixer.music.play()
        return pygame.mixer.music
    import numpy as np
    a=pygame.sndarray.array(pygame.mixer.Sound(str(path)))
    clip=pygame.sndarray.make_sound(a[np.arange(0,len(a),speed).astype(int)])
    return clip.play()
