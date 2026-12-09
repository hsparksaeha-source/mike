"""
싱글곡 썸네일 자동 만들기

앨범 폴더(노래 / 이미지 폴더가 있는 폴더)와 그 앨범의 기획안 md 파일을 주면,
md 의 "엄선된 싱글" 곡마다 썸네일(1280x720 jpg)을 한 장씩 만듭니다.

- 싱글곡: md 의 "## 엄선된 싱글" 목록의 Track 번호 ("예비"는 제외). 번호를 직접 넣어도 됨 (예: 6,1,9).
- 글자:   그 싱글의 "### 썸네일" 칸에 "메인: / 서브:" 문구가 있으면 그 문구,
          없으면 그 트랙의 "### 제목" (예: "Lantern Café (등불 카페)" -> 첫 줄 Lantern Café, 둘째 줄 등불 카페).
          md 가 없으면 노래 파일 이름에서 제목을 가져옴.
- 사진:   이미지/<트랙 번호> 폴더의 첫 번째 사진(만든 날짜 순, 몇 번째 사진인지 고를 수 있음).
          화면에 꽉 차게 가운데 기준으로 자름. (동영상은 건너뜀)
- 모양:   위쪽에 큰 흰 글씨 두 줄 이내, 글꼴은 휴먼둥근헤드라인(없으면 맑은 고딕 굵게).
          글자가 잘 읽히게 위쪽을 살짝 어둡게 하고 글자 밑에 흐린 그림자를 깖.
- 결과:   <앨범 폴더>/싱글 썸네일/싱글_05_Lantern Café.jpg

사용법:
  python single_thumbnails.py <앨범 폴더> [md 파일] [트랙 번호들 예: 6,1,9] [몇 번째 사진=1]
"""

import os
import re
import sys

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

from capcut_assemble_classical import (
    IMAGE_EXTS,
    group_songs_by_title,
    list_media_with_ctime_sorted,
    list_wav_sorted_by_ctime,
    numbered_image_folders,
)

WIDTH, HEIGHT = 1280, 720
OUTPUT_FOLDER = "싱글 썸네일"
AUDIO_EXTS = (".wav", ".mp3", ".m4a", ".flac", ".aac")
FONT_NAME_WANTED = "휴먼둥근헤드라인"
FONT_CANDIDATES = [  # 휴먼둥근헤드라인을 못 찾았을 때
    r"C:\Windows\Fonts\malgunbd.ttf",   # 맑은 고딕 굵게
    r"C:\Windows\Fonts\malgun.ttf",
    "/usr/share/fonts/truetype/nanum/NanumGothicBold.ttf",
    "/usr/share/fonts/truetype/nanum/NanumBarunGothicBold.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
]


# ---------------------------------------------------------------- 곡 제목

def song_titles(song_dir):
    """트랙 번호 순서대로 곡 제목 목록 (1번 곡이 [0])."""
    files = [
        os.path.join(song_dir, f) for f in os.listdir(song_dir)
        if f.lower().endswith(AUDIO_EXTS)
    ]
    files.sort(key=os.path.getctime)
    mastered = [f for f in files if "mastered" in os.path.basename(f).lower()]
    if mastered:  # 가요
        return [re.sub(r"_mastered$", "", os.path.splitext(os.path.basename(f))[0],
                       flags=re.IGNORECASE).strip() for f in mastered]
    return [title for title, _, _ in group_songs_by_title(list_wav_sorted_by_ctime(song_dir))]  # 클래식


def read_md(md_path):
    """기획안 md 에서 (싱글 트랙 번호 목록, {트랙 번호: 제목}, {트랙 번호: (메인, 서브)})."""
    with open(md_path, encoding="utf-8-sig") as f:
        lines = f.read().splitlines()

    titles, track_names = {}, {}
    current = None
    for i, line in enumerate(lines):
        m = re.match(r"^## Track (\d+)\.\s*(.*)$", line)
        if m:
            current = int(m.group(1))
            track_names[current] = m.group(2).strip()
            continue
        if current and line.startswith("### 제목") and current not in titles:
            for nxt in lines[i + 1:i + 6]:
                if nxt.strip() and not nxt.startswith("```"):
                    titles[current] = nxt.strip()
                    break
        if line.startswith("# "):
            current = None

    singles = []
    in_singles = False
    for line in lines:
        if line.startswith("## "):
            in_singles = "엄선된 싱글" in line
            continue
        if in_singles and line.lstrip().startswith("-") and "예비" not in line:
            m = re.search(r"Track\s*(\d+)", line)
            if m:
                singles.append(int(m.group(1)))

    # 싱글 썸네일 칸의 "메인: / 서브:" 문구
    phrases = {}
    single_track = None
    in_thumb = False
    for line in lines:
        m = re.match(r"^## Single \d+\.\s*(.*)$", line)
        if m:
            name = m.group(1).strip().lower()
            single_track = next((n for n, t in track_names.items() if t.lower() == name), None)
            in_thumb = False
            continue
        if line.startswith("## ") or line.startswith("# "):
            single_track, in_thumb = None, False
            continue
        if single_track and line.startswith("### "):
            in_thumb = "썸네일" in line
            continue
        if single_track and in_thumb:
            m = re.match(r"^\s*(메인|서브)\s*:\s*(.+)$", line)
            if m:
                main, sub = phrases.get(single_track, ("", ""))
                phrases[single_track] = (m.group(2).strip(), sub) if m.group(1) == "메인" else (main, m.group(2).strip())
    return singles, titles, phrases


