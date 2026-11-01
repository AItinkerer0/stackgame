#!/usr/bin/env python3
"""터미널 Stack(Ketchapp "Stack") 클론 - 2D 사이드뷰 MVP.

폭 W의 블록이 타워 꼭대기 위에서 좌우로 슬라이드하다가 SPACE(또는 아무 키)로
드롭하면, 바로 아래 블록과의 가로 겹침(overlap)만큼 잘려 새 층이 된다.
완전히 빗나가면 게임오버, 겹침이 있으면 그 폭만큼 줄어들어(삐져나온 조각은
잘려 낙하) 쌓이고, 거의 완벽히 겹치면 폭을 그대로 유지한 채 소폭 회복
보너스까지 받는다.

게임 로직(StackGame 상태 + step/drop 판정)은 curses에 전혀 의존하지 않아
headless self-test로 `--selftest`를 주면 판정 로직만 순수하게 검증할 수
있다(sandgame의 SandSim 분리 패턴과 동일한 구조).
표준 라이브러리만 사용하며 유일한 비자명 import는 curses다.
"""

import sys
import time
import random

import curses


# ============================================================
# 게임 튜닝 상수
# ============================================================

BOARD_WIDTH = 40           # 보드 가로 칸 수(열 개수) - 고정폭, 터미널 크기와 무관
BASE_WIDTH = 12            # 시작 블록 폭(=기본 회복 상한)
PERFECT_TOLERANCE = 1      # 완벽 정렬로 인정하는 최대 삐져나옴(칸)
PERFECT_BONUS = 1          # 완벽 정렬 시 폭 회복량(칸, 상한은 시작 폭)

BASE_SPEED = 9.0           # 초당 이동 칸수(점수 0일 때)
SPEED_PER_SCORE = 0.5      # 점수 1당 속도 증가량
MAX_SPEED = 34.0           # 속도 상한

FALL_GRAVITY = 30.0        # 잘린 조각 낙하 가속도(칸/s^2 근사, 애니메이션 전용)
FALL_INITIAL_VY = 3.0      # 잘린 조각의 초기 낙하 속도(칸/s)
FALL_LIFE_FRAMES = 10      # 잘린 조각이 사라지기까지 남는 프레임 수

VISIBLE_LAYERS = 14        # 카메라 스크롤 창 기본값(표준 터미널 기준 참고용)
HUE_STEP_DEG = 12          # 층마다 서서히 이동하는 색조(도, 무지개 테마) - 30층에 한 바퀴

LAYER_SATURATION = 0.85    # 층 색 채도(모든 테마 공통)
LAYER_VALUE = 0.95         # 무지개 테마의 명도(고정, 기존 동작 유지)
THEME_VALUE_MIN = 0.45     # 단색 테마 명도 변주 하한
THEME_VALUE_MAX = 0.95     # 단색 테마 명도 변주 상한
THEME_VALUE_PERIOD = 10    # 단색 테마 명도가 한 번 오르내리는 데 걸리는 층 수

MIN_TERM_COLS = BOARD_WIDTH + 4
MIN_TERM_ROWS = VISIBLE_LAYERS + 6


def _clamp(value, low, high):
    return max(low, min(high, value))


def _triangle_wave(t):
    """0~1 삼각파(t는 임의 실수, 내부에서 mod 1). sin 없이 순수 산술로 계산해
    새 import 없이 "서서히 올랐다 내려가는" 변주를 만든다 - sawtooth(톱니파)와
    달리 주기 경계에서 값이 뚝 끊기지 않는다(단색 테마 명도 변주에 사용).
    """
    t = t % 1.0
    if t < 0.5:
        return 2.0 * t
    return 2.0 - 2.0 * t


# ============================================================
# 게임 상태 자료구조 (curses에 의존하지 않는 순수 데이터)
# ============================================================

class Layer:
    """쌓인 블록 한 층. (x, width) = 가로 구간(칸), color_index = 그라데이션 인덱스."""

    __slots__ = ("x", "width", "color_index")

    def __init__(self, x, width, color_index):
        self.x = x
        self.width = width
        self.color_index = color_index


