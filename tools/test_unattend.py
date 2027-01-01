#!/usr/bin/env python3
"""Проверяет собранный answer-файл и, если указан --drive, сверяет его с флешкой.

Проверяется: XML well-formed, отсутствие необработанных токенов, обязательные
проходы и элементы. При --drive дополнительно: язык интерфейса из
sources\\lang.ini, наличие индекса образа в sources\\install.wim, конфликтующий
$OEM$\\$$\\Panther\\unattend.xml и актуальность задеплоенного файла (SHA-256).

Пример:
    python tools\\test_unattend.py
    python tools\\test_unattend.py --drive E
"""

from __future__ import annotations

import argparse
import ctypes
import functools
import hashlib
import os
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import ClassVar

REPO_ROOT = Path(__file__).resolve().parent.parent

UNATTEND_NS = {"u": "urn:schemas-microsoft-com:unattend"}
PASSES = ("windowsPE", "specialize", "oobeSystem")
TOKEN_RE = re.compile(r"\{\{[A-Za-z]+\}\}")

# XML-манифест лежит в метаданных ресурса в хвосте WIM, поэтому читаем только хвост
WIM_MANIFEST_TAIL = 4 * 1024 * 1024

DRIVE_REMOVABLE = 2
DEFAULT_BOOT_LABEL = "RUFUS_BOOT"
BOOT_VOLUME_MAX_BYTES = 64 * 1024 * 1024

REQUIRED_NODES = (
    (
        "WillWipeDisk",
        './/u:settings[@pass="windowsPE"]//u:DiskConfiguration/u:Disk/u:WillWipeDisk',
    ),
    (
        "CreatePartitions",
        './/u:settings[@pass="windowsPE"]//u:DiskConfiguration/u:Disk/u:CreatePartitions/u:CreatePartition',
    ),
    ("ImageInstall", './/u:settings[@pass="windowsPE"]//u:ImageInstall/u:OSImage'),
    ("InstallTo", './/u:settings[@pass="windowsPE"]//u:ImageInstall/u:OSImage/u:InstallTo'),
    ("AcceptEula", './/u:settings[@pass="windowsPE"]//u:UserData/u:AcceptEula'),
    ("ProductKey", './/u:settings[@pass="windowsPE"]//u:UserData/u:ProductKey/u:Key'),
    ("OOBE", './/u:settings[@pass="oobeSystem"]//u:OOBE'),
    ("LocalAccount", './/u:settings[@pass="oobeSystem"]//u:LocalAccounts/u:LocalAccount'),
    (
        "FirstLogonCommands",
        './/u:settings[@pass="oobeSystem"]//u:FirstLogonCommands/u:SynchronousCommand',
    ),
)


class Reporter:
    """Счётчики и цветной вывод в стиле прежнего PowerShell-скрипта."""

    LABELS: ClassVar[dict[str, str]] = {"ok": "[ok   ]", "warn": "[warn ]", "error": "[error]"}
    COLORS: ClassVar[dict[str, str]] = {"ok": "\x1b[32m", "warn": "\x1b[33m", "error": "\x1b[31m"}
    RESET: ClassVar[str] = "\x1b[0m"

    def __init__(self) -> None:
        self.errors = 0
        self.warnings = 0
        self._color = _ansi_supported()

    def _write(self, level: str, message: str) -> None:
        label = self.LABELS[level]
        if self._color:
            print(f"{self.COLORS[level]}{label}{self.RESET} {message}")
        else:
            print(f"{label} {message}")

    def ok(self, message: str) -> None:
        self._write("ok", message)

    def warn(self, message: str) -> None:
        self.warnings += 1
        self._write("warn", message)

    def error(self, message: str) -> None:
        self.errors += 1
        self._write("error", message)


@functools.lru_cache(maxsize=1)
def _ansi_supported() -> bool:
    """ANSI-коды работают, только если консоль их понимает."""
    if not sys.stdout.isatty():
        return False
    if os.name != "nt":
        return True
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        handle = kernel32.GetStdHandle(-11)  # STD_OUTPUT_HANDLE
        mode = ctypes.c_uint32()
        if not kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            return False
        return bool(kernel32.SetConsoleMode(handle, mode.value | 0x0004))  # ENABLE_VIRTUAL_TERMINAL_PROCESSING
    except (AttributeError, OSError):
        return False


def read_wim_images(path: Path) -> list[tuple[int, str]]:
    """Читает список образов из XML-манифеста WIM (без DISM и прав администратора).

    Метаданные ресурса лежат в конце файла в UTF-16LE, поэтому берём хвост,
    выравниваем начало по границе двух байт и разбираем последний <WIM>...</WIM>.
    """
    length = path.stat().st_size
    tail = min(WIM_MANIFEST_TAIL, length)
    start = length - tail
    if start % 2:
        start += 1
        tail -= 1

    with path.open("rb") as handle:
        handle.seek(start)
        data = handle.read(tail)

    text = data[: len(data) - (len(data) % 2)].decode("utf-16-le", errors="replace")

    opening = text.rfind("<WIM>")
    if opening < 0:
        return []
    xml_text = text[opening:]
    closing = xml_text.find("</WIM>")
    if closing > 0:
        xml_text = xml_text[: closing + len("</WIM>")]

    manifest = ET.fromstring(xml_text)

    images: list[tuple[int, str]] = []
    for element in manifest.findall("IMAGE"):
        index = element.get("INDEX") or element.findtext("INDEX") or "0"
        name = element.findtext("NAME") or ""
        images.append((int(index), name))
    return images


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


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


