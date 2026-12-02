# MindFinance

Site de organização financeira pessoal feito para o Projeto Integrativo do curso de ADS.

Site publicado: https://mind-finance-gold.vercel.app

## Funcionalidades

- Cadastro com confirmação por e-mail e opção de recuperar a senha
- Registro de renda, despesas e receitas extras, com opção de editar e excluir
- Despesas previstas e despesas fixas com lembrete por e-mail um dia antes e no dia do vencimento
- Contas sem valor definido, como a fatura do cartão, para preencher quando a fatura fechar
- Gastos por categoria com filtro por período
- Metas com valor guardado que sai do saldo, opção de retirar um valor e de finalizar a meta
- Tema claro ou escuro e escolha de cor
- Mindi, assistente que tira dúvidas e, sempre com confirmação, registra e exclui lançamentos, guarda dinheiro nas metas e cadastra ou encerra despesas previstas

## Tecnologias

HTML, CSS, JavaScript, Python e MySQL. O site publicado usa o Vercel e o banco TiDB Cloud.

## Como rodar no computador

1. Instale o Python e o MySQL.
2. Copie o `config.example.py` com o nome `config.py` e coloque o usuário e a senha do seu MySQL.
3. Instale o conector:

   ```
   py -3 -m pip install -r requirements.txt
   ```

4. Abra o `iniciar.bat`. O banco e as tabelas são criados na primeira execução.

## Demonstração

Na página inicial, clique em **Conhecer a demonstração** ou entre com:

- E-mail: `demo@mindfinance.app`
- Senha: `mindfinance`
