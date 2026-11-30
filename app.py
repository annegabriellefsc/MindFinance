from __future__ import annotations

import hashlib
import hmac
import io
import json
import math
import os
import difflib
import re
import secrets
import smtplib
import sqlite3
import time
import unicodedata
from decimal import Decimal
from email.message import EmailMessage
from datetime import date, timedelta
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

import mysql.connector
from mysql.connector import IntegrityError

# ---------- Configurações ----------
# No computador, os dados vêm do config.py.
# Na hospedagem (Vercel) não existe config.py: os dados vêm das "variáveis de ambiente",
# cadastradas no painel do Vercel. Assim nenhuma senha fica no GitHub.
try:
    import config as local_config
except ImportError:
    local_config = None


def setting(name, default=""):
    return os.environ.get(name) or getattr(local_config, name, default)


class config:
    MYSQL_HOST = setting("MYSQL_HOST", "localhost")
    MYSQL_PORT = int(setting("MYSQL_PORT", 3306))
    MYSQL_USER = setting("MYSQL_USER")
    MYSQL_PASSWORD = setting("MYSQL_PASSWORD")
    MYSQL_DATABASE = setting("MYSQL_DATABASE", "mindfinance")
    SMTP_HOST = setting("SMTP_HOST", "smtp.gmail.com")
    SMTP_PORT = int(setting("SMTP_PORT", 587))
    SMTP_USER = setting("SMTP_USER")
    SMTP_PASSWORD = setting("SMTP_PASSWORD")
    SMTP_FROM = setting("SMTP_FROM")


# O Vercel cria algumas dessas variáveis automaticamente; qualquer uma indica que estamos lá.
ON_VERCEL = any(os.environ.get(name) for name in ("VERCEL", "VERCEL_ENV", "VERCEL_REGION", "AWS_LAMBDA_FUNCTION_NAME"))
# Na internet (HTTPS) o cookie de login só deve trafegar por conexão segura.
COOKIE_FLAGS = "Path=/; HttpOnly; SameSite=Lax" + ("; Secure" if ON_VERCEL else "")

BASE = Path(__file__).resolve().parent
DATA = BASE / "dados"
SQLITE_DB = DATA / "mindfinance.db"
SECRET_FILE = DATA / ".secret"
PORT = int(os.environ.get("MINDFINANCE_PORT", "8000"))
# Categorias aceitas para cada tipo de lançamento (as mesmas do script.js).
EXPENSE_CATEGORIES = ["Moradia", "Mercado", "Transporte", "Assinaturas", "Lazer", "Saúde", "Educação", "Outros"]
INCOME_CATEGORIES = ["Salário", "Extra", "Outros"]
# Maior valor que cabe numa coluna DECIMAL(12,2).
MAX_AMOUNT = 9_999_999_999.99
# Somente estes arquivos podem ser abertos pelo navegador.
# Assim config.py (senha do banco) e dados/.secret (chave das sessões) ficam protegidos.
PUBLIC_FILES = {"/index.html", "/style.css", "/script.js"}
IMAGES = BASE / "imagens"
MIME_TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
              ".js": "text/javascript; charset=utf-8", ".png": "image/png"}


def current_month():
    # Calculado a cada pedido, para não ficar preso no mês em que o servidor foi iniciado.
    return date.today().strftime("%Y-%m")


def read_amount(value):
    """Converte um valor em dinheiro. Retorna None se não for um número válido."""
    try:
        amount = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(amount) or amount < 0 or amount > MAX_AMOUNT:
        return None
    return round(amount, 2)

# Chave que assina os cookies de login.
# Na hospedagem ela vem da variável MINDFINANCE_SECRET (lá não dá para gravar arquivos).
# No computador ela fica salva em dados/.secret.
REQUIRED_ON_VERCEL = ["MYSQL_HOST", "MYSQL_PORT", "MYSQL_USER", "MYSQL_PASSWORD", "MYSQL_DATABASE", "MINDFINANCE_SECRET"]
# Variáveis que faltam no painel do Vercel. Em vez de "quebrar" a função, o site avisa quais são.
MISSING_SETTINGS = [name for name in REQUIRED_ON_VERCEL if not os.environ.get(name)] if ON_VERCEL else []

if os.environ.get("MINDFINANCE_SECRET"):
    SECRET = os.environ["MINDFINANCE_SECRET"].encode()
elif ON_VERCEL:
    SECRET = b""  # sem a variável, nenhuma rota da API funciona (veja run_safely)
else:
    try:
        DATA.mkdir(exist_ok=True)
        if SECRET_FILE.exists():
            SECRET = SECRET_FILE.read_bytes()
        else:
            SECRET = secrets.token_bytes(32)
            SECRET_FILE.write_bytes(SECRET)
    except OSError:
        # Disco somente leitura (hospedagem sem a variável MINDFINANCE_SECRET): avisa em vez de quebrar.
        SECRET = b""
        ON_VERCEL = True
        MISSING_SETTINGS = [name for name in REQUIRED_ON_VERCEL if not os.environ.get(name)]


def password_hash(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 180_000)
    return salt.hex() + "$" + digest.hex()


def verify_password(password: str, stored: str) -> bool:
    salt_hex, _, _ = stored.partition("$")
    return hmac.compare_digest(password_hash(password, bytes.fromhex(salt_hex)), stored)


# ---------- Confirmação de e-mail ----------
CODE_MINUTES = 15        # tempo de validade do código
CODE_MAX_ATTEMPTS = 5    # tentativas erradas antes de precisar de um código novo
CODE_RESEND_SECONDS = 60 # espera mínima para reenviar


def code_hash(code: str) -> str:
    # O código não é guardado puro no banco, só o seu "hash" (como fazemos com a senha).
    return hmac.new(SECRET, code.encode(), hashlib.sha256).hexdigest()


def send_email(to_address, subject, text):
    """Envia um e-mail pelo SMTP configurado em config.py.
    Se o SMTP não estiver configurado, mostra a mensagem no terminal do servidor (modo de teste)."""
    smtp_user = getattr(config, "SMTP_USER", "")
    if not smtp_user:
        print(f"\n[E-MAIL DE TESTE - configure o SMTP em config.py]\nPara: {to_address}\n{text}\n")
        return
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = getattr(config, "SMTP_FROM", "") or smtp_user
    message["To"] = to_address
    message.set_content(text)
    with smtplib.SMTP(getattr(config, "SMTP_HOST", "smtp.gmail.com"), getattr(config, "SMTP_PORT", 587), timeout=15) as smtp:
        smtp.starttls()
        smtp.login(smtp_user, config.SMTP_PASSWORD)
        smtp.send_message(message)


def send_verification_code(db, user, reset=False):
    """Gera um código de 6 dígitos, salva o hash no banco e envia para o e-mail da conta.
    reset=True muda o texto do e-mail para recuperação de senha.
    Retorna False se um código acabou de ser enviado (para evitar spam)."""
    now = int(time.time())
    sent_at = (user.get("verify_expires") or 0) - CODE_MINUTES * 60
    if user.get("verify_code") and now - sent_at < CODE_RESEND_SECONDS:
        return False
    code = f"{secrets.randbelow(1_000_000):06d}"
    db.execute("UPDATE users SET verify_code=?, verify_expires=?, verify_attempts=0 WHERE id=?",
               (code_hash(code), now + CODE_MINUTES * 60, user["id"]))
    if reset:
        subject = "MindFinance - código para criar uma nova senha"
        text = (f"Olá, {user['name']}!\n\nSeu código para criar uma nova senha no MindFinance é: {code}\n\n"
                f"Ele vale por {CODE_MINUTES} minutos. Se você não pediu para trocar a senha, ignore este e-mail; "
                "sua senha atual continua valendo.")
    else:
        subject = "MindFinance - seu código de confirmação"
        text = (f"Olá, {user['name']}!\n\nSeu código de confirmação do MindFinance é: {code}\n\n"
                f"Ele vale por {CODE_MINUTES} minutos. Se você não criou uma conta, ignore este e-mail.")
    send_email(user["email"], subject, text)
    return True


