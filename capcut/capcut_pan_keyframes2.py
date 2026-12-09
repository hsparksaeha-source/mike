"""
캡컷 초안 - 사진 좌우 이동(패닝) 2: 속도 / 번갈아 / 왕복 선택

capcut_pan_keyframes.py(1번)는 그대로 두고, 아래 선택을 더한 새 버전입니다.

  (다) 속도:     "1초에 50"처럼 넣으면 모든 사진이 같은 속도로 움직입니다.
                 움직이는 거리 = 속도 x 사진 길이(초). 가운데를 지나가게 놓습니다.
                 확대 범위를 넘으면 범위 끝까지만 움직입니다(그만큼 조금 느려짐).
                 속도를 비워 두면 1번처럼 왼쪽/오른쪽 위치로 정합니다.
  (나) 번갈아:   사진마다 방향을 바꿉니다 (왼→오, 다음 사진은 오→왼 ...).
  (라) 왕복(예비): 긴 사진이 범위 끝에 닿으면 방향을 바꿔 돌아옵니다. 속도는 그대로 유지.
                 속도와 함께 씁니다 (속도를 비워 두면 1초에 50).
  사진 길이:     예: 15 를 넣으면 사진 클립을 15초씩으로 다시 깐 뒤 패닝을 넣습니다.
                 노래 길이는 그대로라서 사진이 길어지면 나오는 사진 수가 줄어듭니다.
                 곡(오디오 클립)마다 그 곡에 쓰던 사진들로만 처음 나온 순서대로 다시 채웁니다.
                 동영상이 섞인 트랙은 길이를 바꾸지 않습니다. 비워 두면 지금 길이 그대로.

- 위치 숫자는 캡컷 "위치 X" 칸의 값과 같은 단위. 확대 120%면 -384 ~ +384 (확대분 x 화면 너비).
- 사진 클립만 (동영상 그대로). 다시 실행하면 예전 줌·패닝을 지우고 새로 넣음.
- 백업은 줌 프로그램과 같은 draft_content.before_zoom.json (맨 처음 한 번).
- 캡컷을 끈 뒤 실행하세요.

사용법:
  python capcut_pan_keyframes2.py <폴더> [확대 %=120] [왼쪽 위치] [오른쪽 위치] [속도] [번갈아 y/n] [왕복 y/n] [사진 길이 초]
"""

import copy
import json
import os
import shutil
import sys
import uuid

# 다른 프로그램 파일 없이 이 파일 하나로 돌아가도록 필요한 부분을 여기에 둔다
DEFAULT_SCALE_PERCENT = 120
DEFAULT_PINGPONG_SPEED = 50
DRAFT_FILE = "draft_content.json"
BACKUP_FILE = "draft_content.before_zoom.json"  # 줌 프로그램과 같은 백업
MOVE_PROPS = ("KFTypeScaleX", "KFTypeScaleY", "UNIFORM_SCALE", "KFTypePositionX")


def content_files(draft_dir):
    """초안 폴더 안의 draft_content.json 들 (맨 위 + Timelines 안의 것들)."""
    found = []
    for root, dirs, files in os.walk(draft_dir):
        dirs.sort()
        if DRAFT_FILE in files:
            found.append(os.path.join(root, DRAFT_FILE))
    return found


def find_drafts(path):
    """폴더 안에서 처리할 초안 폴더 목록."""
    path = path.strip().strip('"').strip()
    if os.path.isfile(os.path.join(path, DRAFT_FILE)) or os.path.isdir(os.path.join(path, "Timelines")):
        return [path]
    drafts_dir = path
    if os.path.isdir(os.path.join(path, "CapCut Drafts")):
        drafts_dir = os.path.join(path, "CapCut Drafts")
    if not os.path.isdir(drafts_dir):
        return []
    return [os.path.join(drafts_dir, n) for n in sorted(os.listdir(drafts_dir))
            if os.path.isdir(os.path.join(drafts_dir, n)) and content_files(os.path.join(drafts_dir, n))]


