# Tablet Screen

Use um tablet Android como **monitor estendido** do Ubuntu, pelo cabo USB.

O PC cria um monitor virtual no GNOME, codifica a imagem em H.264 e envia ao app no tablet.
O toque no tablet volta para o PC. Nada é exposto na rede.

```
┌──────────── Ubuntu (GNOME Wayland) ────────────┐        ┌──── Tablet Android ────┐
│ Mutter: monitor virtual → PipeWire → GStreamer │  USB   │ app: MediaCodec → tela │
│                          (H.264 por hardware)  │ ─────▶ │                        │
│ Mutter: toque  ◀───────── tablet_screen.py     │ ◀───── │ eventos de toque       │
└────────────────────────────────────────────────┘  adb   └────────────────────────┘
```

## Compatibilidade

| Item | Suportado |
|------|-----------|
| Sessão gráfica | **GNOME em Wayland** (padrão do Ubuntu) |
| Não funciona em | sessão X11/Xorg, Kubuntu (KDE), Xubuntu (XFCE), Lubuntu, Windows, macOS |
| Ubuntu | 22.04 ou mais novo |
| Tablet | Android 8.0 ou mais novo, com depuração USB |

O monitor virtual é criado por uma API D-Bus do Mutter (o gerenciador de janelas do GNOME).
Por isso outros ambientes gráficos não são suportados.

### O que foi testado de fato

| Ambiente | Instalação e encoder | Uso real com tablet |
|----------|----------------------|---------------------|
| Ubuntu 26.04, GNOME 50, NVIDIA GTX 1650 + Intel, Galaxy Tab S6 Lite (Android 13) | ✅ | ✅ |
| Ubuntu 24.04 (contêiner, sem GPU) | ✅ `x264enc` | ❌ não testado |
| Ubuntu 22.04 (contêiner, sem GPU) | ✅ `x264enc` | ❌ não testado |
| GPUs Intel/AMD via VA-API | ❌ não testado | ❌ não testado |

## Instalação

### 1. PC

```bash
git clone git@github.com:tiagomatana/tablet-screen.git
cd tablet-screen
./install.sh
```

Confirme que a sessão é Wayland: `echo $XDG_SESSION_TYPE` deve responder `wayland`.
Se responder `x11`, saia da sessão e, na tela de login, escolha a sessão **Ubuntu** (engrenagem no canto).

#### Alternativa: sem instalar nada