def check_code(db, user, code):
    """Confere o código digitado. Retorna uma mensagem de erro, ou None se estiver certo."""
    if not user or not user["verify_code"]:
        return "Não há código pendente para este e-mail. Peça um novo código."
    if user["verify_attempts"] >= CODE_MAX_ATTEMPTS or user["verify_expires"] < time.time():
        return "Este código expirou ou teve tentativas demais. Peça um novo código."
    if not hmac.compare_digest(code_hash(code), user["verify_code"]):
        db.execute("UPDATE users SET verify_attempts=verify_attempts+1 WHERE id=?", (user["id"],))
        left = CODE_MAX_ATTEMPTS - user["verify_attempts"] - 1
        return f"Código incorreto. Tentativas restantes: {left}."
    return None


class DatabaseConnection:
    def __init__(self, connection):
        self.connection = connection

    def __enter__(self):
        return self

    def __exit__(self, error_type, error, traceback):
        try:
            if error_type:
                self.connection.rollback()
            else:
                self.connection.commit()
        finally:
            self.connection.close()

    def execute(self, query, values=()):
        cursor = self.connection.cursor(dictionary=True, buffered=True)
        cursor.execute(query.replace("?", "%s"), values)
        return cursor


def connect_server(database=None):
    settings = {
        "host": config.MYSQL_HOST,
        "port": config.MYSQL_PORT,
        "user": config.MYSQL_USER,
        "password": config.MYSQL_PASSWORD,
        "connection_timeout": 5,
    }
    if database:
        settings["database"] = database
    return mysql.connector.connect(**settings)


def connect():
    return DatabaseConnection(connect_server(config.MYSQL_DATABASE))


def create_database():
    if not re.fullmatch(r"[A-Za-z0-9_]+", config.MYSQL_DATABASE):
        raise ValueError("O nome do banco MySQL só pode ter letras, números e _. ")
    connection = connect_server()
    try:
        cursor = connection.cursor()
        cursor.execute(
            f"CREATE DATABASE IF NOT EXISTS `{config.MYSQL_DATABASE}` "
            "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
        )
        connection.commit()
    finally:
        connection.close()


def migrate_sqlite():
    if not SQLITE_DB.exists():
        return
    old_db = sqlite3.connect(SQLITE_DB)
    old_db.row_factory = sqlite3.Row
    try:
        old_tables = {row["name"] for row in old_db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "users" not in old_tables:
            return
        old_users = old_db.execute("SELECT * FROM users").fetchall()
        with connect() as db:
            user_count = db.execute("SELECT COUNT(*) AS total FROM users").fetchone()["total"]
            if user_count:
                return
            for user in old_users:
                user_data = dict(user)
                db.execute(
                    "INSERT INTO users(id,name,email,password,salary,theme,accent,session_version,created_at,email_verified) "
                    "VALUES(?,?,?,?,?,?,?,?,?,1)",
                    (user_data["id"], user_data["name"], user_data["email"], user_data["password"],
                     user_data["salary"], user_data.get("theme", "dark"), user_data.get("accent", "violet"),
                     user_data.get("session_version", 0), user_data.get("created_at")),
                )
            if "transactions" in old_tables:
                old_transactions = old_db.execute("SELECT * FROM transactions").fetchall()
                for transaction in old_transactions:
                    item = dict(transaction)
                    db.execute(
                        "INSERT INTO transactions(id,user_id,title,category,kind,amount,happened_on,recurring,created_at) "
                        "VALUES(?,?,?,?,?,?,?,?,?)",
                        (item["id"], item["user_id"], item["title"], item["category"], item["kind"],
                         item["amount"], item["happened_on"], item.get("recurring", 0), item.get("created_at")),
                    )
            if "goals" in old_tables:
                old_goals = old_db.execute("SELECT * FROM goals").fetchall()
                for goal in old_goals:
                    item = dict(goal)
                    db.execute(
                        "INSERT INTO goals(id,user_id,title,target,saved,due_on) VALUES(?,?,?,?,?,?)",
                        (item["id"], item["user_id"], item["title"], item["target"], item.get("saved", 0), item.get("due_on")),
                    )
    finally:
        old_db.close()


def reset_demo(db, uid: int):
    today = date.today()
    db.execute("DELETE FROM transactions WHERE user_id=?", (uid,))
    db.execute("DELETE FROM goals WHERE user_id=?", (uid,))
    db.execute("UPDATE users SET name=?, salary=5200, theme='dark', accent='violet' WHERE id=?",
               ("Conta Demonstração", uid))
    examples = [
        ("Salário mensal", "Salário", "income", 5200, 2, 0),
        ("Projeto freelance", "Extra", "income", 450, 5, 0),
        ("Aluguel", "Moradia", "expense", 1500, 3, 1),
        ("Compras do mês", "Mercado", "expense", 700, 7, 0),
        ("Internet e streaming", "Assinaturas", "expense", 130, 8, 1),
        ("Ônibus e app", "Transporte", "expense", 360, 10, 0),
        ("Cinema e jantar", "Lazer", "expense", 280, 12, 0),
        ("Conta de luz", "Moradia", "expense", 185, 14, 1),
    ]
    for title, category, kind, amount, day, recurring in examples:
        happened = today.replace(day=min(day, 28)).isoformat()
        db.execute("INSERT INTO transactions(user_id,title,category,kind,amount,happened_on,recurring) VALUES(?,?,?,?,?,?,?)",
                   (uid, title, category, kind, amount, happened, recurring))
    db.execute("INSERT INTO goals(user_id,title,target,saved,due_on) VALUES(?,?,?,?,?)",
               (uid, "Viagem para o Chile", 5000, 2400, (today + timedelta(days=220)).isoformat()))
    db.execute("INSERT INTO goals(user_id,title,target,saved,due_on) VALUES(?,?,?,?,?)",
               (uid, "Reserva de emergência", 10000, 6200, (today + timedelta(days=365)).isoformat()))


def init_db(reset_demo_data=True):
    create_database()
    tables = [
        """CREATE TABLE IF NOT EXISTS users (
          id BIGINT AUTO_INCREMENT PRIMARY KEY,
          name VARCHAR(80) NOT NULL,
          email VARCHAR(160) NOT NULL UNIQUE,
          password VARCHAR(160) NOT NULL,
          salary DECIMAL(12,2) NOT NULL DEFAULT 0,
          theme VARCHAR(10) NOT NULL DEFAULT 'dark',
          accent VARCHAR(20) NOT NULL DEFAULT 'violet',
          session_version INT NOT NULL DEFAULT 0,
          email_verified TINYINT(1) NOT NULL DEFAULT 0,
          verify_code VARCHAR(64),
          verify_expires BIGINT,
          verify_attempts INT NOT NULL DEFAULT 0,
          created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
        ) ENGINE=InnoDB""",
        """CREATE TABLE IF NOT EXISTS transactions (
          id BIGINT AUTO_INCREMENT PRIMARY KEY,
          user_id BIGINT NOT NULL,
          title VARCHAR(100) NOT NULL,
          category VARCHAR(40) NOT NULL,
          kind VARCHAR(10) NOT NULL,
          amount DECIMAL(12,2) NOT NULL,
          happened_on CHAR(10) NOT NULL,
          recurring TINYINT(1) NOT NULL DEFAULT 0,
          created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
          CHECK (kind IN ('income','expense')),
          CHECK (amount > 0),
          FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        ) ENGINE=InnoDB""",
        """CREATE TABLE IF NOT EXISTS goals (
          id BIGINT AUTO_INCREMENT PRIMARY KEY,
          user_id BIGINT NOT NULL,
          title VARCHAR(100) NOT NULL,
          target DECIMAL(12,2) NOT NULL,
          saved DECIMAL(12,2) NOT NULL DEFAULT 0,
          due_on CHAR(10),
          FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        ) ENGINE=InnoDB""",
    ]
    with connect() as db:
        for table in tables:
            db.execute(table)
        user_columns = db.execute(
            "SELECT COLUMN_NAME AS name FROM information_schema.COLUMNS "
            "WHERE TABLE_SCHEMA=? AND TABLE_NAME='users'",
            (config.MYSQL_DATABASE,),
        ).fetchall()
        column_names = {row["name"] for row in user_columns}
        if "session_version" not in column_names:
            db.execute("ALTER TABLE users ADD COLUMN session_version INT NOT NULL DEFAULT 0")
        if "email_verified" not in column_names:
            # Banco antigo: cria as colunas da confirmação de e-mail.
            db.execute("ALTER TABLE users ADD COLUMN email_verified TINYINT(1) NOT NULL DEFAULT 0, "
                       "ADD COLUMN verify_code VARCHAR(64), ADD COLUMN verify_expires BIGINT, "
                       "ADD COLUMN verify_attempts INT NOT NULL DEFAULT 0")
            # Contas que já existiam antes desta função continuam entrando normalmente.
            db.execute("UPDATE users SET email_verified=1")
    migrate_sqlite()
    with connect() as db:
        demo = db.execute("SELECT id FROM users WHERE email='demo@mindfinance.app'").fetchone()
        if not demo:
            uid = db.execute(
                "INSERT INTO users(name,email,password,salary,email_verified) VALUES(?,?,?,?,1)",
                ("Conta Demonstração", "demo@mindfinance.app", password_hash("mindfinance"), 5200),
            ).lastrowid
        else:
            uid = demo["id"]
        # A demonstração nunca pede código.
        db.execute("UPDATE users SET email_verified=1 WHERE id=?", (uid,))
        # Restaura os dados de exemplo quando a demo é criada ou quando o servidor local inicia.
        # No Vercel o código "liga" várias vezes ao dia, então lá a demo só volta ao padrão no logout.
        if not demo or reset_demo_data:
            reset_demo(db, uid)


_db_ready = False


def ensure_db():
    """Prepara o banco uma vez por processo (no Vercel, na primeira requisição)."""
    global _db_ready
    if not _db_ready:
        init_db(reset_demo_data=False)
        _db_ready = True


def json_value(value):
    if isinstance(value, Decimal):
        return float(value)
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def public_user(row):
    return {"id": row["id"], "name": row["name"], "email": row["email"], "salary": row["salary"],
            "theme": row["theme"], "accent": row["accent"]}


def format_brl(value):
    return f"R$ {float(value):,.2f}".replace(",", "TEMP").replace(".", ",").replace("TEMP", ".")


def normalized_text(value):
    text = "".join(
        char for char in unicodedata.normalize("NFD", value.lower())
        if unicodedata.category(char) != "Mn"
    )
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s]", " ", text)).strip()


