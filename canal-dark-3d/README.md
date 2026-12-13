# Canal dark de impressão 3D (Bambu Lab) — pipeline automatizado

Pipeline em Python que transforma **as suas filmagens** de impressão (timelapse da A1, celular, câmera) em
vídeos prontos para o YouTube: analisa o material, escolhe os trechos, renderiza (Short 9:16 e/ou vídeo 16:9),
gera título/descrição/tags com a Claude a partir dos dados reais do `.3mf`, **espera a sua aprovação** e só então
envia, com publicação agendada.

```
Bambu A1 (FTP/LAN) ─┐
pasta inbox/ ───────┴─► analisa ─► escolhe trechos ─► renderiza ─► textos (Claude) ─► [VOCÊ REVISA] ─► upload agendado
 (+ .3mf mesmo nome)     ffmpeg       movimento/brilho    9:16 / 16:9    fatos do 3mf       approve          YouTube API
```

## O que está pronto e o que foi testado

| Módulo | Função | Estado |
|---|---|---|
| `threemf` | lê nome, impressora, bico, camada, filamentos do `.3mf` | ✅ testado com o seu `AMS_DOG_CANDLE_dachshund_dapple.3mf` |
| `clips` | pontua movimento/brilho por janela; escolhe trechos e velocidade | ✅ testado (vídeo sintético) |
| `render` | Short 1080×1920 / vídeo 1920×1080, fundo borrado, texto de abertura, música opcional | ✅ testado, durações exatas |
| `metadata` | título/descrição/tags via Claude, com *fallback* para template | ✅ testado com cliente simulado; ⚠️ **chamada real à API ainda não executada** (sem credencial neste ambiente) |
| `pipeline` | ledger (sem duplicar), revisão, agendamento | ✅ testado ponta a ponta com YouTube simulado |
| `upload` | OAuth + upload resumável + retentativas + `publishAt` | ✅ testado com serviço simulado; ⚠️ **nunca enviou um vídeo real** |
| `research` | pesquisa no YouTube: vídeos que superam o tamanho do canal | ✅ testado com respostas simuladas; ⚠️ **nunca rodou contra a API real** |
| `bambu` | baixa timelapses da impressora por FTPS (modo LAN) | ✅ lógica testada; ⚠️ **conexão real à impressora não testada** |

`pytest` roda 42 testes (~90 s, precisa de `ffmpeg`).

## Instalação

```bash
cd canal-dark-3d
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
# ffmpeg: macOS `brew install ffmpeg` · Windows `winget install ffmpeg`
cp config.example.yaml config.yaml
python -m cdark check            # mostra o que falta
```

## Uso

```bash
python -m cdark research                 # (opcional) o que está performando no YouTube — precisa de YOUTUBE_API_KEY
python -m cdark pull                     # baixa timelapses novos da A1 para inbox/  (BAMBU_ACCESS_CODE, modo LAN)
python -m cdark run                      # processa inbox/: Shorts em output/<id>/short.mp4 + short.json
python -m cdark run --formats short long # também gera o vídeo horizontal (filmagem ≥ 90 s)
python -m cdark list                     # estado de cada vídeo
#   >>> ASSISTA aos vídeos em output/ e edite o .json se quiser mudar título/descrição <<<
python -m cdark approve                  # aprova o que você revisou (ou: approve <chave>)
python -m cdark upload                   # SIMULAÇÃO: mostra o que seria enviado e quando
python -m cdark upload --yes             # envia de verdade
```

Coloque o `.3mf` **com o mesmo nome** do vídeo (`dog_candle.mp4` + `dog_candle.3mf`) para que o texto use os
dados reais da peça. Sem o `.3mf`, usa só o nome do arquivo.

## Credenciais (nada disso vai para o git)

| Para quê | O que | Onde |
|---|---|---|
| Textos com a Claude | `ant auth login` **ou** `ANTHROPIC_API_KEY` | variável de ambiente / login |
| Pesquisa | chave da YouTube Data API v3 | `YOUTUBE_API_KEY` |
| Upload | OAuth "App para computador" → `client_secret.json` | `secrets/client_secret.json` |
| Impressora | código de acesso LAN da A1 | `BAMBU_ACCESS_CODE` |

## ⚠️ Riscos que você precisa conhecer antes de escalar

1. **Monetização — "conteúdo inautêntico".** Desde 15/07/2025 o YouTube reforçou a regra contra conteúdo em
   massa/repetitivo/de modelo igual. Ela não proíbe canal sem rosto nem voz sintética por si só, mas o risco é
   alto para canais com vídeos quase idênticos e baixo valor. Este pipeline usa **filmagens suas** e exige
   **revisão humana**; mantenha isso, varie os vídeos e acrescente valor (contexto da peça, dificuldades, dicas).
   Texto oficial: política do Programa de Parcerias do YouTube — releia antes de monetizar.
2. **Não reaproveite vídeos de terceiros.** Selecionar/baixar/repostar vídeos de outros canais infringe direitos
   autorais e a mesma política acima. Aqui a "seleção" é **dentro das suas filmagens**. A `research` serve só para
   aprender formatos, temas e duração que funcionam.
3. **Projeto de API sem auditoria = vídeos privados.** Projetos de API criados após 28/07/2020 que não passaram
   na auditoria de conformidade têm os uploads travados em privado. Com 1 vídeo por dia dá para publicar à mão no
   YouTube Studio; para automação total, peça a auditoria (formulário "Audit and Quota Extension").
4. **Cota.** Padrão de 10.000 unidades/dia; o custo do `videos.insert` aparece com valores diferentes nas páginas
   oficiais (100, 1.600 ou balde próprio de uploads) — confira no seu Console.
5. **Música:** use só faixas livres/licenciadas por você (pasta `assets/music/`). Música com direitos de terceiros
   gera bloqueio ou perda de receita.
6. **Voz sintética:** não está incluída. Se adicionar, marque `contains_synthetic_media: true` quando o áudio ou a
   imagem forem realistas e gerados/alterados por IA.
7. **Receita:** não há dado verificado de quanto um canal dark de impressão 3D rende. Trate qualquer número que
   te passem como alegação a verificar, não como projeção.

## Próximos passos sugeridos

1. Rodar `research` com a sua chave e escolher 2–3 formatos para imitar o *formato* (não o conteúdo).
2. Rodar `run` com 3–5 impressões reais e revisar a qualidade visual.
3. Conectar a impressora (`pull`) e fazer o primeiro upload privado de teste.
4. Só depois pensar em narração, legendas, miniaturas e auditoria da API.
