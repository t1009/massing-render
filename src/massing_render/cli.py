"""コマンドの入口。

    massing-render check  条件ファイル.yaml [--out 出力先] [-v]
    massing-render render 条件ファイル.yaml [--preview] [--offline] [--scene-only] [--force] [--out 出力先] [-v]
    massing-render doctor
    massing-render intake 資料フォルダ [--name 物件の名前] [--out 出力先]
    massing-render pdf 図面.pdf [--page N] [--box x0,y0,x1,y1] [--scale 1/100] [--rotate 90] [--out 出力先]
    massing-render compare 前の版 今の版 [--out 出力先]
    massing-render checkback 書き出しフォルダ 書き込みの画像 [--camera カメラ] [--out 出力先]

終わりの番号: 0 = NG なし、1 = NG あり、2 = 入力が壊れている・出力先が使えない。
"""

from __future__ import annotations

import argparse
import datetime as dt
import logging
import re
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from massing_render import __version__
from massing_render.assets.polyhaven import Assets, assets_dir, ensure_assets
from massing_render.check.findings import Level
from massing_render.check.report import render_report
from massing_render.check.run import CheckResult, evaluate
from massing_render.config.load import ConfigError, LoadedConfig, load_config
from massing_render.console import safe_output
from massing_render.fileio import write_text_atomic
from massing_render.render.ids import IdTable
from massing_render.render.named import make_work_images
from massing_render.render.outputs import (
    MANIFEST,
    Manifest,
    SetAside,
    read_manifest,
    remove_stale,
    write_manifest,
)
from massing_render.render.runner import (
    ENV_BLENDER,
    BlenderError,
    RenderOutput,
    find_blender,
    run_blender,
)
from massing_render.scene.assets import attach_assets, wanted_assets
from massing_render.scene.build import build_scene, write_scene
from massing_render.workdir import ENV_WORKDIR, OutputDirError, output_dir

log = logging.getLogger("massing_render")

EXIT_OK = 0
EXIT_NG = 1
EXIT_INPUT = 2

#: 下見（--preview）の横の画素数とサンプル数
PREVIEW_WIDTH = 640
PREVIEW_SAMPLES = 16


