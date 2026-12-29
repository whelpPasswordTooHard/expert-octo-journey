"""独立的离线鼠标轨迹搜索与回放工具。生成需要 numpy，验证仅用游戏核心。"""
import argparse
import hashlib
import json
import math
from pathlib import Path

from charts import ChartError, load_chart
from game import Game, GameState, Target, HoldCircle, Spinner, BOB_RADIUS, TARGET_WAIT_TOUCH_RADIUS_SQ
from physics import GRAVITY, PENDULUM_LENGTH as L, PENDULUM_DAMPING, SLIDER_LIMIT, solve_slider, solver_settings

ROOT = Path(__file__).resolve().parent
FPS = 60
DT = 1 / FPS
RAMP = 24


def controls(moves):
    """每段前 0.4 秒匀速拖动，余下时间停驻。按 1280 宽窗口取整到半单位。"""
    prev = 0
    for frames, end in moves:
        for i in range(1, frames + 1):
            x = prev + (end - prev) * min(i / RAMP, 1)
            yield round(x * 2) / 2
        prev = end


def replay(chart, moves, trace=None):
    game = Game(load_chart(chart).objects)
    game.start_new_run()
    for frame, x in enumerate(controls(moves), 1):
        if not -320 <= x < 320:
            raise ValueError("输入超过窗口范围")
        game.set_inputs(x, True, False, False)
        game.advance(DT)
        if trace:
            trace(game, frame, x)
        if game.is_waiting or game.state not in (GameState.PLAYING, GameState.FINISHED):
            raise ValueError(f"第 {frame} 帧等待或失败，谱面时间 {game.sim_time:.3f}")
        if game.state == GameState.FINISHED:
            return dict(frames=frame, score=round(game.score, 5), maximum=game.max_score,
                        ratios=[round(o.score_ratio, 5) for o in game.objects])
    raise ValueError("轨迹在关卡结算前结束")


