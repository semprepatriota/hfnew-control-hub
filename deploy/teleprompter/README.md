# Teleprompter: pacote do servidor

Adiciona à API (`/root/ALLIANCE-DARK/backend`) as rotas `/api/teleprompter`:

| Rota | O que faz |
|---|---|
| `GET /health` | Diz se o módulo está ativo e se a chave do ChatGPT está configurada (nunca devolve a chave). |
| `GET /scripts` | Roteiros salvos do workspace. |
| `PUT /scripts/sync` | Sincroniza os roteiros entre aparelhos. A edição mais recente de cada roteiro vence, e roteiros apagados são propagados para os outros aparelhos. |
| `POST /generate` | Escreve um roteiro novo (ou melhora o atual) usando a **mesma chave e modelo do ChatGPT do Painel de APIs** (`get_central_chatgpt_config`). |

Os vídeos gravados **não** passam por aqui. Eles ficam no aparelho ou vão para o Forge Max pelo envio retomável que ele já tem.

## O que o instalador muda

Só acrescenta código, sem mudar o comportamento de outros módulos:

- copia `routes/teleprompter.py`, `services/teleprompter_service.py` e `tests/test_teleprompter.py`;
- `main.py`: registra o router e `"teleprompter": True` em `/api/status`;
- `services/access_policy.py`: cria o módulo **Teleprompter** e protege o prefixo `/api/teleprompter`;
- `services/admin_store.py`: categoriza a atividade como `teleprompter`.

Antes de reiniciar, o instalador confere os hashes do pacote, guarda um backup em `/root/hfnew-teleprompter-backup-*`, roda os testes na VPS e espera não haver render em andamento. Depois do reinício confere `/api/status`, a proteção de login e o TOP 10. Se qualquer passo falhar, ele **restaura o backup e reinicia a API** (`ROLLBACK=concluido`).

## Como instalar (do seu PC Windows)

1. Atualize a pasta do repositório no PC (`git pull`).
2. Dê dois cliques em `deploy/teleprompter/INSTALAR.bat`. Ele roda o `deploy.ps1` liberado só para essa execução e deixa a janela aberta no final, mesmo se der erro.
3. Digite a senha root quando o SSH pedir (duas vezes).
4. O final esperado é `TELEPROMPTER_DEPLOY=OK`.

Não precisa instalar nada: o Windows 10/11 já traz `tar`, `ssh` e `scp`.

## Depois de instalar: permissão por plano

Com o pacote instalado, o Teleprompter passa a seguir o plano de cada workspace, como os outros módulos:

- **Você (dono)** continua vendo tudo.
- Para os outros workspaces, ative **Teleprompter** em **Administração**. Quem não tiver o módulo liberado deixa de ver o item no menu.

Enquanto o pacote não estiver instalado, o site continua funcionando como antes: todos veem o Teleprompter, os roteiros ficam só no aparelho e os botões do ChatGPT aparecem desativados com o aviso "Disponível depois da instalação…".

## Testes

Na VPS, `install.py` roda `tests/test_teleprompter.py` com os módulos reais. Localmente, sem a VPS:

```bash
python deploy/teleprompter/build_package.py   # gera manifest.json e dist/teleprompter-backend.tar.gz
```

Para os testes, monte uma pasta com `local_stubs/` mais os arquivos de `backend/`, e rode com `TELEPROMPTER_LOCAL_STUBS=1 PYTHONPATH=<pasta>`. Os stubs só substituem `config`, o contexto do usuário e o armazenamento; eles nunca são enviados ao servidor.

Para conferir os pontos de integração sem gravar nada:

```bash
python install.py --check /root/ALLIANCE-DARK/backend
```
