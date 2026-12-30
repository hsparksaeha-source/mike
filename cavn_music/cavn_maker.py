"""CAVN AI(https://cavn.ai/create) 자동 곡 생성 + 다운로드

md 파일 하나 = CAVN 앨범 하나 (앨범 이름 = md 파일 이름).
곡마다: 커스텀 모드 → 제목·가사·음악 스타일·제외 스타일 입력 → [지금 만들기]
        → 2곡 생성 대기 → 두 곡 다운로드 → wav 크기로 긴 곡/짧은 곡 정하기 → 긴 곡 마스터링

저장 위치: <저장 폴더>\\<md 파일 이름>\\노래\\  (캡컷 조립 프로그램이 읽는 구조)
  긴 곡   제목.mp3 / 제목.wav / 제목.lrc / 제목_구간라벨.txt / 제목_가사본문.txt / 제목.jpg
          → (마스터링을 고르면) 바로 긴 곡 마스터링 제목_mastered.wav
  짧은 곡 제목 (1).mp3 / 제목 (1).wav / 제목 (1).lrc / 제목 (1).jpg      합계 11개
  (가사 비디오, 창작 증명서는 받지 않음)

AI 마스터링 (시작할 때 앨범 전체를 할지 한 번만 물어봄, 1곡당 5크레딧)
  [더 보기 옆 AI 마스터링] → '밝고 선명한' → [AI 처리 시작] → 끝나면 다운로드
  → 제목_mastered.wav  ← 가요 캡컷 조립 프로그램이 읽는 이름
  크레딧을 아끼려고 마스터링은 항상 각 제목의 긴 곡 하나만 한다 (짧은 곡은 하지 않음).

이미 '제목.wav'와 '제목 (1).wav'가 둘 다 있는 곡은 건너뛴다 (중간에 멈춰도 다시 실행하면 이어서 함).
마스터링 파일만 빠진 곡은 곡을 새로 만들지 않고 마스터링만 한다.

사용법:
  python cavn_maker.py <md 파일> [--out F:\\음악생성] [--only 1,3,5] [--master 0|1] [--dry-run]
"""

import argparse
import json
import re
import shutil
import sys
import time
from pathlib import Path

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeout
from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from song_order import fix_song_order
from log_file import record
from md_parser import ask_md_path, ask_only, parse_only, STYLE_MAX_LEN, parse_md_file  # noqa: E402
from thumb_agent.browser import start_real_chrome  # noqa: E402

CREATE_URL = "https://cavn.ai/create"
ALBUMS_URL = "https://cavn.ai/albums"
DEFAULT_OUT = r"F:\음악생성"
PROFILE_DIR = Path.home() / "CavnFlowChromeProfile"  # 로그인 저장 (프로그램 폴더를 새로 받아도 유지)
DEBUG_PORT = 9224  # CAVN·Flow 가 같은 전용 크롬을 함께 씀 (썸네일 9222, 유튜브 자동입력 9223)

POP_STYLE_INCLUDES_GENRE = True  # 가요/팝: 음악 스타일 칸에 '장르'도 앞에 붙여 넣음
GENERATE_TIMEOUT_SEC = 30 * 60   # 곡 생성 최대 대기 (주말엔 느릴 수 있어 넉넉히)
NO_START_SEC = 10 * 60           # 이 시간 동안 목록에 새 곡이 하나도 안 나타나면 생성이 시작되지 않은 것으로 봄
DOWNLOAD_TIMEOUT_MS = 300_000
MASTER_STYLE = "밝고 선명한"     # AI 마스터링 스타일
MASTER_TIMEOUT_SEC = 20 * 60     # 마스터링 처리 최대 대기
CREDITS_PER_SONG = 5             # 곡 만들기 5크레딧/2곡, 마스터링 5크레딧/1곡
MASTER_CHOICES = {0: "안 함", 1: "함 (앨범 전체, 긴 곡만)"}
GENERATING_RE = re.compile(r"생성\s*중|대기\s*중|처리\s*중|\d+\s*%|Generating|Queued|Pending", re.I)
TIME_PAIR_RE = re.compile(r"(\d{1,2}:\d{2}(?::\d{2})?)\s*/\s*(\d{1,2}:\d{2}(?::\d{2})?)")

# (메뉴 항목, 대화창 버튼, 저장 이름 꼬리, 기본 확장자)
AUDIO_ITEMS = [
    ("MP3 오디오 다운로드", None, "", ".mp3"),
    ("WAV 오디오 다운로드", None, "", ".wav"),
    ("스크롤 가사 다운로드", "LRC", "", ".lrc"),
    ("곡 커버 다운로드", None, "", ".jpg"),
]
TEXT_LYRIC_ITEMS = [
    ("텍스트 가사 다운로드", "구간 라벨 유지", "_구간라벨", ".txt"),
    ("텍스트 가사 다운로드", "가사 본문만", "_가사본문", ".txt"),
]
LONG_ITEMS = AUDIO_ITEMS[:3] + TEXT_LYRIC_ITEMS + AUDIO_ITEMS[3:]   # mp3, wav, lrc, 텍스트 가사 2개, 커버
# 연주곡(클래식·경음악)은 가사가 없어서 스크롤 가사·텍스트 가사 메뉴가 눌리지 않음 → mp3, wav, 커버만
INSTRUMENTAL_ITEMS = [it for it in AUDIO_ITEMS if it[3] != ".lrc"]


def items_for(instrumental):
    """(긴 곡 항목, 짧은 곡 항목)"""
    return (INSTRUMENTAL_ITEMS, INSTRUMENTAL_ITEMS) if instrumental else (LONG_ITEMS, AUDIO_ITEMS)


def log(msg):
    print(time.strftime("[%H:%M:%S] ") + msg, flush=True)


def safe_filename(name):
    return re.sub(r'[\\/:*?"<>|]', "_", name).strip().rstrip(".")


def to_seconds(text):
    secs = 0
    for part in text.split(":"):
        secs = secs * 60 + int(part)
    return secs



# ---------------------------------------------------------------- 화면 도우미

