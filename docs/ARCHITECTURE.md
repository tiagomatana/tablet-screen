# Arquitetura

## Arquivos

| Caminho | Papel |
|---------|-------|
| `host/tablet_screen.py` | Host no PC: monitor virtual, vídeo, toque, encaminhamento USB |
| `host/test_tablet_screen.py` | Testes unitários |
| `android/app/src/main/java/dev/tabletscreen/MainActivity.kt` | App: conexão, decodificação, toque |
| `install.sh` | Dependências do PC |

## Protocolo

TCP em `127.0.0.1:27183`, levado ao tablet por `adb reverse`. Inteiros e floats em big-endian.
O PC só escuta em loopback.

| Sentido | Mensagem | Formato |
|---------|----------|---------|
| tablet → PC | hello (uma vez) | `int32 width, int32 height` (tela física) |
| PC → tablet | quadro | `int32 length` + access unit H.264 Annex B |
| tablet → PC | toque | `uint8 action` (0 down, 1 move, 2 up), `uint8 slot`, `float32 x`, `float32 y` (0..1) |

O host aplica `SCALE` ao tamanho recebido e arredonda para par (H.264 4:2:0).
O decodificador do Android lê o tamanho real do SPS e a `SurfaceView` amplia para a tela.

## Caminho do vídeo

1. `org.gnome.Mutter.RemoteDesktop` abre a sessão que permite injetar toque.
2. `org.gnome.Mutter.ScreenCast.RecordVirtual`, ligado a ela, entrega um stream PipeWire.
   Os caps pedidos pelo consumidor definem a resolução do monitor.
3. `pipewiresrc ! queue leaky ! videoconvert ! <encoder> ! h264parse ! appsink`.
4. Cada quadro vai para o socket com o tamanho na frente.

## Armadilhas do Mutter (descobertas medindo)

**Mover só o ponteiro não gera quadro no stream virtual.** O ponteiro aparecia parado no tablet até outra
coisa mudar na tela. Correção: um segundo stream (`RecordMonitor` do mesmo monitor, limitado a 1 fps,
descartado) faz o Mutter redesenhar. Os dois streams precisam de `cursor-mode=1` (embutido):
com cursor oculto ou como metadado o redesenho não acontece.

**Enviar o stream do monitor em vez do virtual** também resolve o ponteiro, mas caiu de ~54 para ~35 fps.

**Mudar o layout dos monitores** encerra o `RecordMonitor` e deixa o stream virtual mandando só buffers
vazios. O encerramento é usado como aviso: 1 s depois o host reinicia o pipeline de vídeo e reabre o
segundo stream. A retomada do ponteiro às vezes demora alguns segundos (causa não identificada).

**Tela parada não gera quadros**, por isso `keepalive-time=100`.

## Outras decisões

- **`SCALE = 0.8`:** em 2000×1200 a cópia da GPU e a conversão de cor na CPU seguravam o compositor.
  Na máquina de referência, 80% levou a animação OpenGL a ~60 fps capturados.
- **`videoconvert n-threads=4`:** testado, piorou (CPU 83%, menos quadros).
- **Encoder:** cada candidato codifica alguns quadros antes de ser aceito, porque um elemento pode existir
  e falhar no hardware, e as propriedades mudam entre versões do GStreamer.
- **USB em vez de Wi-Fi:** latência estável e nada exposto na rede.

## Ideias não implementadas

- DMA-BUF da captura até o encoder, sem cópia pela CPU (ganho não verificado).
- Ponteiro desenhado no tablet a partir dos metadados de cursor (exigiria cliente PipeWire próprio).