def plan(chart, seed, width):
    import numpy as np
    rng = np.random.default_rng(seed)
    events = {}
    holds = []
    wheels = {}
    for obj in load_chart(chart).objects:
        if isinstance(obj, Target):
            t = obj.time_s
            events.setdefault(round(t*FPS), []).append(obj)
        elif isinstance(obj, HoldCircle):
            t = obj.active_start_time_s
            events.setdefault(round(t*FPS), [])
            events.setdefault(round((t+obj.hold_duration_s)*FPS), [])
            holds.append(obj)
        elif isinstance(obj, Spinner):
            begin = round(obj.start_time_s*FPS)
            end = round((obj.start_time_s+obj.duration_s)*FPS)
            events.setdefault(begin, [])
            events.setdefault(end, [])
            wheels[begin] = (end, obj)
    for begin,(end,_) in wheels.items():
        if any(begin < t < end for t in events):
            raise ValueError("转盘区间内不能有其他搜索节点")
    # 滑块是线性系统。两次单位响应给出各中间时刻的位移、速度、加速度。
    bases = [solve_slider(x, v, 0, *solver_settings(True, False, False))
             for x, v in ((1, 0), (0, 1))]
    def coeff(fn, t):
        return tuple(getattr(b, fn)(t) for b in bases)
    px, pv = coeff('position', DT)
    vx, vv = coeff('velocity', DT)
    acc = [coeff('acceleration', t) for t in (0, DT/2, DT)]

    def angular(q, w, a):
        return (GRAVITY*np.sin(q) - a*np.cos(q)) / L - PENDULUM_DAMPING*w

    # 每个备选状态保留完整物理量，不在乐段边界重置摆球。
    states = np.array([[0., 0., math.pi, 0., 0., 0.]])
    paths = [[]]
    last = 0
    for stop, targets in sorted(events.items()):
        if stop <= last:
            raise ValueError("要求首次判定晚于零秒")
        active = [h for h in holds if h.active_start_time_s*FPS <= stop+.01 and
                  (h.active_start_time_s+h.hold_duration_s)*FPS >= last-.01]
        wheel = wheels[last][1] if last in wheels else None
        goal = (targets or active or [wheel or wheels[stop][1]])[0]
        hard = goal.y > -115
        n = width * (5 if hard else 1)
        parent = np.arange(n) % len(paths)
        x, v, q, w, prev, merit = states[parent].T.copy()
        gap = stop - last
        segments = max(1, min(4, round(gap / 50)))
        bounds = np.rint(np.linspace(0, gap, segments+1)).astype(int)
        ends = rng.uniform(-195, 195, (segments,n))
        # 同时尝试小幅修正、直接指向目标、向相反方向蓄力。
        near = n//(5 if hard else 2)
        ends[:, :near] = rng.normal(goal.x, 42, (segments, near))
        ends[:, :len(paths)] = goal.x
        ends[:, len(paths):2*len(paths)] = prev[len(paths):2*len(paths)]
        if not last and isinstance(goal, Target) and goal.direction_deg is None and math.hypot(goal.x,goal.y+L) < 10:
            ends.fill(0)
        ends = np.clip(np.rint(ends), -195, 195)
        allowed = np.ones(n, dtype=bool)
        if wheel:
            def polar():
                rx, ry = x+L*np.sin(q)-wheel.x, L*np.cos(q)-wheel.y
                r2 = rx*rx+ry*ry
                return np.arctan2(ry,rx), (r2 > 1e-12) & (r2 <= (wheel.radius+BOB_RADIUS)**2)
            angle0, inside = polar()
            turns = np.zeros(n)
        for j in range(segments):
            length = bounds[j+1] - bounds[j]
            end = ends[j]
            merit -= .0018*np.abs(end-prev) + .035*(end != prev)
            for step in range(1,length+1):
                mouse = np.rint((prev + (end-prev)*min(step/RAMP,1))*2)/2
                rel = x-mouse
                a,b,c = (u*rel+z*v for u,z in acc)
                k1 = angular(q,w,a)
                w2 = w+DT*k1/2
                k2 = angular(q+DT*w/2,w2,b)
                w3 = w+DT*k2/2
                k3 = angular(q+DT*w2/2,w3,b)
                w4 = w+DT*k3
                k4 = angular(q+DT*w3,w4,c)
                q += DT/6*(w+2*w2+2*w3+w4)
                w += DT/6*(k1+2*k2+2*k3+k4)
                x,v = mouse+px*rel+pv*v, vx*rel+vv*v
                allowed &= np.abs(x)<SLIDER_LIMIT
                if wheel:
                    angle1, touching = polar()
                    delta = (angle1-angle0+np.pi)%(2*np.pi)-np.pi
                    turns += np.where(inside & touching, np.abs(delta)/(2*np.pi), 0)
                    inside, angle0 = touching, angle1
                now = (last+bounds[j]+step)*DT
                for h in active:
                    if h.active_start_time_s-1e-8 <= now <= h.active_start_time_s+h.hold_duration_s+1e-8:
                        allowed &= (x+L*np.sin(q)-h.x)**2+(L*np.cos(q)-h.y)**2 < h.radius**2
            prev = mouse
        sx, cy = np.sin(q), np.cos(q)
        bx, by = x+L*sx, L*cy
        dx, dy = v+L*cy*w, -L*sx*w
        if wheel:
            ratio = np.minimum(1, turns/min(3,wheel.max_turns))
            allowed &= ratio >= .41
            merit += ratio
        for target in targets:
            d2 = (bx-target.x)**2+(by-target.y)**2
            ratio = 1000/(1000+d2)
            if target.wait_mode:
                allowed &= d2 < TARGET_WAIT_TOUCH_RADIUS_SQ
            if target.direction_deg is not None:
                angle = math.radians(target.direction_deg)
                ratio *= np.maximum(0,dx*math.cos(angle)+dy*math.sin(angle))/np.maximum(1e-12,np.hypot(dx,dy))
            allowed &= ratio >= .401
            merit += ratio
        idx = np.flatnonzero(allowed)
        if not len(idx):
            raise ValueError(f"{stop/FPS:g}s 搜索未命中，可增大 --width 或更换 --seed")
        # 先去除近似重复的状态，给不同出圈速度留位置。
        ranked = idx[np.argsort(-merit[idx])]
        chosen, seen = [], set()
        for i in ranked:
            key = tuple(round(z) for z in (x[i]/12, v[i]/30, dx[i]/20, dy[i]/20, prev[i]/16))
            if key not in seen:
                seen.add(key)
                chosen.append(i)
                if len(chosen)==48:
                    break
        states = np.column_stack((x,v,q,w,prev,merit))[chosen]
        paths = [paths[parent[i]]+[(int(t),int(e)) for t,e in zip(np.diff(bounds),ends[:,i])]
                 for i in chosen]
        last = stop
    for moves in paths:
        moves = moves+[(FPS+2, moves[-1][1])]
        try:
            return moves, replay(chart, moves)
        except ValueError:
            continue
    raise ValueError("候选轨迹未通过原引擎复验")