class MovingBlock:
    """현재 좌우로 슬라이드 중인, 아직 놓이지 않은 블록."""

    __slots__ = ("x", "width", "direction", "color_index")

    def __init__(self, x, width, direction, color_index):
        self.x = x
        self.width = width
        self.direction = direction  # +1(오른쪽) / -1(왼쪽)
        self.color_index = color_index


class FallingPiece:
    """드롭 때 삐져나와 잘려 떨어지는 조각(렌더링 전용 애니메이션 상태).

    row는 놓인 지점(화면상 타워 꼭대기 줄)을 0으로 삼는 상대 낙하 거리다 -
    카메라 절대 좌표가 아니라 "그 자리에서 아래로 몇 칸 떨어졌는가"만 센다.
    """

    __slots__ = ("x", "width", "row", "vy", "life", "color_index")

    def __init__(self, x, width, color_index):
        self.x = x
        self.width = width
        self.row = 0.0
        self.vy = FALL_INITIAL_VY
        self.life = FALL_LIFE_FRAMES
        self.color_index = color_index


class DropResult:
    """drop() 한 번의 판정 결과. 렌더/HUD가 이벤트를 알 수 있게 값으로 반환한다."""

    __slots__ = ("outcome", "score", "combo", "new_width")

    def __init__(self, outcome, score, combo, new_width):
        self.outcome = outcome  # "perfect" | "trim" | "gameover"
        self.score = score
        self.combo = combo
        self.new_width = new_width


# ============================================================
# StackGame - 게임 로직 (curses 비의존)
# ============================================================

