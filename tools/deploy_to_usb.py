#!/usr/bin/env python3
"""Раскладывает собранный answer-файл и payload на загрузочную флешку.

Цель ищется в порядке: --target, --drive, метка тома MediaLabel из
config/settings.toml. Перед копированием проверяется, что перед нами
действительно медиа Windows 11 (sources\\install.wim, sources\\boot.wim,
efi\\boot\\bootx64.efi, bootmgr).

Копируются два дерева:
    payload\\oem           -> <медиа>\\sources\\$OEM$   (SetupComplete.cmd и твики)
    payload\\winpe-drivers -> <медиа>\\$WinPEDriver$    (драйверы для WinPE)
Файлы-заглушки .gitkeep пропускаются.

Пример:
    python tools\\deploy_to_usb.py --dry-run
    python tools\\deploy_to_usb.py
    python tools\\deploy_to_usb.py --drive E
"""

from __future__ import annotations

import argparse
import ctypes
import functools
import os
import re
import shutil
import subprocess
import sys
import tomllib
import xml.etree.ElementTree as ET
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT_DIR = Path(__file__).resolve().parent

ANSWER_FILE = REPO_ROOT / "dist" / "autounattend.xml"

DRIVE_REMOVABLE = 2
SKIP_FILES = frozenset({".gitkeep"})
TOKEN_RE = re.compile(r"\{\{[A-Za-z]+\}\}")

REQUIRED_MEDIA_FILES = (
    Path("sources") / "install.wim",
    Path("sources") / "boot.wim",
    Path("efi") / "boot" / "bootx64.efi",
    Path("bootmgr"),
)


class DeployError(Exception):
    """Ошибка, при которой деплой прекращается с кодом 1."""


@functools.lru_cache(maxsize=1)
def _kernel32() -> ctypes.WinDLL:
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetDriveTypeW.argtypes = [ctypes.c_wchar_p]
    kernel32.GetDriveTypeW.restype = ctypes.c_uint
    kernel32.GetVolumeInformationW.argtypes = [
        ctypes.c_wchar_p,
        ctypes.c_wchar_p,
        ctypes.c_uint,
        ctypes.POINTER(ctypes.c_uint),
        ctypes.POINTER(ctypes.c_uint),
        ctypes.POINTER(ctypes.c_uint),
        ctypes.c_wchar_p,
        ctypes.c_uint,
    ]
    kernel32.GetVolumeInformationW.restype = ctypes.c_int
    return kernel32


def _require_windows() -> None:
    if os.name != "nt":
        raise DeployError(
            "поиск флешки по метке тома и проверка типа диска работают только в Windows; "
            "укажите --target и --force"
        )


def drive_type(root: str) -> int:
    return _kernel32().GetDriveTypeW(root)


def volume_label(root: str) -> str | None:
    """Метка тома или None, если диск не готов (нет носителя, пустой привод)."""
    label = ctypes.create_unicode_buffer(261)
    file_system = ctypes.create_unicode_buffer(261)
    ok = _kernel32().GetVolumeInformationW(root, label, 261, None, None, None, file_system, 261)
    return label.value if ok else None


def removable_drives() -> list[tuple[str, str]]:
    """Готовые съёмные диски: [(корень, метка тома)]."""
    found: list[tuple[str, str]] = []
    for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
        root = f"{letter}:\\"
        if drive_type(root) != DRIVE_REMOVABLE:
            continue
        label = volume_label(root)
        if label is None:
            continue
        found.append((root, label))
    return found


def is_removable(path: Path) -> bool:
    _require_windows()
    drive = path.drive
    if not drive:
        return False
    return drive_type(drive + "\\") == DRIVE_REMOVABLE


def load_config(path: Path) -> dict[str, object]:
    try:
        with path.open("rb") as handle:
            return tomllib.load(handle)
    except FileNotFoundError:
        raise DeployError(f"не найден {path}") from None
    except tomllib.TOMLDecodeError as exc:
        raise DeployError(f"синтаксис TOML в {path}: {exc}") from None
    except OSError as exc:
        raise DeployError(f"не читается {path}: {exc}") from None


def resolve_target(root: Path | None, letter: str, label: str) -> Path:
    if root is not None:
        resolved = root.expanduser().resolve()
        if not resolved.is_dir():
            raise DeployError(f"каталог {root} не существует")
        return resolved

    if letter:
        drive = Path(letter.strip().rstrip(":\\") + ":\\")
        if not drive.is_dir():
            raise DeployError(f"диск {drive} недоступен")
        return drive

    _require_windows()
    removable = removable_drives()
    matches = [path for path, found in removable if found.casefold() == label.casefold()]

    if not matches:
        available = ", ".join(f"{path} [{found}]" for path, found in removable)
        raise DeployError(
            f'не найдена флешка с меткой "{label}". '
            f"Доступно: {available or 'нет готовых съёмных дисков'}. "
            "Укажите --drive или --target."
        )
    if len(matches) > 1:
        raise DeployError(f'несколько съёмных дисков с меткой "{label}". Укажите --drive.')
    return Path(matches[0])


