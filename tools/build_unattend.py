#!/usr/bin/env python3
"""Собирает dist\\autounattend.xml из autounattend.template.xml и config\\settings.toml.

Единственный способ получить answer-файл для деплоя: dist перезаписывается
при каждой сборке. Правки вносим в шаблон и в настройки.

Пример:
    python tools\\build_unattend.py
"""

from __future__ import annotations

import argparse
import re
import sys
import tomllib
import xml.etree.ElementTree as ET
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

# Полный список токенов шаблона: лишний токен в шаблоне, которого нет здесь,
# роняет сборку ещё до записи файла.
TOKENS = (
    "UILanguage",
    "SystemLocale",
    "UserLocale",
    "InputLocales",
    "DiskNumber",
    "ImageIndex",
    "ProductKey",
    "Organization",
    "ComputerName",
    "TimeZone",
    "UserName",
    "UserDisplayName",
)

LEFTOVER_TOKEN = re.compile(r"\{\{[A-Za-z]+\}\}")

UTF8_BOM = b"\xef\xbb\xbf"


def _configure_console() -> None:
    """Кириллица в выводе: на консоли Windows уже UTF-8, а в пайпе — кодировка локали.

    Без этого вывод в файл или в другой процесс падает с UnicodeEncodeError.
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (OSError, ValueError):
            pass


class BuildError(Exception):
    """Ошибка, при которой сборка прекращается с кодом 1."""


def load_config(path: Path) -> dict[str, object]:
    try:
        with path.open("rb") as handle:
            return tomllib.load(handle)
    except FileNotFoundError:
        raise BuildError(f"не найден {path}") from None
    except tomllib.TOMLDecodeError as exc:
        raise BuildError(f"синтаксис TOML в {path}: {exc}") from None
    except OSError as exc:
        raise BuildError(f"не читается {path}: {exc}") from None


def load_template(path: Path) -> str:
    # newline="" обязателен: иначе universal newlines превратит CRLF шаблона
    # в LF, и answer-файл перестанет совпадать с исходником побайтово.
    # utf-8-sig срезает BOM шаблона — свой BOM пишем при сохранении, а не два.
    try:
        with path.open(encoding="utf-8-sig", newline="") as handle:
            return handle.read()
    except FileNotFoundError:
        raise BuildError(f"не найден {path}") from None
    except UnicodeDecodeError as exc:
        raise BuildError(f"шаблон не в UTF-8: {exc}") from None
    except OSError as exc:
        raise BuildError(f"не читается {path}: {exc}") from None


def render(template: str, config: dict[str, object]) -> str:
    missing = [key for key in TOKENS if key not in config]
    if missing:
        raise BuildError(f"в настройках нет ключей: {', '.join(missing)}")

    result = template
    for key in TOKENS:
        result = result.replace("{{" + key + "}}", str(config[key]))

    leftover = sorted(set(LEFTOVER_TOKEN.findall(result)))
    if leftover:
        raise BuildError(f"в шаблоне остались неизвестные токены: {', '.join(leftover)}")
    return result


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Собирает answer-файл для установки Windows 11 из шаблона и настроек."
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=REPO_ROOT / "config" / "settings.toml",
        help="настройки (по умолчанию config/settings.toml)",
    )
    parser.add_argument(
        "--template",
        type=Path,
        default=REPO_ROOT / "autounattend.template.xml",
        help="шаблон answer-файла (по умолчанию autounattend.template.xml)",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=REPO_ROOT / "dist" / "autounattend.xml",
        help="куда писать результат (по умолчанию dist/autounattend.xml)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    _configure_console()
    args = parse_args(argv)

    try:
        config = load_config(args.config)
        template = load_template(args.template)
        result = render(template, config)

        payload = result.encode("utf-8")
        # Well-formedness проверяем до записи, ровно как это делал парсер Setup
        try:
            ET.fromstring(payload)
        except ET.ParseError as exc:
            raise BuildError(f"XML не собирается: {exc}") from None

        args.output.parent.mkdir(parents=True, exist_ok=True)
        # Setup требует UTF-8 с BOM для не-ASCII содержимого шаблона
        args.output.write_bytes(UTF8_BOM + payload)
    except BuildError as exc:
        print(f"[error] {exc}", file=sys.stderr)
        return 1

    print(f"[build] {args.output}")
    print(
        f"        DiskID={config['DiskNumber']}  ImageIndex={config['ImageIndex']}  "
        f"User={config['UserName']}  UILanguage={config['UILanguage']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
