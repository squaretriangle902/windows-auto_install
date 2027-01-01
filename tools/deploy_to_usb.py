#!/usr/bin/env python3
r"""Раскладывает собранный answer-файл и payload на загрузочную флешку.

Цель ищется в порядке: --target, --drive, метка тома MediaLabel из
config/settings.toml. Перед копированием проверяется, что перед нами
действительно медиа Windows 11 (sources\\install.wim, sources\\boot.wim,
efi\\boot\\bootx64.efi, bootmgr).

Копируются два дерева:
    payload\oem           -> <медиа>\sources\$OEM$   (SetupComplete.cmd и твики)
    payload\winpe-drivers -> <медиа>\$WinPEDriver$    (драйверы для WinPE)
Файлы-заглушки .gitkeep пропускаются.

Answer-файл кладётся в оба раздела носителя: в корень медиа (NTFS) и,
если он есть, в маленький загрузочный FAT-раздел схемы Rufus UEFI:NTFS.
У части прошивок Windows Setup ищет autounattend.xml именно на загрузочном
разделе, и без этой копии установка начинается с экрана выбора языка.

Пример:
    python tools\deploy_to_usb.py --dry-run
    python tools\deploy_to_usb.py
    python tools\deploy_to_usb.py --drive E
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
from typing import NamedTuple

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT_DIR = Path(__file__).resolve().parent

ANSWER_FILE = REPO_ROOT / "dist" / "autounattend.xml"

DRIVE_REMOVABLE = 2
SKIP_FILES = frozenset({".gitkeep"})
TOKEN_RE = re.compile(r"\{\{[A-Za-z]+\}\}")

# Загрузочный раздел Rufus: 1 МБ FAT с драйвером UEFI:NTFS.
DEFAULT_BOOT_LABEL = "RUFUS_BOOT"
BOOT_VOLUME_MAX_BYTES = 64 * 1024 * 1024
REQUIRED_MEDIA_FILES = (
    Path("sources") / "install.wim",
    Path("sources") / "boot.wim",
    Path("efi") / "boot" / "bootx64.efi",
    Path("bootmgr"),
)


class DeployError(Exception):
    """Ошибка, при которой деплой прекращается с кодом 1."""


class Volume(NamedTuple):
    """Готовый съёмный том: корень, метка, файловая система, размер в байтах."""

    root: str
    label: str
    file_system: str
    size: int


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
    kernel32.GetDiskFreeSpaceExW.argtypes = [
        ctypes.c_wchar_p,
        ctypes.POINTER(ctypes.c_ulonglong),
        ctypes.POINTER(ctypes.c_ulonglong),
        ctypes.POINTER(ctypes.c_ulonglong),
    ]
    kernel32.GetDiskFreeSpaceExW.restype = ctypes.c_int
    return kernel32


def _require_windows() -> None:
    if os.name != "nt":
        raise DeployError(
            "поиск флешки по метке тома и проверка типа диска работают только в Windows; "
            "укажите --target и --force"
        )


def drive_type(root: str) -> int:
    return _kernel32().GetDriveTypeW(root)


def volume_info(root: str) -> Volume | None:
    """Сведения о готовом томе или None, если носителя нет (пустой привод, картридер)."""
    label = ctypes.create_unicode_buffer(261)
    file_system = ctypes.create_unicode_buffer(261)
    kernel32 = _kernel32()
    if not kernel32.GetVolumeInformationW(root, label, 261, None, None, None, file_system, 261):
        return None
    total = ctypes.c_ulonglong()
    if not kernel32.GetDiskFreeSpaceExW(root, None, ctypes.byref(total), None):
        total.value = 0
    return Volume(root, label.value, file_system.value, total.value)


def removable_drives() -> list[Volume]:
    """Готовые съёмные тома."""
    found: list[Volume] = []
    for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
        root = f"{letter}:\\"
        if drive_type(root) != DRIVE_REMOVABLE:
            continue
        volume = volume_info(root)
        if volume is None:
            continue
        found.append(volume)
    return found


def find_boot_partition(media_root: Path, label: str) -> Path | None:
    """Маленький FAT-раздел, с которого стартует UEFI:NTFS.

    Rufus кладёт драйвер UEFI:NTFS на отдельный том, и часть прошивок
    ищет autounattend.xml именно там, а не в корне NTFS-медиа.
    """
    _require_windows()
    media = str(media_root).rstrip("\\").casefold()
    for volume in removable_drives():
        if volume.root.rstrip("\\").casefold() == media:
            continue
        by_label = bool(label) and volume.label.casefold() == label.casefold()
        small_fat = volume.file_system.upper().startswith("FAT") and volume.size <= BOOT_VOLUME_MAX_BYTES
        if by_label or small_fat:
            return Path(volume.root)
    return None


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
    matches = [volume.root for volume in removable if volume.label.casefold() == label.casefold()]

    if not matches:
        available = ", ".join(f"{volume.root} [{volume.label}]" for volume in removable)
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


def deploy_files(target: Path, answer_file: Path, boot_partition: Path | None, dry_run: bool) -> None:
    prefix = "[whatif] " if dry_run else ""

    answer_target = target / "autounattend.xml"
    if not dry_run:
        shutil.copy2(answer_file, answer_target)
    print(f"{prefix}  + {answer_target}")

    # Копия в загрузочный раздел UEFI:NTFS: часть прошивок ищет answer-файл только там
    if boot_partition is not None:
        boot_target = boot_partition / "autounattend.xml"
        if not dry_run:
            shutil.copy2(answer_file, boot_target)
        print(f"{prefix}  + {boot_target} (загрузочный раздел)")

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

    deploy_files(target, ANSWER_FILE, resolve_boot_partition(args, target, config), args.dry_run)


def resolve_boot_partition(
    args: argparse.Namespace, target: Path, config: dict[str, object]
) -> Path | None:
    """Куда положить вторую копию answer-файла (загрузочный раздел UEFI:NTFS)."""
    if args.boot_partition is not None:
        partition = args.boot_partition.expanduser().resolve()
        if not partition.is_dir():
            raise DeployError(f"каталог {partition} не существует")
        return partition

    if args.no_boot_copy:
        return None

    label = str(config.get("BootPartitionLabel", DEFAULT_BOOT_LABEL))
    partition = find_boot_partition(target, label)
    if partition is None:
        print("[info] загрузочный FAT-раздел не найден — копия answer-файла не нужна")
    return partition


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
        "--boot-partition",
        type=Path,
        default=None,
        help="каталог загрузочного раздела для копии answer-файла (по умолчанию — автоопределение)",
    )
    parser.add_argument(
        "--no-boot-copy",
        action="store_true",
        help="не класть копию answer-файла в загрузочный раздел",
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