def copy_payload_tree(source: Path, destination: Path, dry_run: bool) -> int:
    """Копирует дерево по файлам, чтобы пропускать .gitkeep и показывать, что легло на носитель."""
    if not source.is_dir():
        return 0

    files = sorted(path for path in source.rglob("*") if path.is_file() and path.name not in SKIP_FILES)
    for path in files:
        relative = path.relative_to(source)
        target = destination / relative
        if not dry_run:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)
        print(f"      {relative}")
    return len(files)


def deploy_files(target: Path, answer_file: Path, dry_run: bool) -> None:
    prefix = "[whatif] " if dry_run else ""

    answer_target = target / "autounattend.xml"
    if not dry_run:
        shutil.copy2(answer_file, answer_target)
    print(f"{prefix}  + {answer_target}")

    oem_target = target / "sources" / "$OEM$"
    oem_count = copy_payload_tree(REPO_ROOT / "payload" / "oem", oem_target, dry_run)
    if oem_count:
        print(f"{prefix}  + {oem_target} ({oem_count} файл(ов))")
    else:
        print(f"{prefix}  ~ payload/oem пуст — копировать нечего")

    winpe_target = target / "$WinPEDriver$"
    winpe_count = copy_payload_tree(REPO_ROOT / "payload" / "winpe-drivers", winpe_target, dry_run)
    if winpe_count:
        print(f"{prefix}  + {winpe_target} ({winpe_count} файл(ов))")
    else:
        print(f"{prefix}  ~ payload/winpe-drivers пуст — драйверы для WinPE не добавлены")

    # $OEM$\$$\Panther\unattend.xml перекрывает specialize/oobeSystem из autounattend.xml
    legacy = oem_target / "$$" / "Panther" / "unattend.xml"
    if legacy.is_file():
        backup = legacy.parent / (legacy.name + ".bak")
        if dry_run:
            print(f"{prefix}  ~ {legacy} -> {backup.name}")
        else:
            os.replace(legacy, backup)
            print(f"[warn ] Конфликтующий {legacy} переименован в {backup}")

    if dry_run:
        print("[whatif] Изменения не вносились")
        return

    # ---------------------------- пост-проверка ----------------------------
    raw = answer_target.read_bytes()
    try:
        ET.fromstring(raw)
    except ET.ParseError as exc:
        raise DeployError(f"на цели битый XML: {exc}") from None
    if TOKEN_RE.search(raw.decode("utf-8-sig", errors="replace")):
        raise DeployError("на цель попал файл с необработанными токенами")
    print("[ok] Деплой завершён, XML на цели корректен")


def deploy(args: argparse.Namespace) -> None:
    config = load_config(args.config)

    if not args.skip_build:
        builder = SCRIPT_DIR / "build_unattend.py"
        if not builder.is_file():
            raise DeployError(f"не найден {builder}")
        result = subprocess.run([sys.executable, str(builder)], check=False)
        if result.returncode != 0:
            raise DeployError("сборка answer-файла завершилась с ошибкой")

    if not ANSWER_FILE.is_file():
        raise DeployError(f"нет {ANSWER_FILE}. Запустите tools/build_unattend.py")

    target = resolve_target(args.target, args.drive, str(config.get("MediaLabel", "")))
    print(f"Цель: {target}")

    for relative in REQUIRED_MEDIA_FILES:
        if not (target / relative).exists():
            raise DeployError(f"это не похоже на медиа Windows 11: отсутствует {relative}")

    if not is_removable(target) and not args.force:
        raise DeployError(
            f"цель {target} не является съёмным диском. Если это осознанно, повторите с --force."
        )

    deploy_files(target, ANSWER_FILE, args.dry_run)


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


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Раскладывает autounattend.xml и payload на загрузочную флешку."
    )
    parser.add_argument("--drive", default="", help="буква диска цели, например E")
    parser.add_argument(
        "--target",
        type=Path,
        default=None,
        help="корень медиа: для тестов, смонтированного ISO и нестандартных случаев",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=REPO_ROOT / "config" / "settings.toml",
        help="настройки (по умолчанию config/settings.toml)",
    )
    parser.add_argument(
        "--skip-build",
        action="store_true",
        help="не пересобирать dist/autounattend.xml перед деплоем",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="разрешить запись в НЕ съёмный диск",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="показать, что будет скопировано, ничего не меняя",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    _configure_console()
    args = parse_args(argv)
    try:
        deploy(args)
    except DeployError as exc:
        print(f"[error] {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