class StackGame:
    """Stack 게임 상태 + 판정 로직. curses에 전혀 의존하지 않는 순수 로직.

    타워는 layers 리스트(아래->위 순서, layers[0]=바닥)로 쌓이고, 현재
    슬라이드 중인 블록은 self.current 하나만 유지한다. 게임오버 후에는
    self.current가 None이 된다.
    """

    def __init__(self, board_width=BOARD_WIDTH, base_width=BASE_WIDTH, rng=None):
        self.board_width = board_width
        self.base_width = base_width
        self.rng = rng if rng is not None else random.Random()
        self.layers = []
        self.falling_pieces = []
        self.current = None
        self.score = 0
        self.combo = 0
        self.game_over = False
        self.max_width = base_width  # 완벽 정렬 보너스로 회복 가능한 상한(=시작 폭)
        self.reset()

    def reset(self):
        """새 게임 시작: 바닥 블록을 놓고 첫 이동 블록을 스폰한다."""
        self.layers = []
        self.falling_pieces = []
        self.score = 0
        self.combo = 0
        self.game_over = False
        base_x = (self.board_width - self.base_width) // 2
        self.layers.append(Layer(base_x, self.base_width, 0))
        self._spawn_next(self.base_width)

    # --- 내부 헬퍼 -----------------------------------------------------

    def _speed_for_score(self):
        return _clamp(BASE_SPEED + self.score * SPEED_PER_SCORE, BASE_SPEED, MAX_SPEED)

    def _spawn_next(self, width):
        """새 이동 블록을 스폰한다. 폭이 0 이하로 줄었으면 게임오버 처리."""
        if width <= 0:
            self.game_over = True
            self.current = None
            return
        color_index = len(self.layers)
        direction = 1 if self.score % 2 == 0 else -1
        start_x = 0 if direction == 1 else self.board_width - width
        self.current = MovingBlock(float(start_x), width, direction, color_index)

    @property
    def top(self):
        """현재 타워 맨 위(가장 최근에 놓인) 층."""
        return self.layers[-1]

    # --- 시간 기반 갱신(렌더 루프에서 매 프레임 호출) ---------------------

    def step(self, dt):
        """dt초만큼 이동 블록을 슬라이드시키고 낙하 애니메이션을 갱신한다."""
        if not self.game_over and self.current is not None:
            speed = self._speed_for_score()
            block = self.current
            block.x += block.direction * speed * dt
            if block.x <= 0:
                block.x = 0.0
                block.direction = 1
            elif block.x + block.width >= self.board_width:
                block.x = float(self.board_width - block.width)
                block.direction = -1

        if self.falling_pieces:
            alive = []
            for piece in self.falling_pieces:
                piece.vy += FALL_GRAVITY * dt
                piece.row += piece.vy * dt
                piece.life -= 1
                if piece.life > 0:
                    alive.append(piece)
            self.falling_pieces = alive

    # --- 드롭 판정 -------------------------------------------------------

    def drop(self):
        """SPACE(또는 아무 키) 드롭 판정.

        바로 아래(top) 블록과 현재 이동 블록의 가로 겹침을 계산해:
          - 겹침 <= 0 (완전히 빗나감): 게임오버.
          - 겹침 폭이 원폭과 거의 같음(PERFECT_TOLERANCE 이내): 완벽 정렬 -
            폭을 그대로 유지하고 상한(max_width) 안에서 소폭 회복, 콤보 증가.
          - 그 외: 겹친 구간만큼만 남기고 나머지는 잘려 낙하 애니메이션으로.
        게임오버 상태이거나 이동 블록이 없으면 아무 것도 하지 않고 None을
        반환한다.
        """
        if self.game_over or self.current is None:
            return None

        top = self.top
        moving = self.current

        # 슬라이드는 연속값(float)이지만 보드는 정수 칸 단위이므로, 드롭
        # 순간의 위치를 정수 칸으로 스냅해 이후 계산을 전부 정수로 고정한다.
        moving_x = _clamp(int(round(moving.x)), 0, self.board_width - moving.width)
        moving_width = moving.width

        overlap_left = max(top.x, moving_x)
        overlap_right = min(top.x + top.width, moving_x + moving_width)
        overlap_width = overlap_right - overlap_left

        if overlap_width <= 0:
            self.game_over = True
            self.current = None
            return DropResult("gameover", self.score, self.combo, 0)

        trimmed = moving_width - overlap_width

        if trimmed <= PERFECT_TOLERANCE:
            # 완벽 정렬: 폭을 깎지 않고 그대로 유지 + 소폭 회복(상한 있음).
            new_width = min(moving_width + PERFECT_BONUS, self.max_width)
            self.combo += 1
            outcome = "perfect"
        else:
            # 부분 겹침: 겹친 구간만 남기고 나머지는 잘려 떨어진다.
            new_width = overlap_width
            self.combo = 0
            outcome = "trim"

            left_overhang = overlap_left - moving_x
            if left_overhang > 0:
                self.falling_pieces.append(
                    FallingPiece(moving_x, left_overhang, moving.color_index)
                )
            right_overhang = (moving_x + moving_width) - overlap_right
            if right_overhang > 0:
                self.falling_pieces.append(
                    FallingPiece(overlap_right, right_overhang, moving.color_index)
                )

        # 새 층은 겹침 구간 중심에 맞춰 배치(완벽 정렬로 폭이 커져도 중심을
        # 유지하며 자연스럽게 확장되도록).
        center = overlap_left + overlap_width / 2.0
        new_x = _clamp(int(round(center - new_width / 2.0)), 0, self.board_width - new_width)
        new_width = max(0, new_width)

        self.layers.append(Layer(new_x, new_width, len(self.layers)))
        self.score += 1

        if new_width <= 0:
            # 이론상 겹침이 이미 0보다 크다는 조건을 통과했으므로 도달하지
            # 않지만, 스펙이 명시한 "폭이 0으로 줄면 게임오버"를 그대로
            # 지키기 위한 방어적 가드.
            self.game_over = True
            self.current = None
            return DropResult("gameover", self.score, self.combo, new_width)

        self._spawn_next(new_width)
        return DropResult(outcome, self.score, self.combo, new_width)

    # --- 렌더가 참조하는 뷰 헬퍼 ------------------------------------------

    def visible_layers(self, count=VISIBLE_LAYERS):
        """카메라 스크롤: 최근 count개 층만 반환(오래된 아래층은 화면에서 제외)."""
        if count <= 0:
            return []
        return self.layers[-count:]


# ============================================================
# 색상 (256색 그라데이션 매핑) - curses 비의존, 순수 계산
# ============================================================

