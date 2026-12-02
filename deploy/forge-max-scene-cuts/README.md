# Forge Max 3.0: cada cena cortada só com os próprios quadros

## O problema

Ao extrair uma cena, vinham junto pedaços de outras cenas. As causas, encontradas no código e reproduzidas com vídeos de teste com cortes em quadros conhecidos:

| Causa | Efeito |
|---|---|
| Acima de **600 cenas**, o extrator juntava as cenas de 2 em 2 (ou mais) | Em vídeo longo, **toda** cena vinha grudada com a seguinte. Num teste com 1200 cenas, as 600 que apareciam eram todas duplas. |
| Cenas com menos de **0,75 s** eram coladas na próxima (no detector e no extrator) | Num teste com uma cena de 0,47 s, o corte levou **14 quadros** da cena seguinte. |
| Transição suave (dissolve/fade) era cortada no meio | As duas cenas vizinhas levavam quadros misturados da outra. |
| O ajuste do corte para o quadro exato só valia para cortes muito fortes | Cortes entre cenas escuras podiam ficar alguns quadros fora do lugar. |

## A correção

- **As cenas nunca são juntadas.** O limite subiu para 8000, e acima disso a detecção avisa para diminuir a sensibilidade em vez de juntar.
- **Cenas curtas a partir de 0,3 s** viram cenas próprias.
- **Transições suaves** são medidas quadro a quadro e removidas das duas cenas: a anterior termina onde a mistura começa e a seguinte começa onde ela termina.
- **Uma dissolução longa continua sendo uma transição só.** Dois cortes dentro da mesma mistura (imagem mudando sem salto) viram uma transição. Um corte repetido com menos de 0,3 s de diferença é descartado. Uma cena curta de verdade, que tem um salto seco no fim, continua separada.
- **Cortes escuros** também são ajustados ao quadro exato. O critério agora é relativo, não depende do brilho.

Resultado no vídeo de teste (10 cenas, com cena curta, cenas escuras e um dissolve): **10 cenas detectadas e 0 quadros de outra cena** em todos os cortes. Antes eram 9 cenas e 14 quadros de outra cena.

**Vídeos já analisados mantêm as cenas antigas.** Para aplicar a correção num vídeo que já estava no Forge Max, clique em **Detectar cenas** de novo.

## Instalar

O comando de uma linha (PowerShell no PC) baixa este pacote e roda o `deploy.ps1`. Também dá para dar dois cliques em `INSTALAR.bat`. Ele pede a senha root duas vezes e termina com `FORGE_MAX_CENAS_DEPLOY=OK`.

O instalador:
- só aplica se o extrator e o detector do servidor forem versões conhecidas;
- espera o Forge estar parado (sem FFmpeg, análise ou extração em andamento);
- guarda backup;
- roda **todos** os testes do Forge Max na VPS (inclusive o teste completo que detecta, corta e confere quadro a quadro);
- reinicia a API e confere a proteção de login.

Se qualquer passo falhar, ele restaura o backup (`ROLLBACK=concluido`). Nenhum outro módulo é alterado.