class Cavn:
    def __init__(self, page, create_url=CREATE_URL, albums_url=ALBUMS_URL):
        self.page = page
        self.create_url = create_url
        self.albums_url = albums_url

    # -- 위치로 왼쪽(곡 만들기) / 오른쪽(곡 목록) 구분: [지금 만들기] 버튼 오른쪽 끝이 경계
    #    (오른쪽 곡 목록의 앨범 칸은 화면 한가운데보다 왼쪽에 있어서 화면 절반으로 나누면 안 됨)
    def _mid_x(self):
        return self.page.evaluate("""() => {
            const b = [...document.querySelectorAll('button')].find(e =>
                (e.innerText || '').includes('지금 만들기') && e.getBoundingClientRect().width > 0);
            return b ? b.getBoundingClientRect().right + 10 : window.innerWidth / 2;
        }""")

    def _visible(self, locator, side=None):
        mid = self._mid_x()
        found = []
        for el in locator.all():
            try:
                if not el.is_visible():
                    continue
                box = el.bounding_box()
            except PlaywrightError:
                continue
            if not box:
                continue
            center = box["x"] + box["width"] / 2
            if side == "left" and center >= mid or side == "right" and center < mid:
                continue
            found.append(el)
        return found

    def left_textareas(self):
        return self._visible(self.page.locator("textarea"), "left")

    def click_text(self, text, exact=True, timeout=10_000):
        self.page.get_by_text(text, exact=exact).filter(visible=True).first.click(timeout=timeout)

    # -- 시작
    def open_create(self):
        self.page.goto(self.create_url, wait_until="domcontentloaded")
        try:
            self.page.get_by_text("지금 만들기").first.wait_for(timeout=60_000)
        except PlaywrightTimeout:
            log("CAVN 곡 만들기 화면이 보이지 않습니다. 열린 크롬에서 로그인해 주세요.")
            input("로그인을 마치고 곡 만들기 화면이 보이면 Enter 를 누르세요... ")
            self.page.goto(self.create_url, wait_until="domcontentloaded")
            self.page.get_by_text("지금 만들기").first.wait_for(timeout=30_000)
        time.sleep(2)

    # -- 앨범
    def ensure_album(self, name):
        """앨범이 없으면 만든다. 실제로 만들어진 앨범 이름을 돌려준다."""
        page = self.page
        page.goto(self.albums_url, wait_until="domcontentloaded")
        page.get_by_text("앨범 만들기").first.wait_for(timeout=60_000)
        time.sleep(2)
        if self._visible(page.get_by_text(name, exact=True)):
            log(f"앨범 '{name}' 이(가) 이미 있어서 그대로 씁니다.")
            return name
        log(f"앨범 '{name}' 만들기")
        page.get_by_text("앨범 만들기").filter(visible=True).first.click()
        box = self._album_name_box()
        box.click()
        box.fill(name)
        if box.input_value().strip() != name:   # 화면이 fill 을 못 알아들으면 한 글자씩 입력
            box.fill("")
            box.press_sequentially(name, delay=20)
        actual = box.input_value().strip() or name
        if actual != name:
            log(f"  (앨범 이름 글자 수 제한 때문에 '{actual}' 로 저장됩니다)")
        time.sleep(0.8)
        # [만들기] 버튼을 여러 방법으로 눌러 본다. 창이 닫히면 만들어진 것.
        attempts = [
            lambda: page.get_by_role("button", name=re.compile(r"^\s*만들기\s*$")),
            lambda: page.get_by_text(re.compile(r"^\s*만들기\s*$")),
            lambda: page.locator("button").filter(has_text=re.compile(r"^\s*만들기\s*$")),
        ]
        for attempt in attempts + [None]:
            if attempt is None:
                box.press("Enter")
            else:
                targets = [b for b in attempt().all() if b.is_visible()]
                if not targets:
                    continue
                try:
                    targets[-1].click(timeout=3000)   # 창 안의 버튼 = 화면에서 맨 나중 것
                except PlaywrightError:
                    try:
                        targets[-1].click(force=True, timeout=3000)
                    except PlaywrightError:
                        continue
            for _ in range(8):
                time.sleep(0.5)
                if not box.is_visible():
                    time.sleep(1)
                    return actual
        raise RuntimeError("[만들기]를 눌렀지만 앨범 만들기 창이 닫히지 않았습니다.")

    def _album_name_box(self):
        """앨범 만들기 창의 '앨범 이름' 칸 (뒤쪽 화면의 검색칸 등이 잡히지 않게 이름표로 찾는다)."""
        page = self.page
        candidates = [
            page.get_by_placeholder(re.compile("앨범 이름")),
            page.get_by_label(re.compile("앨범 이름")),
            page.locator("xpath=//*[normalize-space(text())='앨범 이름']/following::input[1]"),
        ]
        deadline = time.time() + 10
        while time.time() < deadline:
            for loc in candidates:
                boxes = [b for b in loc.all() if b.is_visible()]
                if boxes:
                    return boxes[0]
            time.sleep(0.5)
        raise RuntimeError("앨범 만들기 창에서 '앨범 이름' 칸을 찾지 못했습니다.")

    def _album_triggers(self, side):
        loc = self.page.locator("button, [role=combobox], [aria-haspopup]").filter(
            has_text=re.compile(r"\(\d+\)\s*$"))
        return self._visible(loc, side)

    def select_album(self, name, side):
        triggers = self._album_triggers(side)
        if not triggers:
            raise RuntimeError(f"{'왼쪽' if side == 'left' else '오른쪽'} 앨범 선택 칸을 찾지 못했습니다.")
        trigger = triggers[-1] if side == "left" else triggers[0]
        if re.match(re.escape(name) + r"\s*\(\d+\)", trigger.inner_text().strip()):
            return
        trigger.click()
        time.sleep(1)
        option_re = re.compile(r"^\s*" + re.escape(name) + r"\s*(\(\d+\))?\s*$")
        options = self._visible(self.page.get_by_text(option_re))
        options = [o for o in options if o.evaluate("e => !e.closest('button[aria-haspopup], [role=combobox]')")] \
            or options
        if not options:
            self.page.keyboard.press("Escape")
            raise RuntimeError(f"앨범 목록에서 '{name}' 을(를) 찾지 못했습니다.")
        options[-1].click()
        time.sleep(1.5)

    # -- 입력
    # 왼쪽 입력칸은 순서가 아니라 바로 위 이름표로 찾는다 (제목 칸도 여러 줄 글상자라서 순서로 세면 밀림)
    FIELD_LABELS = [("title", "^제목"), ("lyrics", "^가사"), ("style", "^음악 스타일"),
                    ("gender", "^가수 성별"), ("model", "^모델 선택")]

    def fields(self):
        """{'title': 칸, 'lyrics': 칸, 'style': 칸} — 이름표와 다음 이름표 사이에 있는 칸. 없으면 빠짐."""
        found = self.page.evaluate("""([labels, mid]) => {
            const own = e => [...e.childNodes].filter(n => n.nodeType === 3).map(n => n.textContent).join('').trim();
            const vis = e => { const r = e.getBoundingClientRect();
                               return r.width > 0 && r.height > 0 && r.left + r.width / 2 < mid; };
            const all = [...document.querySelectorAll('body *')];
            const marks = [];
            for (const [key, re] of labels) {
                const rx = new RegExp(re);
                const el = all.find(e => vis(e) && rx.test(own(e)));
                if (el) marks.push([key, el]);
            }
            marks.sort((a, b) => (a[1].compareDocumentPosition(b[1]) & 4) ? -1 : 1);
            document.querySelectorAll('[data-cavn-field]').forEach(e => e.removeAttribute('data-cavn-field'));
            const boxes = [...document.querySelectorAll('textarea, input:not([type]), input[type=text]')].filter(vis);
            const out = [];
            marks.forEach(([key, el], i) => {
                const next = marks[i + 1] && marks[i + 1][1];
                const f = boxes.find(f => (el.compareDocumentPosition(f) & 4) &&
                                          (!next || (next.compareDocumentPosition(f) & 2)));
                if (f) { f.setAttribute('data-cavn-field', key); out.push(key); }
            });
            // 이름표가 없고 칸 안에 안내 글만 있는 새 화면 ('곡 제목을 입력하세요 (필수)', '직접 가사를 입력하세요' …)
            const hints = {title: /제목|title/i, lyrics: /가사|lyrics/i, style: /스타일|style/i};
            for (const [key, rx] of Object.entries(hints)) {
                if (out.includes(key)) continue;
                const f = boxes.find(f => !f.hasAttribute('data-cavn-field') &&
                    rx.test((f.placeholder || '') + ' ' + (f.getAttribute('aria-label') || '')) &&
                    !/검색|search|제외|exclude/i.test(f.placeholder || ''));
                if (f) { f.setAttribute('data-cavn-field', key); out.push(key); }
            }
            return out;
        }""", [self.FIELD_LABELS, self._mid_x()])
        return {key: self.page.locator(f"[data-cavn-field={key}]").first for key in found}

    def set_mode_custom(self):
        tabs = self._visible(self.page.get_by_text(re.compile(r"^\s*커스텀 모드\s*$")), "left")
        if tabs:
            tabs[0].click()
            time.sleep(1)
        if "title" not in self.fields():
            raise RuntimeError("커스텀 모드 화면(제목 칸)을 찾지 못했습니다.")

    def set_instrumental(self, on):
        """연주곡 스위치. 켜지면 가사 칸이 사라지므로 가사 칸이 있는지로 상태를 확인한다."""
        def is_on():
            return "lyrics" not in self.fields()
        if is_on() == on:
            return
        label = self._visible(self.page.get_by_text("연주곡", exact=True), "left")
        if not label:
            raise RuntimeError("'연주곡' 스위치를 찾지 못했습니다.")
        switch = label[0].evaluate_handle("""el => {
            let p = el;
            for (let i = 0; i < 4 && p; i++, p = p.parentElement) {
                const sw = p.querySelector('[role=switch], input[type=checkbox], button');
                if (sw) return sw;
            }
            return el;
        }""").as_element()
        try:
            switch.click()
        except PlaywrightError:
            label[0].click()
        time.sleep(1)
        if is_on() != on:
            label[0].click()
            time.sleep(1)
        if is_on() != on:
            raise RuntimeError("연주곡 스위치를 바꾸지 못했습니다.")

    def set_gender(self, gender):
        """가수 성별: 랜덤 / 남성 / 여성 (칸이 없으면 건너뜀)."""
        buttons = self._visible(self.page.get_by_role("button", name=re.compile(rf"(^|\s){gender}\s*$")), "left")
        if buttons:
            buttons[0].click()
            time.sleep(0.5)
        else:
            log(f"  (가수 성별 '{gender}' 버튼을 찾지 못해 건너뜁니다)")

    def fill_form(self, track, title, style_text, lyrics_text):
        self.set_mode_custom()
        self.set_instrumental(track.classical)

        f = self.fields()
        for key, name in (("title", "제목"), ("style", "음악 스타일")) + ((("lyrics", "가사"),) if not track.classical else ()):
            if key not in f:
                raise RuntimeError(f"'{name}' 칸을 찾지 못했습니다.")
        f["title"].fill(title)
        if not track.classical:
            f["lyrics"].fill(lyrics_text)
        f["style"].fill(style_text)
        for key, want in (("title", title), ("lyrics", lyrics_text), ("style", style_text)):
            if key in f and (key != "lyrics" or not track.classical):
                if f[key].input_value().strip() != want.strip():
                    raise RuntimeError(f"'{key}' 칸에 글이 제대로 들어가지 않았습니다 (글자 수 제한?).")
        known = [f[k] for k in ("title", "lyrics", "style") if k in f]

        self.set_gender(track.gender())
        if track.exclude:
            self.fill_exclude(track.exclude, known)

    def fill_exclude(self, text, known):
        """고급 설정 안의 제외 스타일 칸 (못 찾으면 건너뜀)."""
        page = self.page
        field = self._find_exclude_field(known)  # 고급 설정이 이미 열려 있으면 바로 찾음
        if not field:
            labels = self._visible(page.get_by_text("고급 설정", exact=True), "left")
            if labels:
                labels[0].click()
                time.sleep(1)
                field = self._find_exclude_field(known)
        if field:
            field.fill(text)
        else:
            log("  (고급 설정에서 '제외 스타일' 칸을 찾지 못해 건너뜁니다)")

    def _find_exclude_field(self, known):
        """왼쪽 칸들 중 이름표(placeholder·바로 위 글씨)에 '제외/Exclude'가 있는 칸.
        이미 채운 제목·가사·스타일 칸(known)은 빼고 찾는다."""
        fields = self._visible(self.page.locator("textarea, input[type=text], input:not([type])"), "left")
        for el in fields:
            if any(el.evaluate("(a, b) => a === b", k.element_handle()) for k in known):
                continue
            hint = el.evaluate("""el => {
                const parts = [el.placeholder, el.getAttribute('aria-label'), el.name, el.id];
                let p = el.parentElement;
                for (let i = 0; i < 3 && p; i++, p = p.parentElement) {
                    const t = (p.innerText || '').trim();
                    if (t) { if (t.length < 80) parts.push(t); break; }
                }
                return parts.filter(Boolean).join(' ');
            }""")
            if re.search(r"제외|exclude|negative|네거티브", hint or "", re.I):
                return el
        return None

    def click_create(self):
        btn = self._visible(self.page.get_by_role("button", name=re.compile("지금 만들기")), "left")
        if not btn:
            raise RuntimeError("[지금 만들기] 버튼을 찾지 못했습니다.")
        btn[0].click()

    # -- 곡 목록
    def search(self, title):
        """오른쪽 목록 위 '곡 검색' 칸에 제목을 넣는다.
        곡이 많은 앨범은 목록에 일부만 보여서, 검색하지 않으면 이미 만든 곡이나 새로 만든 곡을 못 찾는다
        (못 찾으면 새로 또 만들어서 크레딧이 두 번 듦)."""
        boxes = self._visible(self.page.locator("input[placeholder*='검색'], input[type=search]"), "right")
        if not boxes:
            return False
        box = boxes[0]
        try:
            box.fill("")
            box.fill(title)
            box.press("Enter")
        except PlaywrightError:
            return False
        time.sleep(2)
        self.wait_list_loaded(wait=10)
        return True

    def clear_search(self):
        """끝나면 검색칸을 비워서 CAVN 목록에 앨범의 모든 곡이 다시 보이게 한다."""
        boxes = self._visible(self.page.locator("input[placeholder*='검색'], input[type=search]"), "right")
        try:
            if boxes and boxes[0].input_value():
                boxes[0].fill("")
                boxes[0].press("Enter")
        except PlaywrightError:
            pass

    def song_rows(self, title):
        """오른쪽 목록에서 이 제목의 곡 줄들 (위에서부터).
        화면에 보이는 [더 보기]에서 출발해 제목이 들어 있는 가장 가까운 상자 = 곡 한 줄.
        (곡마다 안 보이는 '더 보기'가 하나 더 숨어 있고, 아래 재생바에도 제목이 있어서 둘 다 빼야 함)"""
        count = self.page.evaluate("""([title, mid]) => {
            const norm = t => (t || '').replace(/\\s+/g, ' ').trim();
            const own = e => norm([...e.childNodes].filter(n => n.nodeType === 3).map(n => n.textContent).join(''));
            const shown = e => { const r = e.getBoundingClientRect();
                                 return r.width > 0 && r.height > 0 && getComputedStyle(e).visibility !== 'hidden'; };
            document.querySelectorAll('[data-cavn-row]').forEach(e => e.removeAttribute('data-cavn-row'));
            const rows = new Set();
            for (const more of document.querySelectorAll('body *')) {
                if (own(more) !== '더 보기' || !shown(more)) continue;
                let p = more.parentElement;
                while (p && ![...p.querySelectorAll('*')].some(e => own(e) === norm(title))) p = p.parentElement;
                if (!p) continue;
                const r = p.getBoundingClientRect();
                if (r.height < 400 && r.left + r.width / 2 >= mid) rows.add(p);
            }
            const list = [...rows].sort((a, b) => a.getBoundingClientRect().top - b.getBoundingClientRect().top);
            list.forEach((e, i) => e.setAttribute('data-cavn-row', String(i)));
            return list.length;
        }""", [title, self._mid_x()])
        return [self.page.locator(f"[data-cavn-row='{i}']").first for i in range(count)]

    def wait_list_loaded(self, wait=20):
        """오른쪽 곡 목록이 다 불러와질 때까지 기다린다 (보이는 [더 보기] 개수가 3초 동안 그대로면 끝).
        앨범을 고른 직후엔 목록이 비어 보여서, 바로 세면 이미 있는 곡을 못 보고 새로 만들게 된다."""
        count_js = """mid => [...document.querySelectorAll('body *')].filter(e => {
            const own = [...e.childNodes].filter(n => n.nodeType === 3).map(n => n.textContent).join('').trim();
            const r = e.getBoundingClientRect();
            return own === '더 보기' && r.width > 0 && r.height > 0 && r.left >= mid;
        }).length"""
        mid = self._mid_x()
        deadline = time.time() + wait
        last, since = -1, time.time()
        while time.time() < deadline:
            n = self.page.evaluate(count_js, mid)
            if n != last:
                last, since = n, time.time()
            elif n > 0 and time.time() - since >= 3:
                return n
            time.sleep(0.5)
        return max(last, 0)

    def row_ready(self, row):
        try:
            text = row.inner_text()
        except PlaywrightError:
            return False
        return not GENERATING_RE.search(text)

    def wait_new_rows(self, title, before):
        start = time.time()
        deadline = start + GENERATE_TIMEOUT_SEC
        last_note = 0
        shot_taken = False
        last_search = time.time()
        while time.time() < deadline:
            if time.time() - last_search > 60:   # 목록이 저절로 안 바뀔 수 있어서 1분마다 다시 검색
                self.search(title)
                last_search = time.time()
            rows = self.song_rows(title)
            if len(rows) >= before + 2 and all(self.row_ready(r) for r in rows[:2]):
                time.sleep(5)
                return self.song_rows(title)[:2]
            if not shot_taken and time.time() - start > 30:
                self.save_screen(title, "지금만들기_30초후")   # 무슨 일이 있었는지 나중에 볼 수 있게
                shot_taken = True
            if len(rows) <= before and time.time() - start > NO_START_SEC:
                path = self.save_screen(title, "생성안됨")
                notes = self.screen_messages()
                raise RuntimeError(f"{NO_START_SEC // 60}분 동안 목록에 새 곡이 나타나지 않았습니다 (CAVN 이 곡을 만들지 않은 것 같음)."
                                   + (f" 화면 안내: {notes}" if notes else "") + (f" 화면 저장: {path}" if path else ""))
            if time.time() - last_note > 60:
                log(f"  생성 기다리는 중... (목록에 같은 제목 {len(rows)}개)")
                last_note = time.time()
            time.sleep(5)
        path = self.save_screen(title, "시간초과")
        raise RuntimeError("곡 생성이 제한 시간 안에 끝나지 않았습니다." + (f" 화면 저장: {path}" if path else ""))

    def save_screen(self, title, what):
        """지금 CAVN 화면을 노래\\_확인화면\\ 에 저장 (밤새 돌릴 때 무슨 일이 있었는지 보려고)."""
        if not getattr(self, "shot_dir", None):
            return None
        try:
            self.shot_dir.mkdir(parents=True, exist_ok=True)
            path = self.shot_dir / f"{time.strftime('%m%d_%H%M%S')}_{safe_filename(title)}_{what}.png"
            self.page.screenshot(path=str(path))
            return path
        except (PlaywrightError, OSError):
            return None

    def screen_messages(self):
        """화면에 떠 있는 알림·오류 글 (있으면)."""
        try:
            return self.page.evaluate("""() => {
                const out = new Set();
                for (const e of document.querySelectorAll('[role=alert],[role=status],[class*=toast],[class*=Toast],[class*=error],[class*=Error]')) {
                    const t = (e.innerText || '').replace(/\\s+/g, ' ').trim();
                    const r = e.getBoundingClientRect();
                    if (t && t.length < 200 && r.width > 0 && r.height > 0) out.add(t);
                }
                return [...out].slice(0, 5).join(' / ');
            }""")
        except PlaywrightError:
            return ""

    # -- 곡 길이 (앨범 자켓을 눌러 재생 → 재생바 시간)
    def _player_total(self):
        text = self.page.evaluate("""() => {
            const els = [...document.querySelectorAll('body *')].filter(e =>
                e.children.length < 4 && /\\d:\\d\\d\\s*\\/\\s*\\d/.test(e.innerText || ''));
            els.sort((a, b) => b.getBoundingClientRect().top - a.getBoundingClientRect().top);
            return els.length ? els[0].innerText : '';
        }""")
        m = TIME_PAIR_RE.search(text or "")
        return to_seconds(m.group(2)) if m else None

    def _audio_duration(self):
        return self.page.evaluate("""() => {
            const a = [...document.querySelectorAll('audio, video')].find(x => !x.paused);
            return a && isFinite(a.duration) && a.duration > 0 ? a.duration : null;
        }""")

    def _click_jacket(self, jacket):
        """앨범 자켓 누르기. 자켓 위에 재생 버튼(▶) 막이 덮여 있어서 그 자리를 그대로 누른다."""
        jacket.scroll_into_view_if_needed()
        box = jacket.bounding_box()
        x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        self.page.mouse.move(x, y)   # 마우스를 올리면 ▶ 가 나타남 (hover() 는 막 때문에 기다리기만 해서 안 씀)
        time.sleep(0.3)
        self.page.mouse.click(x, y)

    def _pause(self, jacket):
        paused = self.page.evaluate("""() => {
            let n = 0;
            document.querySelectorAll('audio, video').forEach(a => { if (!a.paused) { a.pause(); n++; } });
            return n;
        }""")
        if not paused:
            try:
                self._click_jacket(jacket)
            except PlaywrightError:
                pass

    def song_length(self, row):
        jacket = row.locator("img").first
        before = self._player_total()
        self._click_jacket(jacket)
        length = None
        for _ in range(60):   # 곡이 늦게 불러와져도 30초까지 기다림
            time.sleep(0.5)
            dur = self._audio_duration()
            total = self._player_total()
            if dur:
                length = round(dur)
                break
            if total and total != before:
                length = total
                break
        if length is None:
            length = self._player_total() or None
        self._pause(jacket)
        time.sleep(0.5)
        return length

    # -- 다운로드
    def _open_menu(self, row):
        more = row.get_by_text("더 보기").filter(visible=True).first
        more.scroll_into_view_if_needed()
        more.click()
        time.sleep(0.8)

    def _menu_item(self, item):
        """더 보기 메뉴의 항목. 2026년 12월부터 mp3·wav 등은 메뉴 왼쪽 아래 [다운로드 및 내보내기] 를
        눌러야 보이므로, 항목이 안 보이면 그것을 먼저 누른다."""
        page = self.page
        loc = page.get_by_text(item, exact=True).filter(visible=True)
        if loc.count():
            return loc.last
        export = page.get_by_text(re.compile(r"^\s*다운로드\s*및\s*내보내기\s*$")).filter(visible=True)
        if export.count():
            export.last.click()
            time.sleep(0.8)
        loc = page.get_by_text(item, exact=True).filter(visible=True)
        loc.last.wait_for(timeout=5_000)
        return loc.last

    def download(self, row, item, choice, dest_base, default_ext):
        """더 보기 → 메뉴 항목 (→ 대화창 버튼) 을 눌러 받은 파일을 dest_base + 확장자로 저장."""
        for attempt in (1, 2):
            try:
                self._open_menu(row)
                dl = self._await_download(lambda: self._menu_item(item).click(), choice)
                ext = Path(dl.suggested_filename).suffix or default_ext
                dest = Path(str(dest_base) + ext.lower())
                dl.save_as(dest)
                self._close_overlays()
                return dest
            except (PlaywrightTimeout, PlaywrightError, RuntimeError) as e:
                self._close_overlays()
                if attempt == 2:
                    log(f"    !! '{item}{' - ' + choice if choice else ''}' 받기 실패: {str(e).splitlines()[0]}")
                    if item == "곡 커버 다운로드":
                        return self._save_cover_image(row, dest_base)
                    return None
                time.sleep(3)

    def _await_download(self, trigger, choice=None):
        """trigger() 로 다운로드를 시작하고 받은 파일(download)을 돌려준다.
        - 고르는 창(LRC, 구간 라벨 유지 …)이 뜨면 choice 버튼을 누른다.
        - WAV·마스터링처럼 파일을 준비한 뒤 [파일 다운로드] 버튼이 있는 창이 뜨면 그 버튼을 누른다.
        - 저장 폴더를 묻는 윈도우 창이 뜨지 않도록, 사이트가 '저장 위치 고르기' 기능을 못 쓰게 막는다
          (그러면 보통 다운로드로 받아지고, 프로그램이 정해진 폴더에 저장한다)."""
        page = self.page
        got = []

        def on_download(dl):
            got.append(dl)
        page.on("download", on_download)
        try:
            page.evaluate("""() => { for (const o of [window, Window.prototype]) {
                try { delete o.showSaveFilePicker; } catch (e) {} } }""")
            trigger()
            if choice:
                self._click_dialog_choice(choice)
            deadline = time.time() + DOWNLOAD_TIMEOUT_MS / 1000
            last_click = 0
            while not got and time.time() < deadline:
                if time.time() - last_click > 15:
                    ready = [b for b in page.get_by_role("button", name=re.compile("파일 다운로드")).all()
                             if b.is_visible() and b.is_enabled()]
                    if ready:
                        ready[-1].click()
                        last_click = time.time()
                time.sleep(1)
            if not got:
                raise RuntimeError("다운로드가 시작되지 않았습니다.")
            return got[0]
        finally:
            page.remove_listener("download", on_download)

    def _click_dialog_choice(self, choice):
        """메뉴 항목을 누른 뒤 고르는 창이 뜨면 해당 버튼을 누른다 (안 뜨면 그냥 넘어감)."""
        btn = self.page.get_by_role("button", name=re.compile(re.escape(choice), re.I))
        try:
            btn.filter(visible=True).first.click(timeout=4_000)
        except PlaywrightTimeout:
            pass

    def _close_overlays(self):
        """열린 메뉴·다운로드 창 닫기. 창이 남아 있으면 화면 전체를 막아서 다음 메뉴를 못 누르게 된다."""
        page = self.page
        for _ in range(2):
            try:
                page.keyboard.press("Escape")
            except PlaywrightError:
                pass
            time.sleep(0.3)
        for _ in range(4):
            left = page.evaluate("""() => {
                const shown = e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
                const dialogs = [...document.querySelectorAll('[role=dialog], [role=alertdialog], [aria-modal=true]')]
                    .filter(shown);
                // role 이 없는 창: [파일 다운로드] 버튼이 들어 있는 상자
                for (const b of document.querySelectorAll('button')) {
                    if (/파일 다운로드/.test(b.innerText || '') && shown(b)) {
                        let d = b;
                        for (let i = 0; i < 6 && d.parentElement; i++) d = d.parentElement;
                        dialogs.push(d);
                    }
                }
                for (const d of dialogs) {
                    const btns = [...d.querySelectorAll('button, [role=button]')].filter(shown);
                    const close = btns.find(x => /닫기|close/i.test(x.getAttribute('aria-label') || '') ||
                                                 /^\\s*[×✕]\\s*$/.test(x.innerText || ''))
                               || btns.find(x => !(x.innerText || '').trim() && x.querySelector('svg'));
                    if (close) { close.click(); return 'closed'; }
                }
                // 창은 안 보이는데 화면이 막혀 있으면(닫히다 멈춘 창) 다시 누를 수 있게 풀어 준다
                if (getComputedStyle(document.body).pointerEvents === 'none') {
                    document.body.style.pointerEvents = 'auto';
                    return 'unblocked';
                }
                return dialogs.length ? 'stuck' : 'clear';
            }""")
            if left == "clear":
                return
            if left == "stuck":
                page.mouse.click(5, 5)   # 창 바깥을 눌러 닫기
            time.sleep(0.6)

    def _save_cover_image(self, row, dest_base):
        src = row.locator("img").first.get_attribute("src")
        if not src or src.startswith("data:"):
            return None
        resp = self.page.request.get(src)
        if not resp.ok:
            return None
        ext = Path(src.split("?")[0]).suffix or ".jpg"
        dest = Path(str(dest_base) + ext.lower())
        dest.write_bytes(resp.body())
        return dest

    # -- AI 마스터링
    def master(self, row, dest_base):
        """곡 줄의 [AI 마스터링] → 스타일 선택 → [AI 처리 시작] → 끝나면 받아서 dest_base + 확장자로 저장."""
        page = self.page
        buttons = self._visible(row.get_by_text("AI 마스터링", exact=True))
        if buttons:
            buttons[0].click()
        else:
            self._open_menu(row)
            page.get_by_text("AI 마스터링", exact=True).filter(visible=True).last.click()
        page.get_by_text("AI 마스터링 스타일 선택").first.wait_for(timeout=60_000)
        time.sleep(2)
        page.get_by_text(MASTER_STYLE, exact=True).filter(visible=True).first.click()
        time.sleep(0.5)
        page.get_by_role("button", name=re.compile("AI 처리 시작")).filter(visible=True).first.click()
        log(f"    '{MASTER_STYLE}' 마스터링 처리 기다리는 중...")

        download_btn = page.get_by_role("button", name=re.compile("다운로드")).or_(
            page.get_by_role("link", name=re.compile("다운로드"))).filter(visible=True)
        deadline = time.time() + MASTER_TIMEOUT_SEC
        while time.time() < deadline:
            if download_btn.count() and download_btn.first.is_enabled():
                break
            time.sleep(3)
        else:
            raise RuntimeError("마스터링이 제한 시간 안에 끝나지 않았습니다.")
        time.sleep(1)
        # 형식을 고르는 창이 뜨면 WAV, [파일 다운로드] 창이 뜨면 그 버튼
        dl = self._await_download(lambda: download_btn.first.click(), "WAV")
        self._close_overlays()
        ext = (Path(dl.suggested_filename).suffix or ".wav").lower()
        dest = Path(str(dest_base) + ext)
        dl.save_as(dest)
        if ext != ".wav":
            log(f"    !! 마스터링 파일이 wav가 아니라 {ext} 로 받아졌습니다.")
        log(f"    받음: {dest.name}")
        return dest