def mentions(text, *terms):
    normalized = normalized_text(text)
    padded = f" {normalized} "
    words = normalized.split()
    for term in terms:
        phrase = normalized_text(term)
        if not phrase:
            continue
        if f" {phrase} " in padded:
            return True
        if " " not in phrase and len(phrase) >= 6:
            for word in words:
                if len(word) >= 5 and difflib.SequenceMatcher(None, phrase, word).ratio() >= 0.84:
                    return True
    return False


# ---------- Conversa simples (cumprimentos, agradecimentos, despedidas) ----------
GREETING_WORDS = {"oi", "oii", "oie", "oiee", "ola", "opa", "eai", "e", "ai", "hey", "hello", "salve",
                  "bom", "boa", "dia", "tarde", "noite"}
COURTESY_WORDS = {"mindi", "tudo", "bem", "bom", "como", "vai", "voce", "esta", "ta", "td", "blz", "beleza", "e", "com"}
THANKS_WORDS = {"obrigado", "obrigada", "obg", "brigado", "brigada", "valeu", "vlw", "agradeco", "muito"}
BYE_WORDS = {"tchau", "tchauzinho", "ate", "mais", "logo", "amanha", "flw", "falou", "adeus"}
HELP_PHRASES = ("quem e voce", "quem e vc", "o que voce faz", "o que vc faz", "o que voce sabe fazer",
                "como voce pode me ajudar", "ajuda", "help", "me ajuda")


def small_talk(question, first_name=None):
    """Responde mensagens curtas de conversa (oi, obrigada, tchau...).
    Retorna None quando a mensagem tem uma pergunta de verdade, para as outras funções responderem."""
    text = normalized_text(question)
    words = set(text.split())
    if not words:
        return None
    hello = f"Oi, {first_name}!" if first_name else "Oi!"
    if text.startswith("bom dia"):
        hello = f"Bom dia, {first_name}!" if first_name else "Bom dia!"
    elif text.startswith("boa tarde"):
        hello = f"Boa tarde, {first_name}!" if first_name else "Boa tarde!"
    elif text.startswith("boa noite"):
        hello = f"Boa noite, {first_name}!" if first_name else "Boa noite!"

    if first_name:
        intro = ("Eu sou a Mindi, a assistente do MindFinance. Posso tirar dúvidas sobre o site, resumir seus gastos "
                 "e metas e registrar despesas ou receitas para você. É só me dizer do que precisa. 😊")
    else:
        intro = ("Eu sou a Mindi, a assistente do MindFinance. Posso explicar como o site funciona e dar dicas sobre "
                 "orçamento, gastos e metas. Para eu consultar seus próprios dados, é só entrar na sua conta. 😊")

    # A mensagem só tem palavras de cumprimento/cortesia? (ex.: "oi", "olá mindi, tudo bem?")
    if words & GREETING_WORDS and words <= GREETING_WORDS | COURTESY_WORDS:
        doing_well = " Tudo bem por aqui, obrigada por perguntar!" if words & {"tudo", "como", "beleza", "blz"} else ""
        return f"{hello}{doing_well} {intro}"
    if words <= COURTESY_WORDS and words & {"tudo", "como", "beleza", "blz"}:
        return f"Tudo bem por aqui, obrigada por perguntar! {intro}"
    if words & THANKS_WORDS and words <= THANKS_WORDS | COURTESY_WORDS | {"ajuda", "pela", "por"}:
        return "De nada! Fico feliz em ajudar. Se precisar de mais alguma coisa, é só chamar. 💜"
    if words & BYE_WORDS and words <= BYE_WORDS | COURTESY_WORDS | THANKS_WORDS:
        return "Até mais! Quando precisar, é só me chamar por aqui. 👋"
    if any(text == phrase or text.startswith(phrase + " ") for phrase in HELP_PHRASES):
        return f"{hello} {intro}"
    return None


