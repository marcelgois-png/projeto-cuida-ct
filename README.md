# Cuida CT

Sistema web do Centro de Tecnologia da UFPB para acompanhar as requisições de manutenção enviadas à SINFRA e os processos de obras e serviços. Em produção em https://cuida.ct.ufpb.br/.

## Stack

- Django 5.2
- HTMX 2 e Bootstrap 5.3 (vendorizados em `static/vendor/`)
- Chart.js
- MySQL 8 em container
- Importação de histórico via XLSM/XLSX/CSV

## Funcionalidades

- Backoffice autenticado para equipe interna
- Painel público nativo com filtros e indicadores
- Cadastro e edição de requisições
- Histórico de mudanças de status
- Regras de prioridade e cálculo GUT no backend
- Importador administrativo com suporte ao modelo atual da planilha
- Módulo Processos: cadastro, orçamentos (com extração de PDF por IA), empenhos, priorização A-Z e painel
- Consulta pública de requisições e processos na página inicial, para cada solicitante acompanhar seu pedido
- APIs públicas e internas

## Estrutura do código

- `apps/tracker/` — módulo Requisições. As views ficam em `apps/tracker/views/`, um arquivo por tela: `base` (permissões, filtros e tabelas), `publico`, `painel_controle`, `requisicoes`, `decisoes`, `priorizacao`, `orcamento`, `gestao_listas` e `api`.
- `apps/processos/` — módulo Processos, com as views em `apps/processos/views/`: `base` (filtros), `processos`, `painel`, `publico`, `priorizacao`, `orcamento`, `empenhos` e `importacao`.
- `apps/accounts/` — usuários, perfis de acesso, "Meu perfil" e "Alterar senha".
- `apps/core/` — cadastros compartilhados e verificação de saúde (`/health/`).
- `templates/base.html` — barra superior e menu lateral no padrão visual dos painéis do CT.
- `static/css/identidade-ct.css` — identidade visual do CT (cores, fonte, layout) por cima do `app.css`. Estilos específicos de uma tela ficam em `static/css/telas/`.
- `static/js/filtros-ct.js` — etiquetas dos filtros ativos. Um formulário ganha etiquetas com `class="uniform-filter-form"` ou o atributo `data-filtros`.

### Filtros

Em todas as telas, os filtros restringem as requisições ou processos e também se ajustam entre si: cada lista mostra só as opções que existem com os demais filtros aplicados (`_smart_filter_options` em `apps/tracker/views/base.py` e `_opcoes_filtros` em `apps/processos/views/base.py`).

## Como rodar localmente

1. Copie `.env.example` para `.env`.
2. Instale as dependências:

```bash
pip install -r requirements-dev.txt -c constraints.txt
```

3. Rode as migrações:

```bash
python manage.py migrate
```

4. Crie um usuário administrativo:

```bash
python manage.py createsuperuser
```

5. Inicie o servidor:

```bash
python manage.py runserver
```

## Docker

```bash
docker compose up --build
```

O banco não publica a porta 3306 (acesso via `docker compose exec db mysql -u ct_sinfra -p ct_sinfra`) e a `SECRET_KEY` é obrigatória no `.env`. O `docker-compose.yml` executa `migrate`, `collectstatic` e inicia o Gunicorn. Para producao, revise as variaveis em `.env.example`, use `DEBUG=False`, uma `SECRET_KEY` forte e configure HTTPS no proxy reverso.

Veja tambem: `docs/PRODUCAO.md`.

## Importação do legado

Via tela interna:

- Faça login com um usuário administrador
- Use a seção de importação no backoffice

Via linha de comando:

```bash
python manage.py importar_requisicoes "CAMINHO_DO_ARQUIVO.xlsm"
```

No Windows, `iniciar.bat` aplica as migrações e sobe o servidor local. `scripts/enriquecer_processos_sipac.py` completa uma planilha de processos com dados públicos do SIPAC antes da importação.

## Endpoints principais

- `/` painel público
- `/auth/login/` autenticação
- `/painel/` backoffice
- `/api/public/indicadores/`
- `/api/public/requisicoes/`
- `/api/public/requisicoes/{id}/`
- `/api/internal/requisicoes/`
- `/api/internal/importacoes/`
- `/api/internal/regras-prioridade/`
- `/api/internal/cadastros/`

## Testes

```bash
python manage.py test --settings=ct_sinfra.settings_test
```

Os testes usam SQLite em memória (sem migrações). A cada push e pull request, o GitHub Actions (`.github/workflows/testes.yml`) roda `check`, confere migrações pendentes, executa os testes e aplica todas as migrações num MySQL 8 de verdade, além de um `collectstatic` com manifest (como em produção).

## Dependências

- `requirements.txt` lista as dependências diretas com versão exata. Não use faixas (`>=`): foi uma atualização automática do django-htmx que removeu o `htmx.min.js` e quebrou os filtros em produção.
- `constraints.txt` trava todas as dependências, inclusive as indiretas. Para atualizar uma versão, altere o `requirements.txt`, rode `pip install -r requirements-dev.txt && pip freeze > constraints.txt` num ambiente limpo (mantendo o cabeçalho) e deixe o CI validar.
- Bibliotecas de front-end (htmx, Bootstrap, Chart.js) ficam em `static/vendor/`, sem CDN.