def _add_common(p: argparse.ArgumentParser) -> None:
    p.add_argument("config", type=Path, help="条件ファイル（YAML）")
    p.add_argument(
        "--out",
        type=Path,
        help=f"出力先。書かなければ 環境変数 {ENV_WORKDIR}（既定 ~/massing-render-work）/<物件の名前>",
    )


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="massing-render",
        description="建物の条件ファイル（YAML）を確かめ、竣工イメージのパースを書き出す",
    )
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    p.add_argument("-v", "--verbose", action="store_true", help="途中の様子を出す")
    sub = p.add_subparsers(dest="command", required=True)

    c = sub.add_parser("check", help="条件ファイルを確かめ、レポートを出す（書き出さない）")
    _add_common(c)
    c.set_defaults(func=cmd_check)

    r = sub.add_parser("render", help="check を通してから書き出す。NG があれば書き出さない")
    _add_common(r)
    r.add_argument(
        "--force",
        action="store_true",
        help="NG があっても書き出す。人に頼まれたときだけ使う。レポートに残る",
    )
    r.add_argument(
        "--scene-only",
        action="store_true",
        help="Blender を動かさず、Blender に渡す scene.json までを書き出す（素材も取りに行かない）",
    )
    r.add_argument(
        "--preview",
        action="store_true",
        help=f"下見。横 {PREVIEW_WIDTH} 画素・{PREVIEW_SAMPLES} サンプルで速く書き出す",
    )
    r.add_argument(
        "--offline",
        action="store_true",
        help="素材を取りに行かない。取り置きにない素材は色だけ・空はグラデーションにする",
    )
    r.set_defaults(func=cmd_render)

    d = sub.add_parser("doctor", help="この PC で動かせるか（Python・部品・Blender・出力先・通信）")
    d.add_argument("--offline", action="store_true", help="通信を確かめない")
    d.set_defaults(func=cmd_doctor)

    it = sub.add_parser(
        "intake", help="資料フォルダから資料一覧・ページの画像と文字・条件ファイルのひな形を作る"
    )
    it.add_argument("folder", type=Path, help="資料フォルダ（読むだけで、書かない）")
    it.add_argument("--name", help="物件の名前（半角英数字）。書かなければ資料フォルダの名前")
    it.add_argument("--out", type=Path, help="出力先。書かなければ作業フォルダの <物件の名前>/")
    it.set_defaults(func=cmd_intake)

    pd = sub.add_parser(
        "pdf",
        help="図面 PDF の範囲を拡大し、寸法の文字と縦横の線の位置を mm（縮尺が分かれば m）で出す",
    )
    pd.add_argument("file", type=Path, help="図面の PDF")
    pd.add_argument("--page", type=int, default=1, help="ページ（1 から）")
    pd.add_argument(
        "--box",
        help="範囲 x0,y0,x1,y1 [mm]（紙の左下が原点、y が上）。書かなければページ全体",
    )
    pd.add_argument("--scale", help="縮尺（100 か 1/100）。書かなければ図面の文字から探す")
    pd.add_argument(
        "--rotate",
        type=int,
        choices=(0, 90, 180, 270),
        help="時計回りに回す角度。書かなければ文字の向きから決める",
    )
    pd.add_argument(
        "--out", type=Path, help="出力先。書かなければ作業フォルダの pdf/<名前>_<8桁>_p<ページ>/"
    )
    pd.set_defaults(func=cmd_pdf)

    cp = sub.add_parser(
        "compare", help="前の版と今の版（書き出しフォルダどうし、または画像どうし）を左右に並べる"
    )
    cp.add_argument("before", type=Path, help="前の版（書き出しフォルダか画像）")
    cp.add_argument("after", type=Path, help="今の版（書き出しフォルダか画像）")
    cp.add_argument(
        "--out",
        type=Path,
        help="出力先。書かなければ、今の版の書き出しフォルダの中の compare/",
    )
    cp.set_defaults(func=cmd_compare)

    cb = sub.add_parser(
        "checkback", help="指摘を書き込んで返された画像から、書き込みと下の部品を表にする"
    )
    cb.add_argument("render", type=Path, help="書き出しフォルダ")
    cb.add_argument("image", type=Path, help="書き込みの画像（PNG・JPEG）")
    cb.add_argument("--camera", help="どのカメラの絵か。書かなければ自動で決める")
    cb.add_argument(
        "--out",
        type=Path,
        help="出力先。書かなければ、書き出しフォルダの中の checkback_<画像の名前>/",
    )
    cb.set_defaults(func=cmd_checkback)
    return p


@dataclass
class _Run:
    """check と render で共通の、読み込みと判定の結果。"""

    loaded: LoadedConfig
    out: Path
    result: CheckResult
    start: float


def _prepare(args: argparse.Namespace) -> _Run | int:
    start = time.perf_counter()
    try:
        loaded = load_config(args.config)
        forbidden = [loaded.documents_folder] if loaded.documents_folder else []
        out = output_dir(loaded.config.name, out=args.out, forbidden=forbidden)
    except (ConfigError, OutputDirError) as e:
        print(e, file=sys.stderr)
        return EXIT_INPUT
    result = evaluate(loaded.config, loaded.documents)
    out.mkdir(parents=True, exist_ok=True)
    return _Run(loaded, out, result, start)


def _write_report(
    run: _Run,
    command: str,
    written: list[Path],
    *,
    forced: bool = False,
    notes: Sequence[str] = (),
    render_info: Sequence[tuple[str, str]] = (),
    credits: Sequence[dict] = (),
) -> Path:
    report = run.out / "report.md"
    text = render_report(
        run.result,
        config_path=run.loaded.path,
        documents_path=run.loaded.documents_path,
        written=[report, *written],
        elapsed=time.perf_counter() - run.start,
        now=dt.datetime.now(),
        command=command,
        forced=forced,
        notes=notes,
        render_info=render_info,
        credits=credits,
    )
    write_text_atomic(report, text)
    log.info("レポートを書きました: %s", report)
    return report


def _print_summary(command: str, run: _Run) -> None:
    r = run.result
    print(
        f"{command}: {run.loaded.config.name} → {r.worst.label}"
        f"（NG {r.count(Level.NG)}・要確認 {r.count(Level.WARN)}・OK {r.count(Level.OK)}）"
    )
    for f in r.findings:
        if f.level is not Level.OK:
            print(f"  [{f.level.label}] {f.no} {f.item}: {f.message}")


def cmd_check(args: argparse.Namespace) -> int:
    """check: 条件ファイルを確かめ、レポートを書く。"""
    run = _prepare(args)
    if isinstance(run, int):
        return run
    report = _write_report(run, "check", [])
    _print_summary("check", run)
    print(f"レポート: {report}")
    return EXIT_NG if run.result.worst is Level.NG else EXIT_OK


