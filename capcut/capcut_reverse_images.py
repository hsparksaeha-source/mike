"""
캡컷 조립 - 이미지 순서 거꾸로 실행기

기존 조립 프로그램(가요 / 클래식 일괄 / 클래식 두바퀴)을 그대로 실행하되,
번호 폴더(이미지\\1, 이미지\\2 ...) 안의 사진·영상만 "만든 날짜가 최근인 것부터" 씁니다.

자동 다운로드가 Flow 에서 가장 최근에 만든 이미지부터 저장하면, 컴퓨터의 만든 날짜가
Flow 순서와 반대가 됩니다. 이 실행기로 조립하면 Flow 에서 만든 순서(1번 -> 마지막)대로 나옵니다.

- 노래 순서(트랙 번호)는 바꾸지 않습니다.
- 번호 폴더 없이 사진을 한 폴더에 모아 둔 방식은 곡과 사진 짝이 어긋나므로 거꾸로 하지 않습니다.
- 기존 조립 프로그램 파일은 바꾸지 않습니다.

사용법:
  python capcut_reverse_images.py <조립 프로그램 이름> <그 프로그램에 줄 값들 ...>
  예) python capcut_reverse_images.py capcut_assemble_classical_2pass.py "F:\\앨범" "" 1
"""

import os
import re
import runpy
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import capcut_assemble_classical as classical  # noqa: E402

_original_media = classical.list_media_with_ctime_sorted
_original_images = classical.list_images_with_ctime_sorted


def _is_numbered_image_folder(folder):
    """이미지\\<번호> 폴더인지 (이미지 폴더 바로 안의, 숫자로 시작하는 폴더)."""
    folder = os.path.normpath(folder)
    return (os.path.basename(os.path.dirname(folder)) == "이미지"
            and re.match(r"\s*\d+", os.path.basename(folder)) is not None)


def _reversed_if_numbered(original):
    def wrapper(folder):
        items = original(folder)
        if _is_numbered_image_folder(folder):
            items = list(reversed(items))
        return items
    return wrapper


classical.list_media_with_ctime_sorted = _reversed_if_numbered(_original_media)
classical.list_images_with_ctime_sorted = _reversed_if_numbered(_original_images)


def main():
    if len(sys.argv) < 2:
        print("사용법: python capcut_reverse_images.py <조립 프로그램 이름> <값들 ...>")
        sys.exit(1)
    target = sys.argv[1]
    if not os.path.isabs(target):
        target = os.path.join(HERE, target)
    if not os.path.isfile(target):
        print(f"!! 조립 프로그램을 찾을 수 없습니다: {target}")
        sys.exit(1)
    print("[이미지 순서 거꾸로] 번호 폴더 안의 이미지를 만든 날짜가 최근인 것부터 씁니다.\n")
    sys.argv = [target] + sys.argv[2:]
    if os.path.basename(target) == os.path.basename(classical.__file__):
        classical.main()  # 클래식 일괄: 위에서 바꾼 정렬을 쓰도록 같은 모듈의 main 을 실행
    else:
        runpy.run_path(target, run_name="__main__")


if __name__ == "__main__":
    main()