# ---------------------------------------------------------------- 곡 하나 처리

def download_song(cavn, row, base, items):
    saved = []
    for item, choice, tail, ext in items:
        path = cavn.download(row, item, choice, Path(str(base) + tail), ext)
        if path:
            saved.append(path.name)
            log(f"    받음: {path.name}")
    return saved


def make_track(cavn, track, out_dir, album_name, master=0, pop_include_genre=POP_STYLE_INCLUDES_GENRE):
    title = track.title
    fname = safe_filename(title)
    long_base = out_dir / fname
    short_base = out_dir / f"{fname} (1)"

    long_items, short_items = items_for(track.classical)
    if status(out_dir, title, master, track.classical) == "need_extra":
        # 곡(wav 2개)은 이미 받았고 텍스트 가사나 마스터링만 빠짐 → 새로 만들지 않고 빠진 것만
        log("  곡은 이미 받았으니 빠진 파일(텍스트 가사·마스터링)만 받습니다.")
        cavn.wait_list_loaded()
        cavn.search(title)
        rows = cavn.song_rows(title)[:2]
        if len(rows) < 2:
            raise RuntimeError("곡 목록에서 이 제목의 곡 2개를 찾지 못했습니다.")
        long_i = load_long_i(out_dir, title)
        if long_i is None:   # 기록이 없으면 재생바 길이로
            lengths = [cavn.song_length(r) for r in rows]
            long_i = 0 if (lengths[0] or 0) >= (lengths[1] or 0) else 1
        for i, base, items in ((long_i, long_base, long_items), (1 - long_i, short_base, short_items)):
            if lrc_ok(long_base, short_base):   # LRC 는 둘 중 하나만 있으면 됨
                items = [it for it in items if it[3] != ".lrc"]
            missing = [it for it in items if not has_file(base, it)]
            if missing:
                download_song(cavn, rows[i], base, missing)
        if master:
            master_songs(cavn, title, long_i, long_base, short_base, album_name, master)
        return

    style = track.style_box(pop_include_genre)
    if len(style) > STYLE_MAX_LEN:
        raise RuntimeError(f"음악 스타일이 {len(style)}자라 {STYLE_MAX_LEN}자를 넘습니다. md 파일을 줄여 주세요.")

    cavn.wait_list_loaded()
    cavn.search(title)
    existing = cavn.song_rows(title)
    if len(existing) >= 2 and all(cavn.row_ready(r) for r in existing[:2]):
        # 지난번에 만들어 놓고 못 받은 곡 → 크레딧을 다시 쓰지 않도록 새로 만들지 않고 그 2곡을 받는다
        log("  앨범에 이 제목의 곡이 이미 2개 있어서, 새로 만들지 않고 그 곡을 받습니다.")
        rows = existing[:2]
    else:
        cavn.fill_form(track, title, style, track.lyrics_box())
        cavn.click_create()
        log("  [지금 만들기] 누름. 2곡 생성 기다리는 중...")
        rows = cavn.wait_new_rows(title, len(existing))

    # 긴 곡/짧은 곡은 wav 파일 크기로 정한다 (두 곡 모두 같은 형식이라 큰 파일 = 긴 곡).
    # 재생바로 길이를 읽는 것보다 정확하고, 곡을 재생하지 않아도 된다.
    tmp = out_dir / ".받는중"
    tmp.mkdir(exist_ok=True)
    for i, row in enumerate(rows):
        log(f"  {i + 1}번째 곡 받기")
        download_song(cavn, row, tmp / f"{fname}__{i}", short_items)
    sizes = [_size(tmp / f"{fname}__{i}.wav") for i in range(2)]
    if not all(sizes):
        log("  !! wav 를 다 받지 못해 긴 곡을 정할 수 없습니다. 받은 파일은 .받는중 폴더에 있습니다.")
        raise RuntimeError("wav 다운로드 실패")
    long_i = 0 if sizes[0] >= sizes[1] else 1
    log(f"  wav 크기: {sizes[0] // 1024:,}KB / {sizes[1] // 1024:,}KB → {long_i + 1}번째 곡이 긴 곡")
    for i, base in ((long_i, long_base), (1 - long_i, short_base)):
        for f in sorted(tmp.glob(f"{glob_escape(fname)}__{i}.*")):
            shutil.move(str(f), str(base) + f.suffix)
    shutil.rmtree(tmp, ignore_errors=True)
    save_long_i(out_dir, title, long_i)
    if not track.classical:   # 연주곡은 가사가 없음
        log("  긴 곡 텍스트 가사 받기")
        download_song(cavn, rows[long_i], long_base, TEXT_LYRIC_ITEMS)

    if master:
        master_songs(cavn, title, long_i, long_base, short_base, album_name, master)


