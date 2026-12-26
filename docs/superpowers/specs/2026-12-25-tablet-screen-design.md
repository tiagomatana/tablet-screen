# Tablet como monitor estendido do Ubuntu (aprovado)

**Intenção:** usar o tablet Samsung como segundo monitor (estendido) do Ubuntu 26.04 / GNOME 50 Wayland, com app Android próprio.

**Objetivos:** monitor virtual a 80% da resolução do tablet (`SCALE`, ajustado por fluidez em 2026-12-25); vídeo com baixa latência; toque controla o ponteiro nesse monitor; reconexão automática.

**Fora da v1:** Wi-Fi, áudio, pressão de caneta, múltiplos tablets.

**Restrições:** USB via `adb reverse` (nada exposto na rede); sem driver de kernel nem dummy plug.

## Abordagens
1. **App próprio + script Python (escolhida).** Mutter D-Bus cria o monitor (`RecordVirtual`), GStreamer/NVENC codifica H.264, app Kotlin decodifica com MediaCodec. Baixa latência, pouco código; depende de API interna do GNOME.
2. GNOME Remote Desktop modo "estender" + cliente RDP. Zero código, sem app próprio, menos controle de latência.
3. Sunshine + Moonlight. Bom para vídeo, mas monitor estendido no Wayland exige gambiarra.

## A cargo de quem implementa
Protocolo do socket, bitrate, layout do projeto.

## Depois da aprovação
Ajustes feitos a partir de medições estão em `docs/ARCHITECTURE.md`.