O Ubuntu Desktop já traz Python, GStreamer e PipeWire; só o `adb` costuma faltar. O `run.sh` usa o `adb`
do sistema e, se não houver, baixa o portátil do Google para `.platform-tools/`, sem `sudo`
(sujeito aos [termos do Android SDK](https://developer.android.com/studio/terms)):

```bash
./run.sh
```

Se faltarem pacotes do GStreamer, o `run.sh` também os baixa do repositório do Ubuntu e extrai em
`.deps/`, sem instalar no sistema. Pode passar de 500 MB numa instalação muito enxuta. Depois de
atualizar o Ubuntu, apague `.deps/` para baixar de novo.

Se `.platform-tools/adb devices` mostrar `no permissions`, faltam as regras USB: `sudo apt install adb`.
Sem git, baixe o projeto com:

```bash
wget -qO- https://github.com/tiagomatana/tablet-screen/archive/refs/heads/main.tar.gz | tar xz
```

### 2. Tablet: ativar a depuração USB

1. Configurações → Sobre o tablet → Informações de software.
2. Toque 7 vezes em **Número de compilação**.
3. Volte, abra **Opções do desenvolvedor** e ligue **Depuração USB**.
4. Conecte o cabo e aceite **Permitir depuração USB** (marque "sempre permitir").

Confira no PC: `adb devices` deve listar o aparelho como `device` (não `unauthorized`).

### 3. Compilar e instalar o app

**APK pronto:** baixe `tablet-screen-1.0.apk` em
[Releases](https://github.com/tiagomatana/tablet-screen/releases) e instale com
`adb install tablet-screen-1.0.apk`. Se preferir compilar, siga abaixo.

Requisitos: JDK 17 ou mais novo (`sudo apt install openjdk-21-jdk`; no 22.04 use `openjdk-17-jdk`) e o
Android SDK com `platforms;android-35` e `build-tools;34.0.0`.

Para o SDK, baixe as *command line tools* em <https://developer.android.com/studio#command-tools>,
extraia em `~/Android/Sdk/cmdline-tools/latest` e rode (isso envolve aceitar a
[licença do SDK](https://developer.android.com/studio/terms)):

```bash
~/Android/Sdk/cmdline-tools/latest/bin/sdkmanager "platforms;android-35" "build-tools;34.0.0" "platform-tools"
```

Depois:

```bash
cd android
echo "sdk.dir=$HOME/Android/Sdk" > local.properties
./gradlew assembleDebug
adb install -r app/build/outputs/apk/debug/app-debug.apk
```

Também dá para abrir a pasta `android/` no Android Studio e clicar em *Run*.

## Uso

```bash
./run.sh          # ou: python3 host/tablet_screen.py
```

Abra o app **Tablet Screen** no tablet. A ordem não importa: o app tenta reconectar a cada segundo.

- **Posição do monitor:** Configurações → Telas.
- **Encerrar:** `Ctrl+C` no PC. Sair do app também remove o monitor.
- **Cabo:** ao reconectar, o host refaz o encaminhamento USB sozinho.
- **Mais de um aparelho Android conectado:** escolha um com `adb devices` e
  `ANDROID_SERIAL=<serial> python3 host/tablet_screen.py`.

O GNOME mostra o indicador de compartilhamento de tela enquanto o tablet está conectado. É esperado.

### Iniciar junto com a sessão (opcional)

`~/.config/systemd/user/tablet-screen.service`, ajustando o caminho:

```ini
[Unit]
Description=Tablet Screen host
PartOf=graphical-session.target
After=graphical-session.target

[Service]
ExecStart=/usr/bin/python3 -u %h/tablet-screen/host/tablet_screen.py
Restart=on-failure

[Install]
WantedBy=graphical-session.target
```

```bash
systemctl --user daemon-reload
systemctl --user enable --now tablet-screen
journalctl --user -u tablet-screen -f   # ver o que está acontecendo
```

## Ajustes

No topo de `host/tablet_screen.py`:

| Constante | Padrão | Efeito |
|-----------|--------|--------|
| `SCALE` | `0.8` | Tamanho do monitor em relação à tela do tablet. `1.0` é mais nítido e mais lento; `0.67` é mais leve e menos nítido. |
| `BITRATE_KBPS` | `20000` | Qualidade da imagem. Aumente se o texto ficar borrado em movimento. |
| `FPS` | `60` | Taxa máxima de quadros. |

O encoder é escolhido sozinho, testando nesta ordem: NVIDIA (`nvh264enc`), Intel/AMD
(`vah264enc`, `vah264lpenc`, `vaapih264enc`) e CPU (`x264enc`, `openh264enc`).
O escolhido aparece na linha `encoder:` ao iniciar.

## Desempenho

Medido na máquina de referência, com uma animação em tela cheia:

| Situação | Quadros por segundo no tablet |
|----------|-------------------------------|
| App desenhando com OpenGL | ~52 |
| App desenhando com Vulkan | ~30 |
| Decodificação no tablet | 7 ms por quadro |

## Limitações conhecidas

- **Apps em Vulkan** (padrão dos apps GNOME recentes) ficam perto de 30 fps no tablet. Parte disso é o custo
  de manter o ponteiro atualizado (sem isso mediam ~38 fps, mas o ponteiro congelava).
  Para um app específico, `GSK_RENDERER=gl nome-do-app` usa OpenGL.
- **Depois de mover o monitor em Configurações → Telas**, o ponteiro pode levar alguns segundos para voltar
  a atualizar. Se não voltar, feche e abra o app.
- **Ponteiro:** ele faz parte do vídeo, então tem o atraso do vídeo (alguns quadros).
- Sem Wi-Fi, áudio, pressão de caneta ou mais de um tablet.
- A API do Mutter é interna do GNOME: uma atualização grande pode quebrar o host.

## Solução de problemas

| Sintoma | O que fazer |
|---------|-------------|
| App fica em "Aguardando o PC…" | O host está rodando? `adb devices` mostra `device`? `adb reverse --list` mostra `tcp:27183`? |
| `adb devices` mostra `unauthorized` | Desbloqueie o tablet e aceite o aviso. Se não aparecer: `adb kill-server && adb start-server`. |
| `adb devices` não lista nada | Troque o cabo (alguns só carregam) e confira a Depuração USB. |
| `missing GStreamer elements` | Rode `./install.sh`. |
| `no working H.264 encoder` | `sudo apt install gstreamer1.0-plugins-ugly`. |
| `X11 session` | Entre na sessão Wayland (ver Instalação). |
| Imagem travando | Veja a linha `encoder:`; se for `x264enc` (CPU), reduza `SCALE`. |
| Erro de D-Bus citando `org.gnome.Mutter` | O ambiente não é GNOME Wayland. |

## Desenvolvimento

```bash
cd host && python3 -m unittest        # testes do protocolo e das escolhas do host
cd android && ./gradlew assembleDebug # compila o app
```

Protocolo, decisões técnicas e armadilhas do Mutter: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Licença

[MIT](LICENSE)