def _keyframe(time_offset, value):
    return {
        "curveType": "Line",
        "graphID": "",
        "left_control": {"x": 0.0, "y": 0.0},
        "right_control": {"x": 0.0, "y": 0.0},
        "id": uuid.uuid4().hex,
        "time_offset": int(time_offset),
        "values": [float(value)],
    }


def canvas_width(data):
    return int((data.get("canvas_config") or {}).get("width") or 1920)


def max_shift(scale_ratio, width):
    """가장자리가 비지 않게 움직일 수 있는 최대 위치 값 (캡컷 위치 X 칸 단위)."""
    return (scale_ratio - 1) * width


def read_number(text, name):
    text = (text or "").strip().rstrip("%")
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        print(f"!! {name} '{text}'을(를) 숫자로 읽지 못했습니다.")
        sys.exit(1)


def path_points(duration_us, limit, left, right, speed, pingpong):
    """한 클립의 (시간 us, 위치 X) 키프레임 목록 (번갈아 뒤집기 전, 왼→오 기준)."""
    seconds = duration_us / 1_000_000
    if speed is None:
        lo = -limit if left is None else left
        hi = limit if right is None else right
        return [(0, lo), (duration_us, hi)]
    distance = speed * seconds
    if distance <= 2 * limit or not pingpong:
        d = min(distance, 2 * limit)
        return [(0, -d / 2), (duration_us, d / 2)]
    # 왕복: -limit 에서 출발, 끝에 닿으면 방향을 바꿔 같은 속도로
    points = [(0, -limit)]
    leg_us = 2 * limit / speed * 1_000_000
    t, x, direction = 0.0, -limit, 1
    while t + leg_us < duration_us:
        t += leg_us
        x = limit * direction
        direction = -direction
        points.append((int(t), x))
    remaining = (duration_us - t) / 1_000_000
    points.append((duration_us, x + direction * speed * remaining))
    return points


def _material_index(data):
    index = {}
    for category, items in (data.get("materials") or {}).items():
        if isinstance(items, list):
            for m in items:
                if isinstance(m, dict) and "id" in m:
                    index[m["id"]] = (category, m)
    return index


def _audio_spans(data):
    """오디오 클립들이 차지하는 구간 [(시작, 끝)] (곡 하나 = 구간 하나)."""
    spans = []
    for track in data.get("tracks", []):
        if track.get("type") == "audio":
            for seg in track.get("segments", []):
                tr = seg.get("target_timerange") or {}
                if tr.get("duration", 0) > 0:
                    spans.append((tr["start"], tr["start"] + tr["duration"]))
    return sorted(spans)


def retime_photos(data, seconds):
    """사진 트랙의 클립을 seconds 초씩으로 다시 깐다. 다시 깐 트랙 수와 건너뛴 트랙 수."""
    slot = int(seconds * 1_000_000)
    materials = _material_index(data)
    photo_ids = {m.get("id") for m in data.get("materials", {}).get("videos", []) if m.get("type") == "photo"}
    spans = _audio_spans(data)
    done = skipped = 0
    for track in data.get("tracks", []):
        if track.get("type") != "video" or not track.get("segments"):
            continue
        segs = sorted(track["segments"], key=lambda x: x["target_timerange"]["start"])
        if any(x.get("material_id") not in photo_ids for x in segs):
            skipped += 1  # 동영상이 섞인 트랙은 그대로
            continue
        track_spans = spans or [(segs[0]["target_timerange"]["start"],
                                 max(x["target_timerange"]["start"] + x["target_timerange"]["duration"] for x in segs))]
        new_segs, used = [], set()
        for span_start, span_end in track_spans:
            in_span = [x for x in segs if span_start <= x["target_timerange"]["start"] < span_end]
            if not in_span:
                continue
            used.update(id(x) for x in in_span)
            order, templates = [], {}
            for x in in_span:  # 처음 나온 순서대로 서로 다른 사진
                if x["material_id"] not in templates:
                    templates[x["material_id"]] = x
                    order.append(x["material_id"])
            cursor, i = span_start, 0
            while cursor < span_end:
                dur = min(slot, span_end - cursor)
                if 0 < span_end - cursor - dur < 500_000:
                    dur = span_end - cursor  # 끝에 0.5초도 안 되는 자투리가 남지 않게
                last = cursor + dur >= span_end
                seg = copy.deepcopy(templates[order[i % len(order)]])
                seg["id"] = uuid.uuid4().hex
                seg["target_timerange"] = {"start": cursor, "duration": dur}
                seg["source_timerange"] = {"start": 0, "duration": dur}
                seg["common_keyframes"] = []
                refs = []
                for ref in seg.get("extra_material_refs", []):
                    if ref not in materials:
                        continue
                    category, mat = materials[ref]
                    if category == "transitions" and (last or dur < 2_500_000):
                        continue  # 마지막 사진이나 아주 짧은 사진에는 전환 없음
                    new_mat = copy.deepcopy(mat)
                    new_mat["id"] = uuid.uuid4().hex
                    data["materials"][category].append(new_mat)
                    materials[new_mat["id"]] = (category, new_mat)
                    refs.append(new_mat["id"])
                seg["extra_material_refs"] = refs
                new_segs.append(seg)
                cursor += dur
                i += 1
        track["segments"] = sorted(new_segs + [x for x in segs if id(x) not in used],
                                   key=lambda x: x["target_timerange"]["start"])
        done += 1
    # 더는 쓰지 않는 속도·전환 항목 정리
    in_use = {r for t in data.get("tracks", []) for x in t.get("segments", []) for r in x.get("extra_material_refs", [])}
    for category in ("speeds", "transitions"):
        if isinstance(data.get("materials", {}).get(category), list):
            data["materials"][category] = [m for m in data["materials"][category] if m.get("id") in in_use]
    return done, skipped


