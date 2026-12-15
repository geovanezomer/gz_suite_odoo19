# MediaPipe Face Landmarker (vendorizado) — câmera guiada, modo rosto

Usado só pelo modo **rosto** da câmera guiada (`static/src/js/camera_guiada/rosto.js`): detecta o
rosto e os pontos dos olhos **no aparelho**, para conferir enquadramento e olhos abertos. Carregado
sob demanda (`import()` dinâmico) ao abrir o modo rosto, nunca no carregamento da página; servido
pelo próprio Odoo (`/gz_clinica/static/lib/mediapipe/`), nunca de CDN. Nenhuma imagem sai do
aparelho. Documento e fatura não usam nada daqui.

## Origem e versão

| arquivo | origem | bytes | sha256 |
|---|---|---|---|
| `vision_bundle.mjs` | npm `@mediapipe/tasks-vision@0.10.35`, `package/vision_bundle.mjs` | 136 993 | `55d7ab624fbb70dcc5adc4ae6d7ea9cfcb569139d3dbfbf2b1deafcb966bc0fe` |
| `vision_wasm_internal.js` | idem, `package/wasm/vision_wasm_internal.js` | 322 044 | `e7fd9858e8e8f221d9b96eddc11f8e077f263e0b7bbd79d3cbe882b134274f8c` |
| `vision_wasm_internal.wasm` | idem, `package/wasm/vision_wasm_internal.wasm` | 11 153 617 | `6a5c64584c2ab61c763b6e204afbdbc7ce1caf7f5216187322bca8df94f646bc` |
| `face_landmarker.task` | `https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task` (md5 do servidor `sOcnSQehZEQE/vZrKN1thQ==`, última alteração 03/05/2023) | 3 758 596 | `64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff` |
| `LICENSE` | `https://raw.githubusercontent.com/google-ai-edge/mediapipe/v0.10.35/LICENSE` | 12 331 | `8707eef0533987efc5b155d64761eeb6e20793f50b9bd1a68dad1cf4719d0ed8` |

Pacote npm: `mediapipe-tasks-vision-0.10.35.tgz`, sha256
`84597a25e13d123b5f4cbe768bb72e97a2c28c7a465f0ace287d8cbe5246bff0`, `dist.shasum`
`ae1ff52d68550e0a4dd971ac6f67ef9aad7f946f`. Os arquivos estão como vieram (nenhum byte alterado).
Total aqui: 15 383 581 bytes (~14,7 MiB).

## Licenças

- `@mediapipe/tasks-vision`: Apache License 2.0 (`package.json` → `"license": "Apache-2.0"`; o
  pacote npm não traz o texto, que é o `LICENSE` do repositório no mesmo tag, copiado aqui).
- `face_landmarker.task` (três modelos: BlazeFace curto alcance, Face Mesh V2 e Blendshape V2):
  Apache License 2.0, conforme os três cartões de modelo do Google ("LICENSED UNDER Apache License,
  Version 2.0"). O cartão do Face Mesh V2 diz que os pontos do rosto não servem para
  reconhecimento/identificação e não guardam representação única do rosto; aqui servem só para
  orientar o enquadramento (nenhuma decisão automática).

## Por que esta versão (e não a 1.x)

A partir da 1.0.0, o `@mediapipe/tasks-vision` envia métricas de uso ao Google
(`https://odml.pa.googleapis.com/v1/log`; o README do pacote: "MediaPipe Tasks APIs send metrics
about the performance and utilization of the APIs in your app to Google"). A regra da suíte é não
mandar nada do aparelho a terceiros, então ficou a **0.10.35** (27/04/2026), a última sem esse
envio: o `vision_bundle.mjs` e o carregador do WASM só buscam os arquivos daqui (`fetch` do modelo,
`<script>` do carregador, o `.wasm`).

## O que ficou de fora (peso)

- `vision_wasm_nosimd_internal.*` (navegador sem WASM SIMD: ~10,5 MB) e
  `vision_wasm_module_internal.*` (variante ES module: ~11,2 MB). Todo navegador atual tem SIMD
  (Chrome/Edge 91+, Firefox 89+, Safari 16.4+); sem ele, o carregamento falha e o modo rosto segue
  sem a checagem do rosto (avisa e deixa o botão manual), como pede a regra.
- Mapas de fonte (`*.map`) e as variantes CommonJS.
- O modelo só existe em float16 (não há variante menor publicada para o Face Landmarker).

## Como atualizar

Baixe o pacote novo (`npm pack @mediapipe/tasks-vision@<versão> --ignore-scripts` num diretório
temporário), confira que não há envio a terceiros (`grep -o "https\?://[^\"' ]*" vision_bundle.mjs`
e `wasm/vision_wasm_internal.js`), a licença, a API usada em `rosto.js` (`FaceLandmarker.
createFromOptions`, `detectForVideo`, `runningMode: "VIDEO"`) no `vision.d.ts`, e atualize esta
tabela com os sha256.