def _hsv_to_rgb(h, s, v):
    """단순 HSV->RGB 변환(각 채널 0~1 범위). 표준 라이브러리 colorsys 없이 직접 구현."""
    i = int(h * 6.0) % 6
    f = h * 6.0 - int(h * 6.0)
    p = v * (1.0 - s)
    q = v * (1.0 - f * s)
    t = v * (1.0 - (1.0 - f) * s)
    if i == 0:
        return v, t, p
    if i == 1:
        return q, v, p
    if i == 2:
        return p, v, t
    if i == 3:
        return p, q, v
    if i == 4:
        return t, p, v
    return v, p, q


def _hsv_to_xterm256(h, s, v):
    """HSV -> xterm 256색 팔레트 인덱스(6x6x6 RGB 큐브, 16~231)."""
    r, g, b = _hsv_to_rgb(h, s, v)
    ri = _clamp(int(round(r * 5)), 0, 5)
    gi = _clamp(int(round(g * 5)), 0, 5)
    bi = _clamp(int(round(b * 5)), 0, 5)
    return 16 + 36 * ri + 6 * gi + bi


def layer_color256(color_index, theme):
    """층 색조를 "현재 테마"에 따라 계산한다(렌더 전용 - 게임 로직과 무관).

    - 무지개(rainbow): color_index가 늘수록 hue가 조금씩 이동(기존 동작 그대로).
    - 단색(mono): hue는 테마 고정값, 명도만 삼각파로 서서히 오르내려 깊이감을 낸다.
    """
    if theme["kind"] == "rainbow":
        hue = ((color_index * HUE_STEP_DEG) % 360) / 360.0
        return _hsv_to_xterm256(hue, LAYER_SATURATION, LAYER_VALUE)

    hue = theme["hue"] / 360.0
    wave = _triangle_wave(color_index / THEME_VALUE_PERIOD)
    value = THEME_VALUE_MIN + (THEME_VALUE_MAX - THEME_VALUE_MIN) * wave
    return _hsv_to_xterm256(hue, LAYER_SATURATION, value)


def _build_themes():
    """THEMES 상수를 만든다 - 대표색(swatch)은 실제 렌더 공식으로 미리 계산해 둔다."""
    themes = [
        {"name": "Rainbow", "kind": "rainbow", "hue": None},
        {"name": "Green", "kind": "mono", "hue": 120.0},
        {"name": "Red", "kind": "mono", "hue": 5.0},
        {"name": "Blue", "kind": "mono", "hue": 215.0},
        {"name": "Purple", "kind": "mono", "hue": 285.0},
    ]
    for theme in themes:
        if theme["kind"] == "rainbow":
            theme["swatch"] = _hsv_to_xterm256(0.0, LAYER_SATURATION, LAYER_VALUE)
        else:
            theme["swatch"] = _hsv_to_xterm256(theme["hue"] / 360.0, LAYER_SATURATION, THEME_VALUE_MAX)
    return themes


THEMES = _build_themes()  # 테마 5종: 이름 + hue/변주 파라미터 + 메뉴용 대표색


UI_FG = 15  # HUD 텍스트용 밝은 흰색(검정 배경 위 가독성)


class ColorCache:
    """256색 값마다 curses color pair를 on-demand 생성해 캐시한다.

    배경은 항상 순검정으로 강제한다(터미널 테마 배경이 비치는 것을 막기 위함).
    256색 미만 터미널에서는 색 인덱스를 사용 가능 범위로 눌러 담아
    graceful degrade하고, color pair 예산을 넘기면 기본 페어(0)로 대체한다.
    """

    def __init__(self):
        self.cache = {}
        self.next_id = 1
        has_color = curses.has_colors()
        self.max_colors = max(curses.COLORS, 1) if has_color else 1
        self.max_pairs = max(curses.COLOR_PAIRS, 1) if has_color else 1
        self.black_bg = 16 if (has_color and curses.COLORS >= 256) else curses.COLOR_BLACK

    def _clamp_color(self, idx):
        if idx < 0:
            return -1
        if idx >= self.max_colors:
            return idx % self.max_colors
        return idx

    def get_pair(self, fg):
        fg = self._clamp_color(fg)
        bg = self._clamp_color(self.black_bg)
        key = (fg, bg)
        cached = self.cache.get(key)
        if cached is not None:
            return cached
        if self.next_id >= self.max_pairs:
            return 0
        pair_id = self.next_id
        try:
            curses.init_pair(pair_id, fg, bg)
        except curses.error:
            return 0
        self.cache[key] = pair_id
        self.next_id += 1
        return pair_id

    def black_on_black_pair(self):
        """화면 전체 배경(bkgd)을 순검정으로 채우기 위한 (BLACK, BLACK) 페어."""
        return self.get_pair(self.black_bg)


