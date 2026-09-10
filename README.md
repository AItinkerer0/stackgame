# stackgame

[포트폴리오](https://github.com/tinkerer0/tinkerer0) · [게임 목록](https://github.com/tinkerer0/tinkerer0/blob/main/docs/GAMES.md)

**분류:** 터미널 게임 · **상태:** 공개 프로토타입

Ketchapp의 모바일 게임 "Stack"을 터미널에서 즐기는 2D 사이드뷰 클론이다. 타워 꼭대기 위에서 좌우로 슬라이드하는 블록을 드롭해 쌓아 올리고, 겹치는 폭만큼만 남기며 얼마나 높이 쌓는지 겨루는 단순한 규칙을 curses TUI로 그대로 옮겼다.

## 설치

따로 설치할 것이 없다. Python 3만 있으면 되고 pip으로 받을 패키지는 하나도 없다.

```bash
git clone https://github.com/tinkerer0/stackgame.git
cd stackgame
python3 stack.py
```

`stack.py` 파일 하나만 내려받아 실행해도 똑같이 동작한다.

**Windows 사용자만 한 가지 준비물이 있다.** Windows용 Python에는 `curses` 모듈이 기본 포함돼 있지 않아 그대로 실행하면 시작하자마자 `ModuleNotFoundError: No module named '_curses'`로 멈춘다. 아래를 먼저 설치하면 된다.

```bash
pip install windows-curses
```

macOS와 Linux는 Python 3에 curses가 기본으로 들어 있어 추가 설치가 필요 없다.

## 실행법

```bash
python3 stack.py
```

터미널은 최소 44열 x 20행 이상이어야 하며, 너무 작으면 크래시 대신 크기를 키워달라는 안내 메시지가 뜬다.

## 게임 규칙

- 폭 W의 블록이 타워 맨 위에서 좌우로 슬라이드하며 화면 가장자리에서 튕긴다.
- 드롭하면 바로 아래 블록과의 가로 겹침만큼만 새 층으로 남고, 삐져나온 부분은 잘려 떨어진다.
- 완전히 빗나가면(겹침이 전혀 없으면) 게임오버.
- 정렬 오차가 아주 작으면 "완벽 정렬"로 인정돼 폭이 줄지 않고 오히려 시작 폭 한도 안에서 살짝 회복되며, 콤보가 올라간다.
- 점수(=쌓은 층수, 곧 타워 높이)가 오를수록 블록이 슬라이드하는 속도가 점점 빨라진다.

## 조작법

| 키 | 동작 |
|---|---|
| `SPACE` (또는 다른 아무 키) | 현재 블록 드롭 |
| `/` | 테마(색감) 선택 메뉴 열기/닫기(`Rainbow`·`Green`·`Red`·`Blue`·`Purple` 5종). 열려 있는 동안 블록 슬라이드는 일시정지된다 — `↑`/`↓`(`k`/`j`)로 이동(순환), `Enter`로 확정+닫기, `Esc` 또는 `/`로 취소(변경 없이 닫기) |
| `ESC` | 종료 |
| `r` | 게임오버 화면에서 재시작 |

화면 하단 한 줄에 점수(높이)·콤보(2 이상일 때)·FPS·조작 힌트가 항상 표시된다. 게임오버 시에는 화면 중앙에 최종 점수와 재시작 안내가 뜬다.

## 자기테스트

curses 화면을 띄우지 않고 게임 판정 로직(`StackGame`)만 검증하는 헤드리스 모드가 있다.

```bash
python3 stack.py --selftest
```

부분 겹침 드롭 시 폭이 겹친 만큼만 줄어드는지, 완전히 빗나가면 게임오버가 되는지, 완벽 정렬 시 폭이 유지·회복되고 콤보가 오르는지, 여러 번 정상적으로 스택했을 때 점수가 정확히 그 횟수만큼 오르며 예외 없이 도는지를 확인하고 마지막 줄에 `SELFTEST PASS` 또는 `SELFTEST FAIL: <이유>`를 출력한다(실패 시 종료 코드도 0이 아니다).

`python3 stack.py --help`는 화면을 띄우지 않고 사용법 요약만 출력한다.

## 의존성

Python 3 표준 라이브러리만 사용한다. 유일하게 눈에 띄는 import는 `curses`이며, pip으로 따로 설치할 패키지는 없다.

## 기여

제가 이런 분야를 접한 지 얼마 안 돼서 부족한 점이 많습니다. 고칠 점이나 알려주실 내용이 있다면 issue나 PR로 남겨주시면 너무 감사하겠습니다.

## 라이선스

MIT License. 자세한 내용은 [LICENSE](LICENSE) 파일을 참고하세요.