def watch(chart, moves):
    """回放只驱动单独创建的 Game，不访问桌面鼠标，也不写设置。"""
    import pygame
    from accompaniment import Piano
    from renderer import PygameRenderer, find_chinese_font
    from settings import load_settings

    pygame.init()
    try:
        screen = pygame.display.set_mode((1280, 720))
        renderer = PygameRenderer(screen, 1280, 720, find_chinese_font())
        clock = pygame.time.Clock()
        music = Piano()
        level = load_chart(chart)
        options = load_settings()
        options.playback_speed = 1
        paused = False

        def draw(game, frame, mouse):
            nonlocal paused
            game.chart_name = level.name
            music.update(level.exercise, game)
            renderer.render(game, options)
            px = round(640 + 2*mouse)
            pygame.draw.polygon(screen, (0, 117, 215),
                                [(px-10, 312), (px+10, 312), (px, 332)])
            pygame.display.flip()
            while True:
                pygame.display.set_caption(f"自动回放 · {level.name}  {frame/FPS:.2f} 秒  |  空格暂停 / Esc 退出")
                for e in pygame.event.get():
                    if e.type == pygame.QUIT or (e.type == pygame.KEYDOWN and e.key == pygame.K_ESCAPE):
                        raise SystemExit
                    if e.type == pygame.KEYDOWN and e.key == pygame.K_SPACE:
                        paused = not paused
                clock.tick(FPS)
                if not paused:
                    return
        replay(chart, moves, draw)
        pygame.time.wait(800)
    finally:
        pygame.quit()


def stress(chart, moves):
    """只扰动最大的一次回拉，后续各动作仍在原定时刻开始。"""
    changes = [i for i in range(1,len(moves)-1)
               if min(moves[i-1][0],moves[i][0]) >= RAMP+3 and moves[i][1]!=moves[i-1][1]]
    if not changes:
        return "无合适的可扰动节点"
    index = max(changes, key=lambda i:abs(moves[i][1]-moves[i-1][1]))
    passed = 0
    for dt in (-3, 0, 3):
        for dx in (-5, 0, 5):
            trial = [list(item) for item in moves]
            trial[index-1][0] += dt
            trial[index][0] -= dt
            trial[index][1] += dx
            try:
                replay(chart, trial)
                passed += 1
            except ValueError:
                pass
    start = sum(m[0] for m in moves[:index])/FPS
    return f"最大位移（{start:.2f}s）扰动复验 {passed}/9"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("charts", nargs="*", type=Path)
    parser.add_argument("--width", type=int, default=800)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--out", type=Path, default=ROOT/"replays")
    parser.add_argument("--verify", action="store_true")
    parser.add_argument("--watch", action="store_true", help="播放已有轨迹")
    parser.add_argument("--stress", action="store_true", help="测试最大动作的局部误差")
    args = parser.parse_args()
    if args.width < 100 or args.seed < 0:
        parser.error("width 至少 100，seed 不能为负数")
    failed = False
    for chart in args.charts or sorted((ROOT/"charts").glob("*.json")):
        dest = args.out / (chart.stem+".replay.json")
        try:
            digest = hashlib.sha256(chart.read_bytes()).hexdigest()
            if args.verify or args.watch:
                data = json.loads(dest.read_text(encoding="utf-8"))
                if data['sha256'] != digest:
                    raise ValueError('谱面已变更')
                if data['fps'] != FPS or data['ramp_frames'] != RAMP:
                    raise ValueError("回放参数与当前引擎不一致")
                result = replay(chart,data['moves'])
                if data['result'] != result:
                    raise ValueError("复验结果不一致")
            else:
                budget = args.width
                try:
                    moves, result = plan(chart, args.seed, budget)
                except ValueError as error:
                    if budget != 800 or "搜索未命中" not in str(error):
                        raise
                    budget = 2200
                    moves, result = plan(chart, args.seed, budget)
                data = dict(chart=chart.name,sha256=digest,seed=args.seed,width=budget,
                            fps=FPS,ramp_frames=RAMP,moves=moves,result=result)
                dest.parent.mkdir(exist_ok=True,parents=True)
                dest.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
            print(chart.name, f"{result['score']:.3f}/{result['maximum']} 最低单项 {min(result['ratios']):.1%}",flush=True)
            if args.stress:
                print(stress(chart, data["moves"]))
            if args.watch:
                watch(chart, data["moves"])
        except (ValueError, OSError, ChartError, KeyError, TypeError) as e:
            failed = True
            print(chart.name, e,flush=True)
    raise SystemExit(int(failed))


if __name__ == "__main__":
    main()