def find_boot_partition(media_root: Path, label: str = DEFAULT_BOOT_LABEL) -> Path | None:
    """Маленький FAT-раздел схемы Rufus UEFI:NTFS, если он есть."""
    if os.name != "nt":
        return None
    kernel32 = _kernel32()
    media = str(media_root).rstrip("\\").casefold()
    for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
        root = f"{letter}:\\"
        if kernel32.GetDriveTypeW(root) != DRIVE_REMOVABLE:
            continue
        name = ctypes.create_unicode_buffer(261)
        file_system = ctypes.create_unicode_buffer(261)
        if not kernel32.GetVolumeInformationW(root, name, 261, None, None, None, file_system, 261):
            continue
        if root.rstrip("\\").casefold() == media:
            continue
        if label and name.value.casefold() == label.casefold():
            return Path(root)
        total = ctypes.c_ulonglong()
        kernel32.GetDiskFreeSpaceExW(root, None, ctypes.byref(total), None)
        if file_system.value.upper().startswith("FAT") and total.value <= BOOT_VOLUME_MAX_BYTES:
            return Path(root)
    return None


def check_boot_partition(
    report: Reporter, media_root: Path, answer_file: Path, override: Path | None
) -> None:
    """Вторая копия answer-файла на загрузочном разделе — на ней спотыкаются прошивки."""
    partition = override if override is not None else find_boot_partition(media_root)
    if partition is None:
        return

    deployed = partition / "autounattend.xml"
    if not deployed.is_file():
        report.warn(
            f"В загрузочном разделе {partition} нет autounattend.xml — на части прошивок "
            "Setup начнётся с экрана выбора языка (запустите tools/deploy_to_usb.py)"
        )
    elif sha256(deployed) == sha256(answer_file):
        report.ok(f"autounattend.xml есть и в загрузочном разделе {partition}")
    else:
        report.warn(
            f"autounattend.xml в загрузочном разделе {partition} устарел — "
            "запустите tools/deploy_to_usb.py"
        )


def check_answer(report: Reporter, document: ET.Element, raw: str) -> None:
    if TOKEN_RE.search(raw):
        report.error("В файле остались необработанные токены {{...}}")
    else:
        report.ok("Токенов не осталось")

    for name in PASSES:
        if document.find(f'.//u:settings[@pass="{name}"]', UNATTEND_NS) is not None:
            report.ok(f'pass "{name}"')
        else:
            report.error(f'Нет settings pass="{name}"')

    for name, path in REQUIRED_NODES:
        if document.find(path, UNATTEND_NS) is not None:
            report.ok(name)
        else:
            report.error(f"Отсутствует обязательный элемент: {name}")

    # ---------------------------- предупреждения ----------------------------
    if "HideLocalAccountScreen" in raw:
        report.warn(
            "HideLocalAccountScreen действует только в Windows Server, "
            "в клиентской Win11 игнорируется"
        )
    if "BypassNRO" in raw:
        report.warn(
            "BypassNRO в сборках 24H2+ не работает: на экране сети нажмите Shift+F10 "
            "и введите start ms-cxh:localonly"
        )

    wipe = document.find(
        './/u:settings[@pass="windowsPE"]//u:DiskConfiguration/u:Disk/u:WillWipeDisk',
        UNATTEND_NS,
    )
    if wipe is not None and (wipe.text or "").strip().lower() == "true":
        report.warn("WillWipeDisk=true: все данные на диске из DiskID будут уничтожены")
    if "<Password>" not in raw:
        report.warn(
            "Учётная запись создаётся без пароля: локальный вход без ввода пароля, "
            "Windows может предложить настроить PIN"
        )


def check_ui_language(report: Reporter, document: ET.Element, raw: str, media_root: Path) -> None:
    node = document.find(
        './/u:component[@name="Microsoft-Windows-International-Core-WinPE"]/u:UILanguage',
        UNATTEND_NS,
    )
    if node is None:
        report.error("В answer-файле нет UILanguage для windowsPE")
        return

    language = node.text or ""

    first = re.search(r"<UILanguage>([^<]+)</UILanguage>", raw)
    if first and first.group(1) != language:
        report.warn(
            f"UILanguage в windowsPE и oobeSystem различаются: {language} / {first.group(1)}"
        )

    lang_ini = media_root / "sources" / "lang.ini"
    if not lang_ini.is_file():
        return

    try:
        lang_text = lang_ini.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        report.warn(f"Не удалось прочитать sources\\lang.ini: {exc}")
        return

    if re.search(rf"(?im)^\s*{re.escape(language)}\s*=", lang_text):
        report.ok(f'UILanguage "{language}" есть в sources\\lang.ini')
    else:
        report.error(
            f'UILanguage "{language}" отсутствует в sources\\lang.ini — установка не стартует'
        )