def split_title(title):
    """"Main (부제)" -> ("Main", "부제")."""
    m = re.match(r"^(.*?)\s*\(([^()]*)\)\s*$", title)
    if m and m.group(1).strip():
        return m.group(1).strip(), m.group(2).strip()
    return title, ""


# ---------------------------------------------------------------- 그리기

_font_path = None


def find_font():
    """설치된 글꼴 중 '휴먼둥근헤드라인'(한컴 글꼴)을 찾는다. 없으면 맑은 고딕 굵게."""
    global _font_path
    if _font_path:
        return _font_path
    folders = [os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"),
               os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "Windows", "Fonts"),
               "/usr/share/fonts"]
    files = []
    for folder in folders:
        if os.path.isdir(folder):
            for root, _, names in os.walk(folder):
                files += [os.path.join(root, n) for n in names if n.lower().endswith((".ttf", ".otf", ".ttc"))]
    # 한컴 글꼴 파일(HM....TTF)을 먼저 살펴봄
    files.sort(key=lambda f: (not os.path.basename(f).upper().startswith("HM"), f))
    for path in files:
        try:
            family = " ".join(ImageFont.truetype(path, 20).getname())
        except Exception:
            continue
        if "휴먼둥근" in family.replace(" ", "") or "humanroundheadline" in family.replace(" ", "").lower():
            _font_path = path
            break
    else:
        _font_path = next((p for p in FONT_CANDIDATES if os.path.exists(p)), "")
        print(f"[안내] '{FONT_NAME_WANTED}' 글꼴을 찾지 못해 다른 굵은 글꼴로 씁니다.")
    return _font_path


def load_font(size):
    path = find_font()
    return ImageFont.truetype(path, size) if path else ImageFont.load_default(size)


def fit_font(draw, text, max_width, start_size, min_size=28):
    size = start_size
    while size > min_size:
        font = load_font(size)
        if draw.textlength(text, font=font) <= max_width:
            return font
        size -= 2
    return load_font(min_size)


TEXT_COLOR = (255, 255, 255)  # 흰 글씨


def make_thumbnail(photo_path, main, sub, out_path):
    with Image.open(photo_path) as img:
        img = ImageOps.exif_transpose(img).convert("RGB")
        canvas = ImageOps.fit(img, (WIDTH, HEIGHT), Image.LANCZOS, centering=(0.5, 0.5))

    # 위쪽을 살짝 어둡게 해서 흰 글자가 잘 읽히게 (아래로 갈수록 원래 사진)
    fade = Image.new("L", (1, HEIGHT))
    for y in range(HEIGHT):
        fade.putpixel((0, y), int(130 * max(0.0, 1 - y / (HEIGHT * 0.5)) ** 1.3))
    fade = fade.resize((WIDTH, HEIGHT))
    canvas = Image.composite(Image.new("RGB", (WIDTH, HEIGHT), (0, 0, 0)), canvas, fade)

    draw = ImageDraw.Draw(canvas)
    max_w = WIDTH * 0.9
    lines = [(main, fit_font(draw, main, max_w, 110))]
    if sub:
        lines.append((sub, fit_font(draw, sub, max_w, 60)))
    placed = []
    y = 44
    for text, font in lines:
        left, top, right, bottom = draw.textbbox((0, 0), text, font=font)
        placed.append((text, font, (WIDTH - (right - left)) / 2 - left, y - top))
        y += (bottom - top) + 24

    # 흐린 그림자를 먼저 깔고 그 위에 흰 글씨
    shadow = Image.new("L", (WIDTH, HEIGHT), 0)
    sdraw = ImageDraw.Draw(shadow)
    for text, font, x, ty in placed:
        sdraw.text((x + 4, ty + 4), text, font=font, fill=190)
    shadow = shadow.filter(ImageFilter.GaussianBlur(6))
    canvas = Image.composite(Image.new("RGB", (WIDTH, HEIGHT), (0, 0, 0)), canvas, shadow)
    draw = ImageDraw.Draw(canvas)
    for text, font, x, ty in placed:
        draw.text((x, ty), text, font=font, fill=TEXT_COLOR)

    canvas.save(out_path, "JPEG", quality=90)