# ============================================================
# curses 렌더
# ============================================================

def _draw_bar(stdscr, row, x, width, max_x, attr):
    """(row, x)에서 width칸짜리 블록 막대를 그린다. 화면 밖은 잘라낸다."""
    x0 = _clamp(int(x), 0, max_x - 1)
    x1 = _clamp(int(x) + int(width), 0, max_x)
    if x1 <= x0 or row < 0:
        return
    try:
        stdscr.addstr(row, x0, "█" * (x1 - x0), attr)
    except curses.error:
        pass


def draw_hud(stdscr, hud_row, max_x, game, colors, fps):
    """하단 한 줄에 점수(=높이)/콤보/FPS/조작 힌트를 표시한다."""
    ui_attr = curses.color_pair(colors.get_pair(UI_FG)) | curses.A_BOLD
    parts = [f" SCORE:{game.score}"]
    if game.combo > 1:
        parts.append(f"COMBO x{game.combo}")
    if fps is not None:
        parts.append(f"{fps:.0f}FPS")
    parts.append("[SPACE:DROP] [/:THEME]")
    line = " | ".join(parts)
    try:
        stdscr.addstr(hud_row, 0, " " * max(0, max_x - 1))
        stdscr.addstr(hud_row, 0, line[: max(0, max_x - 1)], ui_attr)
    except curses.error:
        pass