def _preview(scene: dict) -> None:
    """下見: 横の画素数とサンプル数を下げる（横縦の比は変えない）。"""
    scene["render"]["width"] = PREVIEW_WIDTH
    scene["render"]["samples"] = PREVIEW_SAMPLES
    for c in scene["cameras"]:
        w, h = c["resolution"]
        c["resolution"] = [PREVIEW_WIDTH, max(1, round(PREVIEW_WIDTH * h / w))]


def _blender_render(scene_path: Path, out: Path) -> RenderOutput:
    blender = find_blender()
    if blender is None:
        raise BlenderError(
            "Blender が見つかりません。Blender を入れるか、環境変数 "
            f"{ENV_BLENDER} に blender の実行ファイルの場所を書いてください。"
            "scene.json までは書きました"
        )
    return run_blender(blender, scene_path, out)


def cmd_render(args: argparse.Namespace) -> int:
    """render: check を通してから書き出す。NG があれば書き出さない（--force のときだけ書き出す）。"""
    run = _prepare(args)
    if isinstance(run, int):
        return run
    ng = run.result.worst is Level.NG
    if ng and not args.force:
        report = _write_report(run, "render", [])
        _print_summary("render", run)
        print("NG があるので書き出しません。レポートを見て条件ファイルを直してください")
        print(f"レポート: {report}")
        return EXIT_NG
    forced = ng and args.force

    try:
        scene = build_scene(run.loaded.config)
    except ValueError as e:
        print(f"書き出しの準備ができません: {e}", file=sys.stderr)
        return EXIT_INPUT
    scene_path = run.out / "scene.json"

    assets = Assets()
    if not args.scene_only:
        textures, sky = wanted_assets(scene)
        assets = ensure_assets(textures, sky, assets_dir(), offline=args.offline)
        attach_assets(scene, assets)
        if args.preview:
            _preview(scene)
    write_scene(scene, scene_path)
    written: list[Path] = [scene_path]
    notes = list(scene["notes"])
    credits = scene.get("assets", [])

    if args.scene_only:
        report = _write_report(run, "render", written, forced=forced, notes=notes)
        _finish(run, forced, notes)
        print(f"scene.json: {scene_path}")
        print(f"レポート: {report}")
        return EXIT_OK

    cameras = [c["name"] for c in scene["cameras"]]
    table = IdTable.from_scene(scene["ids"])
    prev = read_manifest(run.out)
    aside = SetAside.prepare(run.out, prev, cameras, table.parts)
    notes += aside.notes
    try:
        output = _blender_render(scene_path, run.out)
    except BlenderError as e:
        notes += aside.restore()
        first = str(e).splitlines()[0]
        log_path = run.out / "blender.log"
        if log_path.is_file():
            written.append(log_path)
        report = _write_report(
            run, "render", written, forced=forced, notes=[*notes, first], credits=credits
        )
        _finish(run, forced, notes)
        print(e, file=sys.stderr)
        print(f"レポート: {report}")
        return EXIT_INPUT
    except BaseException:
        aside.restore()
        raise

    # ここからは書き出せた後。名前つきに失敗しても本番の絵とレポートは残す
    work_files, named = _work_images(run.out, cameras, table, notes)
    removed = remove_stale(run.out, prev, cameras)
    if removed:
        notes.append(
            f"前にあって今回ないカメラの絵を消しました: {', '.join(p.name for p in removed)}"
        )
    aside.discard()
    note = write_manifest(run.out, Manifest(cameras, table.parts, named))
    if note:
        notes.append(note)
    else:
        written.append(run.out / MANIFEST)

    written += output.images
    written += work_files
    written += [p for p in (output.blend, output.log) if p is not None]
    info = [
        ("Blender", output.blender_version),
        ("装置", output.device),
        ("Blender の時間", f"{output.seconds:.1f} 秒"),
        ("下見", "はい（小さく、サンプルを減らして書き出し）" if args.preview else "いいえ"),
        ("素材", "通信しない指定" if args.offline else "取り置き（なければ Poly Haven から取る）"),
    ]
    report = _write_report(
        run, "render", written, forced=forced, notes=notes, render_info=info, credits=credits
    )
    _finish(run, forced, notes)
    for img in output.images:
        print(f"画像: {img}")
    print(f"レポート: {report}")
    return EXIT_OK


