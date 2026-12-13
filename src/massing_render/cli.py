"""コマンドの入口。

    massing-render check  条件ファイル.yaml [--out 出力先] [-v]
    massing-render render 条件ファイル.yaml --scene-only [--force] [--out 出力先] [-v]

終わりの番号: 0 = NG なし、1 = NG あり、2 = 入力が壊れている・出力先が使えない。
"""

from __future__ import annotations

import argparse
import datetime as dt
import logging
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from massing_render import __version__
from massing_render.check.findings import Level
from massing_render.check.report import render_report
from massing_render.check.run import CheckResult, evaluate
from massing_render.config.load import ConfigError, LoadedConfig, load_config
from massing_render.fileio import write_text_atomic
from massing_render.scene.build import build_scene, write_scene
from massing_render.workdir import ENV_WORKDIR, OutputDirError, output_dir

log = logging.getLogger("massing_render")

EXIT_OK = 0
EXIT_NG = 1
EXIT_INPUT = 2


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
        help="Blender を動かさず、Blender に渡す scene.json までを書き出す",
    )
    r.set_defaults(func=cmd_render)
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
        forbidden = [loaded.documents_path.parent] if loaded.documents_path else []
        out = output_dir(loaded.config.name, out=args.out, forbidden=forbidden)
    except (ConfigError, OutputDirError) as e:
        print(e, file=sys.stderr)
        return EXIT_INPUT
    result = evaluate(loaded.config, loaded.documents)
    out.mkdir(parents=True, exist_ok=True)
    return _Run(loaded, out, result, start)


def _write_report(
    run: _Run, command: str, written: list[Path], *, forced: bool = False, notes: Sequence[str] = ()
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


def cmd_render(args: argparse.Namespace) -> int:
    """render: check を通してから書き出す。NG があれば書き出さない（--force のときだけ書き出す）。"""
    if not args.scene_only:
        print(
            "Blender での書き出しは段階2b で作ります。いまは --scene-only で、"
            "Blender に渡す scene.json までを書き出せます",
            file=sys.stderr,
        )
        return EXIT_INPUT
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

    try:
        scene = build_scene(run.loaded.config)
    except ValueError as e:
        print(f"書き出しの準備ができません: {e}", file=sys.stderr)
        return EXIT_INPUT
    scene_path = run.out / "scene.json"
    write_scene(scene, scene_path)
    forced = ng and args.force
    report = _write_report(run, "render", [scene_path], forced=forced, notes=scene["notes"])
    _print_summary("render", run)
    if forced:
        print("強制の指定（--force）で、NG があるまま書き出しました。レポートに残しています")
    for n in scene["notes"]:
        print(f"  [注意] {n}")
    print(f"scene.json: {scene_path}")
    print(f"レポート: {report}")
    return EXIT_OK


def main(argv: Sequence[str] | None = None) -> int:
    """コマンドを実行し、終わりの番号を返す。"""
    # Windows でパイプやファイルに出すと cp932 になる。書けない文字があっても落ちないようにする
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="backslashreplace")
    args = _parser().parse_args(argv)
    logging.basicConfig(
        level=logging.INFO if args.verbose else logging.WARNING,
        format="%(levelname)s %(name)s: %(message)s",
    )
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