def _draw_gameover(stdscr, max_y, max_x, game, colors):
    """게임오버 화면: 최종 점수 + 재시작 안내를 화면 중앙에 띄운다."""
    ui_attr = curses.color_pair(colors.get_pair(UI_FG)) | curses.A_BOLD
    lines = [
        "GAME OVER",
        f"FINAL SCORE: {game.score}",
        "r : RESTART    ESC : QUIT",
    ]
    top = max(0, max_y // 2 - len(lines) // 2)
    for i, text in enumerate(lines):
        row = top + i
        if row >= max_y:
            break
        col = max(0, (max_x - len(text)) // 2)
        try:
            stdscr.addstr(row, col, text[: max(0, max_x - col)], ui_attr)
        except curses.error:
            pass


def draw_theme_picker(stdscr, colors, picker_cursor):
    """`/` 테마 피커 오버레이: 테마 이름 세로 목록(각 이름을 대표색 스와치로 표시).

    현재 강조 중인 행(picker_cursor)만 A_REVERSE로 강조한다 - 아직 확정 전
    임시 커서 위치이며, Enter를 눌러야 실제 theme_index로 반영된다.
    """
    max_y, max_x = stdscr.getmaxyx()
    labels = [theme["name"] for theme in THEMES]
    box_w = min(max(0, max_x - 2), max(len(name) for name in labels) + 6)
    box_h = min(max(0, max_y - 2), len(THEMES) + 2)
    top = max(0, (max_y - box_h) // 2)
    left = max(0, (max_x - box_w) // 2)

    ui_attr = curses.color_pair(colors.get_pair(UI_FG)) | curses.A_BOLD
    try:
        stdscr.addstr(top, left, "SELECT THEME"[:box_w], ui_attr)
    except curses.error:
        pass

    for i, theme in enumerate(THEMES):
        row = top + 1 + i
        if row >= top + box_h or row >= max_y:
            break
        swatch_attr = curses.color_pair(colors.get_pair(theme["swatch"])) | curses.A_BOLD
        text_attr = curses.color_pair(colors.get_pair(UI_FG))
        if i == picker_cursor:
            swatch_attr |= curses.A_REVERSE
            text_attr |= curses.A_REVERSE | curses.A_BOLD
        try:
            stdscr.addstr(row, left, "██", swatch_attr)
            stdscr.addstr(row, left + 3, theme["name"][: max(0, box_w - 3)], text_attr)
        except curses.error:
            pass


def draw(stdscr, game, colors, fps, theme, picker_open=False, picker_cursor=0):
    """한 프레임을 통째로 그린다: 이동 블록 -> 타워 -> 낙하 조각 -> HUD -> (테마 피커)."""
    max_y, max_x = stdscr.getmaxyx()
    stdscr.erase()
    board_rows = max(0, max_y - 1)  # 마지막 한 줄은 HUD

    if not game.game_over and game.current is not None:
        block = game.current
        attr = curses.color_pair(colors.get_pair(layer_color256(block.color_index, theme)))
        _draw_bar(stdscr, 0, block.x, block.width, max_x, attr)

    # 타워: row 1부터 아래로, 최근(맨 위) 층 -> 오래된 층 순서로 그린다
    # (카메라가 항상 타워 꼭대기 근처를 비추는 효과 - 오래된 아래층은 스크롤로 사라짐).
    visible = list(reversed(game.visible_layers(max(0, board_rows - 1))))
    for i, layer in enumerate(visible):
        row = 1 + i
        if row >= board_rows:
            break
        attr = curses.color_pair(colors.get_pair(layer_color256(layer.color_index, theme)))
        _draw_bar(stdscr, row, layer.x, layer.width, max_x, attr)

    for piece in game.falling_pieces:
        row = int(round(piece.row)) + 1
        if 0 <= row < board_rows:
            attr = curses.color_pair(colors.get_pair(layer_color256(piece.color_index, theme))) | curses.A_DIM
            _draw_bar(stdscr, row, piece.x, piece.width, max_x, attr)

    draw_hud(stdscr, max_y - 1, max_x, game, colors, fps)

    if game.game_over:
        _draw_gameover(stdscr, max_y, max_x, game, colors)

    if picker_open:
        draw_theme_picker(stdscr, colors, picker_cursor)

    stdscr.refresh()


# ============================================================
# 터미널 크기 가드
# ============================================================

def _too_small(max_y, max_x):
    return max_x < MIN_TERM_COLS or max_y < MIN_TERM_ROWS


def _wait_for_bigger_terminal(stdscr):
    """터미널이 너무 작으면 크래시 대신 안내 메시지를 띄우고 대기한다."""
    stdscr.nodelay(True)
    while True:
        max_y, max_x = stdscr.getmaxyx()
        if not _too_small(max_y, max_x):
            return
        stdscr.erase()
        msg = f"Terminal too small. Please resize (min {MIN_TERM_COLS}x{MIN_TERM_ROWS}, now {max_x}x{max_y})"
        try:
            stdscr.addstr(0, 0, msg[: max(0, max_x - 1)])
        except curses.error:
            pass
        stdscr.refresh()
        key = stdscr.getch()
        if key == 27:
            raise SystemExit(0)
        time.sleep(0.05)


# ============================================================
# curses 입력 / 메인 루프
# ============================================================

def run_game(stdscr):
    """curses 진입점: 초기화, 메인 루프(입력->물리->렌더), 종료 시 자동 복원(curses.wrapper)."""
    curses.curs_set(0)
    stdscr.nodelay(True)
    stdscr.keypad(True)
    if curses.has_colors():
        curses.start_color()
        try:
            curses.use_default_colors()
        except curses.error:
            pass

    _wait_for_bigger_terminal(stdscr)

    colors = ColorCache()
    try:
        stdscr.bkgd(" ", curses.color_pair(colors.black_on_black_pair()))
    except curses.error:
        pass

    game = StackGame(board_width=BOARD_WIDTH, base_width=BASE_WIDTH)

    frame_duration = 1.0 / 30.0
    frame_times = []
    prev_time = time.perf_counter()
    quit_requested = False

    theme_index = 0       # 기본 0 = 무지개(THEMES[0])
    picker_open = False    # `/` 테마 피커 오버레이 열림 여부
    picker_cursor = 0       # 피커 안에서 강조 중인 행(Enter 전까지는 임시 선택)

    while not quit_requested:
        frame_start = time.perf_counter()
        dt = frame_start - prev_time
        prev_time = frame_start
        if dt <= 0:
            dt = frame_duration

        # --- 입력 처리: 이번 프레임에 쌓인 키를 모두 소진 ---
        while True:
            key = stdscr.getch()
            if key == -1:
                break
            if key == curses.KEY_RESIZE:
                max_y, max_x = stdscr.getmaxyx()
                if _too_small(max_y, max_x):
                    _wait_for_bigger_terminal(stdscr)
                continue

            if picker_open:
                # 테마 피커가 열려 있으면 피커 조작이 최우선이다 - 드롭/종료 등
                # 다른 입력은 여기서 전부 소비되고 아래 드롭 로직까지 내려가지
                # 않는다(스펙: 피커 입력을 드롭 로직보다 먼저 가로챈다).
                if key in (curses.KEY_UP, ord("k")):
                    picker_cursor = (picker_cursor - 1) % len(THEMES)
                elif key in (curses.KEY_DOWN, ord("j")):
                    picker_cursor = (picker_cursor + 1) % len(THEMES)
                elif key in (10, 13, curses.KEY_ENTER):
                    theme_index = picker_cursor
                    picker_open = False
                elif key in (27, ord("/")):
                    picker_open = False  # 취소 - 변경 없이 닫기
                # 그 외 키(스페이스 포함)는 무시 - 드롭되지 않는다.
                continue

            if key == ord("/"):
                picker_open = True
                picker_cursor = theme_index  # 열 때 커서를 현재 테마에 맞춘다
                continue

            if key == 27:
                quit_requested = True
                continue
            if game.game_over:
                if key == ord("r"):
                    game.reset()
                # 게임오버 중엔 r만 반응하고 다른 키(스페이스 포함)는 무시.
                continue
            # 게임오버가 아니고 ESC/리사이즈/`/`도 아닌 모든 키 = 드롭
            # (스펙: "SPACE(또는 아무 키) = 드롭").
            game.drop()

        if quit_requested:
            break

        if not picker_open:
            # 피커가 열려 있는 동안은 블록 슬라이드/낙하 애니메이션을 전부
            # 멈춘다(스펙: 고르는 사이 블록이 흘러가거나 드롭되지 않게).
            game.step(dt)

        # FPS는 직전 프레임 시작부터 이번 프레임 시작까지의 실제 간격
        # (그리기·대기 포함)으로 잰다. 계산에 걸린 시간만 재면 수만 FPS가 나온다.
        frame_times.append(dt)
        if len(frame_times) > 20:
            frame_times.pop(0)
        avg = sum(frame_times) / len(frame_times) if frame_times else frame_duration
        fps = 1.0 / avg if avg > 0 else 0.0

        draw(stdscr, game, colors, fps, THEMES[theme_index], picker_open, picker_cursor)

        elapsed = time.perf_counter() - frame_start
        remaining = frame_duration - elapsed
        if remaining > 0:
            time.sleep(remaining)


# ============================================================
# Headless self-test (curses 없이 순수 게임 로직 검증)
# ============================================================

def run_selftest():
    """--selftest: curses 없이 StackGame 판정 로직의 핵심 불변식을 검증한다."""
    results = []
    ok = True

    # 1) 부분 겹침으로 드롭하면 새 폭 = 겹친 폭이고 원폭보다 줄어드는지.
    try:
        game = StackGame(board_width=40, base_width=12, rng=random.Random(1))
        game.layers[-1] = Layer(x=10, width=12, color_index=0)   # top: [10, 22)
        game.current = MovingBlock(x=16.0, width=12, direction=1, color_index=1)  # [16, 28)
        # 겹침 = [16, 22) = 6칸 -> 원폭 12보다 좁게 잘려야 한다.
        result = game.drop()
        assert result is not None, "drop() returned None"
        assert result.outcome == "trim", f"partial overlap but outcome={result.outcome}"
        assert result.new_width == 6, f"new width is not the overlap width (6): {result.new_width}"
        assert result.new_width < 12, "new width did not shrink below original width"
        assert game.layers[-1].width == 6, f"stacked layer width is not 6: {game.layers[-1].width}"
        assert not game.game_over, "partial overlap but judged as game over"
        results.append("PASS: partial overlap -> new width = overlap width (narrower than before)")
    except AssertionError as e:
        ok = False
        results.append(f"FAIL: partial overlap trim - {e}")

    # 2) 완전히 빗나가게(overlap<=0) 드롭하면 게임오버.
    try:
        game = StackGame(board_width=40, base_width=12, rng=random.Random(2))
        game.layers[-1] = Layer(x=10, width=12, color_index=0)   # top: [10, 22)
        game.current = MovingBlock(x=30.0, width=8, direction=1, color_index=1)  # [30, 38)
        # overlap = max(10,30)=30 ~ min(22,38)=22 -> 폭 -8 (<=0) -> 완전히 빗나감.
        result = game.drop()
        assert result is not None, "drop() returned None"
        assert result.outcome == "gameover", f"complete miss but outcome={result.outcome}"
        assert game.game_over, "complete miss but game_over is not True"
        assert game.current is None, "current still set after game over"
        results.append("PASS: complete miss (overlap<=0) -> game over")
    except AssertionError as e:
        ok = False
        results.append(f"FAIL: complete miss game over - {e}")

    # 3) 완벽 정렬로 드롭하면 폭이 유지(+보너스로 회복)되고 콤보가 증가하는지.
    try:
        game = StackGame(board_width=40, base_width=12, rng=random.Random(3))
        # 이전에 폭이 8로 줄어든 상태를 흉내내, 완벽 정렬 시 시작 폭(12) 쪽으로
        # 회복되는지까지 함께 확인한다.
        game.layers[-1] = Layer(x=16, width=8, color_index=0)     # top: [16, 24)
        game.current = MovingBlock(x=16.0, width=8, direction=1, color_index=1)  # 정확히 일치
        result = game.drop()
        assert result is not None, "drop() returned None"
        assert result.outcome == "perfect", f"perfect alignment but outcome={result.outcome}"
        assert result.new_width >= 8, f"perfect alignment but width not maintained/recovered: {result.new_width}"
        assert result.new_width == 9, f"bonus recovery amount differs from expected (9): {result.new_width}"
        assert result.combo == 1, f"combo did not increase: {result.combo}"
        assert not game.game_over, "perfect alignment but judged as game over"
        results.append("PASS: perfect alignment -> width maintained + recovery bonus + combo increase")
    except AssertionError as e:
        ok = False
        results.append(f"FAIL: perfect alignment - {e}")

    # 4) N번 정상적으로 스택하면 점수 = N, 예외 없이 실행되는지.
    try:
        game = StackGame(board_width=40, base_width=10, rng=random.Random(4))
        n = 15
        for i in range(n):
            top = game.top
            # 자연 슬라이드 대신, 매번 top과 정확히 겹치도록 결정적으로 배치해
            # "정상 스택"(빗나가지 않음)을 보장한다.
            game.current.x = float(top.x)
            result = game.drop()
            assert result is not None, f"drop() #{i} returned None"
            assert result.outcome in ("perfect", "trim"), (
                f"drop #{i} was treated as game over: {result.outcome}"
            )
            assert not game.game_over, f"game became over after drop #{i}"
        assert game.score == n, f"score({game.score}) differs from N({n})"
        results.append(f"PASS: {n} normal stacks -> score={n}, ran without exception")
    except AssertionError as e:
        ok = False
        results.append(f"FAIL: N normal stacks - {e}")
    except Exception as e:  # noqa: BLE001 - self-test는 모든 예외를 포착해 보고해야 함
        ok = False
        results.append(f"FAIL: N normal stacks - exception occurred {type(e).__name__}: {e}")

    for line in results:
        print(line)

    if ok:
        print("SELFTEST PASS")
        return 0
    print("SELFTEST FAIL: one or more checks failed (see FAIL lines above)")
    return 1


# ============================================================
# 진입점
# ============================================================

USAGE = """Usage: stack.py [--selftest | --help]

A terminal 2D side-view clone of Ketchapp "Stack" (curses based).

Options:
  (none)       Run the game
  --selftest   Run headless self-test of the game logic (StackGame), no curses
  --help, -h   Show this help

Controls:
  SPACE (or any key)   Drop the current block
  /                    Open/close the theme picker
  ESC                  Quit
  r                    Restart after game over
"""


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if "--help" in argv or "-h" in argv:
        print(USAGE)
        return 0
    if "--selftest" in argv:
        return run_selftest()
    try:
        curses.wrapper(run_game)
    except SystemExit:
        raise
    except Exception:
        import traceback
        traceback.print_exc()
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
