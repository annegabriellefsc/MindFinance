# MindFinance

Site para organização financeira pessoal, desenvolvido como projeto acadêmico. A pessoa usuária pode registrar sua renda, despesas e metas e acompanhar um resumo do mês.

## Tecnologias

- **HTML** define a estrutura inicial do site.
- **CSS** organiza as telas, componentes, cores e adaptação para celulares.
- **JavaScript** atualiza as páginas, desenha os gráficos e conversa com o servidor.
- **Python** entrega o site, valida os dados e disponibiliza a API.
- **MySQL** armazena usuários, lançamentos, metas e preferências.

## Arquivos do projeto

| Arquivo ou pasta | Para que serve |
| --- | --- |
| `index.html` | Página inicial carregada pelo navegador. |
| `style.css` | Paleta de cores, layout, componentes, temas e regras para telas menores. |
| `script.js` | Navegação, cadastro, login, painel, gráficos, formulários e chamadas à API. |
| `app.py` | Servidor local, API, regras de validação, autenticação e acesso ao banco. |
| `config.py` | Acesso local ao MySQL; não compartilhe esse arquivo. |
| `config.example.py` | Modelo para configurar outro computador. |
| `requirements.txt` | Conector Python necessário para acessar o MySQL. |
| `imagens/` | Logo e outros recursos visuais do site. |
| `dados/` | Chave local usada para assinar as sessões (criada automaticamente). |
| `iniciar.bat` | Inicializa o servidor e abre o site no navegador no Windows. |
| `api/index.py` | Ponto de entrada usado pelo Vercel; reaproveita o `app.py`. |
| `vercel.json` | Diz ao Vercel como montar o site publicado. |

## Configurar o MySQL

1. Inicie o serviço MySQL no Windows.
2. Copie `config.example.py` como `config.py` e informe o usuário e a senha criados no MySQL Workbench.
3. Instale o conector uma vez pelo terminal, dentro da pasta do projeto:

   ```powershell
   py -3 -m pip install -r requirements.txt
   ```

4. Abra `iniciar.bat`. O servidor cria o banco `mindfinance` e as tabelas na primeira execução.

A conta usada precisa ter permissão para criar o banco. O arquivo `config.py` fica fora do Git para evitar publicar a senha.

## Confirmação de e-mail

Ao criar uma conta, o servidor envia um código de 6 dígitos para o e-mail informado. A conta já fica salva, mas só pode ser usada depois que o código é confirmado. Se a pessoa tentar entrar sem ter confirmado, um novo código é enviado e a tela de confirmação aparece de novo. Não é possível criar outra conta com o mesmo e-mail.

- O código vale por 15 minutos e aceita até 5 tentativas erradas.
- No banco fica salvo apenas o hash do código, não o código em si.
- Para enviar e-mails de verdade, preencha os campos `SMTP_...` em `config.py` (veja `config.example.py`). Com Gmail, use uma "senha de app".
- **Modo de teste:** se `SMTP_USER` estiver vazio ou não existir, o código aparece na janela do servidor, sem enviar e-mail.
- Contas que já existiam antes dessa função e a conta de demonstração já são consideradas confirmadas.

## Esqueci minha senha

Na tela **Entrar**, o link **Esqueci minha senha** abre a recuperação em duas etapas:

1. A pessoa informa o e-mail e recebe um código de 6 dígitos (o mesmo sistema da confirmação de cadastro).
2. Digita o código e a nova senha. A senha é trocada, a pessoa já entra na conta e os logins abertos em outros aparelhos são encerrados.

A resposta da primeira etapa é sempre a mesma, exista ou não a conta, para não revelar quais e-mails estão cadastrados. A senha da conta de demonstração não pode ser trocada.

## Hospedagem (Vercel + Aiven)

O site publicado usa dois serviços gratuitos:

- **Vercel** entrega os arquivos do site e roda o `app.py` como "função". `api/index.py` é o ponto de entrada e o `vercel.json` manda todas as rotas `/api/...` para ele.
- **Aiven** guarda o banco MySQL, porque o Vercel não tem MySQL.

