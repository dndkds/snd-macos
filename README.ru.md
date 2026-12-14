# snd-macos

Системный параметрический эквалайзер для macOS с управлением из терминала.

`snd` заводит весь системный звук в [BlackHole](https://github.com/ExistentialAudio/BlackHole),
обрабатывает его в [CamillaDSP](https://github.com/HEnquist/camilladsp) и отдаёт
на реальное устройство вывода. Пресеты, полосы, усиление и маршрутизация —
через короткий CLI и фоновую службу пользователя.

```
приложения ──▶ BlackHole 2ch (системный выход)
                   │
              CamillaDSP  (EQ, шелфы, HP/LP, preamp, loudness)
                   │
              USB DAC / динамики / наушники
                   │
              sndd  ◀──▶  snd   (unix-сокет, JSON)
```

## Возможности

- Эквалайзер для всего системного звука: музыка, видео, браузер, звонки.
- Параметрические полосы (peaking, шелфы, HP/LP, notch, bandpass, allpass),
  preamp, loudness-компенсация в пресетах.
- Мгновенное переключение пресетов и правка полос из терминала.
- Автопресеты по устройству: воткнул наушники — применился нужный пресет,
  системный выход вернулся на BlackHole.
- Служба и движок перезапускаются автоматически.
- Без kext и root-демона: всё работает от твоего пользователя.

## Требования

- macOS 12+ (проверено на Ventura 13, Intel; Apple Silicon поддерживается).
- Python 3.9+ и PyYAML (installer поставит PyYAML в user site-packages).
- Xcode Command Line Tools (`xcode-select --install`) — нужен `swiftc`.
- BlackHole 2ch.
- CamillaDSP 4.1.3 — скачивается installer'ом, SHA256 зафиксирован.

## Установка

### 1. BlackHole

Единственный шаг с `sudo`:

```bash
curl -fL -o /tmp/BlackHole2ch-0.7.1.pkg \
  https://existential.audio/downloads/BlackHole2ch-0.7.1.pkg
echo "57b540f27a3e29c37e310e01bee0fdfab76733087e47f997ef9dccf851400dcf  /tmp/BlackHole2ch-0.7.1.pkg" \
  | shasum -a 256 -c -
sudo installer -pkg /tmp/BlackHole2ch-0.7.1.pkg -target /
sudo killall coreaudiod
```

### 2. snd

```bash
git clone https://github.com/dndkds/snd-macos.git
cd snd-macos
./install.sh
```

Installer копирует файлы в `~/.local`, собирает CoreAudio-хелпер, скачивает
CamillaDSP, создаёт маленький `snd.app` (для идентичности в запросе доступа к
микрофону), ставит LaunchAgent и запускает службу.

### 3. Доступ к микрофону

Захват из BlackHole считается доступом к микрофону. macOS должна спросить
разрешение для **snd** — разреши. Без этого движок работает, но получает тишину.

Если запроса не было: Системные настройки → Конфиденциальность → Микрофон →
включить **snd**. Если приложения нет в списке, запусти демон один раз из терминала:

```bash
snd down
"$HOME/Library/Application Support/snd/snd.app/Contents/MacOS/SndDaemon"
# подтверди запрос, затем Ctrl-C
snd up
```

### 4. Проверка

```bash
snd doctor
snd status
```

## Быстрый старт

```bash
snd preset list
snd preset use bass
snd band add 3.2k -4.5 q1.2
snd shelf low 80 +2 12
snd preamp -4
snd vol 40
```

## Команды

| Команда | Что делает |
|---|---|
| `snd status` / `snd doctor` | состояние и самодиагностика |
| `snd preset list/use/new/show/edit/rm` | пресеты |
| `snd band add <freq> <gain> [q]` | добавить полосу |
| `snd band set <idx> gain=-6` | изменить полосу |
| `snd band rm <idx>` / `snd band clear` | удалить полосы |
| `snd shelf low\|high <freq> <gain> [slope]` | шелф |
| `snd hp <freq> [q]` / `snd lp <freq> [q]` | срезы |
| `snd preamp <dB>` | preamp |
| `snd vol 40` / `40%` / `-6db` / `+2` | громкость |
| `snd mute` / `snd bypass` | mute / обход EQ |
| `snd device list\|set <name>` | устройство вывода |
| `snd reload` | переприменить пресет |
| `snd log [-f]` | логи |
| `snd up\|down\|restart\|panic` | управление службой |

## Пресеты

`~/.config/snd/presets/*.yaml`. Встроенные: `flat`, `bass`, `warm`, `bright`,
`voice`, `night`, `sub`, `ath-m20x`, `ath-m20x-sub`.

Свой пресет:

```yaml
name: mycurve
description: "Мои наушники"
preamp: -3.0
bands:
  - {type: peaking,  freq: 105,  gain: 3.5,  q: 0.7}
  - {type: peaking,  freq: 3200, gain: -4.5, q: 1.2}
  - {type: lowshelf, freq: 80,   gain: 2.0,  slope: 12}
  - {type: highpass, freq: 20,   q: 0.707}
loudness:            # опционально
  ref: -20
  high: 7
  low: 7
limiter:             # опционально, защита от клиппинга
  clip_limit: -0.5
  soft_clip: true
```

Если в пресете есть бусты — ставь отрицательный `preamp`; счётчик `clipped`
виден в `snd status`.

## Автопресеты по устройству

`~/.config/snd/config.yaml`:

```yaml
devices:
  - {match: "Наушники", preset: ath-m20x}
  - {match: "Headphones", preset: ath-m20x}
  - {match: "USB Audio CODEC", preset: flat}
  - {match: "*", preset: flat}
```

`match` — подстрока имени устройства без учёта регистра, `*` — запасной
вариант. После правки: `snd restart`.

## Громкость

- **Системные клавиши / ползунок** — входной уровень BlackHole, до EQ.
- **`snd vol`** — выходной фейдер CamillaDSP, после EQ, с плавным рампом.

## Как это работает

- `sndd` — LaunchAgent `local.snd`: держит CamillaDSP, следит за устройствами
  через `sndwatch`, отдаёт unix-сокет `~/.config/snd/snd.sock` (права 0600).
- `snd` — тонкий клиент, с движком напрямую не общается.
- Пресет рендерится в конфиг CamillaDSP и применяется по websocket; громкость
  идёт через фейдер, без перезапуска устройств.
- BlackHole 0.5+ умеет подстраивать частоту виртуального клока — дрейф
  компенсируется без лишнего ресемплинга.

## Диагностика

```bash
snd doctor
snd log -f
```

- **Нет звука** — `snd down` останавливает службу и возвращает прямой вывод.
- **Движок Running, но тишина** — доступ к микрофону.
- **`engine down`** — проверь `sndwatch list`, затем `snd restart`.
- **Клиппинг** — уменьши `snd preamp`.
- **Плеер в exclusive/hog mode** — обходит BlackHole и EQ.

## Безопасность

- Работает от пользователя: без root-демона и kext.
- Сокет управления — `0600` в домашней папке.
- Пресеты — инертные данные (частоты, усиления, Q), без исполнения кода.
- CamillaDSP качается по HTTPS с проверкой закреплённого SHA256.
- Единственный `sudo` — установка драйвера BlackHole, вручную.
- Installer не запускается от root и не правит shell-конфиги (только печатает
  строку для автодополнения).

## Удаление

```bash
./uninstall.sh          # пресеты и конфиг остаются
./uninstall.sh --purge  # удалить и их
```

BlackHole автоматически не удаляется — скрипт печатает команду.

## Благодарности

- [CamillaDSP](https://github.com/HEnquist/camilladsp)
- [BlackHole](https://github.com/ExistentialAudio/BlackHole)
- [AutoEQ](https://github.com/jaakkopasanen/AutoEq) и
  [Oratory1990](https://www.reddit.com/user/oratory1990) — замеры и профиль ATH-M20x.

## Лицензия

MIT. См. [LICENSE](LICENSE) и [THIRD_PARTY.md](THIRD_PARTY.md).