def _work_images(
    out: Path, cameras: Sequence[str], table: IdTable, notes: list[str]
) -> tuple[list[Path], list[str]]:
    """カメラごとに建物の範囲と名前つきパースを作る。(書いたファイル, 名前つきを作れたカメラ) を返す。"""
    files: list[Path] = []
    named: list[str] = []
    for cam in cameras:
        try:
            made, cam_notes = make_work_images(out, cam, table)
        except Exception as e:  # 名前つきの失敗で、書き出し全体を失敗にしない
            log.exception("名前つきパースを作れませんでした: %s", cam)
            notes.append(
                f"{cam} の名前つきパースを作れませんでした（{e}）。本番の絵は書き出せています"
            )
            continue
        notes += cam_notes
        files += made
        if made:
            named.append(cam)
    return files, named


def _finish(run: _Run, forced: bool, notes: Sequence[str]) -> None:
    _print_summary("render", run)
    if forced:
        print("強制の指定（--force）で、NG があるまま書き出しました。レポートに残しています")
    for n in notes:
        print(f"  [注意] {n}")


def cmd_doctor(args: argparse.Namespace) -> int:
    """doctor: この PC で動かせるかを確かめる。NG があれば 1。"""
    from massing_render.doctor import run_doctor

    return run_doctor(offline=args.offline)


def _numbers(text: str, count: int, what: str) -> tuple[float, ...]:
    try:
        values = tuple(float(v) for v in text.split(","))
    except ValueError:
        values = ()
    if len(values) != count:
        raise ValueError(f"{what} は数を {count} つ、カンマで区切って書いてください: {text}")
    return values


def cmd_intake(args: argparse.Namespace) -> int:
    """intake: 資料一覧を作る。作れなければ 2。"""
    from massing_render.config.model import NAME_PATTERN
    from massing_render.intake import IntakeError, intake
    from massing_render.workdir import workdir_root

    name = args.name or args.folder.resolve().name
    # 条件ファイルの name と同じ決まり。緩いと、作ったひな形を check が止める
    if not re.fullmatch(NAME_PATTERN, name):
        print(
            f"物件の名前は半角英数字で始め、半角英数字と _ - で書きます（{name} は使えません）。"
            "--name で指定してください",
            file=sys.stderr,
        )
        return EXIT_INPUT
    out = args.out or workdir_root() / name
    try:
        r = intake(args.folder, out, name)
    except (IntakeError, OSError) as e:
        print(e, file=sys.stderr)
        return EXIT_INPUT
    print(f"intake: 資料 {len(r.entries)} 件（一覧に足した {r.added} 件）")
    for entry in r.entries:
        pages = f"、{entry.pages} ページ" if entry.pages else ""
        print(f"  {entry.id}  {entry.title}（{entry.kind}・{entry.use}{pages}）  {entry.file}")
    print(f"資料一覧: {out / 'documents.yaml'}（正本。読んだら read を true に）")
    print(f"報告: {out / 'intake' / 'report.md'}")
    for m in r.messages:
        print(f"  [注意] {m}")
    return EXIT_OK


