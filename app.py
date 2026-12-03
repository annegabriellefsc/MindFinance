import calendar
import hashlib
import hmac
import io
import json
import math
import os
import difflib
import gzip
import re
import secrets
import smtplib
import threading
import time
import unicodedata
from decimal import Decimal
from email.message import EmailMessage
from email.utils import parsedate_to_datetime
from datetime import date, datetime, timedelta, timezone
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ElementTree

import mysql.connector
from mysql.connector import IntegrityError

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


ON_VERCEL = any(os.environ.get(name) for name in ("VERCEL", "VERCEL_ENV", "VERCEL_REGION", "AWS_LAMBDA_FUNCTION_NAME"))
COOKIE_FLAGS = "Path=/; HttpOnly; SameSite=Lax" + ("; Secure" if ON_VERCEL else "")

BASE = Path(__file__).resolve().parent
DATA = BASE / "dados"
SECRET_FILE = DATA / ".secret"
PORT = int(os.environ.get("MINDFINANCE_PORT", "8000"))
EXPENSE_CATEGORIES = ["Moradia", "Mercado", "Transporte", "Assinaturas", "Lazer", "Saúde", "Educação", "Outros"]
INCOME_CATEGORIES = ["Salário", "Extra", "Outros"]
MAX_AMOUNT = 9_999_999_999.99
PUBLIC_FILES = {"/index.html", "/style.css", "/script.js"}
IMAGES = BASE / "imagens"
MIME_TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
              ".js": "text/javascript; charset=utf-8", ".png": "image/png"}


def brazil_today():
    return (datetime.now(timezone.utc) - timedelta(hours=3)).date()


def current_month():
    return brazil_today().strftime("%Y-%m")


def read_amount(value):
    try:
        amount = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(amount) or amount < 0 or amount > MAX_AMOUNT:
        return None
    return round(amount, 2)

def transaction_error(data):
    try:
        too_big = float(data.get("amount")) > MAX_AMOUNT
    except (TypeError, ValueError):
        too_big = False
    if too_big:
        return "O valor máximo permitido é R$ 9.999.999.999,99."
    return "Informe descrição, tipo, categoria, valor maior que zero e data válida."

REQUIRED_ON_VERCEL = ["MYSQL_HOST", "MYSQL_PORT", "MYSQL_USER", "MYSQL_PASSWORD", "MYSQL_DATABASE", "MINDFINANCE_SECRET"]
MISSING_SETTINGS = [name for name in REQUIRED_ON_VERCEL if not os.environ.get(name)] if ON_VERCEL else []

SECRET = os.environ.get("MINDFINANCE_SECRET", "").encode()
if not SECRET and not ON_VERCEL:
    DATA.mkdir(exist_ok=True)
    if not SECRET_FILE.exists():
        SECRET_FILE.write_bytes(secrets.token_bytes(32))
    SECRET = SECRET_FILE.read_bytes()


def password_hash(password, salt=None):
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 180_000)
    return salt.hex() + "$" + digest.hex()


def verify_password(password, stored):
    salt_hex, _, _ = stored.partition("$")
    return hmac.compare_digest(password_hash(password, bytes.fromhex(salt_hex)), stored)


CODE_MINUTES = 15
CODE_MAX_ATTEMPTS = 5
CODE_RESEND_SECONDS = 60


def code_hash(code):
    return hmac.new(SECRET, code.encode(), hashlib.sha256).hexdigest()


def send_email(to_address, subject, text):
    smtp_user = config.SMTP_USER
    if not smtp_user:
        print(f"\n[E-MAIL DE TESTE - configure o SMTP em config.py]\nPara: {to_address}\n{text}\n")
        return
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = config.SMTP_FROM or smtp_user
    message["To"] = to_address
    message.set_content(text)
    with smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT, timeout=15) as smtp:
        smtp.starttls()
        smtp.login(smtp_user, config.SMTP_PASSWORD)
        smtp.send_message(message)


def send_verification_code(db, user, reset=False):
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


def reset_demo(db, uid):
    today = brazil_today()
    db.execute("DELETE FROM transactions WHERE user_id=?", (uid,))
    db.execute("DELETE FROM goals WHERE user_id=?", (uid,))
    db.execute("DELETE FROM planned_expenses WHERE user_id=?", (uid,))
    card_due = today + timedelta(days=5)
    db.execute("INSERT INTO planned_expenses(user_id,title,category,amount,due_on,due_day,recurring,variable) VALUES(?,?,?,?,?,?,?,?)",
               (uid, "Fatura do cartão", "Outros", 0, card_due.isoformat(), card_due.day, 1, 1))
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
        happened = today.replace(day=min(day, today.day)).isoformat()
        db.execute("INSERT INTO transactions(user_id,title,category,kind,amount,happened_on,recurring) VALUES(?,?,?,?,?,?,?)",
                   (uid, title, category, kind, amount, happened, recurring))
        if recurring:
            add_fixed_planned(db, uid, title, category, amount, today.replace(day=day).isoformat())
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
        """CREATE TABLE IF NOT EXISTS planned_expenses (
          id BIGINT AUTO_INCREMENT PRIMARY KEY,
          user_id BIGINT NOT NULL,
          title VARCHAR(100) NOT NULL,
          category VARCHAR(40) NOT NULL,
          amount DECIMAL(12,2) NOT NULL,
          due_on CHAR(10) NOT NULL,
          due_day INT NOT NULL,
          recurring TINYINT(1) NOT NULL DEFAULT 0,
          variable TINYINT(1) NOT NULL DEFAULT 0,
          paid TINYINT(1) NOT NULL DEFAULT 0,
          FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        ) ENGINE=InnoDB""",
        """CREATE TABLE IF NOT EXISTS reminders_sent (
          reminder_key VARCHAR(190) PRIMARY KEY,
          sent_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
        ) ENGINE=InnoDB""",
        """CREATE TABLE IF NOT EXISTS goals (
          id BIGINT AUTO_INCREMENT PRIMARY KEY,
          user_id BIGINT NOT NULL,
          title VARCHAR(100) NOT NULL,
          target DECIMAL(12,2) NOT NULL,
          saved DECIMAL(12,2) NOT NULL DEFAULT 0,
          due_on CHAR(10),
          done TINYINT(1) NOT NULL DEFAULT 0,
          FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        ) ENGINE=InnoDB""",
    ]
    with connect() as db:
        for table in tables:
            db.execute(table)
        goal_columns = [row["Field"] for row in db.execute("SHOW COLUMNS FROM goals").fetchall()]
        if "done" not in goal_columns:
            db.execute("ALTER TABLE goals ADD COLUMN done TINYINT(1) NOT NULL DEFAULT 0")
        if not db.execute("SELECT 1 FROM reminders_sent WHERE reminder_key='conversao:fixas'").fetchone():
            convert_old_fixed(db)
            db.execute("INSERT INTO reminders_sent(reminder_key) VALUES('conversao:fixas')")
        demo = db.execute("SELECT id FROM users WHERE email='demo@mindfinance.app'").fetchone()
        if demo:
            uid = demo["id"]
        else:
            uid = db.execute(
                "INSERT INTO users(name,email,password,salary,email_verified) VALUES(?,?,?,?,1)",
                ("Conta Demonstração", "demo@mindfinance.app", password_hash("mindfinance"), 5200),
            ).lastrowid
        if not demo or reset_demo_data:
            reset_demo(db, uid)


_db_ready = False


def ensure_db():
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