Na hospedagem não existe `config.py`. As configurações ficam em **variáveis de ambiente** no painel do Vercel (*Settings → Environment Variables*):

| Variável | O que é |
| --- | --- |
| `MYSQL_HOST`, `MYSQL_PORT`, `MYSQL_USER`, `MYSQL_PASSWORD`, `MYSQL_DATABASE` | Dados de conexão do MySQL no Aiven. |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD` | E-mail que envia o código de confirmação. |
| `MINDFINANCE_SECRET` | Texto aleatório e longo que assina os logins. |

As tabelas e a conta de demonstração são criadas sozinhas no primeiro acesso. Cada alteração enviada ao GitHub é publicada automaticamente pelo Vercel.

## Como as partes se conectam

1. O navegador abre `index.html` e carrega o `style.css` e o `script.js`.
2. O JavaScript envia os pedidos para as rotas `/api/...` do servidor Python.
3. O Python valida os pedidos e lê ou grava os dados no MySQL.
4. O JavaScript atualiza a tela com os dados recebidos.

### Rotas principais da API

| Método e rota | O que faz |
| --- | --- |
| `GET /api/session` | Verifica se há uma sessão ativa. |
| `GET /api/dashboard` | Busca lançamentos e metas para montar o painel e os filtros por data. |
| `POST /api/register` e `POST /api/login` | Cadastra ou autentica uma conta (pede o código se o e-mail não foi confirmado). |
| `POST /api/verify-email` | Confere o código enviado por e-mail e abre a sessão. |
| `POST /api/forgot-password` e `POST /api/reset-password` | Envia o código de recuperação e grava a nova senha. |
| `POST /api/transactions` e `POST /api/goals` | Salva um lançamento ou uma meta. |
| `PATCH /api/transactions/{id}` | Corrige um lançamento da conta autenticada. |
| `PATCH /api/goals/{id}` | Atualiza uma meta da conta autenticada. |
| `PATCH /api/settings` | Atualiza perfil, tema e cor de destaque. |
| `POST /api/assistant` | Envia uma pergunta para a Mindi. |
| `POST /api/logout` | Encerra a sessão atual. |
| `GET /api/health` | Diagnóstico: mostra se as configurações existem e se o banco conecta. |

## Acesso para demonstração

Na página inicial, selecione **Conhecer a demonstração**. Se preferir, use:

- **E-mail:** `demo@mindfinance.app`
- **Senha:** `mindfinance`

A conta de demonstração usa dados fictícios. Ao encerrar ou reiniciar o servidor, seus dados voltam ao padrão.

## Roteiro sugerido para apresentar

1. Mostre a página inicial e explique a proposta do site.
2. Abra a demonstração e apresente a **Visão geral**, com saldo, receitas, despesas e gráficos.
3. Mostre **Lançamentos** e registre uma despesa simples.
4. Abra **Meus gastos** para mostrar a divisão das despesas por categoria e o filtro por período.
5. Abra **Metas** e explique o acompanhamento do progresso.
6. Em **Perfil**, altere o tema ou a cor de destaque.
7. Pergunte à assistente qual categoria teve mais gastos e como está uma meta.
8. Encerre mostrando como sair da demonstração.

## Funcionalidades

- Cadastro e login; as senhas são armazenadas com hash.
- O servidor só entrega ao navegador os arquivos do site (`index.html`, `style.css`, `script.js` e `imagens/`). Arquivos como `config.py` e `dados/.secret` não podem ser abertos pelo endereço.
- Todos os valores, datas e categorias são validados no servidor antes de ir para o banco.
- Renda mensal, receitas extras, despesas fixas e lançamentos do dia a dia.
- Resumo do mês e divisão por categoria com filtros mensal, anual, semanal e personalizado.
- Metas com valor, progresso e data desejada.
- Tema claro ou escuro e escolha entre cinco cores de destaque.
- Mindi, assistente que explica os recursos do site, responde dúvidas financeiras gerais e consulta dados da conta autenticada.
- Banco MySQL criado automaticamente na primeira execução.


