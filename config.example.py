# Copie este arquivo com o nome config.py e preencha com os dados do seu MySQL.
# O config.py fica fora do Git (.gitignore) para a senha não ser publicada.
MYSQL_HOST = "localhost"
MYSQL_PORT = 3306
MYSQL_USER = "seu_usuario"
MYSQL_PASSWORD = "sua_senha"
MYSQL_DATABASE = "mindfinance"

# E-mail usado para enviar o código de confirmação do cadastro.
# Deixe SMTP_USER vazio para o modo de teste: o código aparece no terminal do servidor.
# Com Gmail: ative a verificação em duas etapas e crie uma "senha de app"
# em https://myaccount.google.com/apppasswords (use essa senha abaixo, não a senha normal).
SMTP_HOST = "smtp.gmail.com"
SMTP_PORT = 587
SMTP_USER = ""        # ex.: "mindfinance.projeto@gmail.com"
SMTP_PASSWORD = ""    # senha de app de 16 letras
SMTP_FROM = ""        # opcional; se vazio, usa o SMTP_USER