def fetch_missing_lrc(cavn, track, out_dir):
    """긴 곡·짧은 곡 중 빠진 스크롤 가사(LRC)만 받는다."""
    title = track.title
    fname = safe_filename(title)
    long_base, short_base = out_dir / fname, out_dir / f"{fname} (1)"
    cavn.wait_list_loaded()
    cavn.search(title)
    rows = cavn.song_rows(title)[:2]
    if len(rows) < 2:
        raise RuntimeError("곡 목록에서 이 제목의 곡 2개를 찾지 못했습니다.")
    long_i = load_long_i(out_dir, title)
    if long_i is None:
        return
    lrc = [it for it in AUDIO_ITEMS if it[3] == ".lrc"]
    for i, base in ((long_i, long_base), (1 - long_i, short_base)):
        if not Path(str(base) + ".lrc").exists():
            download_song(cavn, rows[i], base, lrc)


def master_songs(cavn, title, long_i, long_base, short_base, album_name, master):
    """긴 곡 하나만 마스터링 (크레딧 절약). 마스터링 화면으로 갔다가 곡 만들기 화면으로 돌아온다."""
    for i, base, name in [(long_i, long_base, "긴 곡")]:
        if Path(str(base) + "_mastered.wav").exists():
            continue
        log(f"  {name} AI 마스터링")
        cavn.search(title)
        rows = cavn.song_rows(title)[:2]  # 화면을 다녀오면 다시 찾아야 함 (순서는 그대로)
        try:
            cavn.master(rows[i], Path(str(base) + "_mastered"))
        finally:
            cavn.open_create()
            cavn.select_album(album_name, "right")


