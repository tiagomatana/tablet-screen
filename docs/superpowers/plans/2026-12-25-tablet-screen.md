# Tablet Screen Implementation Plan

**Goal:** tablet Android como monitor estendido do Ubuntu via USB.
**Spec:** ../specs/2026-12-25-tablet-screen-design.md

## Protocolo (TCP 127.0.0.1:27183, `adb reverse`, big-endian)
- tablet -> PC, hello: `int32 width, int32 height`
- PC -> tablet: `int32 length` + access unit H.264 Annex B
- tablet -> PC, toque: `uint8 action (0 down, 1 move, 2 up), uint8 slot, float32 x, float32 y` (x, y em 0..1)

## Tarefas
- [ ] 1. `host/tablet_screen.py` (+ `host/test_tablet_screen.py`): monitor virtual Mutter, NVENC (fallback x264), toque, `adb reverse`. Teste: parsing do protocolo; cliente falso recebe vídeo decodificável.
- [ ] 2. `android/`: app Kotlin, uma Activity, fullscreen, MediaCodec, toque, reconexão. Teste: APK compila.
- [ ] 3. Instalar no tablet, verificar imagem e toque, `README.md`.

## Review Focus
- cabo removido/reinserido: monitor some e volta sozinho
- tablet em pé/deitado: app fixo em paisagem
- tela parada (sem damage): imagem ainda aparece ao conectar
- hello com tamanho absurdo: rejeitado
- app em segundo plano: conexão fecha, monitor some