def add_pan_to_content(data, scale_ratio, left, right, speed, alternate, pingpong):
    width = canvas_width(data)
    limit = max_shift(scale_ratio, width)
    photo_ids = {
        m.get("id") for m in data.get("materials", {}).get("videos", [])
        if m.get("type") == "photo"
    }
    count = 0
    capped = 0
    for track in data.get("tracks", []):
        if track.get("type") != "video":
            continue
        photo_segments = sorted(
            (s for s in track.get("segments", []) if s.get("material_id") in photo_ids),
            key=lambda s: (s.get("target_timerange") or {}).get("start", 0))
        for index, seg in enumerate(photo_segments):
            duration = (seg.get("target_timerange") or {}).get("duration", 0)
            if duration <= 0:
                continue
            points = path_points(duration, limit, left, right, speed, pingpong)
            if speed is not None and not pingpong and speed * duration / 1_000_000 > 2 * limit + 0.5:
                capped += 1
            if alternate and index % 2 == 1:  # 거꾸로 (오→왼)
                points = list(zip([t for t, _ in points], [x for _, x in reversed(points)]))
            clip = seg.setdefault("clip", {})
            clip["scale"] = {"x": scale_ratio, "y": scale_ratio}
            clip.setdefault("transform", {"x": 0.0, "y": 0.0})["x"] = points[0][1] / width
            others = [k for k in seg.get("common_keyframes") or []
                      if k.get("property_type") not in MOVE_PROPS]
            others.append({
                "id": uuid.uuid4().hex,
                "keyframe_list": [_keyframe(t, x / width) for t, x in points],
                "material_id": "",
                "property_type": "KFTypePositionX",
            })
            seg["common_keyframes"] = others
            seg["uniform_scale"] = {"on": True, "value": 1.0}
            count += 1
    return count, width, limit, capped


def process_draft(draft_dir, *options, photo_seconds=None):
    results, info = [], None
    retime_notes = []
    for path in content_files(draft_dir):
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise RuntimeError("파일을 읽을 수 없습니다 (캡컷 새 버전이 파일을 암호화했을 수 있음)")
        backup = os.path.join(os.path.dirname(path), BACKUP_FILE)
        if not os.path.exists(backup):
            shutil.copy2(path, backup)
        if photo_seconds:
            done, skipped = retime_photos(data, photo_seconds)
            if skipped:
                retime_notes.append(f"동영상이 섞인 트랙 {skipped}개는 길이를 그대로 둠")
        count, *info = add_pan_to_content(data, *options)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        where = os.path.relpath(os.path.dirname(path), draft_dir)
        results.append(("기본" if where == "." else where, count))
    if info is not None:
        info.append(sorted(set(retime_notes)))
    return results, info