def site_help_answer(question):
    text = normalized_text(question)
    if mentions(text, "economizar", "poupar", "reduzir gastos", "diminuir gastos", "cortar gastos", "organizar meu orcamento", "planejar uma meta", "dica financeira"):
        return None
    asks_how = mentions(
        text, "onde vejo", "onde encontro", "onde fica", "onde ficam", "aonde acesso",
        "qual botao", "qual pagina", "qual tela", "em que pagina", "como faco",
        "como vejo", "como acesso",
        "como funciona", "me ensina", "me mostre", "me ajuda a", "quero alterar",
        "quero editar", "quero mudar", "preciso alterar", "preciso editar",
        "preciso mudar", "alterar", "altero", "edito", "editar", "mudo", "mudar", "trocar",
        "corrigir", "criar", "crio", "adicionar", "adiciono", "coloco", "registro", "entro", "cadastrar", "registrar", "incluir",
        "acessar", "encontrar", "ver", "vejo", "mostrar", "mostra", "consultar",
        "filtrar", "selecionar", "personalizar", "configurar", "abrir",
    )
    asks_to_view = mentions(text, "ver", "vejo", "mostrar", "mostra", "consultar", "consulto", "encontrar", "acessar", "abrir", "acompanhar")
    if asks_how and mentions(text, "lancamento", "lancamentos", "despesa", "receita", "gasto", "compra", "transacao") and mentions(text, "editar", "edito", "edita", "alterar", "altero", "altera", "mudar", "mudo", "muda", "corrigir", "corrijo", "corrige", "errei", "erro", "consertar", "modificar", "atualizar", "atualizo", "arrumar"):
        return (
            "Para corrigir um lançamento, abra o menu de três barras e entre em Lançamentos. "
            "Escolha o período em que ele foi registrado e clique em Editar na linha correspondente. "
            "Atualize os campos e salve as alterações."
        )
    if asks_how and mentions(text, "meta", "metas", "objetivo", "objetivos") and mentions(text, "editar", "edito", "edita", "alterar", "altero", "altera", "mudar", "mudo", "muda", "corrigir", "corrijo", "corrige", "atualizar", "atualizo", "modificar", "modifico", "arrumar"):
        return (
            "Para alterar uma meta, abra o menu de três barras e escolha Metas. "
            "No cartão da meta, clique em Editar, ajuste o nome, os valores ou a data e salve."
        )
    if asks_how and asks_to_view and mentions(text, "meta", "metas", "objetivo", "objetivos"):
        return "Para consultar o andamento das suas metas, abra o menu de três barras e escolha Metas. Se quiser, também posso resumir o progresso de uma meta por aqui."
    if asks_how and mentions(text, "tema", "claro", "escuro", "aparencia", "cor", "roxo", "cor predominante"):
        return (
            "Com a conta aberta, vá a Perfil pelo menu de três barras. Na seção Aparência, "
            "escolha o tema claro ou escuro e, logo abaixo, a cor predominante. A preferência fica salva no perfil."
        )
    if asks_how and mentions(text, "salario", "renda fixa", "meus dados", "nome", "email", "perfil", "dados da conta"):
        return (
            "Para atualizar seus dados, abra o menu de três barras, entre em Perfil e clique em "
            "Editar meus dados. Ali você pode ajustar seu nome e seu salário mensal."
        )
    if asks_how and mentions(text, "periodo", "mes", "ano", "semana", "data inicial", "data final", "personalizado", "filtrar por data", "intervalo", "ver outro mes", "mudar mes", "alterar mes", "mes que quero ver", "mes da analise"):
        return (
            "Em Lançamentos e Meus gastos, use o seletor Período. Escolha Mensal para selecionar "
            "o mês, Anual para selecionar o ano, Semanal para ver a semana atual ou Personalizado "
            "para informar as datas inicial e final. A lista, os totais e a análise acompanham o intervalo escolhido."
        )
    if asks_how and mentions(text, "gastos", "gastando", "gastei", "quanto gastei", "divisao", "categoria", "grafico", "analise", "analise de gastos"):
        return (
            "A divisão dos gastos fica na página Meus gastos, acessível pelo menu de três barras. "
            "Você verá o total e a participação de cada categoria; use o seletor Período para mudar as datas analisadas."
        )
    if asks_how and mentions(text, "meta", "metas", "objetivo", "objetivos", "viagem"):
        return (
            "As metas ficam na página Metas, no menu de três barras. Para criar uma, selecione Nova meta; "
            "informe o nome, quanto pretende juntar, quanto já guardou e, se quiser, uma data prevista."
        )
    if asks_how and asks_to_view and mentions(text, "lancamento", "lancamentos", "despesa", "receita", "gasto", "compra", "transacao"):
        return "Para consultar seus lançamentos, abra o menu de três barras e escolha Lançamentos. Use Período para localizar a data e o filtro para alternar entre despesas e receitas."
    if asks_how and mentions(text, "lancamento", "lancamentos", "despesa", "receita", "gasto", "compra", "renda extra", "extra", "salario"):
        return (
            "Para registrar uma movimentação, abra Lançamentos e clique em Novo lançamento. "
            "Escolha despesa ou receita, preencha descrição, categoria, valor e data; para uma despesa mensal fixa, "
            "marque a opção de recorrência antes de salvar."
        )
    if asks_how and mentions(text, "menu", "tres barras", "navegar", "paginas", "telas", "visao geral", "inicio"):
        return (
            "Depois de entrar na conta, clique no ícone de três barras no canto esquerdo para abrir a navegação. "
            "Ali ficam Visão geral, Lançamentos, Meus gastos, Metas e Perfil. "
            "Clicar na logo leva à Visão geral."
        )
    if asks_how and mentions(text, "conta", "cadastro", "cadastrar", "registrar", "entrar", "login", "demonstracao", "demo", "senha"):
        return (
            "Na página inicial, escolha **Criar conta** para se cadastrar ou **Entrar** para acessar uma conta existente. "
            "Depois do cadastro, enviamos um código para o seu e-mail; digite-o para confirmar e liberar a conta. "
            "Você também pode selecionar **Conhecer a demonstração** para explorar o site com dados fictícios."
        )
    if asks_how and mentions(text, "site", "mindfinance", "funciona", "recurso", "recursos", "ajuda", "usar"):
        return (
            "O MindFinance organiza seu salário e outras receitas, registra despesas e acompanha metas. "
            "Após entrar, use o menu de três barras para acessar **Visão geral**, **Lançamentos**, **Meus gastos**, "
            "**Metas** e **Perfil**. Se me disser o que quer fazer, explico o caminho passo a passo."
        )
    return None


def public_assistant_answer(question):
    text = normalized_text(question)
    if mentions(text, "mindfinance", "site", "cadastro", "criar conta", "entrar na conta", "fazer login", "senha", "tema", "grafico", "lancamento", "registrar despesa", "como funciona"):
        return (
            "O MindFinance ajuda a registrar salário, despesas fixas, gastos do dia a dia, "
            "rendas extras e metas. A visão geral mostra o saldo do mês, os gráficos por categoria "
            "e o andamento das metas. Você pode criar uma conta para salvar seus dados ou explorar a demonstração."
        )
    if mentions(text, "divida", "cartao", "juros", "fatura", "emprestimo", "devo"):
        return (
            "Para organizar dívidas, anote o saldo, a parcela e os juros de cada uma. Mantenha as despesas "
            "essenciais em dia e, se puder, priorize a dívida com juros mais altos. Antes de assumir uma parcela, "
            "confira se ela cabe no seu orçamento."
        )
    if mentions(text, "meta", "metas", "viagem", "viagens", "viajar", "ferias", "objetivo", "objetivos", "reserva", "juntar dinheiro", "poupar para", "prazo para guardar", "guardar para a viagem", "juntar para a meta"):
        return (
            "Para planejar uma meta, defina o valor e quando quer alcançá-la. Divida o que falta pelos meses "
            "disponíveis para estimar quanto guardar por mês. Comece com um valor que caiba depois das despesas "
            "essenciais e ajuste o prazo se precisar."
        )
    if mentions(text, "orcamento", "gasto", "gastos", "despesa", "despesas", "cortar gastos", "controle financeiro", "organizar", "salario", "renda", "dinheiro", "economizar", "poupar", "sobrar", "mercado", "aluguel", "assinatura", "assinaturas"):
        return (
            "Uma forma prática de começar é separar as contas fixas dos gastos do dia a dia, anotar cada gasto "
            "por categoria e revisar os valores toda semana. Defina limites realistas para mercado, transporte "
            "e lazer. Para analisar seus próprios lançamentos, entre na sua conta."
        )
    return (
        "Ainda não entendi essa pergunta. Você pode perguntar, por exemplo, como organizar o orçamento, "
        "como reduzir dívidas ou como planejar uma meta. Para consultar seus próprios gastos, entre na sua conta."
    )


# Palavras que a Mindi associa a cada categoria de despesa.
CATEGORY_ALIASES = {
    "Moradia": ("moradia", "casa", "aluguel", "luz", "agua", "condominio"),
    "Mercado": ("mercado", "supermercado", "comida", "alimentacao", "padaria"),
    "Transporte": ("transporte", "onibus", "combustivel", "gasolina", "uber"),
    "Assinaturas": ("assinatura", "streaming", "internet", "netflix", "spotify"),
    "Lazer": ("lazer", "cinema", "passeio", "restaurante", "jantar"),
    "Saúde": ("saude", "farmacia", "remedio", "medico"),
    "Educação": ("educacao", "curso", "faculdade", "livro"),
    "Outros": ("outros", "outro"),
}

# ---------- Mindi registrando lançamentos ----------
# Verbos que indicam um pedido de ação ("registra uma despesa de 50 no mercado").
ACTION_WORDS = ("coloca", "coloque", "adiciona", "adicione", "registra", "registre", "lanca", "lance",
                "anota", "anote", "inclui", "inclua", "cria", "crie", "gastei", "paguei", "comprei",
                "recebi", "ganhei", "guardei", "depositei")
# Palavras de pergunta: "como adiciono uma despesa?" é dúvida sobre o site, não um pedido.
QUESTION_WORDS = ("como", "onde", "qual", "quais", "quanto", "posso", "consigo", "da pra", "e possivel")
INCOME_WORDS = ("receita", "recebi", "ganhei", "renda", "salario", "freelance", "freela", "extra", "bico")


def assistant_action(question):
    """Retorna "goal" (pedido sobre metas), "entry" (pedido de lançamento) ou None (pergunta comum)."""
    text = normalized_text(question)
    if not mentions(text, *ACTION_WORDS) or mentions(text, *QUESTION_WORDS):
        return None
    if mentions(text, "meta", "metas", "objetivo", "objetivos", "guardei", "depositei"):
        return "goal"
    return "entry"