def glob_escape(name):
    return re.sub(r"([\[\]*?])", r"[\1]", name)


def _size(path):
    return path.stat().st_size if path.exists() else 0


def status(out_dir, title, master=0, instrumental=False):
    """'todo' = 곡을 만들어야 함, 'need_extra' = 곡은 받았고 텍스트 가사·마스터링이 빠짐, 'done' = 끝."""
    fname = safe_filename(title)
    if not ((out_dir / f"{fname}.wav").exists() and (out_dir / f"{fname} (1).wav").exists()):
        return "todo"
    if master and not (out_dir / f"{fname}_mastered.wav").exists():
        return "need_extra"
    long_base, short_base = out_dir / fname, out_dir / f"{fname} (1)"
    long_items, short_items = items_for(instrumental)
    # 스크롤 가사(LRC)는 긴 곡·짧은 곡 중 하나만 있어도 됨 (번역기 이중 자막용)
    if lrc_ok(long_base, short_base):
        long_items = [it for it in long_items if it[3] != ".lrc"]
        short_items = [it for it in short_items if it[3] != ".lrc"]
    if not all(has_file(long_base, it) for it in long_items) or \
            not all(has_file(short_base, it) for it in short_items):
        return "need_extra"
    return "done"


IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp")


def lrc_ok(long_base, short_base):
    return any(Path(str(b) + ".lrc").exists() for b in (long_base, short_base))


