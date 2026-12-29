"""哈农练指法游戏编配。谱面时钟冻结时不重复触发。"""
from pathlib import Path


def study(pattern):
    return tuple(root + offset for root in range(14) for offset in pattern) + tuple(
        root - offset for root in range(18, 4, -1) for offset in pattern
    ) + (0,)


ETUDE = study((0, 2, 3, 4, 5, 4, 3, 2))
SECOND = study((0, 2, 5, 4, 3, 4, 3, 2))
THIRD = study((0, 2, 5, 4, 3, 2, 1, 2))


# 练习主题取自九关路线。新关使用独立的游戏变奏，按技术主题组织。
THEMES = {3:(20,21), 4:(39,41), 5:(44,46), 6:(40,43),
          7:(42,51), 8:(53,54), 9:(60,60)}
WHITE = (0,2,4,5,7,9,11,12,14,16,17,19,21,23,24,26,28,29,31)
KEYS = WHITE + tuple(n for n in range(32) if n not in WHITE)


def variation(theme, finale=False):
    # 每组两拍。前十四组上行，接着下行；半音及七和弦按半音级数处理。
    sequence = []
    for bar in range(28):
        up = bar < 14
        root = bar if up else 27-bar
        if theme in (40,42,43):
            pattern = {40:(0,1,2,3,4,3,2,1), 42:(0,3,6,9,12,9,6,3),
                       43:(0,4,7,10,12,10,7,4)}[theme]
            base = root if theme==40 else (root//2)*2
            sequence.extend(KEYS.index(base+(i if up else max(pattern)-i)) for i in pattern)
            continue
        pattern = {
            20:(0,3,2,1,2,3,5,3),
            21:(0,1,3,2,5,4,2,3),
            39:(0,1,2,3,4,5,4,3),
            41:(0,2,4,2,5,4,2,0),
            44:(0,0,0,2,2,2,4,2),
            46:(0,1,0,1,0,1,2,1),
            51:(0,4,0,4,1,5,1,5),
            53:(0,1,2,3,1,2,3,4),
            54:(0,2,1,3,0,2,1,3),
            60:(0,5,1,5,2,5,1,5) if finale else (0,4,0,4,0,4,1,4),
        }[theme]
        sequence.extend(root+(i if up else max(pattern)-i) for i in pattern)
    return tuple(sequence)+(0,)


SUITES = {n:(variation(a), variation(b,n==9)) for n,(a,b) in THEMES.items()}
SUITES[2] = (SECOND, THIRD)


def piano_note(exercise, game):
    if exercise not in range(1,10) or not game.targets:
        return None
    first = game.targets[0]
    if not first.judged:
        return None
    now = game.sim_time
    if exercise == 1:
        origin, score = getattr(game, "music_start", first.time_s), ETUDE
    elif now < 70 - 1e-7:
        origin, score = 6, SUITES[exercise][0]
    else:
        origin, score = 70, SUITES[exercise][1]
    # 乐句起点若正在等候，保留空白，真正命中后再起奏。
    waiting = game.waiting_object
    if waiting is not None and now in (origin, origin + 28):
        return None
    tick = int((now - origin) * 4 + 1e-7)
    if 0 <= tick < len(score):
        return tick, score[tick]
    return None


class Piano:
    def __init__(self):
        import pygame
        self.notes = []
        self.last = None
        if pygame.mixer.get_init():
            root = Path(__file__).with_name("piano")
            try:
                self.notes = [pygame.mixer.Sound(str(root / f"{i}.wav")) for i in range(len(KEYS))]
            except (OSError, pygame.error) as error:
                print(f"钢琴配乐不可用：{error}")

    def stop(self):
        if self.last is not None:
            for sound in self.notes:
                sound.fadeout(80)
            self.last = None

    def update(self, exercise, game):
        if not self.notes:
            return
        note = piano_note(exercise, game)
        if note is None:
            self.stop()
        elif note != self.last:
            self.notes[note[1]].play()
            self.last = note