# Datas escritas na frase: "11/11", "11/11/2026", "dia 11" ou "dia 11/11".
DATE_PATTERN = re.compile(r"\b(?:dia\s+)?(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?\b|\bdia\s+(\d{1,2})\b", re.IGNORECASE)


def parse_date(question):
    """Descobre a data do lançamento na frase. Sem data, usa hoje."""
    today = date.today()
    text = normalized_text(question)
    if mentions(text, "anteontem"):
        return today - timedelta(days=2)
    if mentions(text, "ontem"):
        return today - timedelta(days=1)
    match = DATE_PATTERN.search(question)
    if not match:
        return today
    day_text, month_text, year_text, only_day = match.groups()
    try:
        if only_day:  # "dia 11" = dia 11 do mês atual
            found = today.replace(day=int(only_day))
        else:
            year = int(year_text) if year_text else today.year
            if year < 100:
                year += 2000  # "11/11/26" -> 2026
            found = date(year, int(month_text), int(day_text))
        # Sem ano escrito e a data ainda não chegou (ex.: "28/12" em novembro): é do ano passado.
        if found > today and not year_text and not only_day:
            found = found.replace(year=found.year - 1)
    except ValueError:
        return None  # data impossível, como 31/02
    return found


def parse_brl(question):
    """Encontra o valor em reais na frase: 50, 50,90, 1.200 ou R$ 1.200,00.
    As datas são retiradas antes, para "dia 11/11" não virar R$ 11,00."""
    text = DATE_PATTERN.sub(" ", question)
    # Prefere o número que vem junto de "R$" ou de "reais".
    match = (re.search(r"r\$\s*(\d[\d.,]*)", text, re.IGNORECASE)
             or re.search(r"(\d[\d.,]*)\s*(?:reais|real|conto)", text, re.IGNORECASE)
             or re.search(r"(\d[\d.,]*)", text))
    if not match:
        return None
    raw = match.group(1).rstrip(".,")
    if "," in raw:
        raw = raw.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"\d{1,3}(\.\d{3})+", raw):
        raw = raw.replace(".", "")
    return read_amount(raw)


def draft_transaction(question):
    """Monta um rascunho de lançamento a partir da frase. Nada é salvo aqui."""
    amount = parse_brl(question)
    if not amount:
        return None
    text = normalized_text(question)
    happened = parse_date(question)
    if happened is None:
        return None
    if mentions(text, *INCOME_WORDS):
        kind = "income"
        if mentions(text, "salario"):
            category = "Salário"
        elif mentions(text, "extra", "freelance", "freela", "bico"):
            category = "Extra"
        else:
            category = "Outros"
        title = {"Salário": "Salário", "Extra": "Renda extra"}.get(category, "Receita")
    else:
        kind = "expense"
        category = next((name for name, words in CATEGORY_ALIASES.items() if mentions(text, name, *words)), "Outros")
        title = category if category != "Outros" else "Despesa"
    return {"title": title, "category": category, "kind": kind, "amount": amount,
            "happened_on": happened.isoformat(), "recurring": False}


def draft_message(draft):
    kind = "uma despesa" if draft["kind"] == "expense" else "uma receita"
    day = date.fromisoformat(draft["happened_on"])
    names = {date.today(): "hoje", date.today() - timedelta(days=1): "ontem",
             date.today() - timedelta(days=2): "anteontem"}
    when = f"de {names[day]} ({day.strftime('%d/%m/%Y')})" if day in names else f"de {day.strftime('%d/%m/%Y')}"
    return (f"Vou registrar {kind} de {format_brl(draft['amount'])} na categoria {draft['category']}, "
            f"com data {when}. Confirma?")


def personal_assistant_answer(question, user, transactions, goals):
    text = normalized_text(question)
    expenses = [item for item in transactions if item["kind"] == "expense"]
    incomes = [item for item in transactions if item["kind"] == "income"]
    expense_total = sum(float(item["amount"]) for item in expenses)
    # Mesma regra da Visão geral: o salário do perfil conta todo mês,
    # a não ser que já exista um lançamento na categoria "Salário" no mês.
    has_salary_entry = any(item["category"] == "Salário" for item in incomes)
    fixed_salary = 0 if has_salary_entry else float(user["salary"] or 0)
    income_total = sum(float(item["amount"]) for item in incomes) + fixed_salary
    balance = income_total - expense_total
    by_category = {}
    for item in expenses:
        by_category[item["category"]] = by_category.get(item["category"], 0) + float(item["amount"])
    top_category = max(by_category.items(), key=lambda item: item[1], default=None)
    first_name = user["name"].split()[0]

    if mentions(text, "meta", "metas", "objetivo", "objetivos", "viagem", "viagens", "prazo", "guardado", "quanto falta", "quanto preciso guardar", "progresso"):
        if not goals:
            return "Você ainda não tem metas cadastradas. Crie uma em “Metas” e eu acompanho o progresso com você."
        goal = next((
            item for item in goals
            if any(mentions(text, word) for word in normalized_text(item["title"]).split() if len(word) >= 5)
        ), None)
        if goal is None:
            goal = next((item for item in goals if float(item["saved"]) < float(item["target"])), goals[0])
        target = float(goal["target"])
        saved = float(goal["saved"])
        progress = min(100, round(saved / target * 100)) if target else 0
        remaining = max(0, target - saved)
        if not goal["due_on"]:
            return f"A meta “{goal['title']}” está {progress}% completa, com {format_brl(remaining)} restantes. Se definir uma data, fica mais fácil planejar quanto guardar por mês."
        try:
            days = max(0, (date.fromisoformat(goal["due_on"]) - date.today()).days)
        except ValueError:
            days = 0
        daily_amount = remaining / days if days else remaining
        return f"A meta “{goal['title']}” está {progress}% completa. Faltam {format_brl(remaining)} e {days} dias até a data escolhida. Para chegar lá nesse prazo, seriam cerca de {format_brl(daily_amount)} por dia."

    if mentions(text, "fixa", "fixas", "recorrente", "recorrentes", "assinatura", "assinaturas", "aluguel", "conta fixa"):
        fixed = [item for item in expenses if item["recurring"]]
        fixed_total = sum(float(item["amount"]) for item in fixed)
        if not fixed:
            return "Não encontrei despesas marcadas como fixas neste mês. Ao registrar uma despesa recorrente, marque “É uma despesa fixa mensal”."
        examples = ", ".join(item["title"] for item in fixed[:3])
        return f"Suas despesas fixas registradas somam {format_brl(fixed_total)}. Entre elas: {examples}{' e outras' if len(fixed) > 3 else ''}."

    if mentions(text, "extra", "extras", "freelance", "adicional", "renda extra", "ganho extra"):
        extra_total = sum(float(item["amount"]) for item in incomes if item["category"] == "Extra")
        if extra_total:
            return f"Você registrou {format_brl(extra_total)} em rendas extras neste mês. Sua renda total registrada é {format_brl(income_total)}."
        return "Ainda não há renda extra registrada neste mês. Adicione um lançamento como Receita e escolha a categoria Extra."

    category = next((
        (name, amount) for name, amount in sorted(by_category.items(), key=lambda item: item[1], reverse=True)
        if mentions(text, name, *CATEGORY_ALIASES.get(name, ()))
    ), None)
    if category:
        share = round(category[1] / expense_total * 100) if expense_total else 0
        return f"Em {category[0]}, você registrou {format_brl(category[1])}, cerca de {share}% das suas despesas do mês. No total, seus gastos somam {format_brl(expense_total)}."

    if mentions(text, "onde", "categoria", "gasto", "gastos", "despesa", "despesas", "gastei", "quanto gastei", "total de gastos", "meu mes", "este mes", "saldo", "resumo", "sobrou", "quanto tenho", "como estou", "situacao"):
        if not top_category:
            return "Ainda não há despesas registradas neste mês para comparar. Adicione um lançamento e eu mostro a divisão por categoria."
        if mentions(text, "meu mes", "este mes", "como estou", "situacao"):
            days_elapsed = max(1, date.today().day)
            daily_average = expense_total / days_elapsed
            income_share = round(expense_total / income_total * 100) if income_total else 0
            situation = "positivo" if balance >= 0 else "negativo"
            return (
                f"Neste mês você gastou {format_brl(expense_total)}, cerca de {income_share}% da renda registrada. "
                f"Sua maior categoria é {top_category[0]} ({format_brl(top_category[1])}) e a média diária até hoje "
                f"é {format_brl(daily_average)}. Depois das receitas, seu saldo está {situation} em {format_brl(abs(balance))}."
            )
        if mentions(text, "quanto gastei", "gastei", "total", "resumo", "meu mes", "este mes", "saldo", "sobrou", "quanto tenho", "despesa", "despesas"):
            situation = "positivo" if balance >= 0 else "negativo"
            return f"Neste mês você gastou {format_brl(expense_total)}. Sua maior categoria é {top_category[0]} ({format_brl(top_category[1])}). Depois das receitas, seu saldo está {situation} em {format_brl(abs(balance))}."
        name, amount = top_category
        share = round(amount / expense_total * 100) if expense_total else 0
        return f"Sua maior categoria é {name}: {format_brl(amount)}, ou {share}% das despesas. Ao todo, você registrou {format_brl(expense_total)} neste mês."

    if mentions(text, "guardar", "economizar", "poupar", "reduzir", "dica", "conselho", "orcamento", "sobrar", "cortar gastos"):
        if balance < 0:
            starting_point = f", começando por {top_category[0].lower()}" if top_category else ""
            return f"Neste mês, as despesas registradas estão {format_brl(abs(balance))} acima das receitas. Confira os lançamentos e veja se há algum gasto que possa ser reduzido{starting_point}."
        if top_category:
            return f"Uma forma simples de avançar é definir um limite para {top_category[0].lower()}, sua maior categoria ({format_brl(top_category[1])}), e conferir esse valor ao longo do mês. Seu saldo registrado está em {format_brl(balance)}."
        return "Comece registrando seus gastos do dia a dia. Com esses dados, posso ajudar a encontrar uma categoria para acompanhar mais de perto."

    if mentions(text, "renda", "receita", "salario", "quanto recebo", "ganho"):
        extra_total = sum(float(item["amount"]) for item in incomes if item["category"] == "Extra")
        extra_note = f", incluindo {format_brl(extra_total)} de extras" if extra_total else ""
        return f"Olá, {first_name}! Sua renda registrada neste mês é {format_brl(income_total)}{extra_note}. As despesas somam {format_brl(expense_total)} e o saldo calculado está em {format_brl(balance)}."

    return (
        "Não entendi exatamente o que você quer consultar. Posso ajudar com seu saldo do mês, gastos por categoria, "
        "despesas fixas, renda extra e metas. Tente perguntar, por exemplo, “quanto gastei no mercado?” ou “como está minha meta de viagem?”."
    )


