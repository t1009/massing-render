"""コマンドの入口。

    massing-render check 条件ファイル.yaml [--out 出力先] [-v]

終わりの番号: 0 = NG なし、1 = NG あり、2 = 入力が壊れている・出力先が使えない。
"""

from __future__ import annotations

import argparse
import datetime as dt
import logging
import sys
import time
from collections.abc import Sequence
from pathlib import Path

from massing_render import __version__
from massing_render.check.findings import Level
from massing_render.check.report import render_report
from massing_render.check.run import evaluate
from massing_render.config.load import ConfigError, load_config
from massing_render.fileio import write_text_atomic
from massing_render.workdir import ENV_WORKDIR, OutputDirError, output_dir

log = logging.getLogger("massing_render")

EXIT_OK = 0
EXIT_NG = 1
EXIT_INPUT = 2


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="massing-render",
        description="建物の条件ファイル（YAML）を確かめ、竣工イメージのパースを書き出す",
    )
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    p.add_argument("-v", "--verbose", action="store_true", help="途中の様子を出す")
    sub = p.add_subparsers(dest="command", required=True)

    c = sub.add_parser("check", help="条件ファイルを確かめ、レポートを出す（書き出さない）")
    c.add_argument("config", type=Path, help="条件ファイル（YAML）")
    c.add_argument(
        "--out",
        type=Path,
        help=f"出力先。書かなければ 環境変数 {ENV_WORKDIR}（既定 ~/massing-render-work）/<物件の名前>",
    )
    c.set_defaults(func=cmd_check)
    return p


def cmd_check(args: argparse.Namespace) -> int:
    """check: 条件ファイルを確かめ、レポートを書く。"""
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
    report = out / "report.md"
    text = render_report(
        result,
        config_path=loaded.path,
        documents_path=loaded.documents_path,
        written=[report],
        elapsed=time.perf_counter() - start,
        now=dt.datetime.now(),
    )
    write_text_atomic(report, text)
    log.info("レポートを書きました: %s", report)

    print(
        f"check: {loaded.config.name} → {result.worst.label}"
        f"（NG {result.count(Level.NG)}・要確認 {result.count(Level.WARN)}・OK {result.count(Level.OK)}）"
    )
    for f in result.findings:
        if f.level is not Level.OK:
            print(f"  [{f.level.label}] {f.no} {f.item}: {f.message}")
    print(f"レポート: {report}")
    return EXIT_NG if result.worst is Level.NG else EXIT_OK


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