GREETING_WORDS = {"oi", "oii", "oie", "oiee", "ola", "opa", "eai", "e", "ai", "hey", "hello", "salve",
                  "bom", "boa", "dia", "tarde", "noite"}
COURTESY_WORDS = {"mindi", "tudo", "bem", "bom", "como", "vai", "voce", "esta", "ta", "td", "blz", "beleza", "e", "com"}
THANKS_WORDS = {"obrigado", "obrigada", "obg", "brigado", "brigada", "valeu", "vlw", "agradeco", "muito"}
BYE_WORDS = {"tchau", "tchauzinho", "ate", "mais", "logo", "amanha", "flw", "falou", "adeus"}
HELP_PHRASES = ("quem e voce", "quem e vc", "o que voce faz", "o que vc faz", "o que voce sabe fazer",
                "como voce pode me ajudar", "ajuda", "help", "me ajuda")


def small_talk(question, first_name=None):
    text = normalized_text(question)
    words = set(text.split())
    if not words:
        return None
    greeting = "Oi"
    for opening in ("bom dia", "boa tarde", "boa noite"):
        if text.startswith(opening):
            greeting = opening.capitalize()
    hello = f"{greeting}, {first_name}!" if first_name else f"{greeting}!"

    if first_name:
        intro = ("Eu sou a Mindi, a assistente do MindFinance. Posso tirar dúvidas sobre o site, resumir seus gastos "
                 "e metas e registrar despesas ou receitas para você. É só me dizer do que precisa. 😊")
    else:
        intro = ("Eu sou a Mindi, a assistente do MindFinance. Posso explicar como o site funciona e dar dicas sobre "
                 "orçamento, gastos e metas. Para eu consultar seus próprios dados, é só entrar na sua conta. 😊")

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

ACTION_WORDS = ("coloca", "coloque", "adiciona", "adicione", "registra", "registre", "lanca", "lance",
                "anota", "anote", "inclui", "inclua", "cria", "crie", "gastei", "paguei", "comprei",
                "recebi", "ganhei", "guardei", "depositei", "guarda", "guarde", "deposita", "deposite",
                "separa", "separe", "poe", "bota", "cadastra", "cadastre", "agenda", "agende")
QUESTION_WORDS = ("como", "onde", "qual", "quais", "quanto", "posso", "consigo", "da pra", "e possivel")
INCOME_WORDS = ("receita", "recebi", "ganhei", "renda", "salario", "freelance", "freela", "extra", "bico")


def assistant_action(question):
    text = normalized_text(question)
    if not mentions(text, *ACTION_WORDS) or mentions(text, *QUESTION_WORDS) or question.strip().endswith("?"):
        return None
    if mentions(text, "meta", "metas", "objetivo", "objetivos", "guardei", "guarda", "guarde", "depositei", "deposita", "deposite"):
        if mentions(text, "cria", "crie", "nova", "altera", "altere", "muda", "mude", "apaga", "apague"):
            return "goal"
        return "deposit"
    return "entry"


TITLE_STOPWORDS = {"para", "minha", "meta", "metas", "nova", "novo", "conta", "contas", "fatura", "das", "dos", "com"}


def find_by_title(question, items, single_fallback=True):
    text = normalized_text(question)
    best, best_score = None, 0
    for item in items:
        words = [word for word in normalized_text(item["title"]).split()
                 if len(word) > 2 and word not in TITLE_STOPWORDS]
        score = sum(1 for word in words if mentions(text, word))
        if score > best_score:
            best, best_score = item, score
    if best is None and single_fallback and len(items) == 1:
        return items[0]
    return best


CANCEL_WORDS = ("cancelei", "cancelar", "cancela", "cancele", "encerrar", "encerra", "encerre",
                "parei de pagar", "nao pago mais", "nao vou pagar mais", "nao quero mais")
REMOVE_WORDS = ("tira", "tirar", "tire", "remove", "remover", "remova", "exclui", "excluir", "exclua",
                "apaga", "apagar", "apague", "deleta", "deletar", "delete", "retira", "retirar", "retire")
DUE_WORDS = ("vence", "vencem", "vencendo", "vencimento", "vencimentos", "a pagar", "pra pagar", "para pagar",
             "previstas", "prevista", "boletos", "proximas contas")
PAST_WORDS = ("paguei", "gastei", "comprei", "recebi", "ganhei", "guardei", "depositei")
LEADING_WORDS = {"me", "lembra", "lembre", "lembrete", "de", "da", "do", "das", "dos", "adiciona", "adicione",
                 "cadastra", "cadastre", "coloca", "coloque", "registra", "registre", "cria", "crie", "anota",
                 "anote", "agenda", "agende", "uma", "um", "a", "o", "as", "os", "nova", "novo", "despesa",
                 "prevista", "pagar", "que", "eu", "preciso", "tenho", "vou", "e", "mindi", "por", "favor"}
TRAILING_WORDS = {"de", "da", "do", "no", "na", "em", "que", "vence", "vencimento", "com", "valor", "todo", "todos",
                  "mes", "meses", "mensal", "fixa", "dia", "e", "reais", "real", "sem", "vai", "vencer", "para",
                  "pra", "o", "a", "os", "as", "sempre", "amanha", "hoje", "mensalmente", "depois", "antes",
                  "ontem", "anteontem"}


def planned_intent(question):
    text = normalized_text(question)
    if mentions(text, *CANCEL_WORDS):
        return "cancel"
    if mentions(text, *REMOVE_WORDS) and mentions(text, "fixa", "fixas", "fixo", "fixos", "assinatura", "mensal", "todo mes"):
        return "cancel"
    asks = mentions(text, *QUESTION_WORDS) or mentions(text, "o que tenho", "tenho que pagar", "quais sao")
    if asks and mentions(text, *DUE_WORDS):
        return "list"
    if asks or mentions(text, *PAST_WORDS) or mentions(text, *REMOVE_WORDS):
        return None
    if mentions(text, "lembra", "lembre", "lembrete", "prevista", "vence", "vencimento", "vai vencer"):
        return "add"
    if mentions(text, "conta", "fatura", "boleto") and DATE_PATTERN.search(question):
        return "add"
    if mentions(text, *ACTION_WORDS) and written_date_is_future(question):
        return "add"
    return None


def written_date_is_future(question):
    found, _ = written_date(question)
    return found is not None and found > brazil_today()


ENTRY_WORDS = ("lancamento", "lancamentos", "gasto", "gastos", "despesa", "receita", "compra", "registro")
GOAL_VALUE_WORDS = ("valor", "dinheiro", "guardado", "guardei", "deposito", "depositei")


def delete_intent(question):
    text = normalized_text(question)
    if not mentions(text, *REMOVE_WORDS) or mentions(text, "fixa", "fixas", "fixo", "assinatura", "mensal", "prevista"):
        return False
    if mentions(text, "meta", "metas"):
        return bool(parse_brl(question)) or mentions(text, *GOAL_VALUE_WORDS)
    return mentions(text, *ENTRY_WORDS)


def find_transaction(question, transactions):
    text = normalized_text(question)
    amount = parse_brl(question)
    items = transactions
    if mentions(text, "meta", "metas"):
        items = [item for item in items if item["category"] == "Metas"]
    elif mentions(text, "receita"):
        items = [item for item in items if item["kind"] == "income"]
    elif mentions(text, "gasto", "gastos", "despesa", "compra"):
        items = [item for item in items if item["kind"] == "expense"]
    if amount:
        items = [item for item in items if abs(float(item["amount"]) - amount) < 0.005]
    named = [dict(item, title=f"{item['title']} {item['category']}") for item in items]
    best = find_by_title(question, named, single_fallback=False)
    if best:
        return next(item for item in items if item["id"] == best["id"])
    if items and (amount or mentions(text, "ultimo", "ultima")):
        return items[0]
    return None