def yes(text):
    return (text or "").strip().lower() in ("y", "yes", "예", "네", "ㅇ", "1")


def main():
    if len(sys.argv) < 2:
        print("사용법: python capcut_pan_keyframes2.py <폴더> [확대 %=120] [왼쪽 위치] [오른쪽 위치] "
              "[속도] [번갈아 y/n] [왕복 y/n]")
        sys.exit(1)

    def arg(i):
        return sys.argv[i] if len(sys.argv) > i else ""

    folder = arg(1)
    scale = read_number(arg(2), "확대 %") or DEFAULT_SCALE_PERCENT
    left = read_number(arg(3), "왼쪽 위치")
    right = read_number(arg(4), "오른쪽 위치")
    speed = read_number(arg(5), "속도")
    alternate = yes(arg(6))
    pingpong = yes(arg(7))
    photo_seconds = read_number(arg(8), "사진 길이")
    if photo_seconds is not None and not 1 <= photo_seconds <= 600:
        print("!! 사진 길이는 1 ~ 600초 사이로 넣어 주세요. 예: 15")
        sys.exit(1)
    if not 100 < scale <= 300:
        print(f"!! 확대는 101 ~ 300 사이로 넣어 주세요. (넣은 값: {scale:g})")
        sys.exit(1)
    if speed is not None and speed <= 0:
        print("!! 속도는 0보다 큰 숫자로 넣어 주세요. 예: 50")
        sys.exit(1)
    if pingpong and speed is None:
        speed = DEFAULT_PINGPONG_SPEED

    drafts = find_drafts(folder)
    if not drafts:
        print(f"!! '{folder}' 에서 캡컷 초안을 찾지 못했습니다.")
        print("   'CapCut Drafts' 폴더나, 그 폴더가 들어 있는 앨범 폴더를 넣어 주세요.")
        sys.exit(1)

    print(f"사진 패닝: 크기 {scale:g}% 고정")
    if speed is not None:
        print(f"  속도: 1초에 {speed:g}" + ("  (왕복)" if pingpong else ""))
    else:
        print("  위치: 왼쪽 " + ("최대" if left is None else f"{left:g}") +
              " → 오른쪽 " + ("최대" if right is None else f"{right:g}"))
    print("  방향: " + ("사진마다 번갈아 (왼→오, 오→왼 ...)" if alternate else "모두 왼→오"))
    print("  사진 길이: " + (f"{photo_seconds:g}초로 다시 깔기" if photo_seconds else "지금 그대로"))
    print(f"초안 {len(drafts)}개를 처리합니다.\n")

    total = 0
    shown = False
    for i, draft in enumerate(drafts, 1):
        name = os.path.basename(draft)
        try:
            results, info = process_draft(draft, scale / 100, left, right, speed, alternate, pingpong,
                                          photo_seconds=photo_seconds)
        except Exception as e:
            print(f"[실패] {name}: {e}")
            continue
        if info and not shown:
            width, limit = info[0], info[1]
            print(f"  (화면 너비 {width}: 가장자리가 비지 않는 범위는 -{limit:g} ~ +{limit:g})")
            if speed is None:
                worst = max(abs(v) for v in (left or 0, right or 0))
                if worst > limit + 0.5:
                    print("  !! 범위를 넘어서 화면 가장자리가 비어 보일 수 있습니다.")
            print()
            shown = True
        count = max((c for _, c in results), default=0)
        total += count
        places = ", ".join(f"{w} {c}개" for w, c in results)
        line = f"[{i}/{len(drafts)}] {name}: 사진 클립에 패닝을 넣었습니다. ({places})"
        if info and info[2]:
            line += f"  - 긴 사진 {info[2]}개는 범위 끝까지만 움직임(조금 느려짐)"
        print(line)
        for note in (info[3] if info else []):
            print(f"      ({note})")
    print(f"\n=== 완료 === 사진 클립 모두 {total}개")
    print("캡컷을 열어 확인해 보세요.")


if __name__ == "__main__":
    main()
