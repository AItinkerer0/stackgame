# stackgame

**좌우로 움직이는 블록을 떨어뜨려 탑을 쌓는 터미널 게임.** Ketchapp의 모바일 게임 "Stack"을 터미널로 옮겼습니다.

```sh
git clone https://github.com/tinkerer0/stackgame.git
cd stackgame
python3 stack.py
```

![플레이 화면](docs/images/gameplay.gif)

SPACE로 블록을 떨어뜨립니다. 아래 블록과 겹친 만큼만 남고 삐져나온 부분은 잘려 나가며, 완전히 빗나가면 끝납니다. 거의 딱 맞추면 폭이 줄지 않고 콤보가 오릅니다. 높이 쌓을수록 블록이 빨라집니다. `/`로 색 테마 5종을 고르고, `r`로 다시 시작, ESC로 끝냅니다.

Python 3만 있으면 되고 설치할 패키지는 없습니다. Windows에서는 먼저 `pip install windows-curses`가 필요합니다. 터미널은 44열 × 20행 이상이어야 합니다.

화면 없이 판정 로직만 확인하려면 `python3 stack.py --selftest`를 실행합니다.

## Feedback

제가 이런 분야를 접한 지 얼마 안 돼서 부족한 점이 많습니다. 고칠 점이나 알려주실 내용이 있다면 issue나 PR로 남겨주시면 너무 감사하겠습니다.

I am still new to this, so there is a lot to improve. Issues and pull requests with fixes or suggestions are very welcome.

## License

[MIT](LICENSE)