def read_date(value):
    """Aceita somente datas no formato AAAA-MM-DD. Retorna None se for inválida."""
    text = str(value or "")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        return None
    try:
        date.fromisoformat(text)
    except ValueError:
        return None
    return text


def read_transaction(data):
    """Valida os campos de um lançamento. Retorna uma tupla pronta para o banco ou None."""
    title = str(data.get("title", "")).strip()[:100]
    kind = str(data.get("kind", "expense"))
    category = str(data.get("category", "Outros")).strip()
    amount = read_amount(data.get("amount"))
    happened = read_date(data.get("happened_on") or date.today().isoformat())
    allowed_categories = EXPENSE_CATEGORIES if kind == "expense" else INCOME_CATEGORIES
    if not title or kind not in ("income", "expense") or category not in allowed_categories:
        return None
    if not amount or not happened:
        return None
    # Só despesas podem ser marcadas como fixas mensais.
    recurring = bool(data.get("recurring")) and kind == "expense"
    return title, category, kind, amount, happened, int(recurring)


def read_goal(data):
    """Valida os campos de uma meta. Retorna uma tupla pronta para o banco ou None."""
    title = str(data.get("title", "")).strip()[:100]
    target = read_amount(data.get("target"))
    saved = read_amount(data.get("saved") or 0)
    due_text = data.get("due_on") or ""
    due = read_date(due_text) if due_text else None
    if not title or not target or saved is None or (due_text and due is None):
        return None
    return title, target, saved, due