def has_file(base, item):
    """받을 항목(item)의 파일이 이미 있는지. 곡 커버는 jpg/png 등 아무 이미지 확장자나."""
    _, _, tail, ext = item
    exts = IMAGE_EXTS if ext in IMAGE_EXTS else (ext,)
    return any(Path(str(base) + tail + e).exists() for e in exts)


STATE_FILE = ".긴곡기록.json"   # 제목마다 목록에서 몇 번째 줄이 긴 곡이었는지 (빠진 파일을 이어 받을 때 씀)


def load_long_i(out_dir, title):
    try:
        return json.loads((out_dir / STATE_FILE).read_text(encoding="utf-8")).get(title)
    except (OSError, ValueError):
        return None


def save_long_i(out_dir, title, long_i):
    path = out_dir / STATE_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    data[title] = long_i
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def ask_master(album, count):
    """앨범 전체를 마스터링할지 처음에 한 번만 묻는다."""
    print("================================================")
    print(f"  앨범 「{album}」 ({count}곡)")
    print(f"  이 앨범 전체를 AI 마스터링('{MASTER_STYLE}') 할까요?")
    print(f"  (긴 곡 하나만, 1곡당 {CREDITS_PER_SONG}크레딧 → 제목_mastered.wav)")
    print("================================================")
    while True:
        answer = input("마스터링 (y/n): ").strip().lower()
        if answer in ("y", "yes", "ㅛ", "예", "네"):
            return 1
        if answer in ("n", "no", "ㅜ", "아니요", "아니오"):
            return 0


