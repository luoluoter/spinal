"""gestures — 无触摸 id 协议上的手势识别(纯逻辑,零依赖,可单测)。

协议 TOUCH 帧只有 (x, y, phase),没有手指 id。双指靠"最近邻槽位分配":
down 时按与既有触点的距离决定新槽位;move 归入最近槽;up 移除。

产出动作(每次 feed 返回 list):
  ("pan", dx, dy)             单指拖动(屏幕像素位移)
  ("zoom", ratio, cx, cy)     双指捏合(比例=本次/上次距离,质心)
  ("tap", x, y)               快速单击
  ("double_tap", x, y)        双击(时间窗+距离窗内第二次单击)
"""


class GestureTracker:
    def __init__(self, tap_max_ms=350, tap_max_move=12,
                 dbl_ms=450, dbl_dist=30, pinch_min_dist=50):
        self.tap_max_ms = tap_max_ms
        self.tap_max_move = tap_max_move
        self.dbl_ms = dbl_ms
        self.dbl_dist = dbl_dist
        self.pinch_min_dist = pinch_min_dist
        self.slots = {}          # slot -> (x, y)
        self.down_t = {}         # slot -> down 时刻(s)
        self.down_pos = {}       # slot -> down 位置
        self.moves = {}          # slot -> move 事件数
        self.last_pos = {}       # slot -> 上次事件位置(pinch 距离基准)
        self.last_tap = None     # (t, x, y)
        self.pinch_base = None   # (dist, cx, cy)

    def _nearest(self, x, y):
        best, bd = None, 1e18
        for k, (sx, sy) in self.slots.items():
            d = (sx - x) ** 2 + (sy - y) ** 2
            if d < bd:
                best, bd = k, d
        return best, bd ** 0.5

    def feed(self, x, y, phase, now=None):
        now = now if now is not None else 0.0
        if phase == 0:
            return self._down(x, y, now)
        if phase == 1:
            return self._move(x, y, now)
        return self._up(x, y, now)

    # ---- down ----
    def _down(self, x, y, now):
        acts = []
        if len(self.slots) == 0:
            self.slots[0] = (x, y)
            self.down_t[0] = now
            self.down_pos[0] = (x, y)
            self.moves[0] = 0
            self.last_pos[0] = (x, y)
            return acts
        # 已有触点:第二个手指 → 距离足够远才成为捏合副指
        _, d = self._nearest(x, y)
        if len(self.slots) == 1 and d >= self.pinch_min_dist:
            self.slots[1] = (x, y)
            self.down_t[1] = now
            self.down_pos[1] = (x, y)
            self.moves[1] = 0
            self.last_pos[1] = (x, y)
            (ax, ay), (bx, by) = self.slots[0], self.slots[1]
            dist = math_dist(ax, ay, bx, by)
            self.pinch_base = (dist, (ax + bx) / 2, (ay + by) / 2)
        # 其余情况:忽略第三个手指/过近的第二触点(防弹跳)
        return acts

    # ---- move ----
    def _move(self, x, y, now):
        slot, _ = self._nearest(x, y)
        if slot is None:
            return []
        old = self.slots[slot]
        self.slots[slot] = (x, y)
        self.moves[slot] = self.moves.get(slot, 0) + 1
        acts = []
        if len(self.slots) == 2 and self.pinch_base:
            (ax, ay), (bx, by) = self.slots[0], self.slots[1]
            dist = math_dist(ax, ay, bx, by)
            cx, cy = (ax + bx) / 2, (ay + by) / 2
            base_d, base_cx, base_cy = self.pinch_base
            ratio = dist / max(1.0, base_d)
            acts.append(("zoom", ratio, cx - base_cx, cy - base_cy))
        elif slot == 0:
            ox, oy = old
            acts.append(("pan", x - ox, y - oy))
        return acts

    # ---- up ----
    def _up(self, x, y, now):
        slot, _ = self._nearest(x, y)
        if slot is None:
            return []
        dt_ms = (now - self.down_t.get(slot, now)) * 1000
        moved = self.moves.get(slot, 0)
        acts = []
        if len(self.slots) == 1 and dt_ms <= self.tap_max_ms and \
                moved <= self.tap_max_move // 6 + 1:
            # 单击判定:时间窗内 + 基本没动
            if self.last_tap:
                lt, lx, ly = self.last_tap
                if now - lt <= self.dbl_ms / 1000 and \
                        math_dist(x, y, lx, ly) <= self.dbl_dist:
                    acts.append(("double_tap", x, y))
                    self.last_tap = None
                    self.slots.clear()
                    for k in (self.down_t, self.down_pos, self.moves,
                              self.last_pos):
                        k.clear()
                    self.pinch_base = None
                    return acts
            acts.append(("tap", x, y))
            self.last_tap = (now, x, y)
        self.slots.pop(slot, None)
        self.down_t.pop(slot, None)
        self.down_pos.pop(slot, None)
        self.moves.pop(slot, None)
        self.last_pos.pop(slot, None)
        self.pinch_base = None
        return acts


def math_dist(ax, ay, bx, by):
    return ((ax - bx) ** 2 + (ay - by) ** 2) ** 0.5