def delete_message(item):
    day = date.fromisoformat(item["happened_on"]).strftime("%d/%m/%Y")
    if item["category"] == "Metas":
        return (f"Vou excluir {format_brl(item['amount'])} guardado na meta “{item['title'][6:]}”, do dia {day}. "
                "O valor sai da meta e volta para o seu saldo. Confirma?")
    return (f"Vou excluir o lançamento “{item['title']}” ({item['category']}) de {format_brl(item['amount'])}, "
            f"do dia {day}. Essa ação não pode ser desfeita. Confirma?")


def parse_due(question):
    today = brazil_today()
    match = DATE_PATTERN.search(question)
    if match and match.group(4):
        day = int(match.group(4))
        if not 1 <= day <= 31:
            return None
        due = today.replace(day=min(day, calendar.monthrange(today.year, today.month)[1]))
        return due if due >= today else next_month_due(due, day)
    found, kind = written_date(question)
    if kind is None:
        return relative_day(question)
    if found and kind == "data" and found < today:
        found = date(found.year + 1, found.month, min(found.day, calendar.monthrange(found.year + 1, found.month)[1]))
    return found


ENTRY_LEADING_WORDS = LEADING_WORDS | {"gastei", "paguei", "comprei", "recebi", "ganhei", "no", "na", "nos", "nas", "em",
                                       "com", "pra", "para", "pelo", "pela", "receita", "reais", "real", "conto",
                                       "ontem", "hoje", "amanha", "anteontem", "antes", "depois", "meu", "minha"}


def planned_title(question, leading=LEADING_WORDS):
    text = DATE_PATTERN.sub(" ", question)
    text = re.sub(r"r\$\s*\d[\d.,]*|\b\d[\d.,]*\s*(?:reais|real|conto)?", " ", text, flags=re.IGNORECASE)
    words = re.findall(r"[\wÀ-ÿ]+", text)
    while words and normalized_text(words[0]) in leading:
        words.pop(0)
    while words and normalized_text(words[-1]) in TRAILING_WORDS:
        words.pop()
    title = " ".join(words)[:100]
    return title[:1].upper() + title[1:] if title else None


def draft_planned(question):
    due = parse_due(question)
    title = planned_title(question)
    if due is None or not title:
        return None
    text = normalized_text(question)
    category = next((name for name, words in CATEGORY_ALIASES.items() if mentions(text, name, *words)), "Outros")
    recurring = mentions(text, "todo mes", "todos os meses", "mensal", "mensalmente", "fixa", "sempre")
    return {"title": title, "category": category, "amount": parse_brl(question) or 0,
            "due_on": due.isoformat(), "recurring": recurring}


def planned_draft_message(draft):
    due = date.fromisoformat(draft["due_on"]).strftime("%d/%m/%Y")
    value = f"de {format_brl(draft['amount'])}" if draft["amount"] else "sem valor definido (você pode colocar depois em Editar)"
    repeat = " Ela vai se repetir todo mês." if draft["recurring"] else ""
    return (f"Vou cadastrar a despesa prevista “{draft['title']}” {value}, categoria {draft['category']}, "
            f"com vencimento em {due}.{repeat} Você recebe um lembrete por e-mail um dia antes e no dia. Confirma?")


def planned_list_answer(question, planned):
    if not planned:
        return ("Você não tem contas previstas. Para cadastrar, diga por exemplo “lembra da fatura do cartão dia 10” "
                "ou use a página Despesas previstas.")
    text = normalized_text(question)
    today = brazil_today()
    if mentions(text, "hoje"):
        limit, period = today, "hoje"
    elif mentions(text, "amanha"):
        limit, period = today + timedelta(days=1), "até amanhã"
    elif mentions(text, "semana"):
        limit, period = today + timedelta(days=7), "nos próximos 7 dias"
    elif mentions(text, "mes"):
        limit, period = today.replace(day=calendar.monthrange(today.year, today.month)[1]), "até o fim do mês"
    else:
        limit, period = None, ""
    items = [item for item in planned if limit is None or date.fromisoformat(item["due_on"]) <= limit]
    if not items:
        return f"Nenhuma conta vence {period}. Sua próxima conta é “{planned[0]['title']}”, em {date.fromisoformat(planned[0]['due_on']).strftime('%d/%m/%Y')}."
    lines = [f"Suas contas {period}:" if period else "Suas próximas contas:"]
    for item in items[:8]:
        due = date.fromisoformat(item["due_on"])
        days = (due - today).days
        if days < 0:
            when = f"atrasada desde {due.strftime('%d/%m')}"
        elif days == 0:
            when = "vence hoje"
        elif days == 1:
            when = "vence amanhã"
        else:
            when = f"vence em {due.strftime('%d/%m')}"
        value = format_brl(item["amount"]) if float(item["amount"]) > 0 else "valor a definir"
        fixed = " (fixa)" if item["recurring"] else ""
        lines.append(f"• {item['title']}{fixed}: {value}, {when}")
    if len(items) > 8:
        lines.append(f"…e mais {len(items) - 8} na página Despesas previstas.")
    total = sum(float(item["amount"]) for item in items)
    missing = " Algumas ainda estão sem valor." if any(float(item["amount"]) == 0 for item in items) else ""
    lines.append(f"Total: {format_brl(total)}.{missing}")
    return "\n".join(lines)


DATE_PATTERN = re.compile(r"\b(?:dia\s+)?(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?\b|\bdia\s+(\d{1,2})\b", re.IGNORECASE)


def written_date(question):
    match = DATE_PATTERN.search(question)
    if not match:
        return None, None
    day_text, month_text, year_text, only_day = match.groups()
    today = brazil_today()
    try:
        if only_day:
            return today.replace(day=int(only_day)), "dia"
        year = int(year_text) if year_text else today.year
        if year < 100:
            year += 2000
        return date(year, int(month_text), int(day_text)), "ano" if year_text else "data"
    except ValueError:
        return None, "invalida"


RELATIVE_DAYS = (("depois de amanha", 2), ("antes de ontem", -2), ("anteontem", -2),
                 ("amanha", 1), ("ontem", -1), ("hoje", 0))


def relative_day(question):
    padded = f" {' '.join(re.findall(r'[a-z]+', normalized_text(question)))} "
    for phrase, days in RELATIVE_DAYS:
        if f" {phrase} " in padded:
            return brazil_today() + timedelta(days=days)
    return None


def parse_date(question):
    today = brazil_today()
    relative = relative_day(question)
    if relative:
        return relative
    found, kind = written_date(question)
    if kind is None:
        return today
    if found and kind == "data" and found > today:
        found = date(found.year - 1, found.month, min(found.day, calendar.monthrange(found.year - 1, found.month)[1]))
    return found


def parse_brl(question):
    text = DATE_PATTERN.sub(" ", question)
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
        title = planned_title(question, ENTRY_LEADING_WORDS) or {"Salário": "Salário", "Extra": "Renda extra"}.get(category, "Receita")
    else:
        kind = "expense"
        category = next((name for name, words in CATEGORY_ALIASES.items() if mentions(text, name, *words)), "Outros")
        title = planned_title(question, ENTRY_LEADING_WORDS) or (category if category != "Outros" else "Despesa")
    return {"title": title, "category": category, "kind": kind, "amount": amount,
            "happened_on": happened.isoformat(), "recurring": False}