# ---------------------------------------------------------------- 실행

def connect(pw):
    cdp = start_real_chrome(PROFILE_DIR, DEBUG_PORT)
    if not cdp:
        raise SystemExit("크롬을 찾지 못했습니다. 크롬을 설치해 주세요.")
    browser = pw.chromium.connect_over_cdp(cdp)
    context = browser.contexts[0] if browser.contexts else browser.new_context()
    # CAVN·Flow 가 같은 크롬을 쓰므로 이 사이트 탭을 찾아 쓰고, 없으면 새 탭
    page = next((p for p in context.pages if "cavn.ai" in p.url), None) or context.new_page()
    page.bring_to_front()
    return page


def run(md_path, out_root, only=None, dry_run=False, page=None,
        create_url=CREATE_URL, albums_url=ALBUMS_URL, confirm=True, master=None, ask_album=True):
    md_path = Path(md_path)
    album = md_path.stem
    tracks = parse_md_file(md_path)
    if only:
        tracks = [t for t in tracks if t.number in only]
    if not tracks:
        raise SystemExit("md 파일에서 곡을 찾지 못했습니다.")

    out_dir = Path(out_root) / safe_filename(album) / "노래"
    kind = "연주곡(클래식·경음악)" if tracks[0].classical else "가요/팝"
    if master is None:
        master = 0 if dry_run else ask_master(album, len(tracks))
    print(f"\nmd 파일 : {md_path.name}\n앨범    : {album}\n종류    : {kind}\n저장 폴더: {out_dir}")
    print(f"AI 마스터링: {MASTER_CHOICES[master]}\n")
    todo = []
    marks = {"done": "완료(건너뜀)", "need_extra": "빠진 파일만 받음 (곡은 새로 만들지 않음)"}
    for t in tracks:
        style_len = len(t.style_box(POP_STYLE_INCLUDES_GENRE))
        state = status(out_dir, t.title, master, t.classical)
        mark = marks.get(state) or ("!! 스타일 1000자 초과" if style_len > STYLE_MAX_LEN else "")
        print(f"  {t.number:>2}. {t.title}  (스타일 {style_len}자) {mark}")
        for w in t.warnings:
            print(f"      !! {w}")
        if state != "done":
            todo.append((t, state))
    new = sum(1 for _, state in todo if state == "todo")
    credits = new * CREDITS_PER_SONG + len(todo) * master * CREDITS_PER_SONG
    print(f"\n만들 곡 {new}개 (곡마다 2곡 생성), 마스터링 {len(todo) * master}곡 → 약 {credits}크레딧")
    if dry_run:
        return
    if not todo:
        fix_song_order(out_dir, tracks)   # 받을 곡이 없어도 날짜 순서는 맞춰 둔다
        return
    if confirm and input("시작할까요? (y/n): ").strip().lower() not in ("y", "yes", "ㅛ"):
        return
    out_dir.mkdir(parents=True, exist_ok=True)

    def work(page):
        cavn = Cavn(page, create_url, albums_url)
        cavn.shot_dir = out_dir / "_확인화면"   # 생성이 안 될 때 CAVN 화면을 저장하는 곳
        try:
            album_name = cavn.ensure_album(album)
        except Exception as e:  # 자동으로 못 만들면 사람이 만들고 이어서 진행
            log(f"!! 앨범을 자동으로 만들지 못했습니다: {str(e).splitlines()[0]}")
            if not ask_album:   # 일괄 작업(사람이 없을 수 있음): 멈춰 기다리지 않고 이 단계를 실패로
                raise RuntimeError(f"앨범 '{album}' 을 만들지 못했습니다. CAVN 에서 직접 만든 뒤 다시 실행해 주세요.")
            print(f"크롬에서 앨범 '{album}' 을(를) 직접 만들어 주세요.")
            input("다 만들었으면 Enter 를 누르세요... ")
            album_name = album
        cavn.open_create()
        cavn.select_album(album_name, "left")
        cavn.select_album(album_name, "right")
        failed = []
        for i, (t, _) in enumerate(todo, 1):
            log(f"[{i}/{len(todo)}] {t.number}. {t.title}")
            try:
                cavn.select_album(album_name, "left")
                make_track(cavn, t, out_dir, album_name, master)
            except Exception as e:  # 한 곡이 실패해도 다음 곡은 계속
                log(f"  !! 실패: {e}")
                failed.append(t)
                cavn.page.goto("about:blank")  # 마스터링 화면 등에 남아 있을 수 있으니 처음부터
                cavn.open_create()
                cavn.select_album(album_name, "right")
        # 스크롤 가사(LRC)는 곡을 막 만든 직후엔 메뉴가 안 눌릴 때가 있다 → 앨범을 다 돈 뒤 빠진 것만 한 번 더
        def lrc_missing(t):
            f = safe_filename(t.title)
            return (out_dir / f"{f}.wav").exists() and not all(
                (out_dir / f"{f}{tail}.lrc").exists() for tail in ("", " (1)"))
        # 빠진 파일이 있거나, LRC 가 하나라도 빠진 곡 (LRC 는 가능하면 둘 다 받는다)
        retry = [t for t, _ in todo if t not in failed and not t.classical
                 and (status(out_dir, t.title, master, t.classical) == "need_extra" or lrc_missing(t))]
        if retry:
            print()
            log(f"빠진 파일(스크롤 가사 등)을 한 번 더 받아 봅니다: {len(retry)}곡")
            for t in retry:
                log(f"  {t.number}. {t.title}")
                try:
                    cavn.open_create()
                    cavn.select_album(album_name, "right")
                    if status(out_dir, t.title, master, t.classical) == "need_extra":
                        make_track(cavn, t, out_dir, album_name, master)
                    if lrc_missing(t):
                        fetch_missing_lrc(cavn, t, out_dir)
                except Exception as e:
                    log(f"  !! 다시 받기 실패: {e}")
        for t, _ in todo:   # 번역기 이중 자막에 LRC 가 하나는 있어야 함
            fname = safe_filename(t.title)
            if not t.classical and (out_dir / f"{fname}.wav").exists() and not any(
                    (out_dir / f"{fname}{tail}.lrc").exists() for tail in ("", " (1)")):
                log(f"  !! {t.number}. {t.title}: 스크롤 가사(LRC)가 하나도 없습니다. 다시 실행하거나 CAVN 에서 직접 받아 주세요.")
        print()
        # 캡컷 조립 프로그램은 노래 파일을 날짜순으로 줄 세우므로, 나중에 받은 곡이 뒤로 가지 않게
        fix_song_order(out_dir, tracks)
        cavn.clear_search()
        log(f"끝. 성공 {len(todo) - len(failed)}곡, 실패 {len(failed)}곡")
        for t in failed:
            print(f"  실패: {t.number}. {t.title}  (다시 실행하면 이 곡부터 이어서 합니다)")
        print(f"저장 폴더: {out_dir}")

    with record(out_dir.parent / "노래작업기록.txt"):   # 실행 기록을 앨범 폴더에도 남김
        if page is not None:
            return work(page)
        with sync_playwright() as pw:
            work(connect(pw))


def main():
    ap = argparse.ArgumentParser(description="CAVN AI 자동 곡 생성 + 다운로드")
    ap.add_argument("md", nargs="?", help="Claude가 만든 음악 md 파일 (없으면 실행할 때 물어봄)")
    ap.add_argument("--out", default=DEFAULT_OUT, help=f"저장 폴더 (기본 {DEFAULT_OUT})")
    ap.add_argument("--only", help="이 트랙 번호만 (예: 1,3,5)")
    ap.add_argument("--master", type=int, choices=[0, 1],
                    help="앨범 전체 AI 마스터링 0=안 함, 1=함(긴 곡만) (안 주면 시작할 때 물어봄)")
    ap.add_argument("--dry-run", action="store_true", help="md 파일만 읽어 보고 끝냄")
    args = ap.parse_args()
    md = ask_md_path(args.md)
    only = parse_only(args.only) if args.only else (None if args.dry_run else ask_only())
    run(md, args.out, only, args.dry_run, master=args.master)


if __name__ == "__main__":
    main()