class Handler(BaseHTTPRequestHandler):
    server_version = "MindFinance/1.0"

    def log_message(self, fmt, *args):
        print("[%s] %s" % (self.log_date_time_string(), fmt % args))

    def send_json(self, payload, status=200, headers=None):
        data = json.dumps(payload, ensure_ascii=False, default=json_value).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(data)

    def body(self):
        length = int(self.headers.get("Content-Length", 0))
        if length > 1_000_000:
            raise ValueError("Requisição muito grande.")
        data = json.loads(self.rfile.read(length) or b"{}")
        if not isinstance(data, dict):
            raise ValueError("O corpo da requisição deve ser um objeto JSON.")
        return data

    def user_id(self):
        jar = cookies.SimpleCookie(self.headers.get("Cookie", ""))
        token = jar.get("mf_session")
        if not token:
            return None
        raw = token.value
        try:
            user, expiry, version, signature = raw.split(".")
            message = user + "." + expiry + "." + version
            expected = hmac.new(SECRET, message.encode(), hashlib.sha256).hexdigest()
            if int(expiry) < time.time() or not hmac.compare_digest(signature, expected):
                return None
            with connect() as db:
                current = db.execute("SELECT session_version FROM users WHERE id=?", (int(user),)).fetchone()
            if not current or int(version) != current["session_version"]:
                return None
            return int(user)
        except (ValueError, TypeError):
            return None

    def set_session(self, uid):
        expiry = str(int(time.time()) + 60 * 60 * 24 * 30)
        with connect() as db:
            row = db.execute("SELECT session_version FROM users WHERE id=?", (uid,)).fetchone()
        version = str(row["session_version"] if row else 0)
        message = f"{uid}.{expiry}.{version}"
        signature = hmac.new(SECRET, message.encode(), hashlib.sha256).hexdigest()
        return f"mf_session={message}.{signature}; {COOKIE_FLAGS}; Max-Age=2592000"

    def send_code_for(self, uid):
        """Envia o código de confirmação. Retorna "sent", "wait" (enviado há pouco) ou "failed"."""
        try:
            with connect() as db:
                user = db.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
                return "sent" if send_verification_code(db, user) else "wait"
        except (OSError, smtplib.SMTPException) as error:
            print(f"Não foi possível enviar o e-mail: {error}")
            return "failed"

    def verify_payload(self, email, sent):
        messages = {
            "sent": f"Enviamos um código de 6 dígitos para {email}. Digite-o para confirmar seu e-mail.",
            "wait": f"Um código foi enviado há pouco para {email}. Confira sua caixa de entrada e o spam.",
            "failed": "Sua conta está salva, mas não conseguimos enviar o e-mail agora. Tente reenviar o código em instantes.",
        }
        return {"verify": True, "email": email, "error": messages[sent], "message": messages[sent]}

    def require_user(self):
        uid = self.user_id()
        if uid is None:
            self.send_json({"error": "Faça login para continuar."}, 401)
        return uid

    # Cada método HTTP passa por run_safely: se acontecer um erro inesperado
    # (por exemplo, o MySQL parar), o navegador recebe uma mensagem em vez de ficar sem resposta.
    def do_GET(self):
        self.run_safely(self.handle_get)

    def do_POST(self):
        self.run_safely(self.handle_post)

    def do_PATCH(self):
        self.run_safely(self.handle_patch)

    def health(self):
        """Página de diagnóstico: diz se as configurações existem (sem mostrar valores) e se o banco conecta."""
        report = {"vercel": ON_VERCEL, "variaveis_faltando": MISSING_SETTINGS, "banco": "não testado"}
        if not MISSING_SETTINGS:
            try:
                ensure_db()
                report["banco"] = "ok"
            except Exception as error:
                report["banco"] = f"erro: {type(error).__name__}: {error}"
        return self.send_json(report, 200 if report["banco"] == "ok" else 500)

    def run_safely(self, handler):
        try:
            if urlparse(self.path).path == "/api/health":
                return self.health()
            if MISSING_SETTINGS and urlparse(self.path).path.startswith("/api/"):
                return self.send_json({"error": "Configure no Vercel as variáveis: " + ", ".join(MISSING_SETTINGS)}, 500)
            if urlparse(self.path).path.startswith("/api/"):
                ensure_db()  # no computador já foi feito ao iniciar; no Vercel acontece no 1º acesso
            handler()
        except Exception as error:
            print(f"Erro ao atender {self.command} {self.path}: {error}")
            try:
                self.send_json({"error": "Ocorreu um erro no servidor. Tente novamente."}, 500)
            except OSError:
                pass

    def send_file(self, path):
        if path == "/":
            path = "/index.html"
        target = (BASE / path.lstrip("/")).resolve()
        # Libera só os arquivos da lista ou o que está dentro da pasta imagens/.
        # O caminho é conferido depois do resolve() para bloquear truques como /imagens/../config.py.
        allowed = path in PUBLIC_FILES or IMAGES in target.parents
        if not allowed or not target.is_file():
            return self.send_error(404)
        content = target.read_bytes()
        mime = MIME_TYPES.get(target.suffix.lower(), "application/octet-stream")
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def handle_get(self):
        path = unquote(urlparse(self.path).path)
        if path == "/api/session":
            uid = self.user_id()
            if uid is None:
                return self.send_json({"user": None})
            with connect() as db:
                user = db.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
            return self.send_json({"user": public_user(user) if user else None})
        if path == "/api/dashboard":
            uid = self.require_user()
            if uid is None:
                return
            with connect() as db:
                user = db.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
                tx = db.execute("SELECT * FROM transactions WHERE user_id=? ORDER BY happened_on DESC,id DESC", (uid,)).fetchall()
                goals = db.execute("SELECT * FROM goals WHERE user_id=? ORDER BY id DESC", (uid,)).fetchall()
            return self.send_json({"user": public_user(user), "transactions": tx, "goals": goals, "month": current_month()})
        if path.startswith("/api/"):
            return self.send_json({"error": "Rota não encontrada."}, 404)
        return self.send_file(path)

    def handle_post(self):
        path = urlparse(self.path).path
        try:
            data = self.body()
        except ValueError:  # json.JSONDecodeError também é um ValueError
            return self.send_json({"error": "Confira os dados enviados."}, 400)
        if path == "/api/assistant":
            return self.assistant(data)
        if path == "/api/register":
            name = str(data.get("name", "")).strip()[:80]
            email = str(data.get("email", "")).strip().lower()[:160]
            password = str(data.get("password", ""))
            salary = read_amount(data.get("salary") or 0)
            if len(name) < 2 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email) or len(password) < 6 or salary is None:
                return self.send_json({"error": "Informe nome, e-mail válido, salário e senha com pelo menos 6 caracteres."}, 400)
            # A coluna email é UNIQUE: se já existir uma conta (confirmada ou não), o MySQL recusa.
            try:
                with connect() as db:
                    uid = db.execute("INSERT INTO users(name,email,password,salary) VALUES(?,?,?,?)",
                                     (name, email, password_hash(password), salary)).lastrowid
                    if salary > 0:
                        db.execute("INSERT INTO transactions(user_id,title,category,kind,amount,happened_on,recurring) VALUES(?,?,?,?,?,?,?)",
                                   (uid, "Salário mensal", "Salário", "income", salary, date.today().isoformat(), 0))
            except IntegrityError:
                return self.send_json({"error": "Este e-mail já está cadastrado. Entre na sua conta."}, 409)
            # A conta fica salva, mas só pode ser usada depois de confirmar o código.
            sent = self.send_code_for(uid)
            return self.send_json(self.verify_payload(email, sent), 201)
        if path == "/api/login":
            email = str(data.get("email", "")).strip().lower()
            with connect() as db:
                user = db.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
            if not user or not verify_password(str(data.get("password", "")), user["password"]):
                return self.send_json({"error": "E-mail ou senha incorretos."}, 401)
            if not user["email_verified"]:
                # Senha certa, mas o e-mail ainda não foi confirmado: manda um código novo.
                sent = self.send_code_for(user["id"])
                return self.send_json(self.verify_payload(email, sent), 403)
            return self.send_json({"ok": True}, headers={"Set-Cookie": self.set_session(user["id"])})
        if path == "/api/verify-email":
            email = str(data.get("email", "")).strip().lower()
            code = re.sub(r"\D", "", str(data.get("code", "")))
            with connect() as db:
                user = db.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
                if not user or user["email_verified"]:
                    return self.send_json({"error": "Não há confirmação pendente para este e-mail. Tente entrar na conta."}, 400)
                error = check_code(db, user, code)
                if error:
                    return self.send_json({"error": error}, 400)
                db.execute("UPDATE users SET email_verified=1, verify_code=NULL, verify_expires=NULL, verify_attempts=0 WHERE id=?",
                           (user["id"],))
            # E-mail confirmado: já entra na conta.
            return self.send_json({"ok": True}, headers={"Set-Cookie": self.set_session(user["id"])})
        if path == "/api/forgot-password":
            # 1ª etapa do "Esqueci minha senha": envia um código para o e-mail.
            email = str(data.get("email", "")).strip().lower()
            # A resposta é sempre a mesma, exista ou não a conta, para ninguém descobrir quais e-mails estão cadastrados.
            message = f"Se {email} estiver cadastrado, enviamos um código de 6 dígitos. Confira também o spam."
            with connect() as db:
                user = db.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
            if user and email != "demo@mindfinance.app":  # a senha da demonstração não pode ser trocada
                try:
                    with connect() as db:
                        send_verification_code(db, user, reset=True)
                except (OSError, smtplib.SMTPException) as error:
                    print(f"Não foi possível enviar o e-mail: {error}")
                    return self.send_json({"error": "Não conseguimos enviar o e-mail agora. Tente novamente em instantes."}, 503)
            return self.send_json({"ok": True, "message": message})
        if path == "/api/reset-password":
            # 2ª etapa: confere o código e grava a senha nova.
            email = str(data.get("email", "")).strip().lower()
            code = re.sub(r"\D", "", str(data.get("code", "")))
            password = str(data.get("password", ""))
            if len(password) < 6:
                return self.send_json({"error": "A nova senha precisa ter pelo menos 6 caracteres."}, 400)
            with connect() as db:
                user = db.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
                error = check_code(db, user, code)
                if error:
                    return self.send_json({"error": error}, 400)
                # Grava o hash da nova senha. O código também prova que o e-mail é da pessoa, então ele fica confirmado.
                # session_version+1 encerra o login em outros aparelhos que usavam a senha antiga.
                db.execute("UPDATE users SET password=?, email_verified=1, verify_code=NULL, verify_expires=NULL, "
                           "verify_attempts=0, session_version=session_version+1 WHERE id=?",
                           (password_hash(password), user["id"]))
            return self.send_json({"ok": True}, headers={"Set-Cookie": self.set_session(user["id"])})
        if path == "/api/logout":
            uid = self.user_id()
            if uid is not None:
                with connect() as db:
                    row = db.execute("SELECT email FROM users WHERE id=?", (uid,)).fetchone()
                    if row and row["email"] == "demo@mindfinance.app":
                        reset_demo(db, uid)
                    db.execute("UPDATE users SET session_version=session_version+1 WHERE id=?", (uid,))
            return self.send_json({"ok": True}, headers={"Set-Cookie": f"mf_session=; {COOKIE_FLAGS}; Max-Age=0"})
        uid = self.require_user()
        if uid is None:
            return
        if path == "/api/transactions":
            values = read_transaction(data)
            if values is None:
                return self.send_json({"error": "Informe descrição, tipo, categoria, valor maior que zero e data válida."}, 400)
            with connect() as db:
                result = db.execute(
                    "INSERT INTO transactions(user_id,title,category,kind,amount,happened_on,recurring) VALUES(?,?,?,?,?,?,?)",
                    (uid, *values)
                )
                row = db.execute("SELECT * FROM transactions WHERE id=? AND user_id=?", (result.lastrowid, uid)).fetchone()
            return self.send_json({"transaction": row}, 201)
        if path == "/api/goals":
            values = read_goal(data)
            if values is None:
                return self.send_json({"error": "Informe o nome da meta, um valor-alvo válido e uma data válida."}, 400)
            with connect() as db:
                result = db.execute("INSERT INTO goals(user_id,title,target,saved,due_on) VALUES(?,?,?,?,?)", (uid, *values))
                row = db.execute("SELECT * FROM goals WHERE id=? AND user_id=?", (result.lastrowid, uid)).fetchone()
            return self.send_json({"goal": row}, 201)
        return self.send_json({"error": "Rota não encontrada."}, 404)

    def assistant(self, data):
        question = str(data.get("question", "")).strip()[:240]
        if not question:
            return self.send_json({"error": "Escreva uma pergunta para a Mindi."}, 400)

        # 0) Conversa simples: oi, obrigada, tchau... (com o primeiro nome, se a pessoa estiver logada)
        first_name = None
        if data.get("requires_account"):
            uid = self.user_id()
            if uid is not None:
                with connect() as db:
                    row = db.execute("SELECT name, email FROM users WHERE id=?", (uid,)).fetchone()
                if row:
                    # Na demonstração o nome é "Conta Demonstração"; "Oi, Conta!" ficaria estranho.
                    first_name = "visitante" if row["email"] == "demo@mindfinance.app" else row["name"].split()[0]
        chat = small_talk(question, first_name)
        if chat:
            return self.send_json({"answer": chat})

        # 1) Pedidos de ação ("registra uma despesa de 50 no mercado").
        action = assistant_action(question)
        if action == "goal":
            return self.send_json({"answer": (
                "Não consigo criar nem alterar metas por aqui. Para isso, abra o menu de três barras e "
                "entre em Metas: lá você pode criar uma nova meta ou clicar em Editar para atualizar o valor guardado."
            )})
        if action == "entry":
            if not data.get("requires_account") or self.user_id() is None:
                return self.send_json({"answer": "Para eu registrar despesas e receitas, entre na sua conta primeiro."})
            if parse_date(question) is None:
                return self.send_json({"answer": "Não entendi essa data. Escreva no formato dia/mês, por exemplo “dia 11/11”."})
            draft = draft_transaction(question)
            if draft is None:
                return self.send_json({"answer": (
                    "Não encontrei o valor. Tente, por exemplo: “registra uma despesa de 50 reais no mercado” "
                    "ou “recebi 300 de freelance”."
                )})
            # A Mindi só devolve um rascunho. O lançamento é salvo apenas quando a pessoa confirma,
            # pela mesma rota /api/transactions usada no formulário (com as mesmas validações).
            return self.send_json({"answer": draft_message(draft), "draft": draft})

        # 2) Dúvidas sobre como usar o site.
        site_answer = site_help_answer(question)
        if site_answer:
            return self.send_json({"answer": site_answer})

        if not data.get("requires_account"):
            return self.send_json({"answer": public_assistant_answer(question)})

        uid = self.user_id()
        if uid is None:
            return self.send_json({"error": "Sua sessão expirou. Entre novamente para consultar os dados da sua conta."}, 401)

        with connect() as db:
            user = db.execute("SELECT id, name, salary FROM users WHERE id=?", (uid,)).fetchone()
            if user is None:
                return self.send_json({"error": "Faça login para continuar."}, 401)
            transactions = db.execute(
                "SELECT title, category, kind, amount, recurring, happened_on "
                "FROM transactions WHERE user_id=? AND substr(happened_on,1,7)=?",
                (uid, current_month()),
            ).fetchall()
            goals = db.execute(
                "SELECT title, target, saved, due_on FROM goals WHERE user_id=? ORDER BY id DESC",
                (uid,),
            ).fetchall()
        answer = personal_assistant_answer(question, user, transactions, goals)
        return self.send_json({"answer": answer})

    def handle_patch(self):
        path = unquote(urlparse(self.path).path)
        transaction_match = re.fullmatch(r"/api/transactions/(\d+)", path)
        goal_match = re.fullmatch(r"/api/goals/(\d+)", path)
        if path != "/api/settings" and not goal_match and not transaction_match:
            return self.send_json({"error": "Rota não encontrada."}, 404)
        uid = self.require_user()
        if uid is None:
            return
        try:
            data = self.body()
        except ValueError:
            return self.send_json({"error": "Confira os dados enviados."}, 400)
        if transaction_match:
            values = read_transaction(data)
            if values is None:
                return self.send_json({"error": "Confira descrição, categoria, tipo, valor e data do lançamento."}, 400)
            transaction_id = int(transaction_match.group(1))
            with connect() as db:
                db.execute(
                    "UPDATE transactions SET title=?,category=?,kind=?,amount=?,happened_on=?,recurring=? WHERE id=? AND user_id=?",
                    (*values, transaction_id, uid)
                )
                row = db.execute("SELECT * FROM transactions WHERE id=? AND user_id=?", (transaction_id, uid)).fetchone()
            if row is None:
                return self.send_json({"error": "Lançamento não encontrado."}, 404)
            return self.send_json({"transaction": row})
        if goal_match:
            values = read_goal(data)
            if values is None:
                return self.send_json({"error": "Informe nome, valor-alvo, progresso e data válidos."}, 400)
            goal_id = int(goal_match.group(1))
            with connect() as db:
                db.execute("UPDATE goals SET title=?,target=?,saved=?,due_on=? WHERE id=? AND user_id=?",
                           (*values, goal_id, uid))
                row = db.execute("SELECT * FROM goals WHERE id=? AND user_id=?", (goal_id, uid)).fetchone()
            if row is None:
                return self.send_json({"error": "Meta não encontrada."}, 404)
            return self.send_json({"goal": row})
        allowed_accents = {"violet", "blue", "green", "rose", "amber"}
        theme = data.get("theme", "dark")
        accent = data.get("accent", "violet")
        name = str(data.get("name", "")).strip()[:80]
        salary = read_amount(data.get("salary", 0))
        if theme not in ("dark", "light") or accent not in allowed_accents or len(name) < 2 or salary is None:
            return self.send_json({"error": "Confira nome, salário, tema e cor escolhidos."}, 400)
        with connect() as db:
            db.execute("UPDATE users SET name=?, salary=?, theme=?, accent=? WHERE id=?", (name, salary, theme, accent, uid))
            user = db.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
        return self.send_json({"user": public_user(user)})