def draft_message(draft):
    kind = "uma despesa" if draft["kind"] == "expense" else "uma receita"
    day = date.fromisoformat(draft["happened_on"])
    today = brazil_today()
    names = {today: "hoje", today - timedelta(days=1): "ontem", today - timedelta(days=2): "anteontem",
             today + timedelta(days=1): "amanhã", today + timedelta(days=2): "depois de amanhã"}
    when = f"de {names[day]} ({day.strftime('%d/%m/%Y')})" if day in names else f"de {day.strftime('%d/%m/%Y')}"
    return (f"Vou registrar {kind} de {format_brl(draft['amount'])} na categoria {draft['category']}, "
            f"com data {when}. Confirma?")


def history_answer(question, user, transactions):
    text = normalized_text(question)
    today = brazil_today()
    month = today.strftime("%Y-%m")
    previous = (today.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
    this_month = [item for item in transactions if item["happened_on"].startswith(month)]

    def total(kind, items):
        return sum(float(item["amount"]) for item in items if item["kind"] == kind)

    if mentions(text, "ultimos lancamentos", "ultimas despesas", "ultimos gastos", "ultimas compras", "lancamentos recentes"):
        if not transactions:
            return "Você ainda não tem lançamentos."
        lines = ["Seus últimos lançamentos:"]
        for item in transactions[:5]:
            sign = "+" if item["kind"] == "income" else "−"
            day = date.fromisoformat(item["happened_on"]).strftime("%d/%m")
            lines.append(f"• {item['title']} ({item['category']}): {sign} {format_brl(item['amount'])}, em {day}")
        return "\n".join(lines)
    if mentions(text, "mes passado", "mes anterior", "ultimo mes"):
        now = total("expense", this_month)
        before = total("expense", [item for item in transactions if item["happened_on"].startswith(previous)])
        if not before:
            return f"Não há despesas no mês passado para comparar. Neste mês você gastou {format_brl(now)}."
        if abs(now - before) < 0.005:
            return f"Você gastou o mesmo que no mês passado: {format_brl(now)}."
        word = "mais" if now > before else "menos"
        return (f"Neste mês você gastou {format_brl(now)}, {format_brl(abs(now - before))} a {word} "
                f"que no mês passado ({format_brl(before)}).")
    if mentions(text, "maior gasto", "maior despesa", "gasto mais alto", "despesa mais alta", "maior compra"):
        expenses = [item for item in this_month if item["kind"] == "expense"]
        if not expenses:
            return "Você ainda não tem despesas neste mês."
        top = max(expenses, key=lambda item: float(item["amount"]))
        day = date.fromisoformat(top["happened_on"]).strftime("%d/%m")
        return f"Seu maior gasto deste mês foi “{top['title']}” ({top['category']}): {format_brl(top['amount'])}, em {day}."
    if mentions(text, "por dia", "diario", "diaria", "posso gastar"):
        has_salary = any(item["category"] == "Salário" for item in this_month if item["kind"] == "income")
        balance = total("income", this_month) + (0 if has_salary else float(user["salary"] or 0)) - total("expense", this_month)
        days_left = calendar.monthrange(today.year, today.month)[1] - today.day + 1
        if balance <= 0:
            state = f"negativo em {format_brl(-balance)}" if balance < 0 else "zerado"
            return f"Seu saldo deste mês está {state}. O ideal é evitar novos gastos até entrar mais dinheiro."
        return (f"Seu saldo deste mês é {format_brl(balance)}. Faltam {days_left} dias para o mês acabar, contando hoje, "
                f"então dá para gastar cerca de {format_brl(balance / days_left)} por dia.")
    return None


def personal_assistant_answer(question, user, transactions, goals):
    text = normalized_text(question)
    expenses = [item for item in transactions if item["kind"] == "expense"]
    incomes = [item for item in transactions if item["kind"] == "income"]
    expense_total = sum(float(item["amount"]) for item in expenses)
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
            days = max(0, (date.fromisoformat(goal["due_on"]) - brazil_today()).days)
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
            days_elapsed = max(1, brazil_today().day)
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
            return f"Uma forma simples de avançar é definir um limite para {top_category[0]}, sua maior categoria ({format_brl(top_category[1])}), e conferir esse valor ao longo do mês. Seu saldo registrado está em {format_brl(balance)}."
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
    text = str(value or "")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        return None
    try:
        date.fromisoformat(text)
    except ValueError:
        return None
    return text


def read_transaction(data):
    title = str(data.get("title", "")).strip()[:100]
    kind = str(data.get("kind", "expense"))
    category = str(data.get("category", "Outros")).strip()
    amount = read_amount(data.get("amount"))
    happened = read_date(data.get("happened_on") or brazil_today().isoformat())
    allowed_categories = EXPENSE_CATEGORIES if kind == "expense" else INCOME_CATEGORIES
    if not title or kind not in ("income", "expense") or category not in allowed_categories:
        return None
    if not amount or not happened:
        return None
    recurring = bool(data.get("recurring")) and kind == "expense"
    return title, category, kind, amount, happened, int(recurring)


def read_planned(data):
    title = str(data.get("title", "")).strip()[:100]
    category = str(data.get("category", "Outros")).strip()
    amount = read_amount(data.get("amount") or 0)
    due = read_date(data.get("due_on") or "")
    if not title or category not in EXPENSE_CATEGORIES or amount is None or not due:
        return None
    recurring = 1 if data.get("recurring") else 0
    return title, category, amount, due, date.fromisoformat(due).day, recurring


def next_month_due(due, day):
    year, month = (due.year + 1, 1) if due.month == 12 else (due.year, due.month + 1)
    return date(year, month, min(day, calendar.monthrange(year, month)[1]))


def add_fixed_planned(db, uid, title, category, amount, happened_on):
    exists = db.execute("SELECT id FROM planned_expenses WHERE user_id=? AND recurring=1 AND paid=0 AND LOWER(title)=?",
                        (uid, title.strip().lower())).fetchone()
    if exists:
        return
    happened = date.fromisoformat(happened_on)
    due = next_month_due(happened, happened.day)
    db.execute("INSERT INTO planned_expenses(user_id,title,category,amount,due_on,due_day,recurring) VALUES(?,?,?,?,?,?,1)",
               (uid, title, category, amount, due.isoformat(), happened.day))


def convert_old_fixed(db):
    rows = db.execute(
        "SELECT t.user_id, t.title, t.category, t.amount, t.happened_on FROM transactions t "
        "JOIN users u ON u.id=t.user_id WHERE t.recurring=1 AND t.kind='expense' AND u.email<>'demo@mindfinance.app' "
        "ORDER BY t.happened_on DESC, t.id DESC"
    ).fetchall()
    today = brazil_today()
    for row in rows:
        first = date.fromisoformat(row["happened_on"])
        due = next_month_due(first, first.day)
        while due < today:
            due = next_month_due(due, first.day)
        exists = db.execute("SELECT id FROM planned_expenses WHERE user_id=? AND recurring=1 AND paid=0 AND LOWER(title)=?",
                            (row["user_id"], row["title"].strip().lower())).fetchone()
        if not exists:
            db.execute("INSERT INTO planned_expenses(user_id,title,category,amount,due_on,due_day,recurring) VALUES(?,?,?,?,?,?,1)",
                       (row["user_id"], row["title"], row["category"], row["amount"], due.isoformat(), first.day))


def collect_reminders(db, today):
    tomorrow = today + timedelta(days=1)
    rows = db.execute(
        "SELECT p.id, p.title, p.category, p.amount, p.due_on, p.recurring, u.id AS user_id, u.name, u.email "
        "FROM planned_expenses p JOIN users u ON u.id=p.user_id "
        "WHERE p.paid=0 AND u.email_verified=1 AND u.email<>'demo@mindfinance.app' AND p.due_on IN (?,?)",
        (today.isoformat(), tomorrow.isoformat())
    ).fetchall()
    return [(row, date.fromisoformat(row["due_on"]), "despesa fixa mensal" if row["recurring"] else "despesa prevista")
            for row in rows]


def reminder_text(name, items, today):
    lines = [f"Olá, {name.split()[0]}!", "", "Este é o lembrete das suas contas no MindFinance:", ""]
    for row, due, kind in items:
        when = "vence hoje" if due == today else "vence amanhã"
        value = format_brl(row["amount"]) if float(row["amount"]) > 0 else "valor a definir"
        lines.append(f"- {row['title']} ({kind}, categoria {row['category']}): "
                     f"{value}, {when}, {due.strftime('%d/%m/%Y')}.")
    lines += ["", "Quando pagar, clique em \"Paguei\" na página Despesas previstas para a conta sair do seu saldo."]
    if any(kind == "despesa fixa mensal" for _, _, kind in items):
        lines.append("As despesas fixas voltam sozinhas para a lista do mês seguinte.")
    lines += ["", "Equipe MindFinance"]
    return "\n".join(lines)


def send_reminders(today=None):
    today = today or brazil_today()
    by_email = {}
    with connect() as db:
        for row, due, kind in collect_reminders(db, today):
            when = "hoje" if due == today else "amanha"
            key = f"prevista:{row['id']}:{due}:{when}"
            try:
                db.execute("INSERT INTO reminders_sent(reminder_key) VALUES(?)", (key,))
            except IntegrityError:
                continue
            info = by_email.setdefault(row["email"], {"name": row["name"], "items": [], "keys": []})
            info["items"].append((row, due, kind))
            info["keys"].append(key)
    sent = 0
    for email, info in by_email.items():
        try:
            send_email(email, "Lembrete de contas - MindFinance", reminder_text(info["name"], info["items"], today))
            sent += 1
        except Exception as error:
            print(f"Não foi possível enviar o lembrete para {email}: {error}")
            with connect() as db:
                for key in info["keys"]:
                    db.execute("DELETE FROM reminders_sent WHERE reminder_key=?", (key,))
    return sent


def reminder_loop():
    while True:
        try:
            send_reminders()
        except Exception as error:
            print(f"Erro ao verificar os lembretes: {error}")
        time.sleep(3600)


MARKET_CACHE = {}
MARKET_ERRORS = {}
NEWS_FEEDS = [("g1", "https://g1.globo.com/rss/g1/economia/"), ("InfoMoney", "https://www.infomoney.com.br/feed/")]
INDICATORS = [("Selic", 432, "% ao ano", "Taxa básica de juros do país, definida pelo Banco Central."),
              ("CDI", 12, "% ao ano", "Referência para a renda fixa (CDB, Tesouro Selic, fundos DI)."),
              ("Inflação (IPCA)", 13522, "% em 12 meses", "Quanto os preços subiram no último ano.")]


def fetch_url(url):
    headers = {"User-Agent": "Mozilla/5.0 (compatible; MindFinance)", "Cache-Control": "no-cache", "Pragma": "no-cache"}
    with urlopen(Request(url, headers=headers), timeout=8) as response:
        raw = response.read(2_000_000)
    return gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw


def cached(key, seconds, loader):
    saved = MARKET_CACHE.get(key)
    if saved and time.time() - saved[0] < seconds:
        return saved[1]
    try:
        value = loader()
    except Exception as error:
        MARKET_ERRORS[key] = f"{type(error).__name__}: {error}"[:200]
        print(f"Não foi possível atualizar {key}: {error}")
        return saved[1] if saved else None
    MARKET_ERRORS.pop(key, None)
    MARKET_CACHE[key] = (time.time(), value)
    return value


def load_quotes():
    try:
        data = json.loads(fetch_url("https://economia.awesomeapi.com.br/json/last/USD-BRL,EUR-BRL,BTC-BRL"))
        names = {"USD": "Dólar", "EUR": "Euro", "BTC": "Bitcoin"}
        return [{"code": item["code"], "name": names[item["code"]], "value": float(item["bid"]),
                 "change": float(item["pctChange"]), "high": float(item["high"]), "low": float(item["low"]),
                 "source": "AwesomeAPI"} for item in data.values() if item["code"] in names]
    except Exception as error:
        MARKET_ERRORS["cotações (AwesomeAPI)"] = f"{type(error).__name__}: {error}"[:200]
        return load_quotes_binance()


def load_quotes_binance():
    def ticker(symbol):
        item = json.loads(fetch_url(f"https://api.binance.com/api/v3/ticker/24hr?symbol={symbol}"))
        return float(item["lastPrice"]), float(item["priceChangePercent"]), float(item["highPrice"]), float(item["lowPrice"])
    dollar, dollar_change, dollar_high, dollar_low = ticker("USDTBRL")
    euro, euro_change, _, _ = ticker("EURUSDT")
    bitcoin, bitcoin_change, bitcoin_high, bitcoin_low = ticker("BTCBRL")
    euro_change_brl = ((1 + euro_change / 100) * (1 + dollar_change / 100) - 1) * 100
    return [{"code": "USD", "name": "Dólar", "value": dollar, "change": dollar_change, "high": dollar_high, "low": dollar_low, "source": "Binance"},
            {"code": "EUR", "name": "Euro", "value": euro * dollar, "change": euro_change_brl, "high": None, "low": None, "source": "Binance"},
            {"code": "BTC", "name": "Bitcoin", "value": bitcoin, "change": bitcoin_change, "high": bitcoin_high, "low": bitcoin_low, "source": "Binance"}]


def load_indicators():
    result = []
    for name, series, unit, about in INDICATORS:
        url = f"https://api.bcb.gov.br/dados/serie/bcdata.sgs.{series}/dados/ultimos/1?formato=json&_={int(time.time())}"
        last = json.loads(fetch_url(url))[-1]
        value = float(last["valor"])
        if name == "CDI":
            value = ((1 + value / 100) ** 252 - 1) * 100
        result.append({"name": name, "value": round(value, 2), "unit": unit, "date": last["data"], "about": about})
    return result


def load_news():
    news = []
    for source, url in NEWS_FEEDS:
        try:
            items = ElementTree.fromstring(fetch_url(url)).findall("./channel/item")
        except Exception as error:
            print(f"Não foi possível ler as notícias de {source}: {error}")
            continue
        for item in items[:15]:
            title, link = (item.findtext("title") or "").strip(), (item.findtext("link") or "").strip()
            try:
                published = parsedate_to_datetime(item.findtext("pubDate")).astimezone(timezone.utc)
            except (TypeError, ValueError):
                continue
            if title and link.startswith("https://"):
                news.append({"title": title[:200], "link": link, "source": source, "published": published.isoformat()})
    if not news:
        raise ValueError("nenhuma notícia encontrada")
    return sorted(news, key=lambda item: item["published"], reverse=True)[:10]


def market_data():
    return {"quotes": cached("cotações", 60, load_quotes), "indicators": cached("indicadores", 3600, load_indicators),
            "news": cached("notícias", 600, load_news), "updated_at": datetime.now(timezone.utc).isoformat()}


def market_answer(question):
    text = normalized_text(question)
    data = market_data()
    for quote in data["quotes"] or []:
        if mentions(text, quote["name"], quote["code"]):
            trend = "subindo" if quote["change"] > 0 else "caindo" if quote["change"] < 0 else "estável"
            change = f"{abs(quote['change']):.2f}".replace(".", ",")
            return (f"O {quote['name'].lower()} está em {format_brl(quote['value'])} agora, {trend} "
                    f"{change}% hoje. Veja mais na aba Mercado.")
    for item in data["indicators"] or []:
        if mentions(text, item["name"].split()[0], *(("ipca", "inflacao") if "IPCA" in item["name"] else ())):
            value = f"{item['value']:.2f}".replace(".", ",")
            return f"{item['name']}: {value}{item['unit']}, segundo o Banco Central. {item['about']}"
    return None


def read_goal(data):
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

    def do_GET(self):
        self.run_safely(self.handle_get)

    def do_POST(self):
        self.run_safely(self.handle_post)

    def do_PATCH(self):
        self.run_safely(self.handle_patch)

    def health(self):
        report = {"vercel": ON_VERCEL, "variaveis_faltando": MISSING_SETTINGS, "banco": "não testado",
                  "erros_mercado": MARKET_ERRORS}
        if not MISSING_SETTINGS:
            try:
                ensure_db()
                report["banco"] = "ok"
            except Exception as error:
                report["banco"] = f"erro: {type(error).__name__}: {error}"
        return self.send_json(report, 200 if report["banco"] == "ok" else 500)

    def run_safely(self, handler):
        try:
            path = urlparse(self.path).path
            if path == "/api/health":
                return self.health()
            if path.startswith("/api/"):
                if MISSING_SETTINGS:
                    return self.send_json({"error": "Configure no Vercel as variáveis: " + ", ".join(MISSING_SETTINGS)}, 500)
                ensure_db()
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
        allowed = path in PUBLIC_FILES or IMAGES in target.parents
        if allowed and target.is_file():
            status = 200
            content = target.read_bytes()
            mime = MIME_TYPES.get(target.suffix.lower(), "application/octet-stream")
        else:
            status = 404
            content = "Página não encontrada.".encode()
            mime = "text/plain; charset=utf-8"
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def handle_get(self):
        path = unquote(urlparse(self.path).path)
        if path == "/api/market":
            return self.send_json(market_data())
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
                planned = db.execute("SELECT * FROM planned_expenses WHERE user_id=? AND paid=0 ORDER BY due_on, id",
                                     (uid,)).fetchall()
            return self.send_json({"user": public_user(user), "transactions": tx, "goals": goals,
                                   "planned": planned, "month": current_month()})
        if path == "/api/cron/reminders":
            secret = os.environ.get("CRON_SECRET", "")
            if not secret or not hmac.compare_digest(self.headers.get("Authorization", "").encode(), f"Bearer {secret}".encode()):
                return self.send_json({"error": "Não autorizado."}, 401)
            return self.send_json({"sent": send_reminders()})
        if path.startswith("/api/"):
            return self.send_json({"error": "Rota não encontrada."}, 404)
        return self.send_file(path)

    def handle_post(self):
        path = urlparse(self.path).path
        try:
            data = self.body()
        except ValueError:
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
            try:
                with connect() as db:
                    uid = db.execute("INSERT INTO users(name,email,password,salary) VALUES(?,?,?,?)",
                                     (name, email, password_hash(password), salary)).lastrowid
                    if salary > 0:
                        db.execute("INSERT INTO transactions(user_id,title,category,kind,amount,happened_on,recurring) VALUES(?,?,?,?,?,?,?)",
                                   (uid, "Salário mensal", "Salário", "income", salary, brazil_today().isoformat(), 0))
            except IntegrityError:
                return self.send_json({"error": "Este e-mail já está cadastrado. Entre na sua conta."}, 409)
            sent = self.send_code_for(uid)
            return self.send_json(self.verify_payload(email, sent), 201)
        if path == "/api/login":
            email = str(data.get("email", "")).strip().lower()
            with connect() as db:
                user = db.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
            if not user or not verify_password(str(data.get("password", "")), user["password"]):
                return self.send_json({"error": "E-mail ou senha incorretos."}, 401)
            if not user["email_verified"]:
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
            return self.send_json({"ok": True}, headers={"Set-Cookie": self.set_session(user["id"])})
        if path == "/api/forgot-password":
            email = str(data.get("email", "")).strip().lower()
            message = f"Se {email} estiver cadastrado, enviamos um código de 6 dígitos. Confira também o spam."
            with connect() as db:
                user = db.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
            if user and email != "demo@mindfinance.app":
                try:
                    with connect() as db:
                        send_verification_code(db, user, reset=True)
                except (OSError, smtplib.SMTPException) as error:
                    print(f"Não foi possível enviar o e-mail: {error}")
                    return self.send_json({"error": "Não conseguimos enviar o e-mail agora. Tente novamente em instantes."}, 503)
            return self.send_json({"ok": True, "message": message})
        if path == "/api/reset-password":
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
                return self.send_json({"error": transaction_error(data)}, 400)
            with connect() as db:
                result = db.execute(
                    "INSERT INTO transactions(user_id,title,category,kind,amount,happened_on,recurring) VALUES(?,?,?,?,?,?,?)",
                    (uid, *values)
                )
                row = db.execute("SELECT * FROM transactions WHERE id=? AND user_id=?", (result.lastrowid, uid)).fetchone()
                if row["recurring"]:
                    add_fixed_planned(db, uid, row["title"], row["category"], row["amount"], row["happened_on"])
            return self.send_json({"transaction": row}, 201)
        delete_match = re.fullmatch(r"/api/transactions/(\d+)/delete", path)
        if delete_match:
            transaction_id = int(delete_match.group(1))
            with connect() as db:
                item = db.execute("SELECT * FROM transactions WHERE id=? AND user_id=?", (transaction_id, uid)).fetchone()
                if item is None:
                    return self.send_json({"error": "Lançamento não encontrado."}, 404)
                if item["category"] == "Metas":
                    db.execute("UPDATE goals SET saved=GREATEST(saved-?,0) WHERE user_id=? AND CONCAT('Meta: ',title)=?",
                               (item["amount"], uid, item["title"]))
                db.execute("DELETE FROM transactions WHERE id=? AND user_id=?", (transaction_id, uid))
            return self.send_json({"ok": True})
        if path == "/api/planned":
            values = read_planned(data)
            if values is None:
                return self.send_json({"error": "Informe descrição, categoria e data de vencimento válidas."}, 400)
            variable = 1 if values[2] == 0 else 0
            with connect() as db:
                result = db.execute(
                    "INSERT INTO planned_expenses(user_id,title,category,amount,due_on,due_day,recurring,variable) "
                    "VALUES(?,?,?,?,?,?,?,?)",
                    (uid, *values, variable)
                )
                row = db.execute("SELECT * FROM planned_expenses WHERE id=? AND user_id=?",
                                 (result.lastrowid, uid)).fetchone()
            return self.send_json({"planned": row}, 201)
        planned_match = re.fullmatch(r"/api/planned/(\d+)/(pay|delete)", path)
        if planned_match:
            planned_id = int(planned_match.group(1))
            with connect() as db:
                item = db.execute("SELECT * FROM planned_expenses WHERE id=? AND user_id=? AND paid=0",
                                  (planned_id, uid)).fetchone()
                if item is None:
                    return self.send_json({"error": "Despesa prevista não encontrada."}, 404)
                if planned_match.group(2) == "pay":
                    if float(item["amount"]) == 0:
                        return self.send_json({"error": "Informe o valor da conta antes de marcar como paga."}, 400)
                    db.execute(
                        "INSERT INTO transactions(user_id,title,category,kind,amount,happened_on,recurring) VALUES(?,?,?,?,?,?,?)",
                        (uid, item["title"], item["category"], "expense", item["amount"], brazil_today().isoformat(),
                         item["recurring"])
                    )
                    if item["recurring"]:
                        next_due = next_month_due(date.fromisoformat(item["due_on"]), item["due_day"])
                        next_amount = 0 if item["variable"] else item["amount"]
                        db.execute("UPDATE planned_expenses SET due_on=?, amount=? WHERE id=? AND user_id=?",
                                   (next_due.isoformat(), next_amount, planned_id, uid))
                    else:
                        db.execute("UPDATE planned_expenses SET paid=1 WHERE id=? AND user_id=?", (planned_id, uid))
                else:
                    db.execute("DELETE FROM planned_expenses WHERE id=? AND user_id=?", (planned_id, uid))
            return self.send_json({"ok": True})
        finish_match = re.fullmatch(r"/api/goals/(\d+)/finish", path)
        if finish_match:
            goal_id = int(finish_match.group(1))
            with connect() as db:
                db.execute("UPDATE goals SET done=? WHERE id=? AND user_id=?", (1 if data.get("done") else 0, goal_id, uid))
                row = db.execute("SELECT * FROM goals WHERE id=? AND user_id=?", (goal_id, uid)).fetchone()
            if row is None:
                return self.send_json({"error": "Meta não encontrada."}, 404)
            return self.send_json({"goal": row})
        deposit_match = re.fullmatch(r"/api/goals/(\d+)/deposit", path)
        if deposit_match:
            amount = read_amount(data.get("amount"))
            if not amount:
                return self.send_json({"error": "Informe um valor maior que zero."}, 400)
            goal_id = int(deposit_match.group(1))
            with connect() as db:
                goal = db.execute("SELECT * FROM goals WHERE id=? AND user_id=?", (goal_id, uid)).fetchone()
                if goal is None:
                    return self.send_json({"error": "Meta não encontrada."}, 404)
                if goal["done"]:
                    return self.send_json({"error": "Esta meta já foi finalizada. Reabra a meta para guardar mais."}, 400)
                if float(goal["saved"]) + amount > MAX_AMOUNT:
                    return self.send_json({"error": "O valor máximo permitido é R$ 9.999.999.999,99."}, 400)
                db.execute("UPDATE goals SET saved=saved+? WHERE id=? AND user_id=?", (amount, goal_id, uid))
                db.execute(
                    "INSERT INTO transactions(user_id,title,category,kind,amount,happened_on,recurring) VALUES(?,?,?,?,?,?,?)",
                    (uid, f"Meta: {goal['title']}"[:100], "Metas", "expense", amount, brazil_today().isoformat(), 0)
                )
                row = db.execute("SELECT * FROM goals WHERE id=? AND user_id=?", (goal_id, uid)).fetchone()
            return self.send_json({"goal": row}, 201)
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

        first_name = None
        if data.get("requires_account"):
            uid = self.user_id()
            if uid is not None:
                with connect() as db:
                    row = db.execute("SELECT name, email FROM users WHERE id=?", (uid,)).fetchone()
                if row:
                    first_name = "visitante" if row["email"] == "demo@mindfinance.app" else row["name"].split()[0]
        chat = small_talk(question, first_name)
        if chat:
            return self.send_json({"answer": chat})

        if delete_intent(question):
            uid = self.user_id() if data.get("requires_account") else None
            if uid is None:
                return self.send_json({"answer": "Para eu excluir lançamentos, entre na sua conta primeiro."})
            with connect() as db:
                transactions = db.execute("SELECT * FROM transactions WHERE user_id=? ORDER BY happened_on DESC, id DESC",
                                          (uid,)).fetchall()
            item = find_transaction(question, transactions)
            if item is None:
                return self.send_json({"answer": (
                    "Não encontrei esse lançamento. Diga o nome ou o valor, por exemplo: "
                    "“exclui o lançamento do mercado de 50 reais” ou “remove o último lançamento”."
                )})
            return self.send_json({"answer": delete_message(item), "draft": {"delete_transaction": {
                "id": item["id"], "title": item["title"], "amount": float(item["amount"])}}})

        if mentions(normalized_text(question), "dolar", "euro", "bitcoin", "selic", "cdi", "ipca", "inflacao", "cotacao"):
            answer = market_answer(question)
            if answer:
                return self.send_json({"answer": answer})

        planned_kind = planned_intent(question)
        if planned_kind:
            uid = self.user_id() if data.get("requires_account") else None
            if uid is None:
                return self.send_json({"answer": "Para eu ver ou cadastrar suas contas a pagar, entre na sua conta primeiro."})
            with connect() as db:
                planned = db.execute("SELECT * FROM planned_expenses WHERE user_id=? AND paid=0 ORDER BY due_on, id",
                                     (uid,)).fetchall()
            if planned_kind == "list":
                return self.send_json({"answer": planned_list_answer(question, planned)})
            if planned_kind == "cancel":
                fixed = [item for item in planned if item["recurring"]]
                if not fixed:
                    return self.send_json({"answer": "Você não tem despesas fixas cadastradas em Despesas previstas."})
                item = find_by_title(question, fixed, single_fallback=False)
                if item is None:
                    names = ", ".join(f"“{entry['title']}”" for entry in fixed)
                    return self.send_json({"answer": f"Não encontrei uma despesa fixa com esse nome. Suas despesas fixas são: {names}."})
                return self.send_json({"answer": (
                    f"Quer encerrar a despesa fixa “{item['title']}”? Ela deixa de aparecer nos próximos meses e para de "
                    "gerar lembretes. Os pagamentos já feitos continuam nos lançamentos."
                ), "draft": {"cancel_planned": {"id": item["id"], "title": item["title"]}}})
            if parse_brl(question) is None and re.search(r"\d", DATE_PATTERN.sub(" ", question)):
                return self.send_json({"answer": "Esse valor não é válido. O máximo permitido é R$ 9.999.999.999,99."})
            draft = draft_planned(question)
            if draft is None:
                return self.send_json({"answer": (
                    "Para cadastrar uma conta a pagar, diga o nome e o dia do vencimento, por exemplo: "
                    "“lembra da fatura do cartão dia 10” ou “conta de luz de 120 reais dia 15”."
                )})
            return self.send_json({"answer": planned_draft_message(draft), "draft": {"planned": draft}})

        action = assistant_action(question)
        if action == "goal":
            return self.send_json({"answer": (
                "Não consigo criar nem alterar metas por aqui. Para isso, abra o menu de três barras e "
                "entre em Metas: lá você pode criar uma nova meta ou editar uma que já existe. "
                "Se quiser guardar dinheiro numa meta, é só me dizer, por exemplo: “guarda 100 reais na meta viagem”."
            )})
        if action == "deposit":
            uid = self.user_id() if data.get("requires_account") else None
            if uid is None:
                return self.send_json({"answer": "Para eu guardar dinheiro nas suas metas, entre na sua conta primeiro."})
            with connect() as db:
                all_goals = db.execute("SELECT id, title, done FROM goals WHERE user_id=? ORDER BY id", (uid,)).fetchall()
            goals = [item for item in all_goals if not item["done"]]
            finished = find_by_title(question, [item for item in all_goals if item["done"]], single_fallback=False)
            goal = find_by_title(question, goals, single_fallback=False)
            if finished and not goal:
                return self.send_json({"answer": f"A meta “{finished['title']}” já foi finalizada. Para guardar mais nela, abra Metas e clique em Reabrir."})
            if not goals:
                return self.send_json({"answer": "Você ainda não tem metas. Crie uma na aba Metas e depois me peça para guardar um valor nela."})
            amount = parse_brl(question)
            if not amount:
                return self.send_json({"answer": "Não encontrei o valor. Tente, por exemplo: “guarda 100 reais na meta viagem”."})
            goal = goal or (goals[0] if len(goals) == 1 else None)
            if goal is None:
                names = ", ".join(f"“{item['title']}”" for item in goals)
                return self.send_json({"answer": f"Em qual meta? Suas metas são: {names}. Diga o nome junto com o valor."})
            draft = {"goal_id": goal["id"], "goal_title": goal["title"], "amount": amount}
            return self.send_json({"answer": (
                f"Vou guardar {format_brl(amount)} na meta “{goal['title']}”. "
                "Esse valor sai do seu saldo e aparece nos lançamentos como Metas. Confirma?"
            ), "draft": draft})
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
            return self.send_json({"answer": draft_message(draft), "draft": draft})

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
                "SELECT title, target, saved, due_on FROM goals WHERE user_id=? AND done=0 ORDER BY id DESC",
                (uid,),
            ).fetchall()
            history = db.execute(
                "SELECT title, category, kind, amount, happened_on FROM transactions WHERE user_id=? "
                "ORDER BY happened_on DESC, id DESC",
                (uid,),
            ).fetchall()
        answer = history_answer(question, user, history) or personal_assistant_answer(question, user, transactions, goals)
        return self.send_json({"answer": answer})

    def handle_patch(self):
        path = unquote(urlparse(self.path).path)
        transaction_match = re.fullmatch(r"/api/transactions/(\d+)", path)
        goal_match = re.fullmatch(r"/api/goals/(\d+)", path)
        planned_match = re.fullmatch(r"/api/planned/(\d+)", path)
        if path != "/api/settings" and not goal_match and not transaction_match and not planned_match:
            return self.send_json({"error": "Rota não encontrada."}, 404)
        uid = self.require_user()
        if uid is None:
            return
        try:
            data = self.body()
        except ValueError:
            return self.send_json({"error": "Confira os dados enviados."}, 400)
        if planned_match:
            values = read_planned(data)
            if values is None:
                return self.send_json({"error": "Informe descrição, categoria e data de vencimento válidas."}, 400)
            planned_id = int(planned_match.group(1))
            with connect() as db:
                item = db.execute("SELECT * FROM planned_expenses WHERE id=? AND user_id=? AND paid=0",
                                  (planned_id, uid)).fetchone()
                if item is None:
                    return self.send_json({"error": "Despesa prevista não encontrada."}, 404)
                variable = 1 if item["variable"] or values[2] == 0 else 0
                db.execute("UPDATE planned_expenses SET title=?,category=?,amount=?,due_on=?,due_day=?,recurring=?,variable=? "
                           "WHERE id=? AND user_id=?", (*values, variable, planned_id, uid))
                row = db.execute("SELECT * FROM planned_expenses WHERE id=? AND user_id=?", (planned_id, uid)).fetchone()
            return self.send_json({"planned": row})
        if transaction_match:
            with connect() as db:
                old = db.execute("SELECT category, title, recurring FROM transactions WHERE id=? AND user_id=?",
                                 (int(transaction_match.group(1)), uid)).fetchone()
            if old and old["category"] == "Metas":
                return self.send_json({"error": "Valores guardados em metas não podem ser editados aqui."}, 400)
            values = read_transaction(data)
            if values is None:
                return self.send_json({"error": transaction_error(data)}, 400)
            transaction_id = int(transaction_match.group(1))
            with connect() as db:
                db.execute(
                    "UPDATE transactions SET title=?,category=?,kind=?,amount=?,happened_on=?,recurring=? WHERE id=? AND user_id=?",
                    (*values, transaction_id, uid)
                )
                row = db.execute("SELECT * FROM transactions WHERE id=? AND user_id=?", (transaction_id, uid)).fetchone()
                if row and old["recurring"] and not row["recurring"]:
                    db.execute("DELETE FROM planned_expenses WHERE user_id=? AND recurring=1 AND paid=0 AND LOWER(title)=?",
                               (uid, old["title"].strip().lower()))
                if row and row["recurring"] and not old["recurring"]:
                    add_fixed_planned(db, uid, row["title"], row["category"], row["amount"], row["happened_on"])
            if row is None:
                return self.send_json({"error": "Lançamento não encontrado."}, 404)
            return self.send_json({"transaction": row})
        if goal_match:
            values = read_goal(data)
            if values is None:
                return self.send_json({"error": "Informe nome, valor-alvo, progresso e data válidos."}, 400)
            goal_id = int(goal_match.group(1))
            with connect() as db:
                old = db.execute("SELECT title FROM goals WHERE id=? AND user_id=?", (goal_id, uid)).fetchone()
                db.execute("UPDATE goals SET title=?,target=?,saved=?,due_on=? WHERE id=? AND user_id=?",
                           (*values, goal_id, uid))
                if old and old["title"] != values[0]:
                    db.execute("UPDATE transactions SET title=? WHERE user_id=? AND category='Metas' AND title=?",
                               (f"Meta: {values[0]}"[:100], uid, f"Meta: {old['title']}"[:100]))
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

    def __init__(self, request_bytes):
        self.request = io.BytesIO(request_bytes)
        self.response = io.BytesIO()

    def makefile(self, mode, *args, **kwargs):
        return self.request if "r" in mode else self.response

    def sendall(self, data):
        self.response.write(data)