def cmd_pdf(args: argparse.Namespace) -> int:
    """pdf: 図面の範囲を拡大し、文字と線の位置を出す。読めなければ 2。"""
    from massing_render.pdf.doc import parse_scale
    from massing_render.pdf.read import PdfReadError, read_pdf

    try:
        box = None
        if args.box:
            x0, y0, x1, y1 = _numbers(args.box, 4, "--box")
            box = (x0, y0, x1, y1)
        scale = parse_scale(args.scale) if args.scale else None
        r = read_pdf(args.file, args.page, box=box, scale=scale, rotate=args.rotate, out=args.out)
    except (PdfReadError, ValueError, OSError) as e:
        print(e, file=sys.stderr)
        return EXIT_INPUT
    print(
        f"{r.path.name} {r.page} ページ: 縮尺 {f'1/{r.scale}' if r.scale else '決めていない'}、"
        f"線 {len(r.lines)} 本、斜めの線 {len(r.slants)} 本、文字 {len(r.words)} 個"
        + (f"、ハッチング {len(r.hatches)} か所（表の斜めの線には入れない）" if r.hatches else "")
    )
    for ln in r.lines[:30]:
        where = f"{'y' if ln.orient == 'h' else 'x'} {ln.pos:.2f} mm"
        if r.scale:
            where += f"（{ln.pos_m(r.scale):.3f} m）、長さ {ln.length_m(r.scale):.3f} m"
        else:
            where += f"、長さ {ln.length:.2f} mm"
        extra = "、破線" if ln.dashed else ""
        extra += f"、文字「{ln.frame_of}」の枠かもしれない" if ln.frame_of else ""
        extra += f"、塗りの四角形（幅 {ln.width:.2f} mm）の真ん中" if ln.width else ""
        print(f"  {ln.no} {where}{extra}")
    if len(r.lines) > 30:
        print(f"  ほか {len(r.lines) - 30} 本は表に")
    for sl in r.slants[:10]:
        ends = f"({sl.x0:.2f}, {sl.y0:.2f})〜({sl.x1:.2f}, {sl.y1:.2f}) mm"
        size = f"長さ {sl.length_m(r.scale):.3f} m" if r.scale else f"長さ {sl.length:.2f} mm"
        extra = "、破線" if sl.dashed else ""
        print(f"  {sl.no} {ends}、{size}、角度 {sl.angle:.2f} 度{extra}")
    if len(r.slants) > 10:
        print(f"  ほか斜めの線 {len(r.slants) - 10} 本は表に")
    print(f"表: {r.report}")
    print(f"拡大画像: {r.zoom}")
    for m in r.messages:
        print(f"  [注意] {m}")
    return EXIT_OK


def cmd_compare(args: argparse.Namespace) -> int:
    """compare: 前の版と今の版を並べる。並べられなければ 2。"""
    from massing_render.compare import (
        COMPARE_DIR,
        CompareError,
        compare_folders,
        compare_images,
        default_out,
    )

    before, after = args.before, args.after
    try:
        if before.is_dir() and after.is_dir():
            result = compare_folders(before, after, args.out or default_out(after))
        elif before.is_file() and after.is_file():
            out = args.out
            if out is None:
                if not (after.parent / MANIFEST).is_file():
                    raise CompareError(
                        "画像どうしを並べるときは、--out で出力先を指定してください"
                        "（今の絵が書き出しフォルダにあれば、その中の compare/ にします）"
                    )
                out = after.parent / COMPARE_DIR
            result = compare_images(before, after, out)
        else:
            raise CompareError(
                f"{before} と {after} は、書き出しフォルダどうしか画像どうしにしてください"
            )
    except (CompareError, OSError, ValueError) as e:
        print(e, file=sys.stderr)
        return EXIT_INPUT
    for f in result.files:
        print(f"並べ図: {f}")
    for n in result.notes:
        print(f"  [注意] {n}")
    return EXIT_OK


def cmd_checkback(args: argparse.Namespace) -> int:
    """checkback: 書き込みと下の部品を表にする。書き込みがなければ 1、読めなければ 2。"""
    from massing_render.checkback import TABLE, CheckbackError, checkback

    try:
        result = checkback(args.render, args.image, camera=args.camera, out=args.out)
    except (CheckbackError, OSError, ValueError) as e:
        print(e, file=sys.stderr)
        return EXIT_INPUT
    print(f"カメラ {result.camera}（{result.method}で合わせた）、書き込み {len(result.notes)} か所")
    for n in result.notes:
        print(f"  [{n.no}] {n.parts_text()}  {n.position}")
    print(f"表: {result.out / TABLE}")
    for m in result.messages:
        print(f"  [注意] {m}")
    return EXIT_OK if result.notes else EXIT_NG


def _join_negative(argv: list[str]) -> list[str]:
    """「--box -5,0,100,80」を「--box=-5,0,100,80」にまとめる。

    負の数で始まる値は、引数の解析で別の引数と取り違えられる（spec の落とし穴）。
    """
    out: list[str] = []
    i = 0
    while i < len(argv):
        a = argv[i]
        if (
            a.startswith("--")
            and "=" not in a
            and i + 1 < len(argv)
            and re.match(r"-\d", argv[i + 1])
        ):
            out.append(f"{a}={argv[i + 1]}")
            i += 2
            continue
        out.append(a)
        i += 1
    return out


def main(argv: Sequence[str] | None = None) -> int:
    """コマンドを実行し、終わりの番号を返す。"""
    safe_output()
    args = _parser().parse_args(_join_negative(list(sys.argv[1:] if argv is None else argv)))
    logging.basicConfig(
        level=logging.INFO if args.verbose else logging.WARNING,
        format="%(levelname)s %(name)s: %(message)s",
    )
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