class _FakeSocket:
    """Imita uma conexão de rede para reaproveitar a classe Handler fora do servidor."""

    def __init__(self, request_bytes):
        self.request = io.BytesIO(request_bytes)
        self.response = io.BytesIO()

    def makefile(self, mode, *args, **kwargs):
        return self.request if "r" in mode else self.response

    def sendall(self, data):
        self.response.write(data)


def app(environ, start_response):
    """Entrada no formato WSGI, usada pelo Vercel quando a predefinição do projeto é "Python".
    Monta o pedido HTTP, passa para a mesma classe Handler e devolve a resposta."""
    path = environ.get("PATH_INFO", "/") or "/"
    if environ.get("QUERY_STRING"):
        path += "?" + environ["QUERY_STRING"]
    length = int(environ.get("CONTENT_LENGTH") or 0)
    body = environ["wsgi.input"].read(length) if length else b""
    lines = [f"{environ.get('REQUEST_METHOD', 'GET')} {path} HTTP/1.1",
             f"Content-Length: {len(body)}",
             f"Content-Type: {environ.get('CONTENT_TYPE', '')}",
             f"Cookie: {environ.get('HTTP_COOKIE', '')}"]
    raw_request = ("\r\n".join(lines) + "\r\n\r\n").encode() + body

    connection = _FakeSocket(raw_request)
    Handler(connection, ("127.0.0.1", 0), None)

    head, _, response_body = connection.response.getvalue().partition(b"\r\n\r\n")
    status_line, *header_lines = head.decode("iso-8859-1").split("\r\n")
    # Cabeçalhos de conexão (ex.: "Connection: close" das páginas 404) não são permitidos no WSGI.
    hop_by_hop = {"connection", "keep-alive", "transfer-encoding", "upgrade"}
    headers = [tuple(line.split(": ", 1)) for line in header_lines
               if ": " in line and line.split(":", 1)[0].lower() not in hop_by_hop]
    start_response(status_line.split(" ", 1)[1], headers)
    return [response_body]


# O servidor só inicia quando o arquivo é executado diretamente (py app.py).
# Isso permite importar as funções em testes sem abrir o servidor.
if __name__ == "__main__":
    try:
        init_db()
        _db_ready = True
    except mysql.connector.Error as error:
        print("Não foi possível conectar ao MySQL. Confira o usuário e a senha em config.py e verifique se o serviço MySQL está iniciado.")
        print(f"Detalhe: {error}")
        raise SystemExit(1)
    print(f"\nMindFinance disponível em http://127.0.0.1:{PORT}")
    print("Demonstração: demo@mindfinance.app / mindfinance\n")
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
