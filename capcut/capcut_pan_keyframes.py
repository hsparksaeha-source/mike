"""
캡컷 초안 - 사진 클립을 크게 키운 뒤 왼쪽에서 오른쪽으로 움직이기(패닝) 자동 넣기

이미 만들어진 캡컷 초안을 열어서 사진 클립마다
  - 크기: 정한 확대 %로 고정 (예: 120%)
  - 위치 X 키프레임 2개: 클립 처음 = 왼쪽 위치, 클립 끝 = 오른쪽 위치
를 넣어서 사진이 옆으로 천천히 흘러가는 것처럼 보이게 합니다.

- 위치 숫자는 캡컷의 "위치 X" 칸에 보이는 값과 같은 단위입니다.
- 확대한 만큼만 움직일 수 있습니다. 1920 화면에서 120%면 -384 ~ +384 (확대분 x 화면 너비).
  그보다 많이 움직이면 화면 가장자리가 비어 보입니다.
- 위치를 비워 두면 가장자리가 비지 않는 최대 범위로 넣습니다 (왼쪽 -최대 -> 오른쪽 +최대).
- 동영상 클립은 건드리지 않습니다 (사진만).
- 다시 실행하면 예전 줌·패닝을 지우고 새 값으로 넣습니다. (줌과 패닝은 함께 쓰지 않고, 나중에 넣은 것만 남음)
- 처음 실행할 때 원래 파일을 draft_content.before_zoom.json 으로 한 번 백업합니다 (줌 프로그램과 같은 백업).
- 캡컷을 끈 뒤 실행하세요.

사용법:
  python capcut_pan_keyframes.py <폴더> [확대 %=120] [왼쪽 위치] [오른쪽 위치]
"""

import json
import os
import shutil
import sys
import uuid

from capcut_zoom_keyframes import BACKUP_FILE, SCALE_PROPS, _keyframe, content_files, find_drafts

DEFAULT_SCALE_PERCENT = 120
MOVE_PROPS = SCALE_PROPS + ("KFTypePositionX",)


def canvas_width(data):
    return int((data.get("canvas_config") or {}).get("width") or 1920)


def max_shift(scale_ratio, width):
    """가장자리가 비지 않게 움직일 수 있는 최대 위치 값 (캡컷 위치 X 칸 단위)."""
    return (scale_ratio - 1) * width


def add_pan_to_content(data, scale_ratio, left, right):
    """사진 클립마다 확대 + 위치 X 키프레임. left/right 가 None 이면 최대 범위. 넣은 클립 수."""
    width = canvas_width(data)
    limit = max_shift(scale_ratio, width)
    left = -limit if left is None else left
    right = limit if right is None else right
    # 캡컷 위치 X 칸 값 / 화면 너비 = 파일에 저장되는 값 (반 화면 너비 단위)
    start, end = left / width, right / width

    photo_ids = {
        m.get("id") for m in data.get("materials", {}).get("videos", [])
        if m.get("type") == "photo"
    }
    count = 0
    for track in data.get("tracks", []):
        if track.get("type") != "video":
            continue
        for seg in track.get("segments", []):
            if seg.get("material_id") not in photo_ids:
                continue
            duration = (seg.get("target_timerange") or {}).get("duration", 0)
            if duration <= 0:
                continue
            clip = seg.setdefault("clip", {})
            clip["scale"] = {"x": scale_ratio, "y": scale_ratio}
            transform = clip.setdefault("transform", {"x": 0.0, "y": 0.0})
            transform["x"] = start
            # 예전에 넣은 크기·좌우 위치 키프레임은 지우고 새로 넣는다
            others = [k for k in seg.get("common_keyframes") or []
                      if k.get("property_type") not in MOVE_PROPS]
            others.append({
                "id": uuid.uuid4().hex,
                "keyframe_list": [_keyframe(0, start), _keyframe(duration, end)],
                "material_id": "",
                "property_type": "KFTypePositionX",
            })
            seg["common_keyframes"] = others
            seg["uniform_scale"] = {"on": True, "value": 1.0}
            count += 1
    return count, width, limit, left, right


def process_draft(draft_dir, scale_ratio, left, right):
    results = []
    info = None
    for path in content_files(draft_dir):
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise RuntimeError("파일을 읽을 수 없습니다 (캡컷 새 버전이 파일을 암호화했을 수 있음)")
        backup = os.path.join(os.path.dirname(path), BACKUP_FILE)
        if not os.path.exists(backup):
            shutil.copy2(path, backup)
        count, *info = add_pan_to_content(data, scale_ratio, left, right)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        where = os.path.relpath(os.path.dirname(path), draft_dir)
        results.append(("기본" if where == "." else where, count))
    return results, info


def read_number(text, name):
    text = (text or "").strip().rstrip("%")
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        print(f"!! {name} '{text}'을(를) 숫자로 읽지 못했습니다.")
        sys.exit(1)


def main():
    if len(sys.argv) < 2:
        print("사용법: python capcut_pan_keyframes.py <CapCut Drafts 폴더 / 앨범 폴더 / 초안 폴더> "
              "[확대 %=120] [왼쪽 위치] [오른쪽 위치]")
        sys.exit(1)

    folder = sys.argv[1]
    scale = read_number(sys.argv[2] if len(sys.argv) > 2 else "", "확대 %") or DEFAULT_SCALE_PERCENT
    left = read_number(sys.argv[3] if len(sys.argv) > 3 else "", "왼쪽 위치")
    right = read_number(sys.argv[4] if len(sys.argv) > 4 else "", "오른쪽 위치")
    if not 100 < scale <= 300:
        print(f"!! 확대는 101 ~ 300 사이로 넣어 주세요. (넣은 값: {scale:g})")
        sys.exit(1)

    drafts = find_drafts(folder)
    if not drafts:
        print(f"!! '{folder}' 에서 캡컷 초안을 찾지 못했습니다.")
        print("   'CapCut Drafts' 폴더나, 그 폴더가 들어 있는 앨범 폴더를 넣어 주세요.")
        sys.exit(1)

    print(f"사진 패닝: 크기 {scale:g}% 고정, 위치 X 왼쪽 → 오른쪽")
    print(f"초안 {len(drafts)}개를 처리합니다.\n")
    total = 0
    shown_range = False
    for i, draft in enumerate(drafts, 1):
        name = os.path.basename(draft)
        try:
            results, info = process_draft(draft, scale / 100, left, right)
        except Exception as e:
            print(f"[실패] {name}: {e}")
            continue
        if info and not shown_range:
            width, limit, l, r = info
            print(f"  (화면 너비 {width}: 가장자리가 비지 않는 범위는 -{limit:g} ~ +{limit:g})")
            print(f"  위치 X: 처음 {l:g} → 끝 {r:g}")
            if max(abs(l), abs(r)) > limit + 0.5:
                print("  !! 범위를 넘어서 화면 가장자리가 비어 보일 수 있습니다. 확대를 키우거나 위치를 줄여 주세요.")
            print()
            shown_range = True
        count = max((c for _, c in results), default=0)
        total += count
        places = ", ".join(f"{w} {c}개" for w, c in results)
        print(f"[{i}/{len(drafts)}] {name}: 사진 클립에 패닝을 넣었습니다. ({places})")
    print(f"\n=== 완료 === 사진 클립 모두 {total}개")
    print("캡컷을 열어 확인해 보세요.")


if __name__ == "__main__":
    main()