def check_image_index(report: Reporter, document: ET.Element, install_wim: Path) -> None:
    image_index = 0
    image_name = ""

    metadata = document.findall(
        './/u:settings[@pass="windowsPE"]//u:ImageInstall/u:OSImage/u:InstallFrom/u:MetaData',
        UNATTEND_NS,
    )
    for entry in metadata:
        key = entry.findtext("u:Key", default="", namespaces=UNATTEND_NS)
        value = entry.findtext("u:Value", default="", namespaces=UNATTEND_NS).strip()
        if key == "/IMAGE/INDEX":
            try:
                image_index = int(value)
            except ValueError:
                image_index = 0
        elif key == "/IMAGE/NAME":
            image_name = value

    if not install_wim.is_file():
        return

    try:
        images = read_wim_images(install_wim)
    except (OSError, ET.ParseError, ValueError) as exc:
        report.warn(f"Сверка с install.wim не удалась: {exc}")
        return

    if not images:
        report.warn("Не удалось прочитать манифест install.wim — сверка редакции пропущена")
    elif image_index > 0:
        names = [name for index, name in images if index == image_index]
        if names:
            report.ok(f"ImageIndex {image_index} = {names[0]}")
        else:
            report.error(
                f"ImageIndex {image_index} отсутствует в install.wim "
                f"(всего образов: {len(images)})"
            )
    elif image_name:
        if any(name.casefold() == image_name.casefold() for _, name in images):
            report.ok(f"ImageName {image_name}")
        else:
            report.error(f'ImageName "{image_name}" отсутствует в install.wim')


def check_media(
    report: Reporter,
    document: ET.Element,
    raw: str,
    answer_file: Path,
    drive: str,
    boot_partition: Path | None = None,
) -> None:
    media_root = Path(drive.strip().rstrip(":\\") + ":\\")
    print()
    print(f"Медиа: {media_root}")

    if not media_root.is_dir():
        report.error(f"Диск {media_root} недоступен")
        return

    install_wim = media_root / "sources" / "install.wim"
    if not install_wim.is_file():
        report.error("На медиа нет sources\\install.wim")

    check_ui_language(report, document, raw, media_root)
    check_image_index(report, document, install_wim)

    # Конфликтующий answer-файл перекрывает specialize/oobeSystem
    legacy = media_root / "sources" / "$OEM$" / "$$" / "Panther" / "unattend.xml"
    if legacy.is_file():
        report.warn(
            f"Найден конфликтующий {legacy} — удалите или переименуйте "
            "(deploy_to_usb.py делает это сам)"
        )

    # Актуальность задеплоенного файла
    deployed = media_root / "autounattend.xml"
    if deployed.is_file():
        if sha256(answer_file) == sha256(deployed):
            report.ok("На флешке актуальный autounattend.xml")
        else:
            report.warn(
                "autounattend.xml на флешке отличается от dist — запустите tools/deploy_to_usb.py"
            )
    else:
        report.warn("На флешке нет autounattend.xml")

    oem_script = media_root / "sources" / "$OEM$" / "$$" / "Setup" / "Scripts" / "SetupComplete.cmd"
    if oem_script.is_file():
        report.ok("SetupComplete.cmd задеплоен")
    else:
        report.warn("SetupComplete.cmd не найден на флешке — payload не развёрнут")

    check_boot_partition(report, media_root, answer_file, boot_partition)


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
        description="Проверяет собранный answer-файл и сверяет его с флешкой."
    )
    parser.add_argument(
        "--answer",
        type=Path,
        default=REPO_ROOT / "dist" / "autounattend.xml",
        help="answer-файл (по умолчанию dist/autounattend.xml)",
    )
    parser.add_argument(
        "--drive",
        default="",
        help="буква диска для сверки с медиа, например E",
    )
    parser.add_argument(
        "--boot-partition",
        type=Path,
        default=None,
        help="загрузочный раздел для проверки копии answer-файла (по умолчанию — автоопределение)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    _configure_console()
    args = parse_args(argv)
    report = Reporter()

    print(f"Файл: {args.answer}")
    if not args.answer.is_file():
        print(
            f"[error] Не найден {args.answer}. Сначала запустите tools/build_unattend.py",
            file=sys.stderr,
        )
        return 1

    raw_bytes = args.answer.read_bytes()
    raw = raw_bytes.decode("utf-8-sig", errors="replace")

    document: ET.Element | None = None
    try:
        document = ET.fromstring(raw_bytes)
        report.ok("XML well-formed")
    except ET.ParseError as exc:
        report.error(f"XML не парсится: {exc}")

    if document is None:
        print()
        print(f"Итог: ошибок {report.errors}, предупреждений {report.warnings}")
        return 1

    check_answer(report, document, raw)

    if args.drive:
        check_media(report, document, raw, args.answer, args.drive, args.boot_partition)

    print()
    print(f"Итог: ошибок {report.errors}, предупреждений {report.warnings}")
    return 1 if report.errors else 0


if __name__ == "__main__":
    sys.exit(main())