# ---------------------------------------------------------------- 실행

def parse_tracks(text):
    numbers = [int(n) for n in re.findall(r"\d+", text)]
    if not numbers:
        raise ValueError
    return numbers


def safe_filename(text):
    return re.sub(r'[\\/:*?"<>|]', "", text).strip()[:80]


def main():
    if len(sys.argv) < 2:
        print("사용법: python single_thumbnails.py <앨범 폴더> [md 파일] [트랙 번호들 예: 6,1,9] [몇 번째 사진=1]")
        sys.exit(1)

    def arg(i):
        return sys.argv[i].strip().strip('"').strip() if len(sys.argv) > i else ""

    album, md_path, tracks_text, photo_text = arg(1), arg(2), arg(3), arg(4)
    photo_no = int(photo_text) if photo_text.isdigit() and int(photo_text) > 0 else 1

    song_dir = os.path.join(album, "노래")
    image_dir = os.path.join(album, "이미지")
    if not os.path.isdir(image_dir):
        print(f"!! '{album}' 안에 '이미지' 폴더가 없습니다.")
        sys.exit(1)

    singles, md_titles, phrases = [], {}, {}
    if md_path:
        if not os.path.isfile(md_path):
            print(f"!! md 파일을 찾을 수 없습니다: {md_path}")
            sys.exit(1)
        singles, md_titles, phrases = read_md(md_path)
        print(f"md 파일: {os.path.basename(md_path)}  (트랙 제목 {len(md_titles)}개, 엄선된 싱글 {singles})")

    if tracks_text:
        try:
            tracks = parse_tracks(tracks_text)
        except ValueError:
            print(f"!! 트랙 번호 '{tracks_text}'을(를) 읽지 못했습니다. 예: 6,1,9")
            sys.exit(1)
    elif singles:
        tracks = singles
    else:
        print("!! 싱글곡 트랙 번호를 넣어 주세요 (예: 6,1,9). md 에서도 '엄선된 싱글'을 찾지 못했습니다.")
        sys.exit(1)

    file_titles = song_titles(song_dir) if os.path.isdir(song_dir) else []
    folders = numbered_image_folders(image_dir)
    out_dir = os.path.join(album, OUTPUT_FOLDER)
    os.makedirs(out_dir, exist_ok=True)
    print(f"싱글곡 트랙: {', '.join(map(str, tracks))}  ({photo_no}번째 사진 사용)")
    print(f"저장 위치: {out_dir}\n")

    made = 0
    for n in tracks:
        if n in phrases and phrases[n][0]:
            main, sub = phrases[n]
            title = main
        elif n in md_titles:
            title = md_titles[n]
            main, sub = split_title(title)
        elif 1 <= n <= len(file_titles):
            title = file_titles[n - 1]
            main, sub = split_title(title)
        else:
            print(f"[건너뜀] {n}번: 곡 제목을 찾지 못했습니다 (md 와 노래 폴더 모두 없음).")
            continue
        folder = folders.get(n)
        if folder is None:
            print(f"[건너뜀] {n}번 '{title}': 이미지\\{n} 폴더가 없습니다.")
            continue
        photos = [p for p, _ in list_media_with_ctime_sorted(folder) if p.lower().endswith(IMAGE_EXTS)]
        if not photos:
            print(f"[건너뜀] {n}번 '{title}': 이미지\\{os.path.basename(folder)} 폴더에 사진이 없습니다.")
            continue
        photo = photos[min(photo_no, len(photos)) - 1]
        out_path = os.path.join(out_dir, f"싱글_{n:02d}_{safe_filename(main)}.jpg")
        try:
            make_thumbnail(photo, main, sub, out_path)
        except Exception as e:
            print(f"[실패] {n}번 '{title}': {e}")
            continue
        made += 1
        print(f"[완료] {n}번  {main}" + (f" / {sub}" if sub else "") + f"   ← {os.path.basename(photo)}")

    print(f"\n=== 완료 === 썸네일 {made}장")
    if made:
        print(f"'{out_dir}' 폴더를 열어 확인해 보세요.")


if __name__ == "__main__":
    main()
