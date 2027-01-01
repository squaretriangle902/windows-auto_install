@{
    # ===== Носитель =====
    # Метка тома флешки: по ней Deploy-ToUsb.ps1 находит цель,
    # если не указан -DriveLetter. Проверить: Get-Volume | ft DriveLetter,FileSystemLabel
    MediaLabel        = 'Win11_26H2'

    # ===== windowsPE: разметка и образ =====
    # ВНИМАНИЕ: диск с этим номером будет полностью очищен (WillWipeDisk).
    DiskNumber        = 0
    # Редакция из sources\install.wim. 1=Home, 2=Home N, 3=Home SL, 4=Education,
    # 5=Education N, 6=Pro, 7=Pro N, 8=Pro Education, 9=Pro Education N,
    # 10=Pro for Workstations, 11=Pro N for Workstations
    ImageIndex        = 6
    # Публичный generic-ключ (задаёт редакцию, НЕ активирует систему)
    ProductKey        = 'VK7JG-NPHTM-C97JM-9MPGT-3V66T'

    # ===== Язык =====
    # UILanguage обязан совпадать с языком медиа (sources\lang.ini)
    UILanguage        = 'en-US'
    SystemLocale      = 'en-US'
    UserLocale        = 'ru-RU'
    InputLocales      = '0409:00000409;0419:00000419'

    # ===== specialize =====
    # '*' = случайное имя компьютера
    ComputerName      = '*'
    TimeZone          = 'Russian Standard Time'
    Organization      = 'Denis'

    # ===== Локальная учётная запись =====
    UserName          = 'Denis'
    UserDisplayName   = 'Denis'
    # PasswordPlainText = $true  -> пароль в открытом виде (легко править)
    # PasswordPlainText = $false -> пароль в Base64 (маскировка, не шифрование)
    UserPassword      = 'Password'
    PasswordPlainText = $true
}