def app(environ, start_response):
    path = environ.get("PATH_INFO", "/") or "/"
    if environ.get("QUERY_STRING"):
        path += "?" + environ["QUERY_STRING"]
    length = int(environ.get("CONTENT_LENGTH") or 0)
    body = environ["wsgi.input"].read(length) if length else b""
    lines = [f"{environ.get('REQUEST_METHOD', 'GET')} {path} HTTP/1.1",
             f"Content-Length: {len(body)}",
             f"Content-Type: {environ.get('CONTENT_TYPE', '')}",
             f"Cookie: {environ.get('HTTP_COOKIE', '')}",
             f"Authorization: {environ.get('HTTP_AUTHORIZATION', '')}"]
    raw_request = ("\r\n".join(lines) + "\r\n\r\n").encode() + body

    connection = _FakeSocket(raw_request)
    Handler(connection, ("127.0.0.1", 0), None)

    head, _, response_body = connection.response.getvalue().partition(b"\r\n\r\n")
    status_line, *header_lines = head.decode("iso-8859-1").split("\r\n")
    hop_by_hop = {"connection", "keep-alive", "transfer-encoding", "upgrade"}
    headers = [tuple(line.split(": ", 1)) for line in header_lines
               if ": " in line and line.split(":", 1)[0].lower() not in hop_by_hop]
    start_response(status_line.split(" ", 1)[1], headers)
    return [response_body]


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
    threading.Thread(target=reminder_loop, daemon=True).start()
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
